"""Real Linux systemd/cgroup-v2 session backend (THR-207 Slice B).

Implements the :class:`SessionBackend` protocol with **real systemd/cgroup
operations** — no OS/version inference:

* ``probe`` creates a harmless transient scope with tiny non-triggering
  limits (``MemoryMax``/``TasksMax``/``CPUQuota``), verifies the unit's
  ``ControlGroup``, the applied limit files (``memory.max``/``pids.max``/
  ``cpu.max``), live membership, and the authoritative counters
  (``memory.current``/``memory.peak``/``pids.peak``/``pids.current``/``cpu.stat``), then
  explicitly stops the scope, verifies cgroup emptiness, and removes the
  probe slice. It reports a capability as ``guaranteed`` **only** for what
  was actually created, applied, and verified; anything else stays
  ``unavailable`` (missing enforcement tightens admission, never widens it).
* ``launch`` runs the target into a per-session transient scope under the
  aggregate HappyRanch slice (``systemd-run --user --scope`` preserves the
  blocking stdio/PID model) and verifies the launched process's cgroup
  membership.
* ``finish`` **explicitly stops the whole scope on every terminal path,
  clean success included**, waits within the measured grace, escalates to
  ``KILL`` when the unit is still active, and verifies cgroup emptiness
  before declaring quiescence. Verified residue that survives a guaranteed
  cleanup is reported as :class:`SurvivorRecord` — the supervisor's
  ``ResidueAccountant`` blocks admission on ``kills_tree_guaranteed``
  residue until reconciliation.
* Counters are captured **while the scope is alive**: a per-session exit-
  watcher thread opens the authoritative kernel counter files
  (``memory.peak``, ``cpu.stat`` ``usage_usec``, ``pids.peak``)
  **independently** — an absent old-kernel ``pids.peak`` never discards
  the guaranteed memory/CPU capture and never invents provenance — and is
  woken by a deterministic exit notification (``pidfd`` poll, with a
  ``waitid(WNOWAIT)`` fallback; no polling cadence for the exit itself) at
  the instant the contained process exits. It preads the final counters
  before systemd garbage-collects the transient scope's cgroup (live
  evidence: the cgroup directory survives the exit by only ~0.3–0.6 ms,
  long before ``finish`` runs on a clean-success path, while the exit-
  instant preads take ~10–30 us on the open fds) and carries that
  immutable observation through wait/reap and actual
  drain/cancellation/cleanup into the finish-time receipt with honest
  KERNEL provenance. ``finish``'s own pre-stop read remains the
  authoritative fallback for paths where the process is still running at
  finish time (user cancellation / daemon drain). ``pids.current`` is only
  a best-effort live membership count — never labeled an authoritative
  kernel peak (an empty-tree teardown value of 0 must not masquerade as
  one); without ``pids.peak`` it is merged honestly with sampled evidence
  under ``sampled`` provenance. A cgroup that has vanished at finish time
  is never silently treated as verified evidence: it is recorded as an
  explicit ``cgroup_vanished`` event, and quiescence is only claimed when
  the unit state is positively terminal (an UNKNOWN unit-state
  interrogation still fails closed to ``INCOMPLETE``).

Slice B applies **no resource limits** to session scopes (the policy
snapshot carries no approved limit values — 16/64/72/4096/2800 remain
unapproved measurement candidates); the probe proves the enforcement
machinery itself works, and lifecycle containment (launch inside the scope,
whole-tree stop, emptiness verification) is what Slice B wires.

Slice C (THR-207) ships the founder-approved **fixed initial Linux
enforcement policy** for real session scopes: task sessions get
``MemoryHigh=14G`` / ``MemoryMax=24G`` and thread/dream/wake/schedule (and
any unknown kind, conservatively) get ``MemoryHigh=2G`` / ``MemoryMax=4G``,
with ``TasksMax=1024`` for every supervised session and **no ``CPUQuota``**
(see ``runtime/platform/enforcement_policy.py``). The immutable per-
invocation envelope is resolved from the existing ``AdmissionRequest``
``invocation_kind`` at ``prepare``/``launch`` and verified as applied to the
scope's cgroup at launch (fail-closed). The probe's deliberately tiny
probe-only limit values (16M/4/10% incl. ``CPUQuota``) are untouched and
are never confused with real session policy.
"""

from __future__ import annotations

import logging
import os
import select
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable

from runtime.platform.enforcement_policy import enforcement_policy_for
from runtime.platform._codex_gate import _current, _TaskOwner, _TaskPending, _TaskRunning, _TaskArgs
from runtime.platform.process_census import (
    LinuxProcReader,
    ProcessTreeCensus,
    is_zombie,
    merge_sample_peaks,
    sample_gaps,
)
from runtime.platform.session_backend import (
    BackendError,
    BackendLaunchError,
    BackendPrepareError,
    Capability,
    CapabilityLevel,
    CapabilityReport,
    CleanupStatus,
    CleanupIdentity,
    CleanupObservation,
    CleanupProcessCheck,
    CleanupTarget,
    MeasurementProvenance,
    PendingHandle,
    Receipt,
    RecoveryResult,
    ResourceSample,
    RunningHandle,
    SessionBackend,
    SurvivorRecord,
)

if TYPE_CHECKING:
    from runtime.platform.enforcement_policy import SessionEnforcementPolicy

logger = logging.getLogger(__name__)

_BACKEND_NAME = "linux-systemd-cgroup-v2"
_BACKEND_VERSION = "0.1"
_UNIT_PREFIX = "happyranch-session-"
_PROBE_UNIT_PREFIX = "happyranch-probe-"
# PID counts the kernel reports are always non-negative; a negative parseable
# value is semantically invalid and must be treated as absent (see
# ``_read_counters``) rather than trusted as authoritative evidence.
_NON_NEGATIVE_PID_COUNTERS = frozenset({"pids.current", "pids.peak"})
_ENFORCEMENT_PROPERTIES = (
    # 16M / 4 tasks / 10% CPU: small enough to prove the property applies,
    # large enough that the probe's own `sleep` pair is never OOM-killed
    # (a 1M limit reliably OOM-kills the probe scope itself).
    ("MemoryMax", "16M"),
    ("TasksMax", "4"),
    ("CPUQuota", "10%"),
)


def _kernel_max(*values: int | float | None) -> int | float | None:
    """Max of the valid kernel-counter observations (``None`` when none).

    The authoritative kernel counters are monotonic (``memory.peak`` /
    ``pids.peak`` are high-water marks, ``cpu.stat`` ``usage_usec`` is
    cumulative), so the max over the exit-watcher's capture and the
    finish-time pre-stop read is the best available KERNEL value.
    """
    valid = [v for v in values if v is not None]
    return max(valid) if valid else None


# Bounded grace for ``finish`` to wait for the exit-watcher's immutable
# observation when the contained process has already exited (the clean
# success / timeout paths where systemd collects the transient scope ~0.3–
# 0.6 ms after the exit-instant read). The watcher does a few microseconds
# of file reads after its exit notification wakes, so this bound is
# generous; a still-running process (user cancellation / daemon drain)
# never blocks on it.
_EXIT_CAPTURE_GRACE = 0.25

# Cadence of the exit-watcher's live ``pread`` of the authoritative kernel
# counter files while the contained process runs, used as the timeout of the
# ``pidfd`` poll between live reads. The exit-instant read (deterministic
# ``pidfd``/``waitid`` wake at process exit) is the authoritative capture;
# the last live read is only the honest fallback when that exit-instant read
# loses the race against systemd's collection of the transient scope (the
# cgroup directory can vanish within microseconds of the process exiting).
_EXIT_CAPTURE_POLL = 0.05


@dataclass(frozen=True)
class _KernelObservation:
    """Immutable authoritative kernel counters captured at the process-exit
    instant while the scope's cgroup was still valid.

    The transient scope's cgroup is collected by systemd milliseconds after
    the contained process exits — long before ``finish`` runs on a clean-
    success path — so the exit-watcher reads these counters in a thread
    woken by a deterministic exit notification (``pidfd`` poll / ``waitid``
    — no polling cadence for the exit itself) and carries the result
    through wait/reap and actual drain/cancellation/cleanup into the
    finish-time receipt. The three counter files are opened and read
    **independently**, so final-read validity is tracked **per counter**
    (``final_read_ok_memory`` / ``final_read_ok_cpu`` /
    ``final_read_ok_pids``): a counter whose exit-instant read succeeded
    holds the authoritative final total/peak; a counter whose exit-instant
    read lost the collection race retains only its last-live value while
    the scope was alive — a genuine kernel-sourced reading that may
    undercount the terminal window, never the authoritative final value.
    ``finish`` downgrades such a retained value (honest non-KERNEL
    provenance) and records a precise per-counter ``capture_final_read_lost``
    event instead of silently labeling it authoritative merely because
    another counter's final read succeeded.
    """

    captured_at: float
    memory_peak_bytes: int | None
    cpu_total_seconds: float | None
    process_peak: int | None
    final_read_ok_memory: bool = False
    final_read_ok_cpu: bool = False
    final_read_ok_pids: bool = False


@dataclass
class _LaunchState:
    """Per-session launch state captured at launch for finish-time checks."""

    unit: str
    cgroup: str
    root_pid: int
    started_at: float
    invocation_id: str = ""
    observation: _KernelObservation | None = None
    capture_done: threading.Event = field(default_factory=threading.Event)
    cleanup_processes: tuple[CleanupIdentity, ...] = ()
    watcher: threading.Thread | None = None
    task_attempt: object | None = None


@dataclass(frozen=True)
class _UnitState:
    active: str = "unknown"
    sub: str = "unknown"
    result: str = "unknown"
    invocation: str = ""
    cgroup: str = ""

    @property
    def terminal(self) -> bool:
        return self.result in ("ok", "not_found") and self.active in ("inactive", "failed")


class LinuxSystemdBackend:
    """Real systemd/cgroup-v2 :class:`SessionBackend`.

    All systemd interactions shell out to the OS-shipped ``systemd-run`` /
    ``systemctl`` (no new dependency) and are injectable for deterministic
    unit tests. Every capability in the report is backed by an actual
    operation the probe performed and verified on the daemon's host.
    """

    name = _BACKEND_NAME

    def __init__(
        self,
        *,
        systemd_run: str = "systemd-run",
        systemctl: str = "systemctl",
        cgroup_root: str | os.PathLike = "/sys/fs/cgroup",
        slice_name: str = "happyranch.slice",
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        proc_reader: LinuxProcReader | None = None,
        max_launch_wait: float = 2.0,
    ) -> None:
        self._systemd_run = systemd_run
        self._systemctl_bin = systemctl
        self._cgroup_root = os.fspath(cgroup_root)
        self._slice_name = slice_name
        self._monotonic = monotonic
        self._sleep = sleep
        self._reader = proc_reader or LinuxProcReader()
        self._census = ProcessTreeCensus(self._reader)
        self._max_launch_wait = max_launch_wait
        self._launched: dict[str, _LaunchState] = {}
        self._launched_lock = threading.Lock()

    # ── shell-outs (single-line argv; injectable) ──────────────────

    def _run(self, argv: list[str], timeout: float = 10.0) -> tuple[int, str]:
        """Run one systemd command; returns (returncode, stdout+stderr)."""
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            return -1, f"timeout after {timeout}s: {' '.join(argv)}"
        except OSError as exc:
            return -1, f"cannot execute {' '.join(argv)}: {exc}"

    def _systemctl(self, *args: str, timeout: float = 10.0) -> tuple[int, str]:
        return self._run([self._systemctl_bin, "--user", *args], timeout=timeout)

    def _systemd_run_scope(
        self,
        unit: str,
        slice_name: str,
        argv: tuple[str, ...],
        *,
        properties: tuple[tuple[str, str], ...] = (),
        spec_stdin,
        spec_stdout,
        spec_stderr,
        spec_text: bool,
        spec_cwd: str,
        spec_env,
    ) -> subprocess.Popen:
        cmd = self.scope_argv(unit, slice_name, argv, properties=properties)
        env = dict(os.environ)
        if spec_env:
            env.update(spec_env)
        token = _current.get()
        expected = token is not None and token.attempt is not None and token.attempt.pending.token == unit
        if expected or isinstance(argv, _TaskArgs):
            if not expected or not isinstance(argv, _TaskArgs):
                raise BackendLaunchError("Codex scope marker lost")
            return token.attempt.create(cmd, dict(cwd=spec_cwd or ".", env=env, stdin=spec_stdin,
                                                  stdout=spec_stdout, stderr=spec_stderr, text=spec_text), argv)
        return subprocess.Popen(
            cmd,
            cwd=spec_cwd or ".",
            env=env,
            stdin=spec_stdin,
            stdout=spec_stdout,
            stderr=spec_stderr,
            text=spec_text,
        )

    def scope_argv(
        self, unit: str, slice_name: str, argv: tuple[str, ...], *,
        properties: tuple[tuple[str, str], ...] = (),
        quiet: bool = False,
    ) -> list[str]:
        """Shared native launch for synchronous sessions and asyncio jobs."""
        cmd = [
            self._systemd_run,
            "--user",
            "--scope",
            f"--unit={unit}",
            f"--slice={slice_name}",
        ]
        if quiet:
            cmd.append('--quiet')
        for name, value in properties:
            cmd.append(f"--property={name}={value}")
        cmd.append("--")
        cmd.extend(argv)
        return cmd

    # ── capability probe (real operations, no residue) ─────────────

    def probe(self) -> CapabilityReport:
        """Operationally probe the daemon's actual environment.

        Bounded, leaves no residue, and reports only capabilities that were
        created, applied, and verified on this host."""
        started = self._monotonic()
        try:
            code, out = self._systemctl("is-system-running", timeout=10)
            if code not in (0, 1):
                return self._unhealthy(
                    started, f"systemd user manager unreachable ({code}: {out.strip()[:200]})"
                )
            controllers = self._cgroup_v2_controllers()
            if controllers is None:
                return self._unhealthy(started, "cgroup v2 not mounted/readable")
            missing = {"memory", "pids", "cpu"} - controllers
            if missing:
                return self._unhealthy(
                    started, f"cgroup v2 controllers missing: {sorted(missing)}"
                )
            caps, evidence = self._probe_scope_operations()
            if not caps:
                return self._unhealthy(started, evidence)
            return CapabilityReport(
                backend=_BACKEND_NAME,
                backend_version=_BACKEND_VERSION,
                capabilities=caps,
                evidence=evidence,
                probed_at=started,
                healthy=True,
            )
        except Exception as exc:  # noqa: BLE001 — probe must degrade honestly
            return self._unhealthy(started, f"probe failed: {exc}")

    def _unhealthy(self, started: float, reason: str) -> CapabilityReport:
        return CapabilityReport(
            backend=_BACKEND_NAME,
            backend_version=_BACKEND_VERSION,
            capabilities={},
            evidence=f"linux backend unhealthy: {reason}",
            reason=reason,
            probed_at=started,
            healthy=False,
        )

    def _cgroup_v2_controllers(self) -> set[str] | None:
        try:
            with open(
                os.path.join(self._cgroup_root, "cgroup.controllers"),
                encoding="utf-8",
            ) as fh:
                return {tok for tok in fh.read().split()}
        except OSError:
            return None

    def _probe_scope_operations(self) -> tuple[dict[Capability, CapabilityLevel], str]:
        """Create + verify + tear down one transient probe scope.

        The scope carries a main process AND a descendant (the mandatory
        whole-tree shape), tiny non-triggering limits, and is verified for:
        ControlGroup resolution, applied limit files, live membership, and
        authoritative counter readability — then explicitly stopped with the
        cgroup verified empty and the probe slice removed. Returns
        (capabilities, evidence); an empty capability dict means unhealthy."""
        probe_id = f"{_PROBE_UNIT_PREFIX}{os.getpid()}-{uuid.uuid4().hex[:8]}"
        unit = f"{probe_id}.scope"
        slice_name = f"{probe_id}.slice"
        proc: subprocess.Popen | None = None
        try:
            proc = self._systemd_run_scope(
                unit,
                slice_name,
                ("sh", "-c", "sleep 30 & exec sleep 30"),
                properties=_ENFORCEMENT_PROPERTIES,
                spec_stdin=subprocess.DEVNULL,
                spec_stdout=subprocess.DEVNULL,
                spec_stderr=subprocess.DEVNULL,
                spec_text=True,
                spec_cwd=".",
                spec_env=None,
            )
            cg = self._wait_for_cgroup(unit, proc)
            if cg is None:
                return {}, f"probe scope {unit} never materialized"
            applied = self._applied_limits(cg)
            counters = self._read_counters(cg)
            members_before = self._cgroup_members(cg)
            ok, teardown_evidence = self._teardown_and_verify(unit, cg, grace=3.0)
            # Remove only the probe-owned chain, through its prefix root;
            # never cross into aggregate or configured backend slices.
            self._cleanup_probe_slice(slice_name)
            caps: dict[Capability, CapabilityLevel] = {}
            if all(
                applied.get(k) for k in ("memory.max", "pids.max", "cpu.max")
            ):
                caps[Capability.LIMITS_MEMORY] = CapabilityLevel.GUARANTEED
                caps[Capability.LIMITS_PIDS] = CapabilityLevel.GUARANTEED
                caps[Capability.LIMITS_CPU] = CapabilityLevel.GUARANTEED
            if ok and len(members_before) >= 2:
                caps[Capability.KILLS_TREE_GUARANTEED] = CapabilityLevel.GUARANTEED
            if "memory.peak" in counters:
                caps[Capability.REPORTS_MEMORY_PEAK] = CapabilityLevel.GUARANTEED
            elif counters.get("memory.current") is not None:
                caps[Capability.REPORTS_MEMORY_PEAK] = CapabilityLevel.BEST_EFFORT
            if counters.get("cpu.stat") is not None:
                caps[Capability.REPORTS_CPU_TOTAL] = CapabilityLevel.GUARANTEED
            if counters.get("pids.peak") is not None:
                caps[Capability.REPORTS_PROCESS_PEAK] = CapabilityLevel.GUARANTEED
            elif counters.get("pids.current") is not None:
                caps[Capability.REPORTS_PROCESS_PEAK] = CapabilityLevel.BEST_EFFORT
            evidence = (
                f"probe scope {unit}: cg={cg}, limits applied="
                f"{[k for k, v in applied.items() if v]}, counters="
                f"{sorted(counters)}, members_before={len(members_before)}, "
                f"teardown={teardown_evidence}"
            )
            return caps, evidence
        except Exception as exc:  # noqa: BLE001
            return {}, f"probe scope failed: {exc}"
        finally:
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except (ProcessLookupError, subprocess.TimeoutExpired, OSError):
                    pass
            # Best-effort residue removal even on a partial probe failure.
            self._systemctl("stop", unit, timeout=5)
            self._systemctl("reset-failed", unit, timeout=5)
            self._cleanup_probe_slice(slice_name)

    def _cleanup_probe_slice(self, slice_name: str) -> None:
        """Stop only the probe-owned slice chain, leaf to prefix root.

        systemd derives parent slices by splitting the unit name on ``-``
        (``a-b.slice`` sits under ``a.slice``). Only names at or below the
        root derived from ``_PROBE_UNIT_PREFIX`` are eligible; unrelated
        names and parents above that root are never stopped. End before the
        first candidate that is the configured backend slice or contains it:
        the configured name's dash-separated parts start with the candidate's
        whole parts. Neither the configured slice nor its ancestors are stopped."""
        if not slice_name.endswith(".slice"):
            return
        parts = slice_name[: -len(".slice")].split("-")
        probe_parts = _PROBE_UNIT_PREFIX.rstrip("-").split("-")
        if parts[:len(probe_parts)] != probe_parts:
            return
        for i in range(len(parts), len(probe_parts) - 1, -1):
            name = "-".join(parts[:i]) + ".slice"
            if self._slice_name.removesuffix(".slice").split("-")[:i] == parts[:i]:
                break
            self._systemctl("stop", name, timeout=5)

    def _wait_for_cgroup(
        self, unit: str, proc: subprocess.Popen, timeout: float | None = None
    ) -> str | None:
        """Resolve the unit's cgroup path, waiting for the scope to exist.

        Reads the launched process's own cgroup membership
        (``/proc/<pid>/cgroup``) — the direct membership proof — up to
        *timeout* (default ``max_launch_wait``). Returns the cgroup path
        relative to the cgroup root, or ``None`` if the scope never
        materialized."""
        timeout = self._max_launch_wait if timeout is None else timeout
        deadline = self._monotonic() + timeout
        while self._monotonic() < deadline:
            if proc.poll() is not None:
                return None  # process exited — no live scope to resolve
            cg = self._proc_cgroup(proc.pid)
            if cg is not None and unit in cg:
                return cg
            self._sleep(0.05)
        return None

    def _proc_cgroup(self, pid: int) -> str | None:
        """The launched process's cgroup path (relative to the cgroup root)."""
        try:
            with open(f"/proc/{pid}/cgroup", encoding="utf-8") as fh:
                line = fh.read().strip()
        except OSError:
            return None
        # Format: "0::/path" (cgroup v2) or "hierarchy:path:controllers" (v1).
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[2]:
            return parts[2]
        return None

    def _control_group_of(self, unit: str) -> str | None:
        code, out = self._systemctl("show", "-p", "ControlGroup", "--value", unit)
        cg = out.strip()
        return cg or None if code == 0 else None

    def _applied_limits(self, cg: str) -> dict[str, bool]:
        """Verify the enforcement property files hold applied values.

        ``MemoryMax=16M`` -> ``memory.max == 16777216``; ``TasksMax=4`` ->
        ``pids.max == 4``; ``CPUQuota=10%`` -> ``cpu.max == "10000 100000"``.
        """
        expected = {
            "memory.max": "16777216",
            "pids.max": "4",
            "cpu.max": "10000 100000",
        }
        applied: dict[str, bool] = {}
        for name, want in expected.items():
            got = self._read_file(cg, name)
            applied[name] = got is not None and got.split()[0] == want.split()[0]
        return applied

    def _session_limits_applied(
        self, cg: str, policy: "SessionEnforcementPolicy"
    ) -> tuple[bool, str]:
        """Verify the session enforcement envelope is applied to *cg*.

        Real-session Slice C check: the scope's cgroup files must hold the
        exact per-invocation envelope resolved from the ``AdmissionRequest``
        ``invocation_kind`` — ``memory.high`` (MemoryHigh soft throttle),
        ``memory.max`` (MemoryMax hard ceiling) and ``pids.max``
        (TasksMax). The ENTIRE normalized file value must equal the
        expected value exactly — a token-prefix match would silently accept
        a suffixed or extra-token value that was not the property that
        landed; any mismatch is a containment failure (fail-closed).
        ``_read_file`` strips the kernel's trailing newline / outer
        whitespace (the real cgroup v2 file shape), nothing else.
        ``CPUQuota`` is deliberately never emitted for real sessions, so
        ``cpu.max`` is not part of this verification.
        """
        expected = {
            "memory.high": str(policy.memory_high_bytes),
            "memory.max": str(policy.memory_max_bytes),
            "pids.max": str(policy.tasks_max),
        }
        missing: list[str] = []
        for name, want in expected.items():
            got = self._read_file(cg, name)
            if got is None or got != want:
                missing.append(f"{name}={got!r} (want {want})")
        if missing:
            return False, "; ".join(missing)
        return True, "envelope-applied"

    def _read_file(self, cg: str, name: str) -> str | None:
        try:
            with open(
                os.path.join(self._cgroup_root, cg.lstrip("/"), name),
                encoding="utf-8",
            ) as fh:
                return fh.read().strip()
        except OSError:
            return None

    def _read_counters(self, cg: str) -> dict[str, object]:
        """Authoritative cgroup counters for *cg* (empty when unreadable).

        Semantically invalid negative PID counts are treated as absent: the
        kernel never reports a negative membership/peak, and a negative value
        must never masquerade as authoritative KERNEL evidence (a
        ``pids.peak`` of ``-1`` must not earn KERNEL provenance nor a
        ``pids.current`` of ``-1`` contaminate the best-effort fallback).
        """
        counters: dict[str, object] = {}
        for name in (
            "memory.current",
            "memory.peak",
            "pids.current",
            "pids.peak",
            "pids.max",
        ):
            raw = self._read_file(cg, name)
            if raw is None:
                continue
            try:
                value = int(raw)
            except ValueError:
                continue
            if name in _NON_NEGATIVE_PID_COUNTERS and value < 0:
                continue
            counters[name] = value
        stat = self._read_file(cg, "cpu.stat")
        if stat is not None:
            usage = None
            for line in stat.splitlines():
                key, _, value = line.partition(" ")
                if key == "usage_usec":
                    usage = int(value)
                    break
            if usage is not None:
                counters["cpu.stat"] = usage / 1_000_000.0
        return counters

    def _cgroup_dir_exists(self, cg: str) -> bool:
        """True while the cgroup directory is still materialized on disk."""
        return os.path.isdir(os.path.join(self._cgroup_root, cg.lstrip("/")))

    def _cgroup_members(self, cg: str) -> dict[int, str] | None:
        """Complete hierarchical membership, or UNKNOWN (never filtered empty)."""
        members, _, complete, _ = self._cleanup_members(cg, self._monotonic() + 1.0)
        return members if complete else None

    def _open_cgroup(self, cg: str) -> int:
        """Walk from the configured root without following directory symlinks."""
        parts = cg.split("/")[1:]
        if not cg.startswith("/") or any(p in ("", ".", "..") for p in parts):
            raise OSError("invalid cgroup path")
        fd = os.open(self._cgroup_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            for part in parts:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=fd)
                os.close(fd)
                fd = child
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _cleanup_members(self, cg: str, deadline: float) -> tuple[dict[int, str], str, bool, tuple[int, int] | None]:
        members: dict[int, str] = {}
        groups, pids, size = 0, 0, 0
        identity = None

        def visit(fd: int) -> None:
            nonlocal groups, pids, size
            groups += 1
            if groups > 256 or self._monotonic() >= deadline:
                raise OSError("cgroup observation exhausted")
            procs = os.open("cgroup.procs", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                chunks = []
                while True:
                    chunk = os.read(procs, min(65536, 1048577 - size))
                    size += len(chunk)
                    if size > 1048576 or self._monotonic() >= deadline:
                        raise OSError("cgroup membership exhausted")
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
            finally:
                os.close(procs)
            for token in raw.decode("ascii").split():
                pids += 1
                if pids > 4096 or not token.isdecimal() or int(token) <= 0 or self._monotonic() >= deadline:
                    raise OSError("invalid or exhausted cgroup membership")
                pid = int(token)
                proc = self._reader.read_process(pid)
                if proc is None or proc.pid != pid or not proc.start_identity or proc.state is None:
                    raise OSError("unresolved cgroup member")
                if not is_zombie(proc.state):
                    if pid in members and members[pid] != proc.start_identity:
                        raise OSError("changed process identity")
                    members[pid] = proc.start_identity
            with os.scandir(fd) as entries:
                for entry in entries:
                    if self._monotonic() >= deadline:
                        raise OSError("cgroup observation exhausted")
                    if entry.is_symlink():
                        raise OSError("aliased cgroup entry")
                    if entry.is_dir(follow_symlinks=False):
                        child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                        dir_fd=fd)
                        try:
                            visit(child)
                        finally:
                            os.close(child)

        try:
            fd = self._open_cgroup(cg)
        except FileNotFoundError:
            return members, "absent", True, None
        except OSError:
            return members, "unknown", False, None
        try:
            info = os.fstat(fd)
            identity = (info.st_dev, info.st_ino)
            visit(fd)
            # One kernel hierarchy-wide empty witness closes the gap between
            # sequential descendant reads (a member can move/fork mid-walk).
            events_fd = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                events = os.read(events_fd, 513)
            finally:
                os.close(events_fd)
            populated = [line.split() for line in events.decode("ascii").splitlines()
                         if line.startswith("populated ")]
            if (len(events) > 512 or len(populated) != 1 or len(populated[0]) != 2
                    or populated[0][1] not in ("0", "1")
                    or (not members and populated[0][1] != "0")
                    or self._monotonic() >= deadline):
                raise OSError("unproven hierarchical emptiness")
            # A removed/replaced directory cannot authenticate the current path.
            current = self._open_cgroup(cg)
            try:
                info = os.fstat(current)
                if (info.st_dev, info.st_ino) != identity:
                    raise OSError("changed cgroup identity")
            finally:
                os.close(current)
            return members, "present", True, identity
        except (OSError, UnicodeError, ValueError):
            return members, "present", False, identity
        finally:
            os.close(fd)

    def _cleanup_unit(self, unit: str, deadline: float) -> _UnitState:
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            return _UnitState(result="timeout")
        try:
            result = subprocess.run([self._systemctl_bin, "--user", "show",
                "--property=LoadState,ActiveState,SubState,InvocationID,ControlGroup", unit],
                capture_output=True, text=True, timeout=remaining)
        except subprocess.TimeoutExpired:
            return _UnitState(result="timeout")
        except OSError:
            return _UnitState(result="error")
        # Diagnostics never enter the state parser, receipt or recovery record.
        if result.returncode != 0:
            return _UnitState(result="error")
        values = {}
        for line in result.stdout.splitlines():
            key, sep, value = line.partition("=")
            if not sep or key in values:
                return _UnitState()
            values[key] = value
        if set(values) != {"LoadState", "ActiveState", "SubState", "InvocationID", "ControlGroup"}:
            return _UnitState()
        active = values["ActiveState"]
        if active not in {"active", "reloading", "inactive", "failed", "activating", "deactivating", "maintenance", "refreshing"}:
            return _UnitState()
        sub = values["SubState"]
        if sub not in {"running", "dead", "failed", "start", "stop", "stop-sigterm", "stop-sigkill", "stop-post", "final-sigterm", "final-sigkill", "abandoned", "exited", "waiting"}:
            sub = "unknown"
        load = values["LoadState"]
        if load not in {"loaded", "not-found"}:
            return _UnitState()
        invocation = values["InvocationID"]
        if invocation and (len(invocation) != 32 or any(c not in "0123456789abcdef" for c in invocation)):
            return _UnitState()
        if len(values["ControlGroup"]) > 4096:
            return _UnitState()
        if load == "not-found" and (invocation or values["ControlGroup"]):
            return _UnitState()
        return _UnitState(active, sub, "not_found" if load == "not-found" else "ok",
                          values["InvocationID"], values["ControlGroup"])

    def _boot_id(self) -> str:
        try:
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as stream:
                return stream.read(64).strip()
        except OSError:
            return ""

    def prepare_cleanup_target(self, pending: PendingHandle, timeout: float = 2.0) -> CleanupTarget:
        """Materialize the aggregate slice, then prove exact prelaunch absence.

        Starting this slice is idempotent and does not start/stop a session
        unit. Its ControlGroup comes from the user manager, never a UID/path
        convention. All commands and observations share one bounded deadline.
        """
        if pending.backend != self.name:
            raise BackendPrepareError("cleanup pending backend mismatch")
        if not self._slice_name.endswith(".slice") or "/" in self._slice_name or "\x00" in self._slice_name:
            raise BackendPrepareError("cleanup parent is not a slice")
        deadline = self._monotonic() + min(max(timeout, 0.0), 2.0)
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            raise BackendPrepareError("cleanup parent preparation timed out")
        code, _ = self._systemctl("start", "--", self._slice_name, timeout=remaining)
        if code != 0:
            raise BackendPrepareError("cleanup parent start failed")
        parent = self._cleanup_unit(self._slice_name, deadline)
        if parent.result != "ok" or parent.active != "active" or not parent.cgroup:
            raise BackendPrepareError("cleanup parent unresolved")
        try:
            fd = self._open_cgroup(parent.cgroup)
            try:
                info = os.fstat(fd)
            finally:
                os.close(fd)
            root_info = os.stat(self._cgroup_root, follow_symlinks=False)
            target = CleanupTarget(unit=pending.token, boot_id=self._boot_id(),
                cgroup_root=os.path.realpath(self._cgroup_root), root_device=root_info.st_dev,
                root_inode=root_info.st_ino, parent_cgroup=parent.cgroup,
                parent_device=info.st_dev, parent_inode=info.st_ino,
                expected_cgroup=parent.cgroup.rstrip("/") + "/" + pending.token,
                prelaunch_absent=True)
            observation = self.inspect_cleanup(target, timeout=max(0.0, deadline - self._monotonic()))
            if (not observation.quiescent or observation.unit_result != "not_found"
                    or observation.cgroup_result != "absent"
                    or parent != self._cleanup_unit(self._slice_name, deadline)):
                raise BackendPrepareError("cleanup prelaunch absence unproven")
            return target
        except (OSError, ValueError) as exc:
            raise BackendPrepareError("cleanup parent identity unproven") from exc

    def cleanup_target(self, running: RunningHandle) -> CleanupTarget:
        """Capture a verified live binding; slice 2 owns prelaunch arming."""
        with self._launched_lock:
            state = self._launched.get(running.token)
            if state is None or running.backend != self.name:
                raise BackendError("cleanup target has no original launch binding")
            # Finish takes this same original state. Serialize the bounded
            # capture with its pop so no authenticated launch member can arrive
            # after finish has already taken a root-only identity snapshot.
            target = self._capture_cleanup_target(running, state)
            if state.task_attempt is not None and target != state.task_attempt.target:
                raise BackendError("Codex cleanup binding changed")
            state.cleanup_processes = target.original_processes
            return target

    def _capture_cleanup_target(
        self, running: RunningHandle, state: _LaunchState, *, cutoff: float | None = None,
    ) -> CleanupTarget:
        deadline = self._monotonic() + 2.0
        if cutoff is not None:
            deadline = min(deadline, cutoff)
        before = self._cleanup_unit(state.unit, deadline)
        root_process = self._reader.read_process(running.root_pid)
        if (root_process is None or root_process.start_identity != running.start_identity
                or root_process.pid != state.root_pid or root_process.state is None or is_zombie(root_process.state)
                or self._proc_cgroup(running.root_pid) != state.cgroup):
            raise BackendError("cleanup target lost its original live process binding")
        root_info = os.stat(self._cgroup_root, follow_symlinks=False)
        parent = state.cgroup.rpartition("/")[0]
        fd = self._open_cgroup(parent)
        try:
            parent_info = os.fstat(fd)
        finally:
            os.close(fd)
        fd = self._open_cgroup(state.cgroup)
        try:
            info = os.fstat(fd)
        finally:
            os.close(fd)
        after = self._cleanup_unit(state.unit, deadline)
        if (before != after or before.result != "ok" or before.cgroup != state.cgroup
                or not state.invocation_id or before.invocation != state.invocation_id):
            raise BackendError("cleanup target binding is unresolved")
        members, _, complete, identity = self._cleanup_members(state.cgroup, deadline)
        originals = {running.root_pid: running.start_identity}
        if (not complete or identity != (info.st_dev, info.st_ino)
                or after != self._cleanup_unit(state.unit, deadline)
                or running.root_pid in members and members[running.root_pid] != running.start_identity):
            raise BackendError("cleanup target process identities are unresolved")
        originals.update(members)
        if len(originals) > 1024:
            raise BackendError("cleanup target process identity budget exhausted")
        return CleanupTarget(unit=state.unit, boot_id=self._boot_id(),
            cgroup_root=os.path.realpath(self._cgroup_root), root_device=root_info.st_dev,
            root_inode=root_info.st_ino, parent_cgroup=parent,
            parent_device=parent_info.st_dev, parent_inode=parent_info.st_ino,
            expected_cgroup=state.cgroup, prelaunch_absent=False, invocation_id=before.invocation,
            cgroup_device=info.st_dev, cgroup_inode=info.st_ino,
            original_processes=tuple(CleanupIdentity(pid=pid, start_identity=ident)
                                     for pid, ident in originals.items()))

    def inspect_cleanup(self, target: CleanupTarget, timeout: float = 2.0, *,
                        remembered_processes: tuple[CleanupIdentity, ...] = ()) -> CleanupObservation:
        """Observe one exact target without signaling or authorizing admission."""
        return self._observe_cleanup(target.unit, target.expected_cgroup,
                                     self._monotonic() + min(max(timeout, 0.0), 2.0), target,
                                     remembered_processes=remembered_processes)

    def _observe_cleanup(self, unit: str, cg: str, deadline: float,
                         target: CleanupTarget | None = None,
                         originals: tuple[CleanupIdentity, ...] = (),
                         expected_invocation: str | None = None,
                         remembered_processes: tuple[CleanupIdentity, ...] = ()) -> CleanupObservation:
        started = self._monotonic()
        deadline = min(deadline, started + 2.0)
        before = self._cleanup_unit(unit, deadline)
        members, path_result, complete, identity = self._cleanup_members(cg, deadline)
        after = self._cleanup_unit(unit, deadline)
        matches = (before.result in ("ok", "not_found") and before == after
                   and (before.cgroup == cg or (not before.cgroup and before.terminal)))
        if expected_invocation is not None:
            matches = matches and (bool(expected_invocation) and before.invocation == expected_invocation
                                   or before.result == "not_found" and path_result == "absent")
        boot = self._boot_id()
        if target is not None:
            matches = matches and target.cgroup_root == os.path.realpath(self._cgroup_root)
            absent = before.result == "not_found" and path_result == "absent"
            try:
                root = os.stat(self._cgroup_root, follow_symlinks=False)
                matches = matches and (root.st_dev, root.st_ino) == (target.root_device, target.root_inode)
            except OSError:
                matches = False
            try:
                fd = self._open_cgroup(target.parent_cgroup)
                try:
                    parent = os.fstat(fd)
                finally:
                    os.close(fd)
                matches = matches and (parent.st_dev, parent.st_ino) == (target.parent_device, target.parent_inode)
            except FileNotFoundError:
                matches = matches and absent
            except OSError:
                matches = False
            if boot != target.boot_id:
                matches = matches and bool(boot) and absent
            elif target.invocation_id is None:
                matches = matches and absent
            else:
                matches = matches and (absent or before.invocation == target.invocation_id)
                if path_result == "present":
                    matches = matches and identity == (target.cgroup_device, target.cgroup_inode)
            originals = target.original_processes
        survivors = tuple(p for p in remembered_processes if p not in originals)
        checks_complete = len(originals) + len(survivors) <= 1024
        checks = tuple(self._check_cleanup_process(original, deadline) for original in originals)
        survivor_checks = tuple(self._check_cleanup_process(p, deadline) for p in survivors[:max(0, 1024-len(originals))])
        return CleanupObservation(unit=unit, started_at=started, finished_at=self._monotonic(),
            active_state=after.active, sub_state=after.sub, unit_result=after.result,
            unit_terminal=after.terminal, membership=("unreadable" if not complete else "present" if members else "empty"),
            cgroup_result=path_result, identity_matches=bool(matches),
            members=tuple(CleanupIdentity(pid=pid, start_identity=ident) for pid, ident in sorted(members.items())),
            boot_id=boot, invocation_id=after.invocation, control_group=after.cgroup,
            cgroup_device=identity[0] if identity else None, cgroup_inode=identity[1] if identity else None,
            original_checks=checks, survivor_checks=survivor_checks, process_checks_complete=checks_complete)

    def _check_cleanup_process(self, original: CleanupIdentity, deadline: float) -> CleanupProcessCheck:
        result, observed_start, observed_state = "unreadable", None, None
        if self._monotonic() < deadline:
            try:
                proc = self._reader.read_process(original.pid)
            except (OSError, ValueError):
                return CleanupProcessCheck(original=original, result="unreadable")
            if proc is None:
                try:
                    os.stat(os.path.join(self._reader._proc_root, str(original.pid)), follow_symlinks=False)
                except FileNotFoundError:
                    result = "absent"
                except OSError:
                    pass
            elif proc.pid == original.pid and proc.start_identity and proc.state is not None:
                observed_start, observed_state = proc.start_identity, str(proc.state)
                result = ("different_process" if observed_start != original.start_identity
                          else "dead" if is_zombie(proc.state) else "live")
        return CleanupProcessCheck(original=original, result=result,
                                   observed_start=observed_start, observed_state=observed_state)

    def stop_preparation(
        self, target: CleanupTarget, *, reserved_unit: str,
        remembered_processes: tuple[CleanupIdentity, ...], remembered_complete: bool,
        authorized: Callable[[], bool], deadline: float,
    ) -> CleanupObservation:
        """One synchronous attempt under the caller's exclusive preparation lock.

        Run on a worker outside DB writers. The caller must exclude launch,
        migration and claim transfer through return, and recheck the exact
        owner, generation, target and complete evidence in bounded authorized()
        calls. A successful observation grants no authority to retire anything.
        """
        import math
        import re
        import signal
        from contextlib import ExitStack

        def require(ok: bool, reason: str) -> None:
            if not ok:
                raise BackendError(reason)

        def check_time() -> None:
            require(self._monotonic() < deadline, "preparation stop deadline")

        def custody() -> None:
            check_time()
            require(authorized() is True, "preparation custody lost")
            check_time()

        require(math.isfinite(deadline), "invalid preparation deadline")
        deadline = min(deadline, self._monotonic() + 2.0)
        check_time()
        require(isinstance(target, CleanupTarget) and target.backend == self.name
                and target.backend_version == _BACKEND_VERSION and target.prelaunch_absent is True
                and target.invocation_id is not None and bool(target.original_processes)
                and reserved_unit == target.unit
                and re.fullmatch(_UNIT_PREFIX + r"[A-Za-z0-9_.-]+-[0-9a-f]{8}\.scope", target.unit) is not None
                and remembered_complete is True and isinstance(remembered_processes, tuple)
                and len(remembered_processes) <= 1024
                and all(isinstance(p, CleanupIdentity) for p in remembered_processes)
                and callable(authorized), "invalid preparation binding")
        originals = target.original_processes
        tracked = dict.fromkeys((*originals, *remembered_processes))
        require(len(tracked) <= 1024 and len({p.pid for p in tracked}) == len(tracked),
                "ambiguous preparation identities")

        def observe() -> CleanupObservation:
            custody()
            parent = self._cleanup_unit(self._slice_name, deadline)
            sample = self._observe_cleanup(target.unit, target.expected_cgroup, deadline, target,
                remembered_processes=tuple(tracked))
            check_time()
            checks = (*sample.original_checks, *sample.survivor_checks)
            require(parent.result == "ok" and parent.active == "active"
                    and parent.cgroup == target.parent_cgroup and sample.identity_matches
                    and sample.boot_id == target.boot_id and sample.process_checks_complete
                    and sample.membership != "unreadable" and sample.cgroup_result != "unknown"
                    and tuple(c.original for c in checks) == tuple(tracked)
                    and all(c.result in ("live", "absent", "dead") for c in checks),
                    "unverified preparation observation")
            members = set(sample.members)
            require(all((c.result == "live") == (c.original in members) for c in checks),
                    "preparation identity outside scope")
            if members:
                require(sample.unit_result == "ok" and sample.active_state == "active"
                        and sample.sub_state == "running" and sample.cgroup_result == "present"
                        and sample.invocation_id == target.invocation_id
                        and sample.control_group == target.expected_cgroup,
                        "inactive preparation binding")
            return sample

        def contained(member: CleanupIdentity) -> int | None:
            check_time()
            proc = self._reader.read_process(member.pid)
            group = self._proc_cgroup(member.pid)
            require(proc is not None and proc.pid == member.pid and proc.state is not None
                    and not is_zombie(proc.state) and proc.start_identity == member.start_identity
                    and group is not None and (group == target.expected_cgroup
                        or group.startswith(target.expected_cgroup + "/")),
                    "preparation member changed")
            return proc.ppid

        try:
            # Revalidate even model_copy inputs. No name-based stop or numeric
            # signal fallback, including after a partial attempt.
            CleanupTarget.model_validate(target.model_dump())
            for identity in remembered_processes:
                CleanupIdentity.model_validate(identity.model_dump())
            first = observe()
            require(len(set(tracked).union(first.members)) <= 1024, "preparation evidence exhausted")
            with ExitStack() as stack:
                handles = {}
                for member in first.members:
                    check_time()
                    require(member.pid not in (1, os.getpid()), "unsafe preparation member")
                    fd = os.pidfd_open(member.pid)
                    stack.callback(os.close, fd)
                    handles[member] = fd

                # An unrecorded member must descend from an authenticated
                # process in this same live census. Pin before checking birth.
                parents = {p: contained(p) for p in handles}
                # Remembered observations constrain quiescence. Membership
                # alone did not authenticate those processes for signalling.
                ordered = [p for p in handles if p in originals]
                known = {p.pid for p in ordered}
                while len(ordered) < len(handles):
                    check_time()
                    children = [p for p in handles if p.pid not in known and parents[p] in known]
                    require(bool(children), "unattributed preparation member")
                    ordered.extend(children)
                    known.update(p.pid for p in children)
                tracked.update(dict.fromkeys(ordered))
                current = observe()
                require(current.members == first.members, "unstable preparation census")
                require(all(contained(p) == parents[p] for p in ordered if p not in originals),
                        "changed preparation ancestry")

                for sig in (signal.SIGTERM, signal.SIGKILL):
                    for member in reversed(ordered):
                        if member not in current.members:
                            continue
                        fresh = observe()
                        require(fresh.members == current.members, "changed preparation census")
                        for live in fresh.members:
                            contained(live)
                        # Recheck the whole binding after calling back into
                        # the owner. Its store read may have taken time.
                        require(observe().members == fresh.members, "preparation changed at signal")
                        contained(member)
                        custody()
                        signal.pidfd_send_signal(handles[member], sig)
                        # Let exiting members leave the hierarchy before the
                        # next bracketed unit query. Never act on a torn read.
                        self._sleep(min(0.03, max(0.0, deadline - self._monotonic())))
                        current = observe()
                        require(set(current.members) <= set(fresh.members), "new preparation member")
                    if current.quiescent:
                        break
                    # No force until a full grace interval after the last TERM.
                    delay = 0.25 if sig == signal.SIGTERM else 0.1
                    until = self._monotonic() + delay
                    require(until < deadline, "insufficient preparation grace")
                    self._sleep(delay)
                    require(self._monotonic() >= until, "interrupted preparation grace")
                    after = observe()
                    require(set(after.members) <= set(current.members), "unstable preparation grace")
                    current = after
                    if current.quiescent:
                        break
                final = observe()
                custody()
                require(current.quiescent and final.quiescent, "preparation quiescence unproven")
                return final
        except BackendError:
            raise
        except Exception:
            raise BackendError("preparation stop unavailable") from None

    # ── lifecycle ─────────────────────────────────────────────────

    def prepare(self, request, policy) -> PendingHandle:
        """Reserve the per-session scope unit name; no scope exists yet.

        Carries the bounded receipt attribution (``invocation_kind`` /
        ``executor_profile``) from the ``AdmissionRequest`` onto the pending
        handle so ``launch`` can resolve the immutable per-invocation
        enforcement envelope and the eventual ``Receipt`` is attributed
        honestly (THR-207 Slice C).
        """
        if not request.logical_id:
            raise BackendPrepareError("logical_id is required")
        unit = f"{_UNIT_PREFIX}{request.logical_id}-{uuid.uuid4().hex[:8]}.scope"
        owner = _current.get()
        guarded = owner is not None and request.cancellation is owner
        if not guarded and (owner is not None or isinstance(getattr(request, "cancellation", None), _TaskOwner)):
            raise BackendPrepareError("Codex scope owner unavailable")
        pending = (_TaskPending if guarded else PendingHandle)(
            backend=_BACKEND_NAME,
            token=unit,
            request_id=request.logical_id,
            invocation_kind=request.invocation_kind,
            executor_profile=request.executor_profile,
        )

        if guarded:
            owner.prepare(self, request, pending)
        return pending

    def launch(self, pending: PendingHandle, spec) -> RunningHandle:
        """Launch *spec.argv* into the per-session scope and verify it landed.

        ``systemd-run --user --scope`` execs the target inside the transient
        scope (blocking stdio/PID model), so the returned handle's
        ``process`` is the contained target; membership is verified by
        reading the process's own cgroup before the handle is returned.

        **Slice C enforcement (THR-207):** real session scopes emit the
        immutable per-invocation envelope resolved from
        ``pending.invocation_kind`` — exact ``MemoryHigh`` / ``MemoryMax`` /
        ``TasksMax`` properties (never ``CPUQuota``). After the scope
        materializes, the applied cgroup files (``memory.high`` /
        ``memory.max`` / ``pids.max``) are verified byte-for-byte against the
        envelope; a mismatch raises :class:`BackendLaunchError` (fail-closed:
        a scope that claims guaranteed limits but did not apply them is not
        containment). The probe's tiny probe-only limit values are untouched
        and never confused with this session policy.
        """
        unit = pending.token
        token = _current.get()
        attempt = token.attempt if token is not None and token.attempt is not None and token.attempt.pending is pending else None
        if isinstance(pending, _TaskPending) != (attempt is not None):
            raise BackendLaunchError("Codex pending handle mismatch")
        policy = enforcement_policy_for(pending.invocation_kind)
        properties = policy.systemd_properties()
        try:
            proc = self._systemd_run_scope(
                unit,
                self._slice_name,
                _TaskArgs(spec.argv) if attempt else tuple(spec.argv),
                properties=properties,
                spec_stdin=spec.stdin,
                spec_stdout=spec.stdout,
                spec_stderr=spec.stderr,
                spec_text=spec.text,
                spec_cwd=spec.cwd,
                spec_env=spec.env,
            )
        except OSError as exc:
            raise BackendLaunchError(
                f"cannot start systemd-run for scope {unit}: {exc}"
            ) from exc
        cg = self._wait_for_cgroup(unit, proc)
        if cg is None and attempt:
            raise BackendLaunchError("Codex scope unavailable")
        if cg is None:
            # The scope never materialized while the process is still alive.
            if proc.poll() is None:
                self._safe_stop(unit)
                proc.kill()
                raise BackendLaunchError(f"scope {unit} was not created")
            # The target exited before ``_wait_for_cgroup`` resolved the
            # scope. This branch is TERMINAL and FAIL-CLOSED by contract:
            # an already-exited process must never yield a RunningHandle —
            # the caller would bind it, fire ``on_started`` with a dead PID,
            # and enter ``launch_body``. The cgroup is resolved through the
            # transient unit's ControlGroup (the established authoritative
            # seam ``finish`` already uses) ONLY to record the exact
            # applied-limits verification as diagnostic evidence — even
            # when ControlGroup remains queryable and memory.high /
            # memory.max / pids.max exactly match, the outcome is the same:
            # the scope is stopped, the (already-dead) process killed, and
            # BackendLaunchError is raised so the caller abandons the
            # pending handle (admission released exactly once), freezes
            # SPAWN_FAILURE, and no ``on_started`` callback or receipt is
            # ever published.
            cg = self._control_group_of(unit)
            if cg:
                applied, detail = self._session_limits_applied(cg, policy)
                evidence = (
                    f"exact session envelope applied ({detail})"
                    if applied
                    else f"session envelope NOT applied ({detail})"
                )
            else:
                evidence = "scope already collected (no ControlGroup evidence)"
            self._safe_stop(unit)
            proc.kill()
            raise BackendLaunchError(
                f"scope {unit} exited before its session enforcement "
                "envelope could be verified (fail-closed: an exited target "
                f"never returns a RunningHandle); applied-limits evidence: "
                f"{evidence}"
            )
        # Slice C: verify the enforcement envelope was actually applied to
        # the scope's cgroup — a guaranteed limit that did not land is a
        # containment failure, never a silent best-effort claim.
        ok, evidence = self._session_limits_applied(cg, policy)
        if not ok and attempt:
            raise BackendLaunchError("Codex scope limits unavailable")
        if not ok:
            self._safe_stop(unit)
            proc.kill()
            raise BackendLaunchError(
                f"scope {unit} did not apply the session enforcement "
                f"envelope ({evidence})"
            )
        root_pid = proc.pid
        identity = self._census.start_identity(root_pid) or ""
        binding = self._cleanup_unit(unit, self._monotonic() + self._max_launch_wait)
        if binding.result != "ok" or binding.cgroup != cg or not binding.invocation:
            if attempt:
                raise BackendLaunchError("Codex scope generation unavailable")
            self._safe_stop(unit)
            proc.kill()
            raise BackendLaunchError("scope generation could not be verified")
        state = _LaunchState(unit=unit, cgroup=cg, root_pid=root_pid, started_at=self._monotonic(),
                             invocation_id=binding.invocation)
        running = (_TaskRunning if attempt else RunningHandle)(
            backend=_BACKEND_NAME,
            token=unit,
            request_id=pending.request_id,
            root_pid=root_pid,
            start_identity=identity,
            process=proc,
            invocation_kind=pending.invocation_kind,
            executor_profile=pending.executor_profile,
        )

        if attempt:
            state.task_attempt = attempt
            try:
                attempt.capture(running, state)
            except Exception:
                raise BackendLaunchError("Codex scope identity unavailable") from None
        with self._launched_lock:
            if attempt and unit in self._launched:
                raise BackendLaunchError("Codex scope already registered")
            self._launched[unit] = state
            if attempt:
                attempt.registered = True
        self._start_exit_capture(state, proc)
        if attempt:
            try:
                attempt.verify()
            except Exception:
                raise BackendLaunchError("Codex waiting image unavailable") from None
        return running

    def _start_exit_capture(
        self, state: _LaunchState, proc: subprocess.Popen
    ) -> None:
        """Spawn the per-session exit-watcher thread.

        **Deterministic exit notification** (not polling): the watcher opens
        the authoritative kernel counter files (``memory.peak`` /
        ``cpu.stat`` ``usage_usec`` / ``pids.peak``) while the scope's
        cgroup is valid — each file opened **independently**, so an absent
        old-kernel ``pids.peak`` disables only that counter and never
        discards the guaranteed memory/CPU capture — then blocks on a
        ``pidfd`` poll (``select.poll``), which the kernel makes readable at
        the exact process-exit instant (part of the child-exit path),
        unlike ``proc.poll()`` which is only sampled every
        ``_EXIT_CAPTURE_POLL``. At wake it immediately preads the final
        counters: live evidence shows systemd collects the transient scope
        ~0.27–0.62 ms after the contained process exits while the three
        preads take ~10–30 us on the open fds, so the exit-instant read
        captures the authoritative final kernel counters **while the scope
        is alive** and the receipt includes terminal-window CPU/peak growth
        that any last-live poll would miss. The live pread on the poll
        timeout (every ``_EXIT_CAPTURE_POLL`` while the process runs)
        remains the honest fallback: on the rare path where collection
        beats the exit-instant read, that counter's final-read validity
        flag stays False and ``finish`` downgrades its retained last-live
        value (honest non-KERNEL provenance) and records a precise
        per-counter ``capture_final_read_lost`` enforcement event instead
        of silently labeling a possibly-stale last-live read as the
        authoritative final total/peak. The immutable observation (max of
        the final read and the last live read — the kernel counters are
        monotonic high-water/cumulative) is written on the launch state by
        reference, so it survives ``finish`` popping the state from the
        registry. A watcher failure is contained: it records nothing and
        the receipt degrades to the honest fallback chain.
        """
        cg = state.cgroup
        if not cg:
            # Defensive guard: launch fails closed without a resolved cgroup
            # (THR-207 Slice C — no unverified enforced session is ever
            # reported launched), so a launch-state cgroup is always
            # populated on this path; there is nothing to capture otherwise.
            return
        pid = proc.pid

        # Pin the task child before it can be reaped by the worker. Keep
        # the existing waitid fallback when pidfd is unavailable.
        pinned = None
        if state.task_attempt is not None:
            try:
                pinned = os.pidfd_open(pid)
            except OSError:
                pass

        def watch() -> None:
            pidfd: int | None = pinned
            fds: dict[str, int] = {}
            try:
                fds = self._open_observation_fds(cg)
                if not fds:
                    # Every counter file is already gone (the cgroup was
                    # collected between launch and now) — nothing to capture.
                    return
                # Baseline live read while the cgroup is guaranteed valid.
                last: dict[str, object] = self._pread_observation(fds)
                try:
                    # Deterministic exit notification: the kernel wakes this
                    # thread the moment the contained process exits.
                    if state.task_attempt is None:
                        pidfd = os.pidfd_open(pid)
                except OSError:
                    pidfd = None
                if pidfd is not None:
                    poller = select.poll()
                    poller.register(pidfd, select.POLLIN)
                    while True:
                        # Blocks up to the live-read cadence; returns
                        # immediately (non-empty) when the process exits.
                        if poller.poll(int(_EXIT_CAPTURE_POLL * 1000)):
                            break
                        current = self._pread_observation(fds)
                        last = {
                            name: _kernel_max(
                                current.get(name), last.get(name)
                            )
                            for name in fds
                        }
                else:
                    # Defensive fallback for a kernel without pidfd (every
                    # kernel exposing memory.peak is >= 5.19 and has pidfd):
                    # block on waitid — still a deterministic exit
                    # notification (WNOWAIT does not reap, so the executor's
                    # own communicate()/wait() still reaps normally).
                    try:
                        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
                    except ChildProcessError:
                        pass  # already reaped — the process has exited
                # The process has exited: one final read while the cgroup
                # still exists (fast pread on the open fds wins the
                # collection race: measured ~0.27–0.62 ms of cgroup
                # lifetime after exit vs ~10–30 us for the reads). ``last``
                # remains the honest fallback when collection already won.
                final = self._pread_observation(fds)
                # Final-read validity is per counter: a counter whose
                # exit-instant read succeeded holds the authoritative final
                # total/peak; one that lost the collection race keeps only
                # its last-live value (downgraded honestly by ``finish``,
                # never silently KERNEL because another counter succeeded).
                final_read_ok_memory = final.get("memory.peak") is not None
                final_read_ok_cpu = final.get("cpu.stat") is not None
                final_read_ok_pids = final.get("pids.peak") is not None
            except Exception:  # noqa: BLE001 — watcher failure is contained
                return
            finally:
                for fd in fds.values():
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                if pidfd is not None:
                    try:
                        os.close(pidfd)
                    except OSError:
                        pass
            observation = _KernelObservation(
                captured_at=self._monotonic(),
                memory_peak_bytes=_kernel_max(
                    final.get("memory.peak"), last.get("memory.peak")
                ),
                cpu_total_seconds=_kernel_max(
                    final.get("cpu.stat"), last.get("cpu.stat")
                ),
                process_peak=_kernel_max(
                    final.get("pids.peak"), last.get("pids.peak")
                ),
                final_read_ok_memory=final_read_ok_memory,
                final_read_ok_cpu=final_read_ok_cpu,
                final_read_ok_pids=final_read_ok_pids,
            )
            with self._launched_lock:
                state.observation = observation
                state.capture_done.set()

        state.watcher = threading.Thread(
            target=watch, name=f"hr-exit-capture-{state.unit}", daemon=True
        )
        try:
            state.watcher.start()
        except BaseException:
            if pinned is not None and state.watcher.ident is None:
                os.close(pinned)
            raise

    def _open_observation_fds(self, cg: str) -> dict[str, int]:
        """Open the authoritative kernel counter files while the cgroup is
        valid, each **independently**.

        An absent file (old-kernel ``pids.peak`` shape, or a counter the
        host's controllers do not expose) disables only that counter — the
        guaranteed ``memory.peak`` / ``cpu.stat`` capture is never discarded
        because one optional file is missing, and a missing file never
        invents provenance. Returns a (possibly empty) map of opened counter
        fds; an empty map means the cgroup is already gone (or no counter
        is readable) and the watcher records nothing, degrading honestly to
        the fallback chain."""
        base = os.path.join(self._cgroup_root, cg.lstrip("/"))
        fds: dict[str, int] = {}
        for name in ("memory.peak", "cpu.stat", "pids.peak"):
            try:
                fds[name] = os.open(os.path.join(base, name), os.O_RDONLY)
            except OSError:
                # Absent file (old-kernel shape) or the cgroup was already
                # collected: leave this counter unopened — the rest still
                # capture.
                continue
        return fds

    def _pread_observation(self, fds: dict[str, int]) -> dict[str, object]:
        """One fast kernel-counter read via pre-opened fds (``pread`` avoids
        the slow per-file ``open`` that would lose the collection race).
        Returns ``{memory.peak, cpu.stat, pids.peak}`` with ``None`` for
        files that vanished (ENODEV after cgroup collection) or carried a
        semantically invalid negative PID count."""
        result: dict[str, object] = {}
        for name, fd in fds.items():
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                raw = os.read(fd, 256)
                if name == "cpu.stat":
                    usage = None
                    for line in raw.decode("utf-8", "replace").splitlines():
                        key, _, value = line.partition(" ")
                        if key == "usage_usec":
                            usage = int(value) / 1_000_000.0
                            break
                    result[name] = usage
                else:
                    value = int(raw.split()[0])
                    # The kernel never reports a negative membership/peak; a
                    # negative parseable value is semantically invalid and
                    # must never earn authoritative KERNEL evidence.
                    result[name] = value if value >= 0 else None
            except OSError:
                result[name] = None
            except (ValueError, IndexError):
                result[name] = None
        return result

    def _await_exit_capture(
        self, state: _LaunchState, running: RunningHandle
    ) -> _KernelObservation | None:
        """Bounded wait for the exit-watcher's immutable observation.

        Waits only when the contained process has already exited (the clean
        success / timeout / post-kill paths where systemd is about to
        collect the scope) and only up to ``_EXIT_CAPTURE_GRACE``; a
        still-running process (user cancellation / daemon drain) never
        blocks — ``finish``'s own pre-stop read is authoritative in that
        window. Returns the observation (possibly all-None when the watcher
        lost the cgroup race) or ``None`` when none exists yet.
        """
        proc = running.process
        if (
            state.cgroup
            and proc is not None
            and proc.poll() is not None
            and state.observation is None
        ):
            deadline = self._monotonic() + _EXIT_CAPTURE_GRACE
            while state.observation is None and self._monotonic() < deadline:
                if state.capture_done.wait(0.005):
                    break
        return state.observation

    def sample(self, running: RunningHandle) -> ResourceSample:
        """One authoritative cgroup-counter sample (kernel provenance)."""
        with self._launched_lock:
            state = self._launched.get(running.token)
        cg = state.cgroup if state else ""
        if not cg:
            return ResourceSample(
                sampled_at=self._monotonic(),
                provenance=MeasurementProvenance.UNAVAILABLE,
            )
        counters = self._read_counters(cg)
        return ResourceSample(
            sampled_at=self._monotonic(),
            memory_peak_bytes=(
                counters["memory.peak"]
                if "memory.peak" in counters
                else (counters["memory.current"] if "memory.current" in counters else None)
            ),
            cpu_total_seconds=counters.get("cpu.stat"),
            process_count=counters.get("pids.current"),
            provenance=MeasurementProvenance.KERNEL,
        )

    def finish(
        self,
        running: RunningHandle,
        terminal_reason: str,
        grace_seconds: float,
        samples: tuple[ResourceSample, ...] | None = None,
        sample_prefix_gap: float = 0.0,
    ) -> Receipt:
        """Verify whole-scope closure on every terminal path, stopping owned units.

        Ordering: await the exit-watcher's immutable kernel observation and
        read authoritative counters (the cgroup disappears on stop — and on
        a clean-success path systemd collects the transient scope ~0.3–0.6
        ms after the contained process exits, before this method runs, so the
        exit-watcher's exit-instant capture while the scope was alive is the
        primary authoritative source) -> generation-checked ``systemctl stop`` -> bounded wait
        for **terminal unit AND cgroup emptiness** (the unit can report ``inactive`` while a
        TERM-resistant member still lives in its cgroup — the control-group
        kill model: merely observing the main PID exit is insufficient) ->
        escalate to ``KILL`` on a still-matching unresolved unit -> verify both
        -> identity-verified survivors (guaranteed-cleanup residue,
        admission-blocking) -> bounded receipt.

        Fail-closed: an unreadable ``cgroup.procs`` or an errored unit-state
        interrogation is UNKNOWN evidence — it can never yield ``CLEAN`` or
        ``quiescent`` (the receipt stays ``INCOMPLETE`` with explicit
        ``cgroup_procs_unreadable`` evidence so admission blocks). A cgroup
        that has **vanished** (scope collected after exit) is genuine
        emptiness corroborated by a positively-terminal unit state and is
        recorded as an explicit ``cgroup_vanished`` event — it never
        short-circuits to a silently-verified ``CLEAN`` and never fabricates
        kernel measurement from ``pids.current`` or a sampled fallback."""
        samples = tuple(samples or ())
        unit = running.token
        started = self._monotonic()
        with self._launched_lock:
            if isinstance(running, _TaskRunning):
                owned = self._launched.get(unit)
                if owned is None or owned.task_attempt is None or owned.task_attempt.running is not running:
                    raise BackendError("Codex scope owner unavailable")
            state = self._launched.pop(unit, None)
        if state is None:
            state = _LaunchState(unit=unit, cgroup="", root_pid=running.root_pid, started_at=started)
        cg = state.cgroup
        if not cg:
            cg = self._cleanup_unit(unit, started + max(grace_seconds, 0.0)).cgroup
        # 0. The exit-watcher captured authoritative kernel counters at the
        #    process-exit instant while the scope's cgroup was still valid
        #    (a deterministic pidfd/waitid exit notification wakes it at the
        #    exit itself, and systemd collects the transient scope ~0.3–0.6
        #    ms later — long before this finish-time read on a clean-success
        #    path). Wait a bounded moment for it when the process has already
        #    exited; a still-running process (cancel/timeout/drain path) has
        #    no exit capture yet and this method's own pre-stop read below is
        #    authoritative instead.
        observation = self._await_exit_capture(state, running)
        # 1. Authoritative counters BEFORE teardown. On a natural-exit path
        #    the cgroup is usually already collected here (the observation
        #    above is the primary source); on a cancel/timeout/drain path
        #    the process is still running and this read succeeds.
        counters = self._read_counters(cg) if cg else {}
        # All stop/query/census/sleep work shares the existing TERM/KILL
        # budgets. Empty membership never ends polling while a unit is active.
        deadline = started + max(grace_seconds, 0.0)
        kill_deadline = deadline + min(max(grace_seconds, 0.0), 2.0)

        generation_lost = False

        def command(*args: str, until: float) -> None:
            nonlocal generation_lost
            if state.task_attempt is not None:
                if generation_lost or not state.task_attempt.owns_unit(until):
                    generation_lost = True
                    return
            remaining = until - self._monotonic()
            if remaining > 0:
                self._systemctl(*args, timeout=remaining)

        remembered: dict[CleanupIdentity, None] = {}
        remembered_complete = True

        def observe(until: float) -> CleanupObservation:
            nonlocal remembered_complete, generation_lost
            originals = state.cleanup_processes or (
                (CleanupIdentity(pid=running.root_pid, start_identity=running.start_identity),)
                if running.start_identity else ())
            target = state.task_attempt.target if state.task_attempt is not None else None
            result = self._observe_cleanup(unit, cg, until, target, originals=originals,
                expected_invocation=state.invocation_id, remembered_processes=tuple(remembered))
            if target is not None and (
                    generation_lost or not result.identity_matches or result.boot_id != target.boot_id):
                generation_lost = True
                result = result.model_copy(update={"identity_matches": False})
            # survivor_checks carries the earlier authenticated set even when
            # this final query fails or sees a replacement. Only matching samples
            # can add current members; recovery must retain the earlier checks.
            if result.identity_matches:
                for member in result.members:
                    if member in originals or member in remembered:
                        continue
                    if len(remembered) + len(originals) >= 1024:
                        remembered_complete = False
                        break
                    remembered[member] = None
            if not remembered_complete:
                result = result.model_copy(update={"process_checks_complete": False})
            return result if running.start_identity else result.model_copy(update={"identity_matches": False})

        def poll(until: float) -> CleanupObservation:
            while True:
                result = observe(until)
                if result.quiescent or self._monotonic() >= until:
                    return result
                delay = min(result.started_at + 0.05, until) - self._monotonic()
                if delay > 0:
                    self._sleep(delay)
                if self._monotonic() >= until:
                    return result

        before_stop = self._cleanup_unit(unit, deadline)
        if (state.invocation_id and before_stop.result == "ok"
                and before_stop.invocation == state.invocation_id and before_stop.cgroup == cg):
            command("stop", unit, until=deadline)
        cleanup_observation = poll(deadline)
        escalated = False
        if not cleanup_observation.quiescent and self._monotonic() < kill_deadline:
            # A blocking TERM stop may consume its entire allowance. Recheck
            # identity using the KILL allowance before deciding to escalate.
            cleanup_observation = observe(kill_deadline)
            # Never signal a generation/path change observed during the census.
            # A query error retains uncertainty, but is not authority to kill.
            if not cleanup_observation.quiescent and cleanup_observation.identity_matches:
                escalated = True
                command("kill", "--kill-who=all", "--signal=KILL", unit, until=kill_deadline)
                command("stop", unit, until=kill_deadline)
            if not cleanup_observation.quiescent:
                cleanup_observation = poll(kill_deadline)
        survivor_identities = {member.pid: member.start_identity for member in cleanup_observation.members}
        for check in (*cleanup_observation.original_checks, *cleanup_observation.survivor_checks):
            if check.result == "live":
                survivor_identities[check.original.pid] = check.original.start_identity
        survivors = tuple(
            SurvivorRecord(pid=pid, start_identity=identity,
                backend=_BACKEND_NAME, discovered_at=started, last_seen_at=self._monotonic())
            for pid, identity in sorted(survivor_identities.items())
        )
        quiescent = cleanup_observation.quiescent
        cleanup = (CleanupStatus.INCOMPLETE if not quiescent
                   else CleanupStatus.KILL if escalated else CleanupStatus.CLEAN)
        enforcement_events = cleanup_observation.events()
        if cleanup_observation.membership == "unreadable":
            enforcement_events += ("cgroup_procs_unreadable",)
        elif cleanup_observation.cgroup_result == "absent":
            enforcement_events += ("cgroup_vanished",)
        if not quiescent:
            logger.warning("session cleanup incomplete unit=%s request=%s members=%s count=%d "
                "unit_state=%s/%s result=%s escalated=%s reasons=%s",
                unit, running.request_id, cleanup_observation.membership, len(survivors),
                cleanup_observation.active_state, cleanup_observation.sub_state,
                cleanup_observation.unit_result, escalated, ",".join(cleanup_observation.reasons))
        # Measurement honesty, per counter: the exit-watcher tracks
        # final-read validity independently for ``memory.peak``,
        # ``cpu.stat`` and ``pids.peak``. A counter whose exit-instant read
        # lost the collection race retains only its last-live value while
        # the scope was alive — a genuine KERNEL-sourced reading that may
        # undercount the final CPU/peak window. That retained value is
        # NEVER published as the authoritative final total/peak merely
        # because another counter's final read succeeded: it is downgraded
        # to the sampled-evidence path below and the receipt records a
        # precise per-counter ``capture_final_read_lost`` event naming every
        # affected counter.
        lost_final_reads: list[str] = []
        if observation is not None:
            for counter, ok, retained in (
                ("memory.peak", observation.final_read_ok_memory, observation.memory_peak_bytes),
                ("cpu.stat", observation.final_read_ok_cpu, observation.cpu_total_seconds),
                ("pids.peak", observation.final_read_ok_pids, observation.process_peak),
            ):
                if not ok and retained is not None:
                    lost_final_reads.append(counter)
        if lost_final_reads:
            enforcement_events = enforcement_events + (
                "capture_final_read_lost:" + ",".join(lost_final_reads),
            )
        memory_peak, cpu_total, process_peak = merge_sample_peaks(samples)
        # A counter whose exit-instant final read failed keeps only its
        # last-live value (a point-in-time kernel-sourced reading): fold it
        # into the sampled-evidence path so it is published with honest
        # non-KERNEL provenance instead of being silently labeled the
        # authoritative final total/peak.
        if observation is not None:
            if not observation.final_read_ok_memory and observation.memory_peak_bytes is not None:
                memory_peak = _kernel_max(memory_peak, observation.memory_peak_bytes)
            if not observation.final_read_ok_cpu and observation.cpu_total_seconds is not None:
                cpu_total = _kernel_max(cpu_total, observation.cpu_total_seconds)
            if not observation.final_read_ok_pids and observation.process_peak is not None:
                process_peak = _kernel_max(process_peak, observation.process_peak)
        # Authoritative kernel sources, newest first, gated per counter on
        # the exit-instant read having succeeded: the exit-watcher's
        # observation value (captured at the process-exit instant while the
        # cgroup was valid) and this finish-time pre-stop read. The kernel
        # counters are monotonic (high-water peak / cumulative CPU), so the
        # max over the valid reads is the best available — both are KERNEL
        # provenance; ``pids.current`` or a sampled value is never
        # relabeled authoritative, and a retained last-live value whose
        # final read failed never earns KERNEL provenance.
        memory_peak_kernel = _kernel_max(
            observation.memory_peak_bytes
            if observation is not None and observation.final_read_ok_memory
            else None,
            counters["memory.peak"] if "memory.peak" in counters else None,
        )
        cpu_total_kernel = _kernel_max(
            observation.cpu_total_seconds
            if observation is not None and observation.final_read_ok_cpu
            else None,
            counters.get("cpu.stat"),
        )
        process_peak_kernel = _kernel_max(
            observation.process_peak
            if observation is not None and observation.final_read_ok_pids
            else None,
            counters.get("pids.peak"),
        )
        process_now = counters.get("pids.current")
        # Deterministic process-peak precedence (an authoritative zero must
        # never be fabricated from an empty-tree teardown pids.current):
        #   1. a valid kernel ``pids.peak`` (the exit-watcher's capture or
        #      the pre-stop read above, both while the cgroup was valid) is
        #      the authoritative peak — KERNEL provenance;
        #   2. absent/invalid ``pids.peak`` with sampled evidence: the
        #      sampled peak merged honestly with the best-effort live
        #      ``pids.current`` (max — a live count can only be a lower
        #      bound on the true peak) — SAMPLED provenance;
        #   3. absent/invalid ``pids.peak`` with ONLY ``pids.current``: the
        #      live count is an explicit best-effort fallback — SAMPLED
        #      provenance, never KERNEL;
        #   4. no usable evidence at all: UNAVAILABLE (None), never a
        #      fabricated 0.
        if process_peak_kernel is not None:
            process_peak_value = process_peak_kernel
            process_peak_provenance = MeasurementProvenance.KERNEL
        elif process_peak is not None:
            merged = process_peak
            if process_now is not None:
                merged = max(merged, process_now)
            process_peak_value = merged
            process_peak_provenance = MeasurementProvenance.SAMPLED
        elif process_now is not None:
            process_peak_value = process_now
            process_peak_provenance = MeasurementProvenance.SAMPLED
        else:
            process_peak_value = None
            process_peak_provenance = MeasurementProvenance.UNAVAILABLE
        gaps = sample_gaps(samples)
        if sample_prefix_gap:
            gaps = (round(sample_prefix_gap, 6),) + gaps
        return Receipt(
            backend=_BACKEND_NAME,
            terminal_reason=terminal_reason,
            cleanup_status=cleanup,
            cleanup_duration_seconds=self._monotonic() - started,
            quiescent=quiescent,
            wall_time_seconds=self._monotonic() - state.started_at,
            memory_peak_bytes=memory_peak_kernel if memory_peak_kernel is not None else memory_peak,
            memory_peak_provenance=(
                MeasurementProvenance.KERNEL
                if memory_peak_kernel is not None
                else (
                    MeasurementProvenance.SAMPLED
                    if memory_peak is not None
                    else MeasurementProvenance.UNAVAILABLE
                )
            ),
            cpu_total_seconds=cpu_total_kernel if cpu_total_kernel is not None else cpu_total,
            cpu_total_provenance=(
                MeasurementProvenance.KERNEL
                if cpu_total_kernel is not None
                else (
                    MeasurementProvenance.SAMPLED
                    if cpu_total is not None
                    else MeasurementProvenance.UNAVAILABLE
                )
            ),
            process_peak=process_peak_value,
            process_peak_provenance=process_peak_provenance,
            sample_gaps=gaps,
            enforcement_events=enforcement_events,
            survivors=survivors,
            invocation_kind=running.invocation_kind,
            executor_profile=running.executor_profile,
            cleanup_observation=cleanup_observation,
        )

    def _withdraw_task(self, attempt, deadline: float) -> None:
        """Retire a definitely unbound inert launch without a host receipt."""
        state, target = attempt.state, attempt.target
        unit = attempt.pending.token
        if (not target or not target.boot_id or not target.invocation_id
                or state.task_attempt is not attempt or target.unit != unit
                or attempt.running.process is not attempt.process or attempt.gate.sent):
            raise BackendLaunchError("Codex scope identity unresolved")

        def check_registration():
            current = self._launched.get(unit)
            if current is not state and (current is not None or attempt.registered):
                raise BackendLaunchError("Codex scope registration changed")

        remembered = set(state.cleanup_processes)

        def observe():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BackendLaunchError("Codex withdrawal expired")
            result = self.inspect_cleanup(target, remaining, remembered_processes=tuple(remembered))
            if (not result.identity_matches or result.boot_id != target.boot_id
                    or not result.process_checks_complete or time.monotonic() >= deadline):
                raise BackendLaunchError("Codex scope generation unresolved")
            remembered.update(result.members)
            return result

        with self._launched_lock:
            check_registration()
        result = observe()
        if not result.quiescent and not result.unit_terminal:
            if not attempt.owns_unit(deadline):
                raise BackendLaunchError("Codex scope replaced")
            with self._launched_lock:
                check_registration()
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._systemctl("stop", unit, timeout=remaining)[0]:
                raise BackendLaunchError("Codex scope stop unresolved")
        if not observe().quiescent or attempt.control._ctx.running() is not None:
            raise BackendLaunchError("Codex withdrawal incomplete")
        with self._launched_lock:
            check_registration()
            if self._launched.get(unit) is state:
                del self._launched[unit]

    def abandon(self, pending: PendingHandle) -> None:
        """Close a prepared-but-never-launched handle.

        No scope exists for a prepared-only handle (the unit is created at
        launch), but a failed launch may have left a partial scope — stop it
        best-effort and drop any recorded state."""
        unit = pending.token
        owner = _current.get()
        if isinstance(pending, _TaskPending) or (
                owner is not None and owner.attempt is not None and owner.attempt.pending.token == unit):
            if (owner is None or owner.attempt is None or owner.attempt.pending is not pending
                    or owner.attempt.backend is not self):
                raise BackendError("Codex abandonment owner unavailable")
            owner.attempt.close()
            return
        with self._launched_lock:
            self._launched.pop(unit, None)
        self._safe_stop(unit)

    def recover(self, handle_token: str) -> RecoveryResult:
        """Observational daemon-crash recovery.

        The daemon is not a supervised systemd unit (a declared gap), so
        true crash-time cleanup needs the separate service-placement ruling.
        Slice B enumerates HappyRanch-owned scopes observationally for
        operator reconciliation and never auto-kills an ambiguous unit."""
        code, out = self._systemctl(
            "list-units", "--all", "--type=scope", "--plain", "--no-legend", timeout=10
        )
        owned = [
            line.split()[0]
            for line in out.splitlines()
            if line.strip().startswith(_UNIT_PREFIX) or line.strip().startswith(_PROBE_UNIT_PREFIX)
        ]
        if owned:
            return RecoveryResult(
                recovered=False,
                evidence=(
                    f"{len(owned)} HappyRanch-owned scope(s) observed: "
                    f"{', '.join(owned[:10])}; daemon-crash reaping requires the "
                    "supervised-service ruling (declared gap)"
                ),
            )
        return RecoveryResult(
            recovered=False,
            evidence="no HappyRanch-owned scopes observed; "
            "daemon-crash cleanup is not guaranteed on this backend",
        )

    # ── internals ─────────────────────────────────────────────────

    def _unit_active(self, unit: str) -> bool:
        """True while quiescence is NOT positively proven (fail-closed).

        Only POSITIVE terminal evidence (``inactive``/``failed``/``dead``/
        ``not-found`` state) yields False. An interrogation error (bad rc,
        timeout, empty output) leaves the unit state UNKNOWN, which is
        treated as still-active — an unknown unit state must never permit a
        CLEAN/quiescent claim."""
        return not self._cleanup_unit(unit, self._monotonic() + 5.0).terminal

    def _safe_stop(self, unit: str) -> None:
        code, out = self._systemctl("stop", unit, timeout=5)
        if code not in (0, 1, 3):  # 0 stopped, 1 not-loaded-ish, 3 inactive
            logger.warning("systemctl stop %s: rc=%s %s", unit, code, out.strip()[:200])

    def _teardown_and_verify(self, unit: str, cg: str, grace: float) -> tuple[bool, str]:
        """Probe helper: stop the unit, verify cgroup emptiness, remove it."""
        self._systemctl("stop", unit, timeout=grace + 1)
        deadline = self._monotonic() + grace
        while self._unit_active(unit) and self._monotonic() < deadline:
            self._sleep(0.05)
        if self._unit_active(unit):
            self._systemctl("kill", "--kill-who=all", "--signal=KILL", unit, timeout=5)
            self._systemctl("stop", unit, timeout=5)
        members = self._cgroup_members(cg) if cg else {}
        if members is None:
            return False, "cgroup.procs unreadable"
        ok = not self._unit_active(unit) and not members
        return ok, "cgroup-empty" if ok else f"residue={sorted(members)}"


# Keep the Protocol check honest at import time.
def _protocol_check() -> None:
    assert isinstance(LinuxSystemdBackend(), SessionBackend)


_protocol_check()
