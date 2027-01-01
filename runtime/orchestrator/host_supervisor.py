"""HostSessionSupervisor: daemon-wide admission + session lifecycle core.

Slice A (THR-207 rulings 1/2/3/4/5/6 as amended; governing spec
``docs/specs/2026-08-24-host-resource-concurrency.md``, with the
founder-approved real-caller amendment THR-207 seq 41-44) ships the
platform-neutral core plus **exactly one** wired production producer; Slice B
ships the real backends behind the capability factory:

* capability/report/sample/receipt/opaque-handle contracts — see
  ``runtime/platform/session_backend.py``;
* one daemon-wide **FIFO-with-aging admission** controller;
* the **HostSessionSupervisor lifecycle** as ONE atomic ownership protocol:
  ownership transfers at admission grant (the ownership record is created
  atomically under the controller lock and stays in its registry until lease
  release); the durable first-wins terminal reason lives on that record from
  grant; the launch gate and bind-time observation read the same record; the
  daemon drain iterates the same registry — so a shutdown that fires when or
  immediately after admission is granted can never miss an admitted attempt;
* schedule fires (``runtime/daemon/schedule_runner.py``) and every task
  session (``runtime/orchestrator/orchestrator.py`` ``_run_agent``) run
  through the supervisor; the production daemon selects the backend via the
  capability factory (``runtime/platform/backend_factory.py``). The executor
  Popen launch bodies (``runtime/orchestrator/executors.py`` ``_run_command``
  and ``CustomAdapterExecutor.run``) launch into the selected backend
  (contained mode); the honest no-enforcement passthrough remains the
  deterministic default of ``build_default_host_supervisor()`` and the
  unsupported/unhealthy-environment fallback. The daemon drain calls
  ``shutdown()`` in the app lifespan finally. Thread, dream, and wake
  producers run through the same daemon-wide supervisor (THR-207 producer
  wiring): each owns a real admission lease + atomic ownership at grant,
  launches through the selected capability backend, finishes containment
  before exactly-once lease release on every terminal path, and leaves a
  drain/cancellation-interrupted row for the existing daemon-restart
  recovery.

Slice B backends (``runtime/platform/linux_systemd.py``,
``runtime/platform/macos_process_group.py``) implement the same contract with
real operations — operational capability probes, per-session containment,
whole-tree stop on every terminal path, authoritative/sampled measurement —
and are exercised by real integration suites; callers branch on capabilities,
never on OS names.

Load-bearing ordering invariants (enforced here, honored by wiring):

1. **Nothing launches before admission.** ``backend.prepare``/``backend.launch``
   and the launch body run only after an admission lease is granted.
2. **Queued cancellation creates no handle.** A request cancelled while queued
   is removed without prepare/launch — no lease, no handle, no launch.
3. **Every terminal path finishes containment before lease release**, success
   included, with the fixed ordering: freeze terminal result → collect
   receipt → backend finish (tree teardown + quiescence check) → capability-
   appropriate residue accounting/reconciliation → publish bounded receipt →
   release lease.
4. **Cleanup errors never replace the primary terminal reason.** Both travel
   in the outcome; the lease is still released exactly once.
5. **Residue consequences are capability-conditional.** Guaranteed-cleanup
   residue blocks admission until explicit reconciliation (survivor exit /
   successful re-probe / operator acknowledgement after verified cleanup).
   Best-effort verified survivors stay censused/charged/visible and block only
   on census/measurement failure or a conservative survivor threshold.
6. **Policy snapshots are immutable per invocation.** The snapshot passed to
   ``prepare`` is frozen; the supervisor never mutates or re-derives it, and
   never derives caps from host resources.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from contextlib import ExitStack, contextmanager
from types import MethodType
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone, timedelta
from typing import Any, Protocol

from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupRecord
from runtime.org_secrets.diagnostics import activate_environment, mask_text, session_diagnostics, session_masker
from runtime.platform.session_backend import (
    BackendError,
    Capability,
    CapabilityLevel,
    CapabilityReport,
    CleanupStatus,
    CleanupObservation,
    LaunchSpec,
    PendingHandle,
    PrelaunchRefused,
    Receipt,
    ResourceSample,
    RunningHandle,
    SessionBackend,
    SurvivorRecord,
    TerminalReason,
)

logger = logging.getLogger(__name__)

# Receipt-boundedness: the supervisor retains at most this many samples per
# attempt (dropping the oldest) so the bounded receipt's serialized sampling
# gaps stay cardinality-bounded while the dropped prefix span is preserved
# truthfully as the leading gap.
_MAX_RETAINED_SAMPLES = 1024

# Bounded exposure of the capability-report evidence string and the censused
# survivor identities in the operator health/metrics view (THR-207
# observability slice). The exact census count is preserved; only the
# identity list is truncated.
_MAX_HEALTH_EVIDENCE_CHARS = 200
_MAX_HEALTH_SURVIVORS = 16


def _inotify_watch_pressure() -> bool:
    """Advisory positive lower bound, never a census or clearance certificate.

    One same-user inotify instance occupying >=95% of the per-user allowance
    proves low capacity without double-counting inherited/duplicated fds.
    Distributed usage, unreadability and bounded partial scans prove nothing.
    This existing health observation path never writes limits or native state.
    """
    deadline = time.monotonic() + 0.05
    remaining = 8 * 1024 * 1024
    try:
        with Path('/proc/sys/fs/inotify/max_user_watches').open('rb') as source:
            limit = int(source.read(32))
        if limit <= 0 or limit > 65536:
            return False  # Never scan an unbounded watch list.
        threshold = (limit * 95 + 99) // 100
        with os.scandir('/proc') as processes:
            for index, process in enumerate(processes):
                if index >= 256 or time.monotonic() >= deadline:
                    break
                if not process.name.isdecimal():
                    continue
                try:
                    if process.stat(follow_symlinks=False).st_uid != os.getuid():
                        continue
                    with os.scandir(process.path + '/fd') as descriptors:
                        for fd_index, fd in enumerate(descriptors):
                            if fd_index >= 64 or time.monotonic() >= deadline:
                                break
                            if os.readlink(fd.path) != 'anon_inode:inotify':
                                continue
                            count = 0
                            with Path(process.path, 'fdinfo', fd.name).open('rb') as info:
                                if os.fstat(info.fileno()).st_uid != os.getuid():
                                    continue
                                for _ in range(65540):
                                    line = info.readline(min(512, remaining))
                                    remaining -= len(line)
                                    if not line or remaining <= 0 or time.monotonic() >= deadline:
                                        break
                                    if line.startswith(b'inotify wd:'):
                                        count += 1
                                        if count >= threshold:
                                            return True
                            if remaining <= 0:
                                return False
                except (OSError, ValueError):
                    continue
    except (OSError, ValueError):
        pass
    return False


# ── Cancellation ─────────────────────────────────────────────────────


class CancellationToken:
    """Thread-safe cancellation signal for one logical invocation.

    A queued or running invocation may register at most one **opaque
    control** — the containment-handle binding that drives backend teardown.
    Cancellation goes through the control (and therefore the backend), never
    a bare PID signal. Each retry replaces the current attempt's control;
    registration replays an already fired logical signal.
    """

    def __init__(self) -> None:
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._control: "_OpaqueCancelControl | None" = None
        self._waker: Callable[[], None] | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def register(self, control: "_OpaqueCancelControl") -> bool:
        """Bind the opaque cancel control for the **current** attempt.

        Latest-wins: a 429 retry starts a fresh attempt with a fresh
        containment handle, so the control must be rebound per attempt; a
        previous attempt's control is stale by definition.

        The handshake is atomic with respect to launch: when cancellation
        already fired **before** registration, the control is invoked
        immediately (replaying the fired token) and ``True`` is returned so
        the caller abandons the pending handle without launching. Returns
        ``False`` when the token is not yet fired (the caller's launch fence
        then arbitrates any cancellation that lands after registration)."""
        with self._lock:
            self._control = control
            fired = self._cancelled.is_set()
        if fired:
            control.invoke()
        return fired

    def set_waker(self, waker: Callable[[], None]) -> None:
        """Wake the blocking admission wait when cancellation fires."""
        with self._lock:
            self._waker = waker

    def signal(self) -> bool:
        """Latch only: no callbacks, I/O or teardown under the caller's locks."""
        with self._lock:
            won = not self._cancelled.is_set()
            self._cancelled.set()
        return won

    def cancel(self) -> bool:
        """Signal and synchronously dispatch, including a prior signal-only stop.

        Wake admission before teardown. Attempt both callbacks independently;
        retain the first error and attach any secondary failure.
        """
        won = self.signal()
        with self._lock:
            control = self._control
            waker = self._waker
        primary = None
        for callback in (waker, control.invoke if control is not None else None):
            if callback is not None:
                try:
                    callback()
                except BaseException as exc:
                    if primary is None:
                        primary = exc
                    else:
                        primary.add_note(f"cancellation secondary: {exc!r}")
        if primary is not None:
            raise primary
        return won

    def wait(self, timeout: float | None = None) -> bool:
        """Block until cancelled (True) or *timeout* elapses (False)."""
        return self._cancelled.wait(timeout)


# ── Admission request & policy ───────────────────────────────────────


@dataclass(frozen=True)
class AdmissionRequest:
    """Identity + producer metadata for one top-level agent invocation.

    ``enqueued_at`` is the **original** enqueue time (monotonic) and is
    preserved across 429-retry re-entry so aging survives re-admission.
    """

    org: str
    invocation_kind: str
    logical_id: str
    executor_profile: str
    enqueued_at: float | None = None
    retry_attempt: int = 0
    on_started: Callable[[int], None] | None = None
    cancellation: CancellationToken = field(default_factory=CancellationToken)
    agent_id: str | None = None
    move_reservation: Any = None
    cleanup_owner: Any = None

    def with_retry_attempt(self, attempt: int) -> "AdmissionRequest":
        """A fresh request for a retry: same identity, original enqueue age,
        fresh containment handle for the new attempt."""
        return AdmissionRequest(
            org=self.org,
            agent_id=self.agent_id,
            move_reservation=self.move_reservation,
            cleanup_owner=self.cleanup_owner,
            invocation_kind=self.invocation_kind,
            logical_id=self.logical_id,
            executor_profile=self.executor_profile,
            enqueued_at=self.enqueued_at,
            retry_attempt=attempt,
            on_started=self.on_started,
            cancellation=self.cancellation,
        )


@dataclass(frozen=True)
class CapPolicy:
    """A capability-conditional admission cap input.

    ``binding=True`` caps reduce the effective admission ceiling.
    ``binding=False`` (shadow) is recorded and instrumented but **never**
    reduces admission below the producer envelope.
    """

    value: int
    binding: bool


@dataclass(frozen=True)
class PolicySnapshot:
    """Immutable per-invocation policy snapshot.

    Explicit **canary inputs only** — never derived from host resources
    (CPU count, RAM) at runtime. The Linux ``<=11`` shadow is a non-binding
    shadow input (initial Linux safety is containment plus pressure gates);
    the macOS cap of 4 is a binding input. The cleanup grace is a measured
    low-single-digit canary input, not a universal final constant. Final
    thresholds/grace remain receipt-driven and unapproved.
    """

    global_session_cap: int
    producer_envelope: int
    linux_shadow_cap: CapPolicy
    macos_binding_cap: CapPolicy
    cleanup_grace_seconds: float
    best_effort_survivor_threshold: int
    sample_interval_seconds: float = 0.0
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def __post_init__(self) -> None:
        if self.global_session_cap < 1:
            raise ValueError("global_session_cap must be >= 1")
        if self.producer_envelope < 1:
            raise ValueError("producer_envelope must be >= 1")
        if self.linux_shadow_cap.binding:
            raise ValueError(
                "the Linux cap is a non-binding shadow/canary input; "
                "binding=True is not allowed"
            )
        if self.linux_shadow_cap.value < 1 or self.linux_shadow_cap.value > 11:
            raise ValueError("the Linux shadow cap must be 1..11 (canary bound)")
        if not self.macos_binding_cap.binding or self.macos_binding_cap.value < 1:
            raise ValueError("the macOS cap is a binding input with value >= 1")
        if self.cleanup_grace_seconds <= 0:
            raise ValueError("cleanup_grace_seconds must be > 0")
        if self.best_effort_survivor_threshold < 0:
            raise ValueError("best_effort_survivor_threshold must be >= 0")
        if self.sample_interval_seconds < 0:
            raise ValueError("sample_interval_seconds must be >= 0")

    def effective_cap(self, *, enforcement_guaranteed: bool) -> int:
        """Configured cap lowered only by binding capability caps.

        Capability-derived, never OS-name-derived: when the active backend
        guarantees the enforcement family (memory/PID/CPU limits), the
        Linux ``<=11`` ceiling stays a non-binding shadow input over the
        producer envelope. When enforcement is missing (macOS-style), the
        binding cap applies — missing enforcement tightens admission."""
        caps = [self.global_session_cap]
        if enforcement_guaranteed:
            return min(caps)
        caps.extend(
            p.value
            for p in (self.linux_shadow_cap, self.macos_binding_cap)
            if p.binding
        )
        return min(caps)


def canary_policy(
    *,
    cleanup_grace_seconds: float = 5.0,
    global_session_cap: int = 13,
    producer_envelope: int = 13,
    best_effort_survivor_threshold: int = 3,
    sample_interval_seconds: float = 1.0,
) -> PolicySnapshot:
    """The founder-approved canary policy inputs.

    Linux shadow 11 remains non-binding under guaranteed enforcement. The
    default producer envelope is 13 slots (6 task + 4 thread + 1 dream +
    1 wake + 1 schedule); macOS cap 4 =
    intentionally binding. Cleanup grace is a measured low-single-digit
    canary input. All values are explicit inputs, never host-derived.
    """
    return PolicySnapshot(
        global_session_cap=global_session_cap,
        producer_envelope=producer_envelope,
        linux_shadow_cap=CapPolicy(value=11, binding=False),
        macos_binding_cap=CapPolicy(value=4, binding=True),
        cleanup_grace_seconds=cleanup_grace_seconds,
        best_effort_survivor_threshold=best_effort_survivor_threshold,
        sample_interval_seconds=sample_interval_seconds,
    )


# ── pressure gates ───────────────────────────────────────────────────

# The enforcement family whose presence makes the Linux <=11 ceiling a
# non-binding shadow input; its absence (macOS-style) is what the binding
# cap responds to. Capability-derived, never OS-name-derived.
_ENFORCEMENT_FAMILY = (
    Capability.LIMITS_MEMORY,
    Capability.LIMITS_PIDS,
    Capability.LIMITS_CPU,
)


def enforcement_guaranteed(report: CapabilityReport) -> bool:
    """True when the backend guarantees the whole enforcement family."""
    return all(
        report.level(cap) == CapabilityLevel.GUARANTEED
        for cap in _ENFORCEMENT_FAMILY
    )


@dataclass(frozen=True)
class AdmissionScope:
    """Coverage of a cause; invalid identities conservatively cover the host."""

    kind: str = "host"
    org: str | None = None
    agent_id: str | None = None
    logical_id: str | None = None

    def __post_init__(self) -> None:
        parts = {"host": (), "org": (self.org,), "agent": (self.org, self.agent_id),
                 "session": (self.org, self.agent_id, self.logical_id)}
        values = parts.get(self.kind)
        if values is None or any(type(v) is not str or not v.strip() for v in values):
            object.__setattr__(self, "kind", "host")
        if self.kind == "host":
            object.__setattr__(self, "org", None)
        if self.kind in ("host", "org"):
            object.__setattr__(self, "agent_id", None)
        if self.kind != "session":
            object.__setattr__(self, "logical_id", None)

    @property
    def rank(self) -> int:
        return ("host", "org", "agent", "session").index(self.kind)

    def covers(self, request: AdmissionRequest) -> bool:
        if self.kind == "host" or type(request.org) is not str or not request.org.strip():
            return True
        if self.org != request.org:
            return False
        if self.kind == "org" or type(request.agent_id) is not str or not request.agent_id.strip():
            return True
        if self.agent_id != request.agent_id:
            return False
        return (self.kind == "agent" or type(request.logical_id) is not str
                or not request.logical_id.strip() or self.logical_id == request.logical_id)

    def within(self, other: AdmissionScope) -> bool:
        if other.kind == "host":
            return True
        return (self.rank >= other.rank and self.org == other.org
                and (other.kind == "org" or self.agent_id == other.agent_id)
                and (other.kind != "session" or self.logical_id == other.logical_id))

    def detail(self) -> dict:
        return {"kind": self.kind, "org": self.org, "agent_id": self.agent_id,
                "logical_id": self.logical_id}


def cleanup_scope(record: HostCleanupRecord | None,
                  observation: CleanupObservation | None) -> AdmissionScope:
    """Only a validated record and complete exact native coverage can start at A.

    Caller owns current-record/store validation. Stored observations alone are
    never passed by discovery. Scope narrowing additionally requires ScopeProof.
    """
    if record is None or record.target is None or observation is None or not record.remembered_complete:
        return AdmissionScope()
    target = record.target
    remembered = set(record.remembered_processes) | set(target.original_processes)
    checks = (*observation.original_checks, *observation.survivor_checks)
    if (observation.unit != target.unit or observation.boot_id != target.boot_id
            or not observation.identity_matches or not observation.process_checks_complete
            or observation.membership == "unreadable" or observation.cgroup_result == "unknown"
            or not set(target.original_processes).issubset({p.original for p in observation.original_checks})
            or not remembered.issubset({p.original for p in checks})
            or any(p.result == "unreadable" for p in checks)):
        return AdmissionScope()
    return AdmissionScope("agent", record.owner.org, record.owner.agent_id)


@dataclass(frozen=True)
class ScopeProof:
    """Fresh observation of this exact immutable record, under recovery I/O custody.

    Construction is not clearance: compare_update_scope also checks the cause
    token, record revision and owner atomically. Recovery validates current disk
    state outside the accountant lock before supplying this proof.
    """

    record: HostCleanupRecord
    observation: CleanupObservation

    def supports(self, revision: HostCleanupRecord | None, scope: AdmissionScope) -> bool:
        proven = cleanup_scope(self.record, self.observation)
        return (revision == self.record and proven.kind == "agent"
                and self.observation.quiescent and scope.within(proven)
                and all(p.result != "different_process" for p in (*self.observation.original_checks, *self.observation.survivor_checks)))


@dataclass(frozen=True)
class AdmissionCause:
    cause_id: str
    generation: int
    reason: str
    scope: AdmissionScope
    owner: CleanupOwner | None = None
    revision: HostCleanupRecord | tuple | None = None
    proof_revision: HostCleanupRecord | None = None
    request: AdmissionRequest | None = None
    raised_at: float = 0.0


@dataclass(frozen=True)
class SurvivorOwnership:
    identities: frozenset[tuple[int, str]]
    scope: AdmissionScope
    owner: CleanupOwner | None
    revision: HostCleanupRecord | None
    generation: int


@dataclass(frozen=True)
class GateVerdict:
    """Admission-gate decision."""

    admit: bool
    reason: str | None = None
    blocking_scopes: tuple[AdmissionScope, ...] = ()


class PressureGate(Protocol):
    """A live pressure/census gate consulted at admission time.

    A denied request stalls in the FIFO queue (keeping its age) with the
    verdict reason as its stall reason.
    """

    def evaluate(self) -> GateVerdict: ...


# ── Admission controller ─────────────────────────────────────────────


class AdmissionTimeout(Exception):
    """A queued request timed out before admission."""


class AdmissionLease:
    """Held lease for one admitted invocation. Release exactly once.

    The lease carries the **ownership record** (an :class:`_AttemptContext`)
    created atomically at grant: ownership transfers the instant admission is
    granted, so the daemon drain always observes the attempt — including one
    still between grant and its first gate — and can freeze the durable
    first-wins terminal reason on it. Double-release is a fail-closed error —
    the supervisor's retry loop releases in a ``finally`` so the lease is
    always released exactly once per attempt.
    """

    def __init__(
        self, controller: "AdmissionController", ctx: "_AttemptContext"
    ) -> None:
        self._controller = controller
        self._ctx = ctx
        self._lease_id: int | None = None
        self._released = False
        self._lock = threading.Lock()

    @property
    def ctx(self) -> "_AttemptContext":
        """The ownership record bound to this lease (created at grant)."""
        return self._ctx

    def release(self) -> None:
        with self._lock:
            if self._released:
                raise RuntimeError("admission lease released more than once")
            self._released = True
        self._controller._release(self)

    def __enter__(self) -> "AdmissionLease":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


@dataclass
class _QueuedRequest:
    request: AdmissionRequest
    enqueued_at: float
    stall_reason: str | None = None
    ticket: int = 0
    deadline: float | None = None
    blocking_scopes: tuple[AdmissionScope, ...] = ()


class AdmissionController:
    """Daemon-wide FIFO-with-aging admission controller.

    One controller covers every top-level agent invocation across orgs,
    producers, providers, and profiles. The first eligible retained ticket may
    grant itself; scoped blocked predecessors retain their tickets and age.
    Queued cancellation removes the request without launch.

    Aging: requests carry their original enqueue time (preserved across 429
    retries); the controller records queue depth and oldest wait so
    starvation is observable before any scheduler change is considered.
    """

    def __init__(
        self,
        *,
        cap: int,
        safety_cap: int | None = None,
        gates: Sequence[PressureGate] = (),
        monotonic: Callable[[], float] = time.monotonic,
        max_retained_samples: int = _MAX_RETAINED_SAMPLES,
    ) -> None:
        if cap < 1:
            raise ValueError("cap must be >= 1")
        self._session_limit = cap
        self._safety_cap = safety_cap
        self._cap = min(cap, safety_cap) if safety_cap is not None else cap
        self._task_limit: int | None = None
        self._wake_tasks: Callable[[], None] | None = None
        self._busy_tasks = 0
        self._confirmed_task: object | None = None
        self._task_leases: set[int] = set()
        self._gates = list(gates)
        self._monotonic = monotonic
        self._max_retained_samples = max_retained_samples
        self._cv = threading.Condition(threading.Lock())
        self._queue: deque[_QueuedRequest] = deque()
        self._active = 0
        self._shutdown = False
        self._shutdown_generation = 0
        self._next_lease_id = 0
        self._next_ticket = 0
        self._scope_block_versions = tuple(g._blocks_revision for g in self._gates if type(g) is ResidueAccountant)
        self._scope_blocks = {"by_kind": dict.fromkeys(("host", "org", "agent", "session"), 0),
                              "details": [], "overflow": {}, "unavailable": False}
        # Atomic ownership registry: every admitted-but-not-yet-released
        # attempt, keyed by lease id. The ownership record (``_AttemptContext``)
        # is created HERE at grant, under the controller lock — the single
        # point where a request transitions from queued to owned. The drain
        # freezes the durable first-wins terminal reason on every record it
        # finds, so no admitted attempt can ever be absent from a shutdown.
        self._ownerships: dict[int, _AttemptContext] = {}
        self._admitted_total = 0
        self._released_total = 0
        self._cancelled_queued_total = 0

    # ── stats ─────────────────────────────────────────────────────

    def bind_workers(self, limit: int, wake: Callable[[], None]) -> None:
        with self._cv:
            if self._task_limit is not None or limit < 1 or self._shutdown:
                raise RuntimeError("task admission unavailable")
            self._task_limit, self._wake_tasks = limit, wake

    @contextmanager
    def _task_selection(self) -> Iterator[tuple[frozenset[AdmissionScope], bool] | None]:
        # Queue publication lock -> controller -> accountants, as at grant.
        # No external gate evaluation or dispatcher I/O on this path.
        with self._cv, ExitStack() as locks:
            gates = dict.fromkeys(g for g in self._gates if type(g) is ResidueAccountant)
            for gate in gates:
                locks.enter_context(gate._lock)
            if (self._shutdown or self._wake_tasks is None or self._task_limit is None
                    or self._busy_tasks >= self._task_limit
                    or any(AdmissionScope() in gate._scope_index for gate in gates)):
                yield None
                return
            scopes = frozenset(scope for gate in gates for scope in gate._scope_index)
            ahead = self._busy_tasks - len(self._task_leases)
            window = 6
            if ahead < window:
                yield scopes, False
                return
            free = self._cap - self._active
            if not scopes or free <= 0:
                yield None
                return
            now = self._monotonic()
            held = sum(
                1 for entry in self._queue
                if entry.request.invocation_kind == "task" and not entry.request.cancellation.cancelled
                and (entry.deadline is None or entry.deadline > now)
                and any(not gate._evaluate_locked(entry.request).admit for gate in gates)
            )
            if ahead < window + min(held, free, window):
                yield scopes, False
            elif ahead == held and self._confirmed_task is None:
                # All preparations are already waiting under scoped vetoes.
                # Hand the warmed runner to a confirmed candidate only. This
                # owner cannot fund another handoff, even if caught by a hold.
                yield scopes, True
            else:
                yield None

    def task_candidates(self) -> tuple[frozenset[AdmissionScope], bool] | None:
        """Current coverage and whether speculation has been exhausted."""
        with self._task_selection() as selection:
            return selection

    def can_take_task(self, has_candidate: Callable[[], bool] | None = None) -> bool:
        """Whether unconfirmed work can enter the preparation window."""
        with self._task_selection() as selection:
            return selection is not None and not selection[1] and (has_candidate is None or has_candidate())

    def take_task(self, dequeue: Callable[[frozenset[AdmissionScope], bool], Any]) -> Any:
        """Recheck coverage and actual room under the publication locks."""
        with self._task_selection() as selection:
            if selection is None:
                return None
            item = dequeue(*selection)
            if item is not None:
                self._busy_tasks += 1
                if selection[1]:
                    self._confirmed_task = item
            return item

    def retire_task(self, item: object) -> None:
        with self._cv:
            if not self._busy_tasks:
                raise RuntimeError("task admission underflow")
            self._busy_tasks -= 1
            if self._confirmed_task is item:
                self._confirmed_task = None

    def close_workers(self) -> None:
        with self._cv:
            self._wake_tasks = None

    def capacity(self) -> dict[str, Any]:
        with self._cv:
            return {
                "live_apply_supported": self._wake_tasks is not None and not self._shutdown,
                "active": {
                    "queue_workers": self._task_limit,
                    "host_global_session_cap": self._session_limit,
                } if self._task_limit is not None else None,
                "usage": {
                    "busy_tasks": self._busy_tasks,
                    "task_sessions": len(self._task_leases),
                    "total_sessions": self._active,
                } if self._task_limit is not None else None,
                "safety_cap": self._safety_cap,
                "effective_admission_cap": self._cap,
            }

    def apply_capacity(self, queue_workers: int, host_global_session_cap: int) -> None:
        # Both FIFO decisions read these fields under this same condition.
        # No file, audit, queue callback or worker join under the condition.
        with self._cv:
            wake = self._wake_tasks
            if self._shutdown or wake is None or min(queue_workers, host_global_session_cap) < 1:
                raise RuntimeError("live capacity unavailable")
            self._task_limit = queue_workers
            self._session_limit = host_global_session_cap
            self._cap = (min(self._session_limit, self._safety_cap)
                         if self._safety_cap is not None else self._session_limit)
            self._cv.notify_all()
        wake()

    def cap(self) -> int:
        return self._cap

    def queue_depth(self) -> int:
        with self._cv:
            return len(self._queue)

    def active_count(self) -> int:
        with self._cv:
            return self._active

    def admitted_total(self) -> int:
        with self._cv:
            return self._admitted_total

    def released_total(self) -> int:
        with self._cv:
            return self._released_total

    def cancelled_queued_total(self) -> int:
        with self._cv:
            return self._cancelled_queued_total

    def oldest_wait(self) -> float:
        """Age (seconds) of the oldest queued request, 0.0 when empty."""
        with self._cv:
            if not self._queue:
                return 0.0
            now = self._monotonic()
            return max(now - e.enqueued_at for e in self._queue)

    def head_stall_reason(self) -> str | None:
        with self._cv:
            if not self._queue:
                return None
            if self._active >= self._cap:
                return "capacity_full"
            return self._queue[0].stall_reason

    def is_shutdown(self) -> bool:
        with self._cv:
            return self._shutdown

    def shutdown_generation(self) -> int:
        """Current shutdown generation (incremented by ``shutdown``).

        An ownership record's ``granted_generation`` records the generation at
        the instant admission granted it; after a shutdown the current value is
        strictly greater for every attempt granted before it."""
        with self._cv:
            return self._shutdown_generation

    @contextmanager
    def _thread_release_observation_guard(self, selection, budget):
        """Timed read of the actual ownership registry; no terminal callbacks."""
        from runtime.infrastructure.thread_delivery_release import ReleaseUnavailable
        if not self._cv.acquire(timeout=budget.lock_timeout()):
            raise ReleaseUnavailable("controller_busy")
        try:
            budget.check()
            count = budget.population(self._ownerships)
            active = budget.integer(self._active)
            admitted = budget.integer(self._admitted_total)
            released = budget.integer(self._released_total)
            if (type(self._shutdown) is not bool or self._shutdown or active != count
                    or admitted < released or admitted - released != count):
                raise ReleaseUnavailable("host_ownership_unavailable")
            identities = []
            for key, context in self._ownerships.items():
                if budget.integer(key) == 0 or type(context) is not _AttemptContext:
                    raise ReleaseUnavailable("host_identity_unavailable")
                identity = context._move_identity
                if identity is None:
                    raise ReleaseUnavailable("host_unscoped_owner")
                if type(identity) is not tuple or len(identity) != 3:
                    raise ReleaseUnavailable("host_identity_unavailable")
                org, agent, logical = identity
                budget.text(logical)
                if org is None:
                    raise ReleaseUnavailable("host_unscoped_owner")
                budget.text(org)
                if agent is None:
                    raise ReleaseUnavailable("host_unattributed_owner")
                budget.text(agent)
                if org == selection.org_slug and agent == selection.agent_id:
                    # A retained terminal lease is still ownership.
                    raise ReleaseUnavailable("host_current_owner")
                identities.append((key, org, agent, logical))
            budget.check()
            yield (admitted, released, tuple(identities))
        finally:
            self._cv.release()

    def ownerships_snapshot(self) -> tuple["_AttemptContext", ...]:
        """Every admitted-but-not-yet-released ownership record.

        The drain iterates this set — never a separately-maintained active
        registry — so an attempt granted immediately before shutdown is always
        observed and frozen durably before it can launch."""
        with self._cv:
            return tuple(self._ownerships.values())

    # ── lifecycle ─────────────────────────────────────────────────

    def acquire(
        self, request: AdmissionRequest, timeout: float | None = None
    ) -> AdmissionLease | None:
        """Block until admitted, cancelled while queued (None), or timeout.

        Returns ``None`` when the request was cancelled while queued or the
        controller is shut down — in both cases nothing launched and no
        handle exists. Raises :class:`AdmissionTimeout` when *timeout*
        elapses while still queued.
        """
        if request.cancellation.cancelled:
            return None
        now = self._monotonic()
        entry = _QueuedRequest(
            request=request,
            enqueued_at=request.enqueued_at if request.enqueued_at is not None else now,
        )
        deadline = None if timeout is None else now + timeout
        # A cancellation fired while queued must wake this wait so the
        # request is removed without launch (no handle, no lease).
        request.cancellation.set_waker(self._notify_all)
        while True:
            with self._cv:
                arriving = entry.ticket == 0
                if arriving:
                    if self._shutdown:
                        return None
                    self._next_ticket += 1
                    entry.ticket, entry.deadline = self._next_ticket, deadline
                    self._queue.append(entry)
                    self._cv.notify_all()
                if self._shutdown or request.cancellation.cancelled:
                    self._queue.remove(entry)
                    if not self._shutdown:
                        self._cancelled_queued_total += 1
                    self._refresh_locked()
                    self._cv.notify_all()
                    return None
                if deadline is not None and self._monotonic() >= deadline:
                    self._queue.remove(entry)
                    self._refresh_locked()
                    self._cv.notify_all()
                    raise AdmissionTimeout(f"admission timed out after {timeout}s for {request.logical_id}")
                # Custom pressure gates retain their host-wide meaning. Production
                # residue selection and ownership insertion share the same locks.
                custom = [gate.evaluate() for gate in self._gates if type(gate) is not ResidueAccountant]
                with ExitStack() as locks:
                    for gate in dict.fromkeys(g for g in self._gates if type(g) is ResidueAccountant):
                        locks.enter_context(gate._lock)
                    selected = self._refresh_locked(custom, accountant_locked=True)
                    if (selected is entry and self._active < self._cap
                            and not request.cancellation.cancelled and not self._shutdown):
                        self._queue.remove(entry)
                        self._active += 1
                        self._admitted_total += 1
                        self._next_lease_id += 1
                        lease_id = self._next_lease_id
                        ctx = _AttemptContext(
                            request.logical_id,
                            granted_generation=self._shutdown_generation,
                            monotonic=self._monotonic,
                            max_retained_samples=self._max_retained_samples,
                            move_identity=(request.org, request.agent_id, request.logical_id),
                        )
                        self._ownerships[lease_id] = ctx
                        if request.invocation_kind == "task":
                            self._task_leases.add(lease_id)
                        lease = AdmissionLease(self, ctx)
                        lease._lease_id = lease_id
                        self._refresh_locked(custom, accountant_locked=True)
                        self._cv.notify_all()
                        wake = self._wake_tasks if request.invocation_kind == "task" else None
                        break
                if arriving and entry.blocking_scopes and request.invocation_kind == "task":
                    # A hold raised after dequeue can first be attributed here.
                    # Wake once outside the locks, then recheck before sleeping.
                    wake = self._wake_tasks
                else:
                    remaining = None if deadline is None else max(0, deadline - self._monotonic())
                    self._cv.wait(remaining)
                    continue
            self._wake_pump(wake)
        self._wake_pump(wake)
        return lease

    @staticmethod
    def _wake_pump(wake: Callable[[], None] | None) -> None:
        if wake is not None:
            # Never let a closing worker loop strand an already granted lease.
            try:
                wake()
            except RuntimeError:
                logger.exception("task pump wake failed")

    def _refresh_locked(self, custom: list[GateVerdict] | None = None, *,
                        accountant_locked: bool = False) -> _QueuedRequest | None:
        """Mutation-time queue/cache refresh, never invoked by the watchdog."""
        if not accountant_locked:
            custom = [gate.evaluate() for gate in self._gates if type(gate) is not ResidueAccountant]
            with ExitStack() as locks:
                for gate in dict.fromkeys(g for g in self._gates if type(g) is ResidueAccountant):
                    locks.enter_context(gate._lock)
                return self._refresh_locked(custom, accountant_locked=True)
        selected = None
        now = self._monotonic()
        causes = [cause for gate in self._gates if type(gate) is ResidueAccountant
                  for cause in gate._blocks]
        details = []
        counts = dict.fromkeys(("host", "org", "agent", "session"), 0)
        overflow = dict(counts)
        for cause in causes:
            counts[cause.scope.kind] += 1
            if len(details) < 64:
                details.append(dict(cause.scope.detail(), cause=cause.reason, cause_id=cause.cause_id,
                                    generation=cause.generation, affected_queued_count=0,
                                    oldest_affected_enqueued_at=None))
            else:
                overflow[cause.scope.kind] += 1
        for queued in self._queue:
            if queued.request.cancellation.cancelled or (queued.deadline is not None and queued.deadline <= now):
                continue
            verdicts = [*(custom or []), *(g._evaluate_locked(queued.request) for g in self._gates if type(g) is ResidueAccountant)]
            scopes = tuple(scope for verdict in verdicts for scope in verdict.blocking_scopes)
            verdict = next((v for v in verdicts if not v.admit), None)
            queued.stall_reason, queued.blocking_scopes = verdict.reason if verdict else None, scopes
            # A dequeue is not a grant. Recheck even a first-lease waiter
            # already in this FIFO when a smaller task limit was published.
            task_full = (queued.request.invocation_kind == "task"
                         and self._task_limit is not None
                         and len(self._task_leases) >= self._task_limit)
            if verdict is None and task_full:
                queued.stall_reason = "task_capacity_full"
            elif verdict is None and selected is None:
                selected = queued
            for cause, detail in zip(causes, details):
                if cause.scope.covers(queued.request):
                    detail["affected_queued_count"] += 1
                    age = detail["oldest_affected_enqueued_at"]
                    detail["oldest_affected_enqueued_at"] = queued.enqueued_at if age is None else min(age, queued.enqueued_at)
        self._scope_block_versions = tuple(g._blocks_revision for g in self._gates if type(g) is ResidueAccountant)
        self._scope_blocks = {"by_kind": counts, "details": details, "overflow": overflow,
                              "truncated": any(overflow.values()), "unavailable": False}
        return selected

    def _release(self, lease: AdmissionLease) -> None:
        with self._cv:
            if self._active <= 0:
                raise RuntimeError("admission underflow: released with no active lease")
            self._active -= 1
            self._released_total += 1
            # Remove the ownership record: the attempt is fully terminal and
            # the drain must no longer see it. Keyed by lease id so a retry's
            # re-acquire never collides with a stale record.
            if lease._lease_id is not None:
                self._ownerships.pop(lease._lease_id, None)
                self._task_leases.discard(lease._lease_id)
            self._refresh_locked()
            self._cv.notify_all()
            wake = self._wake_tasks
        self._wake_pump(wake)

    def wake(self) -> None:
        """Refresh both queues even when clearance is the only event."""
        with self._cv:
            self._refresh_locked()
            self._cv.notify_all()
            wake = self._wake_tasks
        self._wake_pump(wake)

    def _notify_all(self) -> None:
        with self._cv:
            self._refresh_locked()
            self._cv.notify_all()

    def shutdown(self) -> None:
        """Stop admission, advance the shutdown generation, and cancel every
        queued request.

        Active invocations keep their leases until their own finish; the
        supervisor's drain freezes the durable SHUTDOWN reason on every
        ownership record and finishes bound handles. Queued waiters observe
        ``None`` on wake (nothing launched, no handle). The generation bump
        makes ``shutdown`` observable: an ownership record granted before it
        has ``granted_generation < shutdown_generation()``."""
        with self._cv:
            self._shutdown = True
            self._shutdown_generation += 1
            self._cv.notify_all()


# ── Residue accounting / reconciliation ──────────────────────────────


@dataclass(frozen=True)
class ReconciliationResult:
    """Outcome of one residue-reconciliation input."""

    accepted: bool
    blocked: bool
    reason: str | None = None


class ResidueAccountant:
    """Capability-conditional residue census + admission pressure gate.

    * Guaranteed-cleanup residue is an anomaly: it marks containment
      unhealthy and blocks admission until explicit reconciliation.
    * Best-effort verified survivors stay censused/charged/visible; they
      block admission only when census/measurement fails or a conservative
      survivor-count threshold is crossed.

    Reconciliation inputs modeled: survivor exit, successful re-probe, and
    operator acknowledgement **after verified cleanup** (unverified
    acknowledgements are rejected fail-closed).
    """

    def __init__(
        self,
        *,
        policy: PolicySnapshot,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._policy = policy
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._survivors: dict[tuple[int, str], SurvivorRecord] = {}
        self._measurement_healthy = True
        self._cleanup_causes: dict[str, AdmissionCause] = {}
        self._cause_generation = 0
        self._last_discovery_generation = 0
        self._blocks: tuple[AdmissionCause, ...] = ()
        self._blocks_revision = 0
        self._threshold_generation = 0
        self._threshold_blocked = False
        self._scope_index: dict[AdmissionScope, AdmissionCause] = {}
        from runtime.daemon.admission_causes import ADMISSION_CAUSES
        self._cause_policies = ADMISSION_CAUSES
        self._survivor_owners: dict[str, SurvivorOwnership] = {}
        self._guaranteed_survivors: set[tuple[int, str]] = set()
        self._gate_reason: str | None = None
        self._waker: Callable[[], None] | None = None

    def set_waker(self, waker: Callable[[], None]) -> None:
        self._waker = waker

    # ── census ────────────────────────────────────────────────────

    @contextmanager
    def _thread_release_observation_guard(self, budget):
        """Constant-size residue facts, never survivors/probe/reason projection."""
        from runtime.infrastructure.thread_delivery_release import ReleaseUnavailable
        if not self._lock.acquire(timeout=budget.lock_timeout()):
            raise ReleaseUnavailable("residue_busy")
        try:
            budget.native()
            if (type(self._survivors) is not dict
                    or type(self._measurement_healthy) is not bool):
                raise ReleaseUnavailable("residue_unavailable")
            # len ONLY: even a below-threshold survivor blocks this operation.
            if len(self._survivors) or not self._measurement_healthy or self._gate_reason is not None:
                raise ReleaseUnavailable("residue_or_measurement_unknown")
            budget.check()
            yield (0, True, False)
        finally:
            self._lock.release()

    def census(self) -> tuple[SurvivorRecord, ...]:
        """Identity-verified survivors currently censused/charged/visible."""
        with self._lock:
            return tuple(self._survivors.values())

    def account(
        self, receipt: Receipt, capabilities: Sequence[Capability], *, cause_id: str | None = None,
        scope: AdmissionScope = AdmissionScope(), owner: CleanupOwner | None = None,
        revision: HostCleanupRecord | None = None,
    ) -> None:
        """Every survivor keeps every owning cause; cross-org sharing is host-wide."""
        with self._lock:
            if not receipt.survivors:
                return
            key = cause_id or "legacy"
            if key == "legacy":
                scope = AdmissionScope()
            scope = self._validated_scope("guaranteed_cleanup_residue", scope, owner, revision, receipt.cleanup_observation)
            observation = receipt.cleanup_observation
            covered = ({(p.pid, p.start_identity) for p in observation.members}
                       | {(p.original.pid, p.original.start_identity) for p in (*observation.original_checks, *observation.survivor_checks)}) if observation else set()
            if not {sv.key for sv in receipt.survivors}.issubset(covered):
                scope = AdmissionScope()
            for sv in receipt.survivors:
                self._survivors[sv.key] = sv
            previous = self._survivor_owners.get(key)
            identities = (previous.identities if previous else frozenset()) | frozenset(sv.key for sv in receipt.survivors)
            if previous is not None and not previous.scope.within(scope):
                scope = AdmissionScope()
            self._cause_generation += 1
            self._survivor_owners[key] = SurvivorOwnership(identities, scope, owner, revision, self._cause_generation)
            if Capability.KILLS_TREE_GUARANTEED in capabilities:
                self._guaranteed_survivors.update(sv.key for sv in receipt.survivors)
            self._recompute_block_locked()
        self._wake()

    def _validated_scope(self, reason: str, scope: AdmissionScope,
                         owner: CleanupOwner | None, revision: HostCleanupRecord | tuple | None,
                         coverage: CleanupObservation | None = None, request: AdmissionRequest | None = None) -> AdmissionScope:
        policy = self._cause_policies[reason]
        if scope.kind not in policy["allowed_scopes"]:
            return AdmissionScope()
        if scope.kind == "host":
            return scope
        if scope.kind == "org":
            return scope if (reason == "task_cleanup_capture_pending" and type(revision) is tuple
                             and len(revision) == 2 and revision[0] == scope.org
                             and type(revision[1]) is str and revision[1].startswith("/")) else AdmissionScope()
        if (type(owner) is not CleanupOwner or type(revision) is not HostCleanupRecord
                or revision.owner != owner or (scope.org, scope.agent_id) != (owner.org, owner.agent_id)):
            return AdmissionScope()
        if cleanup_scope(revision, coverage).kind != "agent":
            return AdmissionScope()
        if policy["scope_policy"] == "proven" and not coverage.quiescent:
            return AdmissionScope()
        if scope.kind == "session" and (request is None or (request.org, request.agent_id, request.logical_id)
                != (scope.org, scope.agent_id, scope.logical_id)):
            return AdmissionScope()
        return scope

    def note_measurement_failure(self, reason: str = "measurement_unhealthy", *,
                                 cause_id: str = "legacy", generation: int | None = None,
                                 scope: AdmissionScope = AdmissionScope(), owner: CleanupOwner | None = None,
                                 revision: HostCleanupRecord | tuple | None = None, coverage: CleanupObservation | None = None,
                                 request: AdmissionRequest | None = None) -> int:
        """Raise a new monotone token. Existing wider coverage never narrows here."""
        with self._lock:
            if cause_id in ("legacy", "sample:legacy"):
                scope = AdmissionScope()
            if cause_id.startswith("sample:") and type(revision) is HostCleanupRecord and cause_id != "sample:" + revision.record_id:
                scope = AdmissionScope()
            scope = self._validated_scope(reason, scope, owner, revision, coverage, request)
            previous = self._cleanup_causes.get(cause_id)
            if cause_id == "sample:legacy" and previous is not None and previous.revision != revision:
                revision = None
            if previous is not None and not previous.scope.within(scope):
                scope = previous.scope if scope.within(previous.scope) else AdmissionScope()
            self._cause_generation = max(self._cause_generation + 1, generation or 0)
            generation = self._cause_generation
            if cause_id == "cleanup_discovery":
                self._last_discovery_generation = generation
            self._cleanup_causes[cause_id] = AdmissionCause(cause_id, generation, reason, scope, owner, revision, request=request, raised_at=self._monotonic())
            self._recompute_block_locked()
        self._wake()
        return generation

    def discovery_token(self) -> tuple[int | None, int]:
        """Include the last raise to detect even a raise/clear during an absent pass."""
        with self._lock:
            current = self._cleanup_causes.get("cleanup_discovery")
            return (current.generation if current else None, self._last_discovery_generation)

    def compare_update_scope(self, *, cause_id: str, generation: int,
                             revision: HostCleanupRecord | tuple | None, scope: AdmissionScope,
                             proof: ScopeProof | None = None, updated_revision: HostCleanupRecord | None = None) -> bool:
        """Atomic widening, or fresh-proof narrowing of exactly this generation/revision.

        Widening retains the clear token. A later raise invalidates every old
        proof/clear, even if its durable record generation happens to be equal.
        """
        with self._lock:
            current = self._cleanup_causes.get(cause_id)
            if current is None or current.generation != generation or current.revision != revision:
                return False
            next_revision = updated_revision if updated_revision is not None else revision
            if updated_revision is not None and (type(revision) is not HostCleanupRecord
                    or revision.owner != updated_revision.owner or revision.unit != updated_revision.unit
                    or updated_revision.target is None
                    or not (set(revision.remembered_processes) | (set(revision.target.original_processes) if revision.target else set())).issubset(
                        set(updated_revision.remembered_processes) | set(updated_revision.target.original_processes))):
                return False
            requested = scope
            scope = self._validated_scope(current.reason, scope, current.owner, next_revision,
                                          proof.observation if proof else None, current.request)
            if scope != requested:
                return False
            narrowing = not current.scope.within(scope)
            if narrowing and (proof is None or not proof.supports(next_revision, scope)
                              or current.owner != proof.record.owner or proof.observation.started_at < current.raised_at):
                return False
            ownership = self._survivor_owners.get(cause_id)
            if ownership is not None and ownership.owner != current.owner:
                return False
            if narrowing and ownership is not None:
                checked = {(p.original.pid, p.original.start_identity)
                           for p in (*proof.observation.original_checks, *proof.observation.survivor_checks)}
                if not ownership.identities.issubset(checked):
                    return False
            self._cleanup_causes[cause_id] = replace(current, scope=scope, revision=next_revision,
                proof_revision=proof.record if narrowing else None)
            if ownership is not None:
                self._survivor_owners[cause_id] = replace(ownership, scope=scope, revision=next_revision)
            self._recompute_block_locked()
        self._wake()
        return True

    def cause_snapshot(self, cause_id: str) -> AdmissionCause | None:
        with self._lock:
            return self._cleanup_causes.get(cause_id)

    # ── pressure gate ─────────────────────────────────────────────

    def evaluate(self, request: AdmissionRequest | None = None) -> GateVerdict:
        """Aggregate observation for legacy callers, exact coverage for admission."""
        with self._lock:
            return self._evaluate_locked(request)

    def _evaluate_locked(self, request: AdmissionRequest | None = None) -> GateVerdict:
        if request is None or type(request.org) is not str or not request.org.strip():
            matching = self._blocks
        elif (type(request.agent_id) is not str or not request.agent_id.strip()
                or type(request.logical_id) is not str or not request.logical_id.strip()):
            matching = tuple(c for scope, c in self._scope_index.items() if scope.covers(request))
            matching = tuple(sorted(matching, key=lambda c: (c.scope.rank, c.generation, c.cause_id)))
        else:
            # Four hash lookups for a fully identified candidate, independent
            # of outstanding-record population. Every cause at a covered scope
            # denies; the oldest representative supplies the stable reason.
            keys = (AdmissionScope(), AdmissionScope("org", request.org),
                    AdmissionScope("agent", request.org, request.agent_id),
                    AdmissionScope("session", request.org, request.agent_id, request.logical_id))
            matching = tuple(self._scope_index[key] for key in keys if key in self._scope_index)
        if matching:
            return GateVerdict(False, matching[0].reason, tuple(c.scope for c in matching))
        return GateVerdict(True)

    # ── reconciliation inputs ─────────────────────────────────────

    def handle_survivor_exit(self, pid: int, start_identity: str) -> ReconciliationResult:
        """A censused survivor exited; re-evaluate the block."""
        with self._lock:
            removed = self._survivors.pop((pid, start_identity), None)
            if removed is None:
                return ReconciliationResult(
                    accepted=False, blocked=self._is_blocked_locked(), reason=self._gate_reason
                )
            self._recompute_block_locked()
            blocked = self._is_blocked_locked()
            reason = self._gate_reason
        self._wake()
        return ReconciliationResult(accepted=True, blocked=blocked, reason=reason)

    def handle_successful_reprobe(
        self, report: CapabilityReport | None = None, *, cause_id: str | None = None,
        generation: int | None = None
    ) -> ReconciliationResult:
        """Compare-clear only the obligation covered by fresh exact-target proof.

        The recovery owner supplies a captured generation after required durable
        publication. A global/unscoped probe cannot clear independent causes.
        """
        with self._lock:
            if report is not None and not report.healthy:
                return ReconciliationResult(
                    accepted=False, blocked=True, reason="reprobe_unhealthy"
                )
            current = self._cleanup_causes.get(cause_id)
            if cause_id is None or current is None or current.generation != generation:
                return ReconciliationResult(False, self._is_blocked_locked(), "reprobe_cause_changed")
            del self._cleanup_causes[cause_id]
            ownership = self._survivor_owners.pop(cause_id, None)
            covered = ownership.identities if ownership else frozenset()
            other = set().union(*(o.identities for o in self._survivor_owners.values())) if self._survivor_owners else set()
            for key in covered - other:
                self._survivors.pop(key, None)
                self._guaranteed_survivors.discard(key)
            self._measurement_healthy = not self._cleanup_causes
            self._recompute_best_effort_block_locked()
            blocked = self._is_blocked_locked()
        self._wake()
        return ReconciliationResult(accepted=True, blocked=blocked)

    def handle_operator_acknowledgement(
        self,
        pid: int,
        start_identity: str,
        *,
        verified_cleanup_evidence: str,
    ) -> ReconciliationResult:
        """Operator acknowledges a survivor after **verified** cleanup.

        Unverified acknowledgements are rejected fail-closed — an unhealthy
        state must have a defined, evidence-backed way out."""
        if not verified_cleanup_evidence.strip():
            with self._lock:
                return ReconciliationResult(
                    accepted=False,
                    blocked=self._is_blocked_locked(),
                    reason="operator_ack_requires_verified_cleanup_evidence",
                )
        with self._lock:
            removed = self._survivors.pop((pid, start_identity), None)
            if removed is None:
                return ReconciliationResult(
                    accepted=False, blocked=self._is_blocked_locked(), reason="unknown_survivor"
                )
            self._recompute_block_locked()
            blocked = self._is_blocked_locked()
            reason = self._gate_reason
        self._wake()
        return ReconciliationResult(accepted=True, blocked=blocked, reason=reason)

    # ── internals ─────────────────────────────────────────────────

    def _recompute_block_locked(self) -> None:
        for cause, ownership in tuple(self._survivor_owners.items()):
            remaining = ownership.identities.intersection(self._survivors)
            if not remaining:
                del self._survivor_owners[cause]
            elif remaining != ownership.identities:
                self._survivor_owners[cause] = replace(ownership, identities=frozenset(remaining))
        blocks = list(self._cleanup_causes.values())
        for key in self._survivors:
            owners = [cause for cause, ownership in self._survivor_owners.items() if key in ownership.identities]
            contexts = [(self._survivor_owners[cause].owner, self._survivor_owners[cause].revision,
                         self._survivor_owners[cause].scope) for cause in owners]
            orgs = {owner.org for owner, _, _ in contexts if owner is not None}
            unknown = not contexts or any(scope.kind == "host" for _, _, scope in contexts) or len(orgs) > 1
            guaranteed = key in self._guaranteed_survivors
            if unknown and (guaranteed or len(self._survivors) <= self._policy.best_effort_survivor_threshold):
                reason = "guaranteed_cleanup_residue" if guaranteed else "measurement_unhealthy"
                blocks.append(AdmissionCause(f"survivor:{key}", min((self._survivor_owners[c].generation for c in owners), default=self._cause_generation), reason, AdmissionScope()))
            elif guaranteed:
                for cause, (owner, revision, scope) in zip(owners, contexts):
                    blocks.append(AdmissionCause(f"survivor:{cause}:{key}", self._survivor_owners[cause].generation,
                                                 "guaranteed_cleanup_residue", scope, owner, revision))
        # Amendment 1: unchanged GLOBAL leak budget is always a host block.
        exceeded = len(self._survivors) > self._policy.best_effort_survivor_threshold
        if exceeded and not self._threshold_blocked:
            self._cause_generation += 1
            self._threshold_generation = self._cause_generation
        self._threshold_blocked = exceeded
        if exceeded:
            blocks.append(AdmissionCause("survivor_threshold", self._threshold_generation, "survivor_threshold_exceeded", AdmissionScope()))
        self._blocks = tuple(sorted(blocks, key=lambda c: (c.scope.rank, c.generation, c.cause_id)))
        self._blocks_revision += 1
        self._scope_index = {}
        for cause in self._blocks:
            self._scope_index.setdefault(cause.scope, cause)
        self._measurement_healthy = not self._cleanup_causes
        self._gate_reason = self._blocks[0].reason if self._blocks else None

    def _recompute_best_effort_block_locked(self) -> None:
        self._recompute_block_locked()

    def _is_blocked_locked(self) -> bool:
        return self._gate_reason is not None

    def _wake(self) -> None:
        waker = self._waker
        if waker is not None:
            waker()


# ── Launch result & outcome ──────────────────────────────────────────


@dataclass(frozen=True)
class LaunchResult:
    """Result of the executor launch body (communicate + parse).

    The supervisor maps this to a frozen :class:`TerminalReason`:
    ``timed_out`` -> TIMEOUT; ``rate_limited and not success`` ->
    RATE_LIMITED (retry-worthy); ``success`` -> SUCCESS; else FAILURE.
    """

    success: bool
    duration_seconds: float
    returncode: int | None = None
    error: str | None = None
    rate_limited: bool = False
    timed_out: bool = False
    payload: Any = None


@dataclass
class SessionOutcome:
    """Terminal outcome of one logical invocation (possibly multi-attempt)."""

    request: AdmissionRequest
    terminal_reason: TerminalReason
    attempt: int
    receipt: Receipt | None = None
    cleanup_status: CleanupStatus | None = None
    cleanup_error: str | None = None
    error: str | None = None
    retry_worthy: bool = False
    cancelled_while_queued: bool = False
    payload: Any = None


# ── Per-attempt state machine ────────────────────────────────────────


class _AttemptContext:
    """The atomic **ownership record** for one admitted attempt.

    Created by :class:`AdmissionController.acquire` **at grant**, under the
    controller lock, and registered in the controller's ownership registry
    until the lease releases. It serializes terminal-reason freezing and
    idempotent finish, and it is the single durable authority for the
    first-wins terminal reason from the instant ownership transfers:

    * the daemon drain and the opaque cancel control both freeze the reason
      here (first wins);
    * the launch gate (:meth:`commit_launch`) refuses launch atomically when a
      winner already froze;
    * the bind-time observation (:meth:`terminal_reason` checked after
      ``bind_running``) replays a winner that froze between commitment and
      bind, so the blocking body is never entered uncontained;
    * ``finish_once``/``finalize_once`` run containment, residue accounting,
      and receipt publication exactly once.

    Release of the admission lease is owned by the run loop, not this
    context.
    """

    def __init__(
        self,
        logical_id: str,
        granted_generation: int,
        monotonic: Callable[[], float],
        max_retained_samples: int = _MAX_RETAINED_SAMPLES,
        move_identity: tuple[str, str | None, str] | None = None,
    ) -> None:
        self._move_identity = move_identity
        self._logical_id = logical_id
        self._granted_generation = granted_generation
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._sample_lock = threading.Lock()
        self._terminal_reason: TerminalReason | None = None
        self._error: str | None = None
        self._cleanup_error: str | None = None
        self._mask_text = session_masker()
        self._launch_result: LaunchResult | None = None
        self._retry_worthy = False
        self._running: RunningHandle | None = None
        self._grace_seconds: float = 5.0
        self._finish_done = False
        self._finish_in_progress = False
        self._finalized = False
        self._finalize_owner: int | None = None
        self._finalize_settled = False
        self._receipt: Receipt | None = None
        self._samples: list[ResourceSample] = []
        self._max_retained_samples = max_retained_samples
        self._dropped_samples = 0
        self._dropped_span = 0.0
        self._sample_errors = 0
        self._started_at: float = monotonic()

    # ── ownership ────────────────────────────────────────────────

    def granted_generation(self) -> int:
        """Shutdown generation at the instant admission granted the lease.

        After a shutdown that fired after this grant, the controller's current
        generation is strictly greater — the durable proof that the attempt
        was granted before the shutdown generation became active."""
        with self._lock:
            return self._granted_generation

    def commit_launch(self) -> bool:
        """Atomic launch gate: refuse when a terminal winner already froze.

        This is the **single** gate between prepare and launch. A terminal
        reason frozen at or after grant (shutdown drain, cancellation replay)
        refuses; otherwise the attempt owns the launch and any later terminal
        reason drives idempotent containment. One-shot per attempt (the
        refusal is permanent: a winner that froze stays frozen)."""
        with self._lock:
            if self._terminal_reason is not None:
                return False
            return True

    # ── terminal freeze ───────────────────────────────────────────

    def freeze_terminal(self, reason: TerminalReason) -> TerminalReason:
        """Freeze the primary terminal reason (first wins)."""
        with self._lock:
            if self._terminal_reason is None:
                self._terminal_reason = reason
            return self._terminal_reason

    def terminal_reason(self) -> TerminalReason | None:
        with self._lock:
            return self._terminal_reason

    def set_error(self, error: str) -> None:
        with self._lock:
            self._error = self._mask_text(error)

    def error(self) -> str | None:
        with self._lock:
            return self._error

    def cleanup_error(self) -> str | None:
        with self._lock:
            return self._cleanup_error

    # ── launch result ─────────────────────────────────────────────

    def set_launch_result(self, result: LaunchResult) -> None:
        with self._lock:
            if result.error is not None:
                result = replace(result, error=self._mask_text(result.error))
            self._launch_result = result
            if result.timed_out:
                reason = TerminalReason.TIMEOUT
            elif result.rate_limited and not result.success:
                reason = TerminalReason.RATE_LIMITED
            elif result.success:
                reason = TerminalReason.SUCCESS
            else:
                reason = TerminalReason.FAILURE
            if self._terminal_reason is None:
                self._terminal_reason = reason
            # Retry only when RATE_LIMITED actually won the terminal freeze —
            # a concurrent cancellation that froze first must not relaunch.
            self._retry_worthy = (
                result.rate_limited
                and not result.success
                and self._terminal_reason is TerminalReason.RATE_LIMITED
            )

    def launch_result(self) -> LaunchResult | None:
        with self._lock:
            return self._launch_result

    def retry_worthy(self) -> bool:
        with self._lock:
            return self._retry_worthy

    # ── running handle / grace ────────────────────────────────────

    def bind_running(self, running: RunningHandle, grace_seconds: float) -> None:
        with self._lock:
            self._running = running
            self._grace_seconds = grace_seconds

    def running(self) -> RunningHandle | None:
        with self._lock:
            return self._running

    def grace_seconds(self) -> float:
        with self._lock:
            return self._grace_seconds

    # ── sampling sink ─────────────────────────────────────────────

    def sample_once(self, sampler, running: RunningHandle) -> bool:
        """Settle an in-flight sample before terminal evidence is frozen.

        Finish shares this lock. No late value/error can change the evidence
        after finish or release, even when the sampler's bounded join expires.
        """
        with self._sample_lock:
            with self._lock:
                if self._finish_done:
                    return False
            try:
                self.add_sample(sampler(running))
            except Exception:
                self.note_sample_error()
                return False
            return True

    def add_sample(self, sample: ResourceSample) -> None:
        """Retain one bounded sample; the oldest is dropped at capacity.

        The dropped inter-sample span is accumulated so the receipt's
        serialized gap series can preserve the truthful elapsed time of the
        truncated prefix (samples beyond the bound are never presented as a
        gap-free or fabricated cadence)."""
        with self._lock:
            if len(self._samples) >= self._max_retained_samples:
                if len(self._samples) >= 2:
                    self._dropped_span += round(
                        self._samples[1].sampled_at - self._samples[0].sampled_at,
                        6,
                    )
                self._dropped_samples += 1
                self._samples.pop(0)
            self._samples.append(sample)

    def dropped_samples(self) -> int:
        """Samples dropped by the retention bound (0 when none)."""
        with self._lock:
            return self._dropped_samples

    def dropped_span(self) -> float:
        """Truthful elapsed time from the first-ever sample to the first
        retained sample (the sum of the dropped inter-sample gaps)."""
        with self._lock:
            return self._dropped_span

    def note_sample_error(self) -> None:
        with self._lock:
            self._sample_errors += 1

    def sample_failed(self) -> bool:
        with self._lock:
            return self._sample_errors > 0

    def samples_snapshot(self) -> tuple[ResourceSample, ...]:
        with self._lock:
            return tuple(self._samples)

    def wall_time_seconds(self) -> float:
        return self._monotonic() - self._started_at

    def receipt(self) -> Receipt | None:
        with self._lock:
            return self._receipt

    # ── idempotent finish ─────────────────────────────────────────

    def finish_once(
        self,
        backend: SessionBackend,
        grace_seconds: float | None = None,
    ) -> Receipt | None:
        """Run backend teardown exactly once per attempt; block stragglers.

        Returns the resulting receipt (or ``None`` when teardown raised —
        the primary terminal reason is preserved separately). Concurrent
        callers (finish/cancel race) wait for the in-flight finish and see
        the same receipt."""
        with self._sample_lock:
            return self._finish_after_sample(backend, grace_seconds)

    def _finish_after_sample(
        self, backend: SessionBackend, grace_seconds: float | None
    ) -> Receipt | None:
        grace = self._grace_seconds if grace_seconds is None else grace_seconds
        with self._cond:
            if self._finish_done:
                while self._finish_in_progress:
                    self._cond.wait()
                return self._receipt
            self._finish_done = True
            self._finish_in_progress = True
            reason = self._terminal_reason or TerminalReason.FAILURE
        started = self._monotonic()
        try:
            receipt = backend.finish(
                self._running,  # type: ignore[arg-type]  # caller ensures running bound
                str(reason),
                grace,
                samples=self.samples_snapshot(),
                sample_prefix_gap=self.dropped_span(),
            )
        except Exception as exc:
            receipt = None
            self._cleanup_error = self._mask_text(str(exc))
        finally:
            with self._cond:
                self._finish_in_progress = False
                if receipt is not None:
                    self._receipt = receipt
                self._cond.notify_all()
        return receipt

    def finalize_once(
        self,
        accountant: "ResidueAccountant",
        capabilities: Sequence[Capability],
        publisher: Callable[[Receipt], None],
    ) -> None:
        """Attempt residue accounting/publication once; wait for settlement.

        A different thread waits for the claiming owner's attempt, including
        contained publication failure. Same-thread callback reentry is a no-op;
        callbacks run outside the condition and every owner exit settles it.
        Errors keep their existing owner-only propagation; callers never retry.
        """
        owner = threading.get_ident()
        with self._cond:
            if self._finalized:
                if self._finalize_owner == owner:
                    return
                while not self._finalize_settled:
                    self._cond.wait()
                return
            self._finalized = True
            self._finalize_owner = owner
        try:
            receipt = self._receipt
            if receipt is None:
                return
            cleanup_record = getattr(self, "_cleanup_record", None)
            cause_id = cleanup_record.record_id if cleanup_record is not None else "legacy"
            owner = cleanup_record.owner if cleanup_record is not None else None
            scope = cleanup_scope(cleanup_record, receipt.cleanup_observation)
            accountant.account(receipt, capabilities, cause_id=cause_id,
                scope=scope, owner=owner, revision=cleanup_record)
            if self.sample_failed():
                # Census/measurement genuinely failed: tighten admission (fail-closed).
                accountant.note_measurement_failure(cause_id="sample:" + cause_id,
                    scope=AdmissionScope(), owner=owner,
                    revision=cleanup_record if cleanup_record is not None else (self.running(), receipt))
            elif (
                receipt.cleanup_status == CleanupStatus.INCOMPLETE
                and Capability.KILLS_TREE_GUARANTEED in capabilities
                and not receipt.survivors
            ):
                # Guaranteed teardown that could not be verified AND produced no
                # verified census is an anomaly. Best-effort INCOMPLETE is an
                # expected outcome for verified detached survivors: ``account``
                # keeps them censused/charged/visible and blocks only on actual
                # census/measurement failure or the conservative threshold.
                accountant.note_measurement_failure(cause_id=cause_id,
                    scope=AdmissionScope(), owner=owner, revision=cleanup_record)
            try:
                publisher(receipt)
            except Exception as exc:  # noqa: BLE001 — publication is contained
                # A receipt-publication failure is operationally contained: it is
                # logged, never replaces the primary terminal reason, never
                # disrupts the cleanup ordering already completed above, and
                # never leaks the admission lease (the run loop releases it
                # exactly once in ``finally`` regardless).
                logger.warning(
                    "host session receipt publisher raised (contained): %s", self._mask_text(str(exc))
                )
        finally:
            with self._cond:
                self._finalize_settled = True
                self._cond.notify_all()


# ── sampler thread ───────────────────────────────────────────────────


class _Sampler:
    """Daemon thread sampling the live descendant tree at a bounded interval.

    Samples land in the attempt context; the backend merges them into the
    receipt at finish time. A raising sampler is recorded as a measurement
    failure (fail-closed: missing enforcement tightens admission)."""

    def __init__(
        self,
        *,
        backend: SessionBackend,
        running: RunningHandle,
        sampler: Callable[[RunningHandle], ResourceSample],
        interval_seconds: float,
        ctx: _AttemptContext,
        monotonic: Callable[[], float],
    ) -> None:
        self._backend = backend
        self._running = running
        self._sampler = sampler
        self._interval = interval_seconds
        self._ctx = ctx
        self._monotonic = monotonic
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, name=f"hr-sampler-{running.request_id}", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self._ctx.sample_once(self._sampler, self._running):
                return
            self._stop.wait(self._interval)


# ── opaque cancel control ────────────────────────────────────────────


class _OpaqueCancelControl:
    """Thin bridge between the caller-owned ``CancellationToken`` and the
    ownership record.

    Cancellation goes through the containment handle, never a bare PID.
    ``invoke`` freezes CANCELLED (first-wins) on the durable ownership record
    and, once the running handle is bound, drives idempotent containment.

    A cancellation that lands before the running handle binds needs no
    window-specific handling: the frozen reason is durably observed by the
    ownership gates — the post-register gate, the :meth:`_AttemptContext
    .commit_launch` launch gate, or the bind-time observation — whichever runs
    next. There is no parallel pre-bind terminal set and no replay method:
    the ownership record IS the handoff.
    """

    def __init__(self, supervisor: "HostSessionSupervisor", ctx: _AttemptContext) -> None:
        self._supervisor = supervisor
        self._ctx = ctx

    def invoke(self) -> None:
        ctx = self._ctx
        ctx.freeze_terminal(TerminalReason.CANCELLED)
        if ctx.running() is not None:
            self._supervisor._finish_and_reconcile(ctx)


# ── the supervisor ───────────────────────────────────────────────────


class HostSessionSupervisor:
    """Owns admission + containment ordering for one logical invocation.

    Constructed once per daemon process (real-caller wiring: schedule fires
    in this slice); exercised with dependency-injected
    backend/measurement/publisher fakes in the unit suites. The backend is
    injected (the daemon selects it by platform via the backend factory in a
    later slice); the publisher receives bounded receipts for later
    projection into health/metrics/audit payloads.

    The lifecycle is **one atomic ownership protocol**: ownership transfers
    at admission grant (the ``AdmissionController`` creates the ownership
    record under its lock and keeps it in its registry until the lease
    releases); the durable first-wins terminal reason lives on that record;
    the launch gate and the bind-time observation both read the same record;
    and the drain always iterates the controller registry, never a separate
    active set, so a shutdown that fires when or immediately after admission
    is granted can never miss an admitted attempt.
    """

    def __init__(
        self,
        *,
        backend: SessionBackend,
        policy: PolicySnapshot,
        publisher: Callable[[Receipt], None],
        admission: AdmissionController | None = None,
        residue: ResidueAccountant | None = None,
        sampler: Callable[[RunningHandle], ResourceSample] | None = None,
        sample_interval_seconds: float | None = None,
        max_retained_samples: int = _MAX_RETAINED_SAMPLES,
        max_retry_attempts: int = 0,
        backoff_seconds: Sequence[float] = (),
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_retry_attempts < 0:
            raise ValueError("max_retry_attempts must be >= 0")
        self._backend = backend
        self._cleanup_recovery = None
        self._policy = policy
        self._publisher = publisher
        self._monotonic = monotonic
        self._sleep = sleep
        self._max_retry_attempts = max_retry_attempts
        self._backoff_seconds = tuple(backoff_seconds)
        # Cached capability report (probe at startup/refresh, not per session)
        # must exist before the admission cap is resolved below.
        self._capability_report: CapabilityReport | None = None
        self._capability_lock = threading.Lock()
        self._residue = residue or ResidueAccountant(policy=policy, monotonic=monotonic)
        self._admission = admission or AdmissionController(
            cap=policy.global_session_cap,
            safety_cap=None if enforcement_guaranteed(self.probe()) else policy.macos_binding_cap.value,
            gates=(self._residue,),
            monotonic=monotonic,
            max_retained_samples=max_retained_samples,
        )
        self._residue.set_waker(self._admission.wake)
        if sampler is not None:
            self._sampler: Callable[[RunningHandle], ResourceSample] | None = sampler
            self._sample_interval_seconds = (
                policy.sample_interval_seconds
                if sample_interval_seconds is None
                else sample_interval_seconds
            )
        else:
            self._sampler = None
            self._sample_interval_seconds = 0.0
        # No separate active registry: the admission controller's ownership
        # registry IS the active set (created atomically at grant), so the
        # drain always sees every admitted attempt.

    # ── capability probing ────────────────────────────────────────

    def probe(self) -> CapabilityReport:
        """Probe (or return the cached) backend capability report.

        A failed probe degrades to an empty capability set — missing
        enforcement tightens admission rather than silently widening it."""
        with self._capability_lock:
            if self._capability_report is not None:
                return self._capability_report
            try:
                report = self._backend.probe()
            except Exception as exc:
                report = CapabilityReport(
                    backend=getattr(self._backend, "name", "unknown"),
                    backend_version="unknown",
                    evidence=f"probe failed: {exc}",
                    healthy=False,
                )
            self._capability_report = report
            return report

    def _backend_capabilities(self) -> Sequence[Capability]:
        report = self.probe()
        return tuple(
            cap
            for cap, level in report.capabilities.items()
            if level == CapabilityLevel.GUARANTEED
        )

    # ── run ───────────────────────────────────────────────────────

    @session_diagnostics(new_session=True)
    def run(
        self,
        request: AdmissionRequest,
        *,
        launch_spec: LaunchSpec,
        launch_body: Callable[[RunningHandle], LaunchResult],
        grace_seconds: float | None = None,
        timeout: float | None = None,
        pre_launch_validator: Callable[[], None] | None = None,
        final_prelaunch_validator: Callable[[], None] | None = None,
        prelaunch_wrapper: Callable[[Callable[[], SessionOutcome]], SessionOutcome] | None = None,
        on_terminal: "Callable[[SessionOutcome | None], None] | None" = None,
        allow_retries: bool = True,
    ) -> SessionOutcome:
        """Run one logical invocation to a terminal outcome.

        Load-bearing ordering: admission acquire -> prepare -> launch ->
        launch body -> freeze terminal result -> finish containment ->
        residue accounting/reconciliation -> publish receipt -> release lease
        (exactly once, in ``finally``). A retry-worthy (429) result finishes
        the attempt fully, releases the lease, sleeps **without capacity**,
        then re-enters admission with the original enqueue age and a fresh
        containment handle.

        ``pre_launch_validator`` (when provided) runs **per attempt** —
        including supervisor-level 429 retries — after the grant-to-
        registration ownership gate and before ``backend.prepare``/launch, so
        a failing integrity check never creates a containment handle.

        ``final_prelaunch_validator`` is an optional, caller-selected final
        check after ``backend.prepare`` and cancellation registration, but
        immediately before launch commitment. It is intentionally distinct
        from the ordinary validator: only callers with a post-prepare
        ownership/deadline boundary opt in, so ordinary validation timing and
        count remain unchanged. A failure abandons the prepared handle and
        follows normal finalization/release without calling ``backend.launch``.

        ``prelaunch_wrapper`` optionally spaces provider launches after the
        post-registration ownership gate, before final validation and launch
        commitment. Only the host lease spans cleanup and releases before
        429 backoff and re-admission. Spacing exceptions abandon the pending
        handle and escape unchanged.

        ``allow_retries`` is a per-invocation override for the configured
        retry schedule.  It defaults to ``True`` so ordinary callers retain
        the daemon policy; a bounded recovery can pass ``False`` to make a
        rate-limited attempt final without a sleep or re-admission.

        ``on_terminal`` is an optional caller-owned hook invoked on the
        invocation's **final** terminal path — AFTER the attempt's
        finalization (finish/receipt/residue reconciliation/publish) and
        BEFORE the lease releases — so the caller can clear its own
        per-invocation state (e.g. the task producer's SessionTracker opaque
        cancel control / PID / active-session record) without leaving
        residue. It is deliberately NOT invoked between 429 retry attempts
        (the logical invocation is still live: a retry re-enters admission
        with the same cancellation token). It is also invoked with ``None``
        when the invocation ended without an outcome (unexpected exception)
        and on the cancelled-while-queued path. Hook exceptions are
        swallowed (logged) — they never replace the terminal reason and
        never break the exactly-once lease release."""

        grace = self._policy.cleanup_grace_seconds if grace_seconds is None else grace_seconds
        task_invocation = final_prelaunch_validator if hasattr(final_prelaunch_validator, "_task_pause_commit") else None
        thread_invocation = final_prelaunch_validator if (hasattr(final_prelaunch_validator, "_thread_move_commit") or hasattr(final_prelaunch_validator, "_producer_move_commit")) else None
        attempt = 0
        retry_limit = self._max_retry_attempts
        retry_schedule = tuple(self._backoff_seconds[i] if i < len(self._backoff_seconds) else 0.0 for i in range(retry_limit))
        if task_invocation is not None:
            with task_invocation.store.db._lock:
                row = task_invocation.store.row_uncommitted(task_invocation.store.root_uncommitted(task_invocation.task.id)["id"])
                retry = task_invocation._entry(row)["retry"]
            if retry and retry["boundary"] == "host":
                attempt = retry["ordinal"]
                retry_limit, retry_schedule = retry["budget"], tuple(retry["schedule"])
                age = max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(retry["enqueued_at"])).total_seconds())
                request = replace(request, enqueued_at=self._monotonic() - age, retry_attempt=attempt)
            elif task_invocation.owner not in {"draft", "recovery"}:
                age = max(0.0, self._monotonic() - request.enqueued_at) if request.enqueued_at is not None else 0.0
                task_invocation.retry_attempt(boundary="host", ordinal=0, budget=retry_limit, schedule=retry_schedule,
                    enqueued_at=(datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat())
        if thread_invocation is not None:
            attempt, retry_schedule = thread_invocation.retry_schedule("host", tuple(retry_schedule))
            retry_limit = len(retry_schedule)
        while True:
            if request.move_reservation is not None:
                reservation = request.move_reservation
                if (request.org != reservation.identity.org_slug
                        or request.agent_id != reservation.identity.agent_id
                        or (task_invocation is None and thread_invocation is None)
                        or (task_invocation or thread_invocation).move_reservation is not reservation):
                    from runtime.orchestrator.team_move import DeferredTeamMove
                    raise DeferredTeamMove("team_move_host_owner_mismatch")
                # A held task never enters the host FIFO or spends a slot.
                reservation.before_fifo()
            lease = self._admission.acquire(request, timeout=timeout)
            if lease is None:
                outcome = SessionOutcome(
                    request=request,
                    terminal_reason=TerminalReason.CANCELLED,
                    attempt=attempt,
                    cancelled_while_queued=True,
                )
                if on_terminal is not None:
                    self._invoke_terminal_hook(on_terminal, outcome, request.move_reservation)
                return outcome
            try:
                outcome = self._execute_attempt(
                    request,
                    ctx=lease.ctx,
                    launch_spec=launch_spec,
                    launch_body=launch_body,
                    grace_seconds=grace,
                    attempt=attempt,
                    pre_launch_validator=pre_launch_validator,
                    final_prelaunch_validator=final_prelaunch_validator,
                    prelaunch_wrapper=prelaunch_wrapper,
                )
            except BaseException as exc:
                if request.move_reservation is not None:
                    from runtime.orchestrator.task_pause import DeferredRootPause
                    from runtime.orchestrator.team_move import DeferredTeamMove
                    if not isinstance(exc, (DeferredRootPause, DeferredTeamMove)):
                        request.move_reservation.failed_cleanup()
                # Unexpected exception: the lease still releases exactly
                # once; run the caller's terminal hook (best-effort, with
                # None — no outcome exists) so per-invocation state is
                # never left behind, then re-raise unchanged.
                if thread_invocation is not None:
                    try:
                        thread_invocation.terminal(None)
                    except BaseException as settlement:
                        exc.add_note(f"thread terminal evidence failed: {settlement}")
                        logger.exception("Thread terminal evidence failed while preserving primary error")
                if on_terminal is not None:
                    self._invoke_terminal_hook(on_terminal, None, request.move_reservation)
                raise
            else:
                if thread_invocation is not None:
                    thread_invocation.terminal(outcome)
                # Final terminal path only: NOT invoked for a retry-worthy
                # attempt that still has budget (the invocation continues
                # and the caller-owned control must survive the retry sleep
                # and re-acquire). Fires AFTER ``_execute_attempt`` finished
                # containment/reconcile/publish and BEFORE lease release.
                if on_terminal is not None and not (
                    allow_retries and outcome.retry_worthy
                    and attempt < retry_limit
                ):
                    self._invoke_terminal_hook(on_terminal, outcome, request.move_reservation)
            finally:
                record = getattr(lease.ctx, "_cleanup_record", None)
                if record is not None:
                    try:
                        self._cleanup_recovery.returned(record,
                            no_launch=not lease.ctx._org_launch_started and lease.ctx._org_abandoned)
                    except Exception:
                        self._residue.note_measurement_failure("cleanup_return_unavailable", cause_id=record.record_id,
                            scope=AdmissionScope(), owner=record.owner, revision=record)
                lease.release()
            if (
                allow_retries and outcome.retry_worthy
                and attempt < retry_limit
            ):
                attempt += 1
                idx = attempt - 1
                backoff = retry_schedule[idx] if idx < len(retry_schedule) else 0.0
                if task_invocation is not None:
                    task_invocation.host_terminal(outcome)
                    task_invocation.retry_attempt(boundary="host", ordinal=attempt,
                                                  budget=retry_limit, backoff=backoff, schedule=retry_schedule)
                if thread_invocation is not None:
                    thread_invocation.next_attempt(attempt)
                if hasattr(thread_invocation, "abort_control"):
                    if request.cancellation.wait(max(0.0, backoff)):
                        # Keep the authentic previous attempt winner. No new
                        # handle/attempt is minted just to report cancellation.
                        if on_terminal is not None:
                            self._invoke_terminal_hook(on_terminal, outcome, request.move_reservation)
                        return outcome
                elif backoff > 0:
                    self._sleep(backoff)
                request = request.with_retry_attempt(attempt)
                if task_invocation is not None:
                    # An unknown returned attempt retains its original owner;
                    # the copy carries the next actual attempt's reservation.
                    request = replace(request, move_reservation=task_invocation.move_reservation)
                continue
            return outcome

    @staticmethod
    def _invoke_terminal_hook(
        hook: "Callable[[SessionOutcome | None], None]",
        outcome: "SessionOutcome | None",
        reservation: Any = None,
    ) -> None:
        """Invoke the caller's terminal hook without letting a hook failure
        replace the primary terminal reason or break the exactly-once lease
        release."""
        try:
            hook(outcome)
        except BaseException as exc:  # preserve primary host winner/unknown cleanup
            if reservation is not None:
                reservation.failed_cleanup()
            logger.warning(
                "HostSessionSupervisor on_terminal hook raised: %s", mask_text(str(exc)),
            )
            if not isinstance(exc, Exception):
                raise

    # ── attempt execution ─────────────────────────────────────────

    def _execute_attempt(
        self,
        request: AdmissionRequest,
        *,
        ctx: _AttemptContext,
        launch_spec: LaunchSpec,
        launch_body: Callable[[RunningHandle], LaunchResult],
        grace_seconds: float,
        attempt: int,
        pre_launch_validator: Callable[[], None] | None = None,
        final_prelaunch_validator: Callable[[], None] | None = None,
        prelaunch_wrapper: Callable[[Callable[[], SessionOutcome]], SessionOutcome] | None = None,
    ) -> SessionOutcome:
        from runtime.infrastructure.org_access_fence import original_org_fence
        from runtime.daemon.sessions import OrgFenceGuardian
        guardian = OrgFenceGuardian(original_org_fence(request.org))
        guardian.original_owner = ctx
        ctx._org_preparation_started = False
        ctx._org_launch_started = False
        ctx._org_abandoned = False
        try:
            return self._execute_guarded_attempt(
                request, ctx=ctx, launch_spec=launch_spec, launch_body=launch_body,
                grace_seconds=grace_seconds, attempt=attempt,
                pre_launch_validator=pre_launch_validator,
                final_prelaunch_validator=final_prelaunch_validator,
                prelaunch_wrapper=prelaunch_wrapper,
            )
        finally:
            receipt = ctx.receipt()
            no_native = (not ctx._org_preparation_started or
                         not ctx._org_launch_started and ctx._org_abandoned)
            if (no_native or receipt is not None and receipt.quiescent is True
                    and receipt.cleanup_status is not CleanupStatus.INCOMPLETE
                    and ctx.cleanup_error() is None):
                try:
                    guardian.close_confirmed()
                except Exception:
                    # Keeper uncertainty cannot replace the original native
                    # winner, receipt or caller's terminal callback semantics.
                    logger.exception('Original org access guardian closure remains unconfirmed')
            # No receipt, old/unknown owner, failed abandon or cleanup: HOLD.

    def _execute_guarded_attempt(
        self,
        request: AdmissionRequest,
        *,
        ctx: _AttemptContext,
        launch_spec: LaunchSpec,
        launch_body: Callable[[RunningHandle], LaunchResult],
        grace_seconds: float,
        attempt: int,
        pre_launch_validator: Callable[[], None] | None = None,
        final_prelaunch_validator: Callable[[], None] | None = None,
        prelaunch_wrapper: Callable[[Callable[[], SessionOutcome]], SessionOutcome] | None = None,
    ) -> SessionOutcome:
        """Run one granted attempt to a terminal outcome under its ownership
        record.

        ``ctx`` is the ownership record created atomically at grant and
        registered in the admission controller until lease release. The
        durable first-wins terminal reason lives on it from the instant of
        grant: every gate below is the SAME mechanism — observe
        ``ctx.terminal_reason()`` — so a shutdown/cancellation that fires in
        any window (grant→registration, registration→prepare, prepare→launch
        commitment, commitment→bind, after bind/body) is durably observed and
        drives idempotent containment before the lease releases."""
        # ── ownership gate (grant→registration) ──
        # A terminal winner (daemon shutdown drained at/after grant) already
        # froze on the ownership record: refuse before any handle exists.
        if ctx.terminal_reason() is not None:
            return self._outcome(request, ctx, attempt)
        # ── pre-launch integrity validation (per attempt, incl. 429 retries) ──
        # Runs BEFORE ``backend.prepare``/launch so a failing check never
        # creates a containment handle (fail-closed; the supervisor re-runs it
        # on every retry, mirroring the executors' pre-Popen validator
        # contract). An exception freezes FAILURE with the actionable error.
        if pre_launch_validator is not None:
            try:
                pre_launch_validator()
            except Exception as exc:
                from runtime.orchestrator.task_pause import DeferredRootPause, PauseControlError
                from runtime.orchestrator.team_move import DeferredTeamMove
                if isinstance(exc, (DeferredRootPause, DeferredTeamMove, PauseControlError)):
                    raise
                ctx.freeze_terminal(TerminalReason.FAILURE)
                ctx.set_error(f"pre-launch validation failed: {exc}")
                return self._outcome(request, ctx, attempt)
        # ── prepare (never before admission) ──
        ctx._org_preparation_started = True
        try:
            pending = self._backend.prepare(request, self._policy)
        except BackendError as exc:
            ctx.freeze_terminal(TerminalReason.PREPARE_FAILURE)
            ctx.set_error(str(exc))
            return self._outcome(request, ctx, attempt)
        # ── bind the per-attempt opaque cancel control; a token that already
        # fired is replayed (first-wins). ──
        control = _OpaqueCancelControl(self, ctx)
        fired = request.cancellation.register(control)
        if fired:
            ctx.freeze_terminal(TerminalReason.CANCELLED)
        # ── ownership gate (registration→launch commitment) ──
        # A terminal winner frozen during prepare/registration abandons the
        # pending handle without launching.
        if ctx.terminal_reason() is not None:
            self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
            return self._outcome(request, ctx, attempt)
        # The optional provider admission runs after cancel-control registration
        # and before final validation/commitment. Its slot spans this attempt's
        # entire launch/body/cleanup, including every abandon and exception.
        entered = False

        def launch_prepared() -> SessionOutcome:
            nonlocal entered
            entered = True
            # Shutdown/cancellation may have won during provider admission.
            if ctx.terminal_reason() is not None:
                self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
                return self._outcome(request, ctx, attempt)
            return self._execute_prepared_attempt(
                request, ctx=ctx, pending=pending, launch_spec=launch_spec,
                launch_body=launch_body, grace_seconds=grace_seconds,
                attempt=attempt, final_prelaunch_validator=final_prelaunch_validator,
            )

        if prelaunch_wrapper is None:
            return launch_prepared()
        try:
            return prelaunch_wrapper(launch_prepared)
        except BaseException:
            if not entered:
                # Slot/spacing admission can veto before final validation owns
                # cleanup. Preserve typed deferrals and abandon exactly once.
                ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
            raise

    def _execute_prepared_attempt(
        self,
        request: AdmissionRequest,
        *,
        ctx: _AttemptContext,
        pending: PendingHandle,
        launch_spec: LaunchSpec,
        launch_body: Callable[[RunningHandle], LaunchResult],
        grace_seconds: float,
        attempt: int,
        final_prelaunch_validator: Callable[[], None] | None,
    ) -> SessionOutcome:
        # ── recovery-only final launch validation ────────────────────
        # Preparation may consume a bounded recovery interval or permit a
        # replacement/cancellation. This hook deliberately runs after that
        # window, and immediately before the existing atomic commitment. It
        # is opt-in so ordinary callers do not re-run their validators here.
        task_commit = getattr(final_prelaunch_validator, "_task_pause_commit", None)
        if task_commit is None:
            task_commit = getattr(final_prelaunch_validator, "_thread_move_commit", None)
        if task_commit is None:
            task_commit = getattr(final_prelaunch_validator, "_producer_move_commit", None)
        if task_commit is not None:
            from runtime.orchestrator.task_pause import DeferredRootPause
            try:
                finalized = task_commit(ctx)
            except PrelaunchRefused as exc:
                # The final commitment refused before backend.launch. Abandon
                # owns preparation closure; failures remain sticky as before.
                ctx.freeze_terminal(TerminalReason.FAILURE)
                ctx.set_error(exc.code)
                ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                return self._outcome(request, ctx, attempt)
            except DeferredRootPause:
                ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                raise
            except BaseException:
                ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                raise
            if finalized is None:
                self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
                return self._outcome(request, ctx, attempt)
            launch_spec = finalized
        else:
            if final_prelaunch_validator is not None:
                try:
                    final_prelaunch_validator()
                except Exception as exc:
                    from runtime.orchestrator.task_pause import DeferredRootPause, PauseControlError
                    from runtime.orchestrator.team_move import DeferredTeamMove
                    if isinstance(exc, (DeferredRootPause, DeferredTeamMove, PauseControlError)):
                        ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                        raise
                    ctx.freeze_terminal(TerminalReason.FAILURE)
                    ctx.set_error(exc.code if isinstance(exc, PrelaunchRefused)
                        else f"final pre-launch validation failed: {exc}")
                    # Keep the actionable validation error; _abandon_pre_launch
                    # intentionally replaces it with the concurrent terminal
                    # winner's generic text for cancellation/shutdown paths.
                    ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                    return self._outcome(request, ctx, attempt)
            # ── launch commitment: the single atomic gate ──
            if not ctx.commit_launch():
                self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
                return self._outcome(request, ctx, attempt)
        # Observe a winner that landed while a caller-owned commitment was
        # returning, before invoking the opaque backend launch operation.
        if ctx.terminal_reason() is not None:
            self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
            return self._outcome(request, ctx, attempt)
        # ── launch ──
        if self._cleanup_recovery is not None and self._backend.name == "linux-systemd-cgroup-v2":
            try:
                ctx._cleanup_record = self._cleanup_recovery.arm(request, pending,
                    request.cleanup_owner if request.cleanup_owner is not None else final_prelaunch_validator,
                    register=lambda record: setattr(ctx, "_cleanup_record", record))
            except Exception:
                ctx._org_abandoned = self._safe_abandon(self._backend, pending, request.move_reservation)
                ctx.freeze_terminal(TerminalReason.SPAWN_FAILURE)
                ctx.set_error("durable cleanup arming unavailable")
                return self._outcome(request, ctx, attempt)
            if ctx.terminal_reason() is not None:
                self._abandon_pre_launch(ctx, pending, attempt, request.move_reservation)
                return self._outcome(request, ctx, attempt)
        activate_environment(launch_spec.env)
        ctx._org_launch_started = True
        try:
            running = self._backend.launch(pending, launch_spec)
        except BackendError as exc:
            self._safe_abandon(self._backend, pending, request.move_reservation)
            ctx.freeze_terminal(TerminalReason.SPAWN_FAILURE)
            ctx.set_error(str(exc))
            # Partial containment must still be torn down/verified.
            return self._outcome(request, ctx, attempt)
        ctx.bind_running(running, grace_seconds)
        if getattr(ctx, "_cleanup_record", None) is not None:
            try:
                ctx._cleanup_record = self._cleanup_recovery.bind(ctx._cleanup_record, running)
            except Exception:
                ctx.freeze_terminal(TerminalReason.SPAWN_FAILURE)
                ctx.set_error("durable cleanup binding unavailable")
                self._finish_and_reconcile(ctx)
                return self._outcome(request, ctx, attempt)
        from runtime.orchestrator.task_pause import TaskInvocation
        if isinstance(final_prelaunch_validator, TaskInvocation) and final_prelaunch_validator.owner == 'sequential':
            final_prelaunch_validator.workflow_dispatcher.observed_handle(
                final_prelaunch_validator.task.id, final_prelaunch_validator.agent,
                final_prelaunch_validator.session_id, running)
        # ── bind-time observation ──
        # A terminal winner that froze between the launch commitment and the
        # running-handle bind is durably observed here: containment finishes
        # without ever entering the blocking launch body, and the run loop
        # releases the lease exactly once.
        if ctx.terminal_reason() is not None:
            self._finish_and_reconcile(ctx)
            return self._outcome(request, ctx, attempt)
        if request.on_started is not None and (
                not (hasattr(final_prelaunch_validator, "_thread_move_commit") or hasattr(final_prelaunch_validator, "_producer_move_commit")) or running.process is not None):
            request.on_started(running.root_pid)

        # ── sampling ──────────────────────────────────────────────
        sampler = self._start_sampler(running, ctx)

        # ── launch body ───────────────────────────────────────────
        deferred_thread_admission = None
        try:
            result = launch_body(running)
        except Exception as exc:  # launch body never replaces terminal state
            from runtime.orchestrator.team_move import DeferredTeamMove
            native_owner = (hasattr(final_prelaunch_validator, "_thread_move_commit")
                or hasattr(final_prelaunch_validator, "_producer_move_commit"))
            if (native_owner and isinstance(exc, PrelaunchRefused)
                    and running.backend == "passthrough" and running.process is None
                    and final_prelaunch_validator.attempt_open
                    and not final_prelaunch_validator.state.attempts[-1].launched):
                # The host's passthrough handle is not a process. The exact
                # original owner still proves no Popen/on_started occurred.
                final_prelaunch_validator.defer_selflaunch()
                ctx.set_error(exc.code)
                ctx.freeze_terminal(TerminalReason.FAILURE)
            elif native_owner and isinstance(exc, DeferredTeamMove):
                deferred_thread_admission = exc
                ctx.freeze_terminal(TerminalReason.CANCELLED)
            else:
                ctx.set_error(f"launch body raised: {exc}")
                ctx.freeze_terminal(TerminalReason.FAILURE)
        else:
            ctx.set_launch_result(result)
        finally:
            self._stop_sampler(sampler, ctx)

        # ── finish + residue + publish (idempotent w/ cancel) ─
        self._finish_and_reconcile(ctx)
        if deferred_thread_admission is not None:
            # Cleanup/receipt publication still precedes lease release. Typed
            # deferral escapes without a provider failure or native callback.
            final_prelaunch_validator.terminal(self._outcome(request, ctx, attempt))
            raise deferred_thread_admission
        return self._outcome(request, ctx, attempt)

    def _abandon_pre_launch(
        self,
        ctx: _AttemptContext,
        pending: PendingHandle,
        attempt: int,
        reservation: Any = None,
    ) -> None:
        """Abandon a prepared-but-not-launched handle after a pre-launch
        terminal winner.

        ``freeze_terminal`` is first-wins, so if the daemon drain froze
        SHUTDOWN first it stays the primary reason; the error text names the
        actual winner. The caller returns the outcome via ``_outcome``."""
        ctx._org_abandoned = self._safe_abandon(self._backend, pending, reservation)
        winner = ctx.terminal_reason() or ctx.freeze_terminal(TerminalReason.CANCELLED)
        ctx.set_error(
            "cancelled before launch"
            if winner is TerminalReason.CANCELLED
            else f"terminal ({winner.value}) before launch"
        )

    def _finish_and_reconcile(self, ctx: _AttemptContext) -> None:
        """Idempotent terminal teardown + reconciliation + publish.

        Safe to call from both the run path and the opaque cancel control:
        ``finish_once`` runs backend teardown exactly once (stragglers wait
        for the in-flight finish), and ``finalize_once`` accounts residue and
        attempts bounded receipt publication exactly once. Different-thread
        finalizers wait until that attempt settles, even on an owner error;
        same-thread claimed callback reentry remains a no-op."""
        if ctx.running() is None:
            # No live containment (e.g. spawn failure) — nothing to finish;
            # the backend already abandoned partial state.
            return
        ctx.finish_once(self._backend)
        def publish(receipt: Receipt) -> None:
            record = getattr(ctx, "_cleanup_record", None)
            if record is not None:
                try:
                    self._cleanup_recovery.finished(record, receipt, failed=ctx.sample_failed())
                except Exception:
                    self._residue.note_measurement_failure("cleanup_publication_unavailable", cause_id=record.record_id,
                        scope=AdmissionScope(), owner=record.owner, revision=record)
                    raise
            self._publisher(receipt)

        ctx.finalize_once(self._residue, self._backend_capabilities(), publish)
        if ctx.cleanup_error() is not None:
            # Teardown raised: the primary terminal reason is preserved in
            # the outcome; the lease is still released exactly once, and
            # missing verification tightens admission (fail-closed).
            record = getattr(ctx, "_cleanup_record", None)
            self._residue.note_measurement_failure("cleanup_failed", cause_id=record.record_id if record else "legacy",
                scope=AdmissionScope(), owner=record.owner if record else None, revision=record)
            if record is not None:
                try:
                    self._cleanup_recovery.finished(record, None, failed=True)
                except Exception:
                    self._residue.note_measurement_failure("cleanup_publication_unavailable", cause_id=record.record_id,
                        scope=AdmissionScope(), owner=record.owner, revision=record)

    def reconcile_legacy_sample(self, generation: int) -> bool:
        """Explicit exact-target legacy reconciliation; no guessed record linkage."""
        from runtime.platform.session_backend import CleanupIdentity
        cause = self._residue.cause_snapshot("sample:legacy")
        if (cause is None or cause.generation != generation or type(cause.revision) is not tuple
                or len(cause.revision) != 2):
            return False
        running, receipt = cause.revision
        if running is None or not hasattr(self._backend, "inspect_cleanup"):
            return False
        try:
            target = self._backend.cleanup_target(running)
            survivors = tuple(CleanupIdentity(pid=sv.pid, start_identity=sv.start_identity)
                              for sv in receipt.survivors)
            observation = self._backend.inspect_cleanup(target, remembered_processes=survivors)
            if (not observation.quiescent or observation.unit != target.unit
                    or observation.boot_id != target.boot_id
                    or tuple(p.original for p in observation.original_checks) != target.original_processes
                    or tuple(p.original for p in observation.survivor_checks) != survivors):
                return False
        except Exception:
            return False
        return self._residue.handle_successful_reprobe(cause_id="sample:legacy", generation=generation).accepted

    def _outcome(
        self,
        request: AdmissionRequest,
        ctx: _AttemptContext,
        attempt: int,
    ) -> SessionOutcome:
        receipt = ctx.receipt()
        return SessionOutcome(
            request=request,
            terminal_reason=ctx.terminal_reason() or TerminalReason.FAILURE,
            attempt=attempt,
            receipt=receipt,
            cleanup_status=receipt.cleanup_status if receipt is not None else None,
            cleanup_error=ctx.cleanup_error(),
            error=ctx.error(),
            retry_worthy=ctx.retry_worthy(),
            payload=ctx.launch_result(),
        )

    @staticmethod
    def _safe_abandon(backend: SessionBackend, pending: PendingHandle, reservation: Any = None) -> bool:
        """Best-effort teardown of a prepared-but-not-launched handle."""
        try:
            backend.abandon(pending)
            return True
        except BaseException as exc:
            if reservation is not None:
                reservation.failed_cleanup()
            logger.warning("backend.abandon(%r) raised: %s", pending.token, mask_text(str(exc)))
            if not isinstance(exc, Exception):
                raise
            return False

    # ── drain / shutdown ────────────────────────────────────────

    def active_count(self) -> int:
        """Admitted-but-not-yet-released attempts (the ownership registry)."""
        return len(self._admission.ownerships_snapshot())

    @contextmanager
    def _thread_release_observation_guard(self, selection, budget):
        """Supported default owner topology, controller -> residue through COMMIT."""
        from runtime.infrastructure.thread_delivery_release import ReleaseUnavailable
        budget.native()
        if (type(self) is not HostSessionSupervisor
                or type(self._admission) is not AdmissionController
                or type(self._residue) is not ResidueAccountant
                or type(self._admission._gates) is not list
                or len(self._admission._gates) != 1
                or self._admission._gates[0] is not self._residue
                or type(self._residue._waker) is not MethodType
                or self._residue._waker.__self__ is not self._admission
                or self._residue._waker.__func__ is not AdmissionController.wake):
            raise ReleaseUnavailable("host_topology_unavailable")
        with self._admission._thread_release_observation_guard(selection, budget) as host:
            with self._residue._thread_release_observation_guard(budget) as residue:
                yield (host, residue)

    def team_move_census(self, org: str, agents: tuple[str, ...]) -> tuple[dict, ...]:
        """Native ownership/residue observation for Founder predecessor attestation.

        This unbounded census retains its historical identifier. Never infer
        identity from logical_id or use the bounded health DTO as a
        clearance certificate. Unattributed host residue blocks conservatively.
        This reads ownership only and changes no host admission/cleanup policy.
        """
        result = []
        for context in self._admission.ownerships_snapshot():
            identity = context._move_identity
            if identity is None or (identity[0] == org and (identity[1] is None or identity[1] in agents)):
                result.append({"kind": "host_attempt_unsettled", "owner_id": "unknown" if identity is None else identity[2],
                    "remedy": "Wait for the actual host attempt, terminal publication and containment cleanup"})
        residue = self._residue.census()
        verdict = self._residue.evaluate()
        if residue or not verdict.admit:
            result.append({"kind": "host_residue_or_measurement_unknown", "owner_id": org,
                "remedy": "Native host owner must reconcile process residue/measurement; no caller idle assertion"})
        return tuple(result)

    def _cleanup_recovery_snapshot(self, *, blocked: bool, survivors: int) -> dict:
        """Read coordinator/accountant facts without waiting for native I/O.

        Nullable counts/times mean observation unavailable, never zero. A live
        scheduled task is required for every automatic-retry claim. Internal
        identifiers, raw reasons/errors and native descriptors never leave here.
        """
        recovery = self._cleanup_recovery
        result = {"state": "unavailable", "outstanding_count": None,
                  "cause_count": None, "last_checked_at": None,
                  "next_check_at": None, "reason": "coordinator_unavailable",
                  "host_cause": None}
        if recovery is None:
            return result
        # Monotonic journal values survive daemon restarts, but are meaningful
        # only on the same host boot. Reading the boot identity is observation,
        # outside coordinator/accountant locks and never clearance authority.
        boot_id = self._backend._boot_id() if hasattr(self._backend, "_boot_id") else ""
        active = (recovery._task is not None and not recovery._task.done()
                  and not recovery._closed and recovery._stop is not None
                  and not recovery._stop.is_set())
        # A single immutable observation survives busy and stopped snapshots.
        if not recovery._io.acquire(blocking=False):
            problem = recovery.discovery_reason
            if problem is not None:
                result["discovery_reason"] = problem
            if active:
                result.update(state="checking" if blocked else "idle", reason="checking" if blocked else "clear")
            return result
        try:
            if recovery.discovery_reason is not None:
                result["discovery_reason"] = recovery.discovery_reason
            with recovery._lock:
                # Count the complete authoritative inventory, independently of
                # the receipt/detail cap. Only fixed aggregates leave here.
                records = dict(recovery._records)
                records.update(recovery._pending)
                records.update((key, pair[0]) for key, pair in recovery._unpublished.items())
                records.update((key, record) for key, record in recovery._live.items()
                               if record.causes and record.phase in ("unresolved", "publish_pending", "retiring"))
                with self._residue._lock:
                    result["cause_count"] = len(self._residue._cleanup_causes)
                    discovering = "cleanup_discovery" in self._residue._cleanup_causes
                    owned_survivors = survivors and any(
                        identities.identities.intersection(self._residue._survivors)
                        for key, identities in self._residue._survivor_owners.items() if key in records)
                result["outstanding_count"] = len(records)
                now = recovery.monotonic()
                wall = datetime.now(timezone.utc)
                checked = [record.last_checked_at for record in records.values()
                           if record.last_checked_at is not None and record.last_checked_at <= now
                           and boot_id and record.latest_observation is not None
                           and record.latest_observation.boot_id == boot_id]
                due = [recovery._due[key] for key in records if key in recovery._due]
                if checked:
                    result["last_checked_at"] = (wall - timedelta(seconds=max(0, now - max(checked)))).isoformat()
                if active and due:
                    result["next_check_at"] = (wall + timedelta(seconds=max(0, min(due) - now))).isoformat()
                if not active:
                    return result
                publishing = any(record.phase in ("publish_pending", "retiring")
                                 or (record.latest_observation is not None and record.latest_observation.quiescent)
                                 for record in records.values())
                if publishing:
                    result.update(state="publishing_evidence", reason="evidence_pending")
                elif owned_survivors:
                    result.update(state="retrying", reason="survivors_present")
                elif discovering or (due and min(due) <= now):
                    result.update(state="checking", reason="checking")
                elif records:
                    result.update(state="retrying", reason="checking")
                elif blocked:
                    result.update(state="idle", reason="unrelated_block")
                else:
                    result.update(state="idle", reason="clear")
        finally:
            recovery._io.release()
        if blocked and result["state"] in ("checking", "retrying") and _inotify_watch_pressure():
            result["host_cause"] = "inotify_watch_pressure"
        return result

    def admission_observation(self) -> dict | None:
        """Nonblocking bounded cached projection; no gate/census/queue/native I/O."""
        admission, residue = self._admission, self._residue
        if not admission._cv.acquire(blocking=False):
            return None
        try:
            if not residue._lock.acquire(blocking=False):
                return None
            try:
                expected = tuple(g._blocks_revision for g in admission._gates if type(g) is ResidueAccountant)
                if expected != admission._scope_block_versions:
                    return None  # Producer has not yet delivered its cache-refresh wake.
                head = admission._queue[0] if admission._queue else None
                reason = ("shutdown" if admission._shutdown else
                          "capacity_full" if head is not None and admission._active >= admission._cap else
                          head.stall_reason if head is not None else None)
                global_reason = reason if reason in ("shutdown", "capacity_full") or (
                    head and not head.blocking_scopes and reason != "task_capacity_full"
                ) else None
                record_id = head.request.logical_id if head is not None else None
                now = admission._monotonic()
                oldest_wait = max(0.0, now - head.enqueued_at) if head is not None else 0.0
                cause = reason
                if residue._gate_reason is not None:
                    reason = residue._gate_reason
                    record_id = next(iter(residue._cleanup_causes), None) or next(iter(residue._survivor_owners), None)
                    cause = residue._cleanup_causes[record_id].reason if record_id in residue._cleanup_causes else reason
                cached = admission._scope_blocks
                details = []
                for item in cached["details"]:
                    detail = dict(item)
                    age = detail.pop("oldest_affected_enqueued_at")
                    detail["oldest_affected_seconds"] = round(max(0, now - age), 3) if age is not None else 0.0
                    details.append(detail)
                projection = dict(cached, details=details)
                return {"reason": reason, "cause": cause, "record_id": record_id,
                        "oldest_wait_seconds": oldest_wait, "global_reason": global_reason,
                        "scope_blocks": projection}
            finally:
                residue._lock.release()
        finally:
            admission._cv.release()

    def health_snapshot(self) -> dict:
        """Bounded, capability-honest live view for the operator health/metrics
        surfaces (THR-207 observability slice).

        Reads the cached capability probe, the admission controller's live
        stats (cap/active/queue depth/oldest wait/stall/shutdown/cumulative
        counters), and the residue accountant's gate + identity-safe census.
        Capability levels are reported exactly as declared (never inferred
        from OS names); the census survivor identity list is truncated to a
        bounded exposure while the exact count is preserved; evidence strings
        are truncated. Never raises for the normal path: ``probe()`` already
        degrades a failed probe to an unhealthy report, and each sub-read is
        lock-protected — the health/metrics composer additionally wraps the
        whole read as a second containment layer.
        """
        report = self.probe()
        verdict = self._residue.evaluate()
        survivors = self._residue.census()
        admission = self._admission
        observed = self.admission_observation()
        projection = observed["scope_blocks"] if observed is not None else {
            "by_kind": None, "details": [], "overflow": {}, "truncated": False, "unavailable": True}
        return {
            "backend": {
                "name": report.backend,
                "version": report.backend_version,
                "healthy": report.healthy,
                "probed_at": report.probed_at,
                "capabilities": {
                    cap.value: level.value
                    for cap, level in report.capabilities.items()
                },
                "evidence": (report.evidence or "")[: _MAX_HEALTH_EVIDENCE_CHARS]
                or None,
            },
            "admission": {
                "cap": admission.cap(),
                "active": admission.active_count(),
                "queue_depth": admission.queue_depth(),
                "oldest_wait_seconds": round(admission.oldest_wait(), 6),
                "head_stall_reason": admission.head_stall_reason(),
                "shutdown": admission.is_shutdown(),
                "admitted_total": admission.admitted_total(),
                "released_total": admission.released_total(),
                "cancelled_queued_total": admission.cancelled_queued_total(),
            },
            "residue": {
                "scope_blocks": projection,
                "admission_blocked": not verdict.admit,
                "block_reason": verdict.reason,
                "cleanup_recovery": self._cleanup_recovery_snapshot(
                    blocked=not verdict.admit, survivors=len(survivors)),
                "survivors_count": len(survivors),
                "survivors": [
                    {
                        "pid": sv.pid,
                        "start_identity": sv.start_identity,
                        "backend": sv.backend,
                        "last_seen_at": sv.last_seen_at,
                    }
                    for sv in survivors[:_MAX_HEALTH_SURVIVORS]
                ],
            },
        }

    def shutdown(self) -> None:
        """Stop admission, cancel queued, and finish every owned attempt.

        Ownership transferred at grant: every admitted attempt — including
        one still between grant and its first gate — is in the admission
        controller's ownership registry, so the drain always freezes the
        durable first-wins SHUTDOWN reason on it. The attempt observes the
        frozen reason at its next gate: refusing launch before any handle
        (grant→registration, registration→launch commitment), or finishing
        containment exactly once if the launch was already committed
        (fence→bind via the bind-time observation, or after bind directly).
        The run loops release the leases exactly once in ``finally``."""
        self._admission.shutdown()
        for ctx in self._admission.ownerships_snapshot():
            ctx.freeze_terminal(TerminalReason.SHUTDOWN)
            if ctx.running() is not None:
                ctx.finish_once(self._backend)

    # ── sampler helpers ───────────────────────────────────────────

    def _start_sampler(self, running: RunningHandle, ctx: _AttemptContext) -> _Sampler | None:
        if self._sampler is None or self._sample_interval_seconds <= 0:
            return None
        sampler = _Sampler(
            backend=self._backend,
            running=running,
            sampler=self._sampler,
            interval_seconds=self._sample_interval_seconds,
            ctx=ctx,
            monotonic=self._monotonic,
        )
        sampler.start()
        return sampler

    def _stop_sampler(self, sampler: _Sampler | None, ctx: _AttemptContext) -> None:
        if sampler is not None:
            sampler.stop()


# ── daemon construction (real-caller wiring) ─────────────────────────


def build_default_host_supervisor(
    *,
    backend: SessionBackend | None = None,
    policy: PolicySnapshot | None = None,
    publisher: Callable[[Receipt], None] | None = None,
    max_retry_attempts: int = 0,
    backoff_seconds: Sequence[float] = (),
) -> HostSessionSupervisor:
    """Daemon-wide supervisor for the real-caller wiring (THR-207 Slice B).

    The daemon's production construction (``runtime/daemon/state.py``) passes
    the capability-factory-selected real backend
    (:func:`runtime.platform.backend_factory.select_session_backend`) and the
    configured 429 retry schedule so a rate-limited attempt fully finishes,
    releases its lease, sleeps **without capacity**, then re-enters admission
    with the original enqueue age and a fresh containment handle. The default
    (no arguments) stays the honest no-enforcement passthrough with no
    supervisor-level retry — the exact Slice A/B default that the schedule-
    fire integration suites and unit fakes rely on, with the executor's
    own throttle-internal 429 retry inside the launch body.
    The publisher logs bounded receipts — no metrics/audit/health payload
    expansion.
    """
    from runtime.platform.backend_factory import session_backend_for_wired_producer

    selected = backend or session_backend_for_wired_producer()
    return HostSessionSupervisor(
        backend=selected,
        policy=policy or canary_policy(),
        publisher=publisher or _log_bounded_receipt,
        max_retry_attempts=max_retry_attempts,
        backoff_seconds=backoff_seconds,
        # Wire the process-group owner's identity history, not a separate
        # descendant-only sampler. Linux retains its existing kernel counters
        # and their provenance; passthrough still claims no measurement.
        sampler=selected.sample if getattr(selected, "name", None) == "macos-process-group" else None,
    )


def _log_bounded_receipt(receipt: Receipt) -> None:
    """Log one bounded receipt (no metrics/audit surface expansion)."""
    logger.info(
        "host session receipt: terminal=%s cleanup=%s quiescent=%s wall=%.1fs",
        receipt.terminal_reason,
        receipt.cleanup_status.value,
        receipt.quiescent,
        receipt.wall_time_seconds,
    )
