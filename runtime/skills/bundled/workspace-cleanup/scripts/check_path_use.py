#!/usr/bin/env python3
"""Bounded, read-only current-use scanner for a workspace-cleanup candidate path.

TASK-8672 prototype (founder THR-259 seq185 approving seq183; retained seq171).
This is the ONE bounded stdlib helper intended to become
``runtime/skills/bundled/workspace-cleanup/scripts/check_path_use.py`` during the
production-integration leg. It is dependency-injectable so the complete finite
case matrix can be exercised deterministically without real /proc.

Contract (approved same-user population, seq185 name+role accident-prevention):
  * Complete means every process running as the agent's user was read, except
    confirmed exited processes and the fixed login/session daemon roles
    identified by an EXACT readable process name AND its exact bounded expected
    cgroup role:
      - ``sshd-session`` in ``session-<N>.scope`` under the user slice;
      - ``systemd`` (the per-user manager, comm ``systemd``) and ``(sd-pam)`` in
        ``user@<UID>.service/init.scope`` under the user slice;
      - ``ssh-agent`` in ``user@<UID>.service/app.slice/ssh-agent.service``;
      - ``gpg-agent`` in ``user@<UID>.service/app.slice/gpg-agent.service``;
      - ``gcr-ssh-agent`` OR its ``ssh-agent`` child alias in
        ``user@<UID>.service/app.slice/gcr-ssh-agent.service``.
    Name alone, role alone, a lookalike unit/session suffix, a generic
    ``*.service``/``*agent`` wildcard, an arbitrary cgroup or a different UID
    never qualifies. A qualifying exception is deliberately NOT inspected: an
    unreadable ``exe``/namespace does not reintroduce a veto, and this is an
    accident-prevention boundary, not executable-identity authentication.
  * Root-owned processes are outside this scan (scope exclusion only -- never
    proof of non-use and never permission to execute as root).
  * Any other unreadable same-user process makes coverage unknown -> the caller
    must skip.
  * Confirmed exit is distinct from EACCES/EPERM, PID/TID reuse, changed
    credentials, incomplete enumeration and transient unreadable references.
  * Checked per thread: cwd, root, exe, maps and private FD table.
  * Cross-mount-namespace processes require established path identity or
    stable mount exclusion with independent per-object inode coverage.
  * Positive non-exempt use blocks even when coverage is otherwise incomplete.
  * Enumeration is re-derived until bounded convergence; new processes are
    examined, never silently dropped.

Outcome is exactly one of ``clear_observation``, ``blocked`` or ``unknown``.
Never ``safe``.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import io
import json
import os
import re
import stat as stat_mod
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

# seq185 exact name+role exception table. ``gcr-ssh-agent`` also matches when the
# kernel reports the ``ssh-agent`` child alias inside the gcr unit.
EXCEPTION_ROLES = ("sshd-session", "systemd --user", "(sd-pam)",
                   "ssh-agent", "gpg-agent", "gcr-ssh-agent")

DEFAULT_MAX_PIDS = 4096
DEFAULT_MAX_THREADS = 256
DEFAULT_MAX_FDS = 4096
DEFAULT_MAX_MAPS_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_MAPS_LINES = 20000
DEFAULT_DEADLINE_SECONDS = 30.0
DEFAULT_MAX_ENUM_PASSES = 6
DEFAULT_MAX_WORKTREES = 4096
MAX_PROCESS_GAPS = 64


# ── typed read outcomes ───────────────────────────────────────────────────
@dataclass(frozen=True)
class Outcome:
    kind: str  # ok | denied | vanished | error | truncated
    value: object = None
    detail: str = ""
    errno: int | None = None


OK = "ok"
DENIED = "denied"
VANISHED = "vanished"
ERROR = "error"
TRUNCATED = "truncated"


# ── /proc seam ────────────────────────────────────────────────────────────
class RealProc:
    """Read-only /proc accessor. Every failure is a typed outcome, never an
    exception that silently disappears."""

    def __init__(self, proc_root: str = "/proc") -> None:
        self.root = proc_root
        self.host_mount_digest: bytes | None = None
        self.host_mount_failure: Outcome | None = None
        self.host_mount_rows: list[_MountRow] = []
        self.host_mount_error: str | None = None
        self.visible_proc = False
        self._stat_cache: dict[str, Outcome] = {}
        self._skip_ino_prefixes = ("/proc/", "/sys/", "/dev/")
        self._admit = lambda: True

    def bind_admission(self, admit) -> None:
        """Bind the scan's one shared read/iteration admission deadline."""
        self._admit = admit

    def _path(self, pid: str, rel: str) -> str:
        return os.path.join(self.root, pid, rel) if rel else os.path.join(self.root, pid)

    def list_pids(self, max_pids: int) -> Outcome:
        # F6: cap while iterating -- never fully materialize a directory before
        # applying the bound. Once the cap is reached the call returns truncated
        # and the caller must stop rather than reading further entries.
        try:
            it = os.scandir(self.root)
        except OSError as exc:  # pragma: no cover - host dependent
            return Outcome(ERROR, None, exc.__class__.__name__, exc.errno)
        pids: list[str] = []
        truncated = False
        try:
            with it:
                for entry in it:
                    if not self._admit():
                        return Outcome(TRUNCATED, pids, "deadline_exceeded")
                    if not entry.name.isdecimal():
                        continue
                    if len(pids) >= max_pids:
                        truncated = True
                        break
                    pids.append(entry.name)
        except OSError as exc:  # pragma: no cover - host dependent
            return Outcome(ERROR, None, exc.__class__.__name__, exc.errno)
        if truncated:
            return Outcome(TRUNCATED, pids, f"pids>{max_pids}")
        pids.sort(key=int)
        return Outcome(OK, pids)

    def listdir(self, pid: str, rel: str, max_entries: int) -> Outcome:
        p = self._path(pid, rel)
        try:
            it = os.scandir(p)
        except FileNotFoundError as exc:
            return Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            return Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            return Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)
        names: list[str] = []
        truncated = False
        try:
            with it:
                for entry in it:
                    if not self._admit():
                        return Outcome(TRUNCATED, names, "deadline_exceeded")
                    if len(names) >= max_entries:
                        truncated = True
                        break
                    names.append(entry.name)
        except FileNotFoundError as exc:
            return Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            return Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            return Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)
        if truncated:
            return Outcome(TRUNCATED, names, f"{p}>{max_entries}")
        return Outcome(OK, names)

    def read_text(self, pid: str, rel: str, max_bytes: int) -> Outcome:
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        p = self._path(pid, rel)
        try:
            with open(p, "rb") as fh:
                data = fh.read(max_bytes + 1)
        except FileNotFoundError as exc:
            return Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            return Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            return Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)
        if len(data) > max_bytes:
            return Outcome(TRUNCATED, data[:max_bytes].decode("utf-8", "replace"), p)
        return Outcome(OK, data.decode("utf-8", "replace"))

    def readlink(self, pid: str, rel: str) -> Outcome:
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        p = self._path(pid, rel)
        try:
            return Outcome(OK, os.readlink(p))
        except FileNotFoundError as exc:
            return Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            return Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            return Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)

    def stat_link(self, pid: str, rel: str) -> Outcome:
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        p = self._path(pid, rel)
        try:
            st = os.stat(p)
        except FileNotFoundError as exc:
            return Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            return Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            return Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)
        return Outcome(OK, st, p)

    def directory_mount(self, pid: str, rel: str, expected: os.stat_result) -> Outcome:
        """Pin a directory via its proc link and identify the actual mount, even across aliases."""
        if not self._admit() or not hasattr(os, "O_PATH"):
            return Outcome(ERROR)
        try:
            fd = os.open(self._path(pid, rel), os.O_PATH | os.O_DIRECTORY)
            try:
                if not self._admit() or not os.path.samestat(expected, os.fstat(fd)):
                    return Outcome(ERROR)
                # This descriptor belongs to the scanner, not the foreign task.
                if not self._admit():
                    return Outcome(ERROR)
                with open(f"/proc/self/fdinfo/{fd}", "rb") as stream:
                    if not self._admit():
                        return Outcome(ERROR)
                    info = stream.read(4097)
                if len(info) > 4096 or not info.endswith(b"\n"):
                    return Outcome(ERROR)
                ids = [line for line in info.splitlines() if line.startswith(b"mnt_id:")]
                if len(ids) == 1 and re.fullmatch(rb"mnt_id:\s+[1-9][0-9]*", ids[0]):
                    return Outcome(OK, ids[0].split()[1].decode("ascii"))
            finally:
                os.close(fd)
        except OSError as exc:
            return Outcome(ERROR, errno=exc.errno)
        return Outcome(ERROR)

    def stat_path(self, path: str) -> Outcome:
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        if path.startswith(self._skip_ino_prefixes):
            return Outcome(VANISHED, None, path)
        if path in self._stat_cache:
            return self._stat_cache[path]
        try:
            out = Outcome(OK, os.stat(path), path)
        except FileNotFoundError:
            out = Outcome(VANISHED, None, path)
        except PermissionError:
            out = Outcome(DENIED, None, path)
        except OSError as exc:
            out = Outcome(ERROR, None, f"{path}:{exc.__class__.__name__}")
        self._stat_cache[path] = out
        return out

    def stat_path_fresh(self, path: str) -> Outcome:
        """Uncached stat for the F3 observation-coherence final revalidation.

        ``stat_path`` deliberately caches within one scan, so a repeated cached
        lookup would mask a replacement that happened during collection. This
        method never consults or writes the cache.
        """
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        if path.startswith(self._skip_ino_prefixes):
            return Outcome(VANISHED, None, path)
        try:
            return Outcome(OK, os.stat(path), path)
        except FileNotFoundError:
            return Outcome(VANISHED, None, path)
        except PermissionError:
            return Outcome(DENIED, None, path)
        except OSError as exc:
            return Outcome(ERROR, None, f"{path}:{exc.__class__.__name__}")

    def stat_through_root(self, pid: str, path: str) -> Outcome:
        """Resolve ``path`` inside ``pid``'s mount namespace (identity check)."""
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        if path.startswith(self._skip_ino_prefixes):
            return Outcome(VANISHED, None, path)
        key = f"{pid}\0{path}"
        if key in self._stat_cache:
            return self._stat_cache[key]
        p = f"{self.root}/{pid}/root{path}"
        try:
            out = Outcome(OK, os.stat(p), p)
        except FileNotFoundError as exc:
            out = Outcome(VANISHED, None, p, exc.errno)
        except PermissionError as exc:
            out = Outcome(DENIED, None, p, exc.errno)
        except OSError as exc:
            out = Outcome(ERROR, None, f"{p}:{exc.__class__.__name__}", exc.errno)
        self._stat_cache[key] = out
        return out

    def host_context(self, self_pid: str) -> dict:
        """Establish whether this context enumerates the host process population.

        Necessary condition only: PID1 is the host init and /proc is a single
        unstacked (non-private) proc mount. The scanner may itself run in a
        child PID namespace while /proc still enumerates the host's initial
        population, so PID-namespace agreement is recorded as context, not a
        veto; a private sandbox proc mount (e.g. PID1=bwrap, stacked /proc)
        still fails.
        """
        comm = self.read_text("1", "comm", 64)
        pid1_comm = comm.value.strip() if comm.kind == OK else None
        pid1_pid = self.readlink("1", "ns/pid")
        self_pid_ns = self.readlink(self_pid, "ns/pid")
        pid1_mnt = self.readlink("1", "ns/mnt")
        self_mnt = self.readlink(self_pid, "ns/mnt")
        mi = self.read_text(self_pid, "mountinfo", 1 << 20)
        self.host_mount_failure = mi if mi.kind != OK else None
        self.host_mount_digest = hashlib.sha256(mi.value.encode()).digest() if mi.kind == OK else None
        proc_mounts = 0
        self.host_mount_error = "mountinfo_unavailable"
        self.host_mount_rows = []
        if mi.kind == OK:
            try:
                self.host_mount_rows = _mount_rows(mi.value, lambda: not self._admit(), host=True)
                proc_mounts, self.host_mount_error = _host_population(self.host_mount_rows)
            except ValueError:
                self.host_mount_error = "mountinfo_malformed"
        stacked = proc_mounts != 1 or self.host_mount_error == "proc_overmount"
        pid_ns_agree = (pid1_pid.kind == OK and self_pid_ns.kind == OK
                        and pid1_pid.value == self_pid_ns.value)
        mnt_agree = (pid1_mnt.kind == OK and self_mnt.kind == OK
                     and pid1_mnt.value == self_mnt.value)
        ok = pid1_comm in ("systemd", "init") and self.host_mount_error is None
        self.visible_proc = ok and "hidepid=" not in mi.value
        return {"pid1_comm": pid1_comm, "pid_ns_agree": pid_ns_agree,
                "mnt_agree": mnt_agree, "proc_mounts": proc_mounts,
                "stacked": stacked, "mountinfo": mi.kind,
                "pid1_ns_readable": pid1_pid.kind == OK, "ok": ok}

    def registered_worktrees(self, path: str, max_entries: int) -> Outcome:
        """Return the primary identity and registered roots containing ``path``."""
        if not self._admit():
            return Outcome(TRUNCATED, None, "deadline_exceeded")
        try:
            listed = subprocess.run(
                ["git", "-C", path, "worktree", "list", "--porcelain"],
                capture_output=True, text=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Outcome(ERROR, None, exc.__class__.__name__)
        if listed.returncode:
            return Outcome(ERROR, None, "git_worktree_list")
        registered_roots: list[str] = []
        for line in listed.stdout.splitlines():
            if not self._admit():
                return Outcome(TRUNCATED, None, "deadline_exceeded")
            if not line.startswith("worktree "):
                continue
            if len(registered_roots) >= max_entries:
                return Outcome(TRUNCATED, None, f"worktrees>{max_entries}")
            raw_root = line[9:]
            if not raw_root:
                return Outcome(ERROR, None, "git_worktree_list_malformed")
            registered_roots.append(os.path.realpath(raw_root))
        if not registered_roots:
            return Outcome(ERROR, None, "git_worktree_list_empty")
        containing = tuple(
            root for root in registered_roots
            if path == root or path.startswith(root.rstrip("/") + "/")
        )
        return Outcome(
            OK,
            {"primary": registered_roots[0], "containing": containing},
        )


class FakeProc:
    """Deterministic fault-injection seam over the same interface.

    ``spec`` is ``{pid: process-dict}``. Per-process keys: ``uid`` (4-list),
    ``comm``, ``ppid``, ``exe`` (realpath string or None), ``exe_stat`` (tuple
    (uid, mode, is_file) or None), ``cwd``, ``root``, ``maps`` (list of path
    strings), ``fds`` ({fd: link}), ``threads`` ({tid: {cwd,root,exe,maps,fds}}),
    ``ns`` ({pid,mnt,user}), ``cgroup``, ``starttime``.
    ``deny`` / ``vanish`` / ``error`` are sets of ``(pid, rel)``.
    """

    def __init__(self, spec: dict, *, deny=(), vanish=(), error=(), self_ns=None,
                 list_state: str | None = None, stat_map: dict | None = None,
                 default_stat: tuple[int, int] | None = None,
                 host_context: dict | None = None,
                 root_unverified: set | None = None,
                 registered_worktrees: list[str] | None = None,
                 primary_worktree: str | None = None) -> None:
        self.spec = spec
        self.deny = set(deny)
        self.vanish = set(vanish)
        self.error = set(error)
        self.self_ns = self_ns or {}
        self.list_state = list_state
        self.stat_map = stat_map or {}
        self.default_stat = default_stat
        self.root_unverified = set(root_unverified or ())
        self._registered_worktrees = list(registered_worktrees or ())
        self._primary_worktree = (
            os.path.realpath(primary_worktree)
            if primary_worktree is not None else None
        )
        self._host_context = host_context or {"ok": True, "synthetic": True,
                                              "pid1_comm": "systemd",
                                              "pid_ns_agree": True, "mnt_agree": True,
                                              "proc_mounts": 1, "stacked": False}

    def host_context(self, self_pid: str) -> dict:
        return dict(self._host_context)

    def registered_worktrees(self, path: str, max_entries: int) -> Outcome:
        registered_roots = [
            os.path.realpath(root) for root in self._registered_worktrees
        ]
        if len(registered_roots) > max_entries:
            return Outcome(TRUNCATED, None, f"worktrees>{max_entries}")
        containing = tuple(
            root for root in registered_roots
            if path == root or path.startswith(root.rstrip("/") + "/")
        )
        return Outcome(
            OK,
            {"primary": self._primary_worktree, "containing": containing},
        )

    def _outcome(self, pid: str, rel: str):
        if (pid, rel) in self.deny:
            return Outcome(DENIED)
        if (pid, rel) in self.vanish:
            return Outcome(VANISHED)
        if (pid, rel) in self.error:
            return Outcome(ERROR)
        return Outcome(OK)

    def list_pids(self, max_pids: int) -> Outcome:
        if self.list_state == "truncated":
            return Outcome(TRUNCATED, sorted(self.spec, key=int)[:max_pids])
        if self.list_state in ("denied", "error"):
            return Outcome(self.list_state)
        pids = sorted(self.spec, key=int)
        if len(pids) > max_pids:
            return Outcome(TRUNCATED, pids[:max_pids])
        return Outcome(OK, pids)

    def _proc(self, pid: str) -> dict:
        return self.spec.get(pid, {})

    def listdir(self, pid: str, rel: str, max_entries: int) -> Outcome:
        if pid not in self.spec:
            return Outcome(VANISHED)
        out = self._outcome(pid, rel)
        if out.kind != OK:
            return out
        d = self._proc(pid)
        if rel == "task":
            return Outcome(OK, list(d.get("threads", {})))
        if rel == "fd":
            return Outcome(OK, list(d.get("fds", {})))
        if rel.startswith("task/") and rel.endswith("/fd"):
            tid = rel.split("/")[1]
            th = d.get("threads", {}).get(tid, {})
            return Outcome(OK, list(th.get("fds", {})))
        return Outcome(OK, [])

    def read_text(self, pid: str, rel: str, max_bytes: int) -> Outcome:
        if pid not in self.spec:
            return Outcome(VANISHED)
        out = self._outcome(pid, rel)
        if out.kind != OK:
            return out
        d = self._proc(pid)
        if rel == "status":
            uid = d.get("uid", [])
            lines = [f"Name:\t{d.get('comm', '?')}",
                     "Uid:\t" + "\t".join(str(u) for u in uid),
                     f"PPid:\t{d.get('ppid', '0')}"]
            return Outcome(OK, "\n".join(lines) + "\n")
        if rel == "comm":
            return Outcome(OK, d.get("comm", ""))
        if rel == "cgroup":
            return Outcome(OK, d.get("cgroup", ""))
        if rel == "maps":
            return Outcome(OK, "\n".join(d.get("maps", [])) + ("\n" if d.get("maps") else ""))
        if rel == "stat":
            return Outcome(OK, _stat_text(pid, d.get("starttime", 0)))
        if rel.startswith("task/"):
            parts = rel.split("/")
            if len(parts) >= 3:
                tid = parts[1]
                th = d.get("threads", {}).get(tid)
                if th is None:
                    return Outcome(VANISHED)
                if parts[2] == "maps":
                    return Outcome(OK, "\n".join(th.get("maps", []))
                                   + ("\n" if th.get("maps") else ""))
                if parts[2] == "stat":
                    return Outcome(OK, _stat_text(
                        tid, th.get("starttime", d.get("starttime", 0))))
                if parts[2] == "status":
                    uid = th.get("uid", d.get("uid", []))
                    lines = [f"Name:\t{th.get('comm', d.get('comm', '?'))}",
                             "Uid:\t" + "\t".join(str(u) for u in uid),
                             f"PPid:\t{th.get('ppid', d.get('ppid', '0'))}"]
                    return Outcome(OK, "\n".join(lines) + "\n")
        return Outcome(OK, "")

    def readlink(self, pid: str, rel: str) -> Outcome:
        if pid not in self.spec:
            return Outcome(VANISHED)
        out = self._outcome(pid, rel)
        if out.kind != OK:
            return out
        d = self._proc(pid)
        if rel in ("exe", "cwd", "root"):
            v = d.get(rel)
            return Outcome(OK, v) if v is not None else Outcome(VANISHED)
        if rel.startswith("ns/"):
            v = d.get("ns", {}).get(rel.split("/", 1)[1])
            return Outcome(OK, v) if v is not None else Outcome(DENIED)
        if rel.startswith("fd/"):
            v = d.get("fds", {}).get(rel.split("/", 1)[1])
            return Outcome(OK, v) if v is not None else Outcome(VANISHED)
        if rel.startswith("task/"):
            parts = rel.split("/")
            tid = parts[1]
            th = d.get("threads", {}).get(tid, {})
            if parts[2] in ("cwd", "root", "exe"):
                v = th.get(parts[2])
                return Outcome(OK, v) if v is not None else Outcome(VANISHED)
            if parts[2] == "fd" and len(parts) == 4:
                v = th.get("fds", {}).get(parts[3])
                return Outcome(OK, v) if v is not None else Outcome(VANISHED)
        return Outcome(VANISHED)

    def stat_link(self, pid: str, rel: str) -> Outcome:
        if pid not in self.spec:
            return Outcome(VANISHED)
        out = self._outcome(pid, rel)
        if out.kind != OK:
            return out
        d = self._proc(pid)
        if rel == "exe":
            es = d.get("exe_stat")
            if es is None:
                return Outcome(DENIED)
            uid, mode, is_file = es
            return Outcome(OK, SimpleStat(uid, mode, is_file))
        return self._outcome(pid, rel)

    def stat_path(self, path: str) -> Outcome:
        if path in self.stat_map:
            dev, ino = self.stat_map[path]
            return Outcome(OK, RealishStat(dev, ino))
        if self.default_stat is not None:
            dev, ino = self.default_stat
            return Outcome(OK, RealishStat(dev, ino))
        return Outcome(VANISHED)

    def stat_path_fresh(self, path: str) -> Outcome:
        # FakeProc has no stat cache; the fresh read is the same observation, so
        # a mutation to ``stat_map`` (target replacement) is visible here.
        return self.stat_path(path)

    def stat_through_root(self, pid: str, path: str) -> Outcome:
        if pid in self.root_unverified:
            return Outcome(DENIED, None, path)
        return self.stat_path(path)


@dataclass
class SimpleStat:
    st_uid: int
    st_mode: int
    is_file: bool


@dataclass
class RealishStat:
    st_dev: int
    st_ino: int


# ── identity evidence + exception classification ──────────────────────────
@dataclass
class IdentityEvidence:
    pid: str
    uid_quad: tuple[int, int, int, int] | None
    comm: str | None
    ppid: str | None
    exe_path: str | None
    exe_stat: object | None
    exe_verified_root_file: bool
    cgroup: str | None
    agent_uid: int
    # B1: how readable the executable actually was. One of
    # ``verified`` (root-owned non-writable executable inode),
    # ``readable_unverified`` (the executable was observed but is not a verified
    # root role binary -- contrary evidence), or ``unreadable`` (ptrace-denied /
    # absent, so no executable identity is available).
    exe_status: str = "unreadable"
    gid_quad: tuple[int, int, int, int] | None = None
    groups: tuple[int, ...] = ()
    parent_role: str | None = None
    parent_comm: str | None = None
    parent_uid: tuple[int, int, int, int] | None = None
    parent_cgroup: str | None = None
    evidence_gaps: list[str] = field(default_factory=list)

    @property
    def unit(self) -> str:
        # F4: collapse only an UNAMBIGUOUS single applicable path. Conflicting
        # systemd/unified paths yield "" so they can never grant an exception.
        return _cgroup_unit(self.cgroup)

    @property
    def cgroup_conflict(self) -> bool:
        return _cgroup_ambiguous(self.cgroup)

    @property
    def parent_unit(self) -> str:
        return _cgroup_unit(self.parent_cgroup)

    @property
    def exe_readable(self) -> bool:
        """True when the executable was actually observed (verified or not)."""
        return self.exe_status in ("verified", "readable_unverified")


def _basename(path: str | None) -> str | None:
    if not path:
        return None
    return os.path.basename(path.rstrip("/")) or None


def _exe_is_verified(exe_path: str | None, exe_stat: object | None) -> bool:
    """Root-owned, non-group/world-writable regular *executable* inode.

    An executable path alone is NOT reliable: the inode must be root-owned, not
    writable by group/other, a regular file, AND carry at least one execute bit
    (B2). A root-owned regular file without execute permission (e.g. 0o644) is
    not an executable and must never be accepted as verified executable
    evidence.
    """
    if not exe_path or exe_stat is None:
        return False
    st_uid = getattr(exe_stat, "st_uid", -1)
    st_mode = getattr(exe_stat, "st_mode", 0)
    is_file = getattr(exe_stat, "is_file", None)
    if is_file is None:
        is_file = stat_mod.S_ISREG(st_mode)
    if st_uid != 0:
        return False
    if st_mode & 0o022:
        return False
    if not (st_mode & 0o111):
        return False
    return bool(is_file)


def _cgroup_paths(cgroup_text: str | None) -> list[str]:
    """All applicable systemd/unified cgroup paths, in observed order, de-duped."""
    if not cgroup_text:
        return []
    paths: list[str] = []
    for line in cgroup_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if ":" not in line:
            if line.startswith("/"):
                paths.append(line)
            continue
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        controllers, path = parts[1], parts[2].strip()
        if controllers == "" or "name=systemd" in controllers:
            if path:
                paths.append(path)
    seen: set[str] = set()
    out: list[str] = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _cgroup_unit(cgroup_text: str | None) -> str:
    """The single unambiguous systemd cgroup path, or ``""`` when absent/ambiguous."""
    paths = _cgroup_paths(cgroup_text)
    return paths[0] if len(paths) == 1 else ""


def _cgroup_ambiguous(cgroup_text: str | None) -> bool:
    return len(_cgroup_paths(cgroup_text)) > 1


def _user_slice_prefix(uid: int) -> str:
    return f"/user.slice/user-{uid}.slice"


def _session_scope_re(uid: int):
    return re.compile(rf"^{re.escape(_user_slice_prefix(uid))}/session-\d+\.scope$")


def expected_exception_role(comm: str | None, uid: int,
                            unit: str | None) -> str | None:
    """Return the exact bounded role for an exact (comm, cgroup-unit) pair.

    Name-only, role-only, lookalike, wildcard and cross-UID matches return
    ``None``. This is deliberately a pure metadata match (seq185): it prevents
    accidental folder use by a known login/session daemon, and is not
    executable-identity authentication.
    """
    name = comm or ""
    if not unit:
        return None
    prefix = _user_slice_prefix(uid)
    if not unit.startswith(prefix + "/"):
        return None
    if name == "sshd-session" and _session_scope_re(uid).fullmatch(unit):
        return "sshd-session"
    user_service = f"{prefix}/user@{uid}.service"
    if name == "systemd" and unit == f"{user_service}/init.scope":
        return "systemd --user"
    if name == "(sd-pam)" and unit == f"{user_service}/init.scope":
        return "(sd-pam)"
    app_slice = f"{user_service}/app.slice"
    if name == "ssh-agent" and unit in (f"{app_slice}/ssh-agent.service",
                                        f"{app_slice}/gcr-ssh-agent.service"):
        return "ssh-agent"
    if name == "gpg-agent" and unit == f"{app_slice}/gpg-agent.service":
        return "gpg-agent"
    if name == "gcr-ssh-agent" and unit == f"{app_slice}/gcr-ssh-agent.service":
        return "gcr-ssh-agent"
    return None


_KNOWN_EXCEPTION_NAMES = ("sshd-session", "systemd", "(sd-pam)", "ssh-agent",
                          "gpg-agent", "gcr-ssh-agent")


def looks_exceptional(ev: IdentityEvidence) -> bool:
    """True when the observed name or cgroup unit resembles an exception.

    Used only for honest accounting of name-only / role-only mismatches; it never
    grants an exemption.
    """
    name = ev.comm or ""
    unit = ev.unit or ""
    if name in _KNOWN_EXCEPTION_NAMES:
        return True
    tail = unit.rsplit("/", 1)[-1] if unit else ""
    return tail in ("ssh-agent.service", "gpg-agent.service",
                    "gcr-ssh-agent.service", "init.scope") or "session-" in tail


def classify_exception(ev: IdentityEvidence) -> str:
    """Return the exact bounded role, or ``none`` for an ordinary member.

    Only :func:`expected_exception_role` (exact readable process name AND exact
    bounded cgroup role) can exempt a process. The executable inode, parent chain
    and any weaker claim are recorded for observation but never authenticate or
    veto a qualifying exception; a name-only/role-only lookalike is an ordinary
    member that is scanned. A conflicting applicable cgroup observation is
    ambiguous (F4) and therefore an ordinary member, never an exemption.
    """
    if ev.cgroup_conflict:
        return "none"
    return expected_exception_role(ev.comm, ev.agent_uid, ev.unit) or "none"


# ── scanner ───────────────────────────────────────────────────────────────
@dataclass
class Bounds:
    max_pids: int = DEFAULT_MAX_PIDS
    max_threads: int = DEFAULT_MAX_THREADS
    max_fds: int = DEFAULT_MAX_FDS
    max_maps_bytes: int = DEFAULT_MAX_MAPS_BYTES
    max_maps_lines: int = DEFAULT_MAX_MAPS_LINES
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS
    max_enum_passes: int = DEFAULT_MAX_ENUM_PASSES


@dataclass
class ScanResult:
    state: str
    target: str
    hits: list[dict] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)
    exempt: list[dict] = field(default_factory=list)
    cycles: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"state": self.state, "target": self.target, "hits": self.hits,
                "reasons": sorted(set(self.reasons)), "coverage": self.coverage,
                "exempt": self.exempt, "cycles": self.cycles}


def _unique_status_field(text: str, name: str) -> str | None:
    values = [line.split(":", 1)[1].strip() for line in text.splitlines()
              if line.startswith(name + ":")]
    return values[0] if len(values) == 1 else None


def _decimal(value: str | None, *, positive: bool = False) -> bool:
    pattern = r"[1-9][0-9]*" if positive else r"[0-9]+"
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _parse_uid(status_text: str) -> tuple[int, int, int, int] | None:
    value = _unique_status_field(status_text, "Uid")
    parts = value.split() if value is not None else []
    if len(parts) != 4 or not all(_decimal(v) for v in parts):
        return None
    try:
        return tuple(int(v) for v in parts)
    except ValueError:
        return None


def _parse_gid(status_text: str) -> tuple[int, int, int, int] | None:
    for line in status_text.splitlines():
        if line.startswith("Gid:"):
            parts = line.split()
            if len(parts) >= 5:
                try:
                    return (int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4]))
                except ValueError:
                    return None
    return None


def _parse_groups(status_text: str) -> tuple[int, ...]:
    for line in status_text.splitlines():
        if line.startswith("Groups:"):
            out = []
            for tok in line.split(":", 1)[1].split():
                try:
                    out.append(int(tok))
                except ValueError:
                    return ()
            return tuple(out)
    return ()


def _parse_status_field(status_text: str, name: str) -> str | None:
    for line in status_text.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip()
    return None


def _stat_text(pid, starttime) -> str:
    # Fields 3..22 after the comm: state, ppid, then placeholders. ``starttime``
    # is field 22 == rest[19] (there must be exactly 19 tokens before it).
    fields = ["S", "1"] + ["0"] * 17
    return f"{pid} (x) " + " ".join(fields) + f" {starttime}"


_TASK_STATES = "RSDZTtXxKWPI"


def _parse_stat(stat_text: str) -> tuple[str, str, int, str] | None:
    # Fields 3, 20 and 22; the comm may itself contain spaces/parentheses.
    match = re.fullmatch(r"([1-9][0-9]*) \((.*)\) (.*)", stat_text.rstrip("\n"), re.S)
    if match is None:
        return None
    fields = match[3].split()
    if (len(fields) < 20 or fields[0] not in _TASK_STATES
            or len(fields[0]) != 1 or not _decimal(fields[17])
            or not _decimal(fields[19])):
        return None
    return match[1], fields[0], int(fields[17]), fields[19]


def _parse_starttime(stat_text: str) -> str | None:
    parsed = _parse_stat(stat_text)
    return parsed[3] if parsed is not None else None


@dataclass(frozen=True)
class _TaskIdentity:
    tid: str
    tgid: str
    starttime: str
    uid: tuple[int, int, int, int]
    state: str
    threads: int
    zombie: bool

    @property
    def key(self) -> tuple:
        return self.tgid, self.tid, self.starttime, self.uid


_Failure = tuple[str, int | None]


def _read_task_identity(
    proc, pid: str, tid: str | None = None,
) -> tuple[_TaskIdentity | None, str, _Failure | None]:
    task_id = pid if tid is None else tid
    prefix = "" if tid is None else f"task/{tid}/"
    stat = proc.read_text(pid, prefix + "stat", 4096)
    if stat.kind == VANISHED:
        return None, "gone", ("stat", stat.errno)
    if stat.kind != OK:
        return None, stat.kind, ("stat", stat.errno)
    parsed = _parse_stat(stat.value)
    if parsed is None or parsed[0] != task_id or parsed[2] == 0:
        return None, "malformed", ("stat", None)
    proc.remember(pid, task_id, stat.value, parsed[3])
    status = proc.read_text(pid, prefix + "status", 8192)
    if status.kind != OK:
        return None, status.kind, ("status", status.errno)
    identity, kind = _task_identity(stat.value, status.value, pid, task_id)
    return identity, kind, None if identity else ("status", None)


def _task_identity(
    stat_text: str, status_text: str, pid: str, task_id: str,
) -> tuple[_TaskIdentity | None, str]:
    parsed = _parse_stat(stat_text)
    if parsed is None or parsed[0] != task_id or parsed[2] == 0:
        return None, "malformed"
    uid = _parse_uid(status_text)
    status_pid = _unique_status_field(status_text, "Pid")
    group = _unique_status_field(status_text, "Tgid")
    state = _unique_status_field(status_text, "State")
    if (uid is None or status_pid != task_id or group != pid
            or not _decimal(status_pid, positive=True)
            or not _decimal(group, positive=True) or state is None
            or re.fullmatch(r"[" + _TASK_STATES + r"] \([^()\n]+\)", state) is None):
        return None, "malformed"
    return _TaskIdentity(task_id, group, parsed[3], uid, parsed[1],
                         parsed[2], parsed[1] == "Z" and state[0] == "Z"), "ok"


@dataclass
class _TaskAccounting:
    exited: set = field(default_factory=set)
    vanished: set = field(default_factory=set)
    group_absences: int = 0

    def exit(self, res: ScanResult, identity: _TaskIdentity | None,
             pid: str, *, absent: bool = False) -> None:
        key = identity.key if identity is not None else (pid, "absent_slot")
        if key not in self.exited:
            self.exited.add(key)
            res.coverage["exited"] += 1
        if absent:
            self.close(res, key, "stat")

    def close(self, res: ScanResult, key: tuple, rel: str) -> None:
        marker = key, rel
        if marker not in self.vanished:
            self.vanished.add(marker)
            res.coverage["vanished"] += 1

    def opened(self, key: tuple, rel: str) -> None:
        self.vanished.discard((key, rel))


def _under(path: str | None, target_real: str) -> bool:
    if not path:
        return False
    p = path
    if p.endswith(" (deleted)"):
        p = p[: -len(" (deleted)")]
    if p == target_real:
        return True
    return p.startswith(target_real.rstrip("/") + "/")


def _matches_any(path: str | None, roots: dict) -> bool:
    return any(_under(path, root) for root in roots)


# F1: the ONLY cache directories the skill may remove, and therefore the only
# paths whose containing worktree must additionally be observed.
CACHE_BASENAMES = ("node_modules", ".venv")


def _path_identity(st: Outcome):
    if st.kind != OK:
        return None
    return (getattr(st.value, "st_dev", None), getattr(st.value, "st_ino", None))


@dataclass
class _Rec:
    pid: str
    uid: tuple | None = None
    gid: tuple | None = None
    groups: tuple[int, ...] = ()
    comm: str | None = None
    ppid: str | None = None
    starttime: str | None = None
    status_kind: str = OK
    stat_kind: str = OK
    identity_failures: tuple[_Failure, ...] = ()
    exe_failures: tuple[Outcome, ...] = ()
    role: str | None = None
    ev: IdentityEvidence | None = None
    handled: bool = False
    identity: _TaskIdentity | None = None
    frontier: dict[str, _TaskIdentity] = field(default_factory=dict)
    dead_refs: set[str] = field(default_factory=set)
    frontier_complete: bool = False
    frontier_passes: int = 0
    renewed_objects: bool = False
    views: dict[str, tuple[str, str, str]] = field(default_factory=dict)


class _DeadlineProc:
    """Admit every /proc/filesystem observation through one shared deadline.

    RealProc also binds the same admission callback inside its directory
    iterators and compound host-context read. The wrapper keeps injected test
    seams and any future accessor implementation subject to the same contract.
    """

    _OUTCOME_METHODS = {
        "list_pids", "listdir", "read_text", "readlink", "stat_link",
        "stat_path", "stat_path_fresh", "stat_through_root",
        "registered_worktrees",
    }

    def __init__(self, inner, admit) -> None:
        self._inner = inner
        self._admit = admit
        self.identities: dict[tuple[str, str], tuple[str, str | None]] = {}
        self.gaps = 0

    def remember(self, pid: str, tid: str, stat: str, start: str) -> None:
        # Only stat field 2 and field 22, never argv or full proc contents.
        comm = stat.partition("(")[2].rpartition(")")[0]
        self.identities[pid, tid] = comm[:64], start[:24]

    def gap(self, res: ScanResult, reason: str, pid: str, tid: str | None = None,
            *failures: _Failure | None) -> None:
        res.reasons.append(reason)
        self.gap_details(res, reason, pid, tid, *failures)

    def gap_details(self, res: ScanResult, reason: str, pid: str, tid: str | None,
                    *failures: _Failure | None) -> None:
        key = pid, tid or pid
        comm, start = self.identities.get(key, (None, None))
        # Only failures supplied by this observation can explain this gap.
        for failed, number in [f for f in failures if f is not None] or [(None, None)]:
            self.gaps += 1
            if self.gaps > MAX_PROCESS_GAPS:
                if self.gaps == MAX_PROCESS_GAPS + 1:
                    res.cycles.append({"phase": "process_gaps_truncated"})
                return
            res.cycles.append({"phase": "process_gap", "pid": pid[:24], "tid": key[1][:24],
                               "comm": comm, "starttime": start, "reason": reason[:128],
                               "field": failed[:48] if failed else None, "errno": number})

    def __getattr__(self, name):
        value = getattr(self._inner, name)
        if name == "host_context":
            def host_context(*args, **kwargs):
                if not self._admit():
                    return {"ok": False, "deadline_exceeded": True}
                return value(*args, **kwargs)
            return host_context
        if name in self._OUTCOME_METHODS:
            def read(*args, **kwargs):
                if not self._admit():
                    return Outcome(TRUNCATED, None, "deadline_exceeded")
                return value(*args, **kwargs)
            return read
        return value


def _deepest_non_primary_worktree(
    registered: Outcome,
) -> tuple[str, str] | None:
    """Resolve one deepest containing linked worktree, preserving ambiguity."""
    value = registered.value
    if (registered.kind != OK or not isinstance(value, dict)
            or set(value) != {"primary", "containing"}
            or not isinstance(value["containing"], tuple)):
        return None
    primary = value["primary"]
    if not isinstance(primary, str) or not primary:
        return None
    if any(not isinstance(root, str) or not root for root in value["containing"]):
        return None
    candidates = [
        root for root in value["containing"]
        if root != primary
    ]
    if not candidates:
        return None
    deepest_level = max(root.rstrip(os.sep).count(os.sep) for root in candidates)
    deepest = [
        root for root in candidates
        if root.rstrip(os.sep).count(os.sep) == deepest_level
    ]
    if len(deepest) != 1:
        return None
    return primary, deepest[0]


def _darwin_scan(target: str, containing_worktree: str | os.PathLike | None,
                 bounds: Bounds, agent_uid: int, clock) -> ScanResult:
    # Fixed sibling source works in installed skills and the frozen runpy route.
    import importlib.util
    from pathlib import Path

    started = clock()
    path = Path(__file__).resolve().with_name("darwin_process.py")
    native = sys.modules.get("darwin_process")
    if native is None:
        spec = importlib.util.spec_from_file_location("darwin_process", path)
        native = importlib.util.module_from_spec(spec)
        sys.modules["darwin_process"] = native
        try:
            exec(compile(path.read_bytes(), str(path), "exec"), native.__dict__)
        except BaseException:
            del sys.modules["darwin_process"]
            raise
    elif Path(native.__file__).resolve() != path:
        raise ImportError("unexpected Darwin process module source")
    result = ScanResult(state="unknown", target=os.path.realpath(target))
    roots = {}
    containing = None
    try:
        if os.path.abspath(target) != result.target:
            raise ValueError("candidate_aliased")
        value = os.lstat(result.target)
        if not stat_mod.S_ISDIR(value.st_mode):
            raise ValueError("candidate_not_literal_directory")
        roots[result.target] = (value.st_dev, value.st_ino)
        if os.path.basename(result.target) in CACHE_BASENAMES:
            accessor = RealProc()
            accessor.bind_admission(lambda: clock() - started < bounds.deadline_seconds)
            registered = _deepest_non_primary_worktree(
                accessor.registered_worktrees(result.target, DEFAULT_MAX_WORKTREES))
            if registered is None:
                raise ValueError("containing_worktree_unresolved")
            containing = registered[1]
            if containing_worktree is not None and os.path.abspath(containing_worktree) != containing:
                raise ValueError("containing_worktree_mismatch")
            value = os.lstat(containing)
            if not stat_mod.S_ISDIR(value.st_mode) or os.path.realpath(containing) != containing:
                raise ValueError("containing_worktree_aliased")
            roots[containing] = (value.st_dev, value.st_ino)
        elif containing_worktree is not None and os.path.abspath(containing_worktree) != result.target:
            raise ValueError("containing_worktree_mismatch")
        observed = native.scan_paths(roots, bounds, agent_uid=agent_uid, clock=clock, started=started)
        result.state = observed["state"]
        result.hits = observed["hits"]
        result.reasons = observed["reasons"]
        result.coverage = observed["coverage"]
        result.cycles = observed["cycles"]
        result.coverage.update(target_dev_ino=list(roots[result.target]),
            containing_worktree=containing,
            containing_worktree_dev_ino=list(roots[containing]) if containing else None)
    except (OSError, ValueError) as exc:
        result.reasons.append(str(exc))
    return result


def scan(target: str | os.PathLike, *, proc=None, self_pid: int | None = None,
         agent_uid: int | None = None, bounds: Bounds | None = None,
         clock=time.monotonic,
         containing_worktree: str | os.PathLike | None = None) -> ScanResult:
    """Scan the approved same-user population for current use of ``target``.

    Read-only and bounded. Never returns ``safe``. Never mutates anything.

    F1: when ``target`` is a literal ``node_modules``/``.venv`` cache candidate,
    the deepest containing registered non-primary worktree (or an explicitly
    supplied matching path) is observed as well, so use anywhere in that
    worktree blocks. An unresolvable containing worktree is unknown, never a
    literal-path fallback.
    """
    if sys.platform == "darwin" and proc is None:
        return _darwin_scan(os.fspath(target), containing_worktree, bounds or Bounds(),
                            os.getuid() if agent_uid is None else agent_uid, clock)
    raw_proc = proc or RealProc()
    bounds = bounds or Bounds()
    self_pid = str(self_pid if self_pid is not None else os.getpid())
    agent_uid = agent_uid if agent_uid is not None else os.getuid()
    started = clock()
    res = ScanResult(state="unknown", target=os.fspath(target))

    def expired() -> bool:
        return (clock() - started) > bounds.deadline_seconds

    def admit() -> bool:
        if not expired():
            return True
        if "deadline_exceeded" not in res.reasons:
            res.reasons.append("deadline_exceeded")
        if res.coverage:
            res.coverage["truncated"] = res.coverage.get("truncated", 0) + 1
        return False

    if hasattr(raw_proc, "bind_admission"):
        raw_proc.bind_admission(admit)
    proc = _DeadlineProc(raw_proc, admit)
    if not admit():
        return res
    target_real = os.path.realpath(os.fspath(target))
    res.target = target_real
    tstat = proc.stat_path(target_real)
    target_id = ((getattr(tstat.value, "st_dev", None), getattr(tstat.value, "st_ino", None))
                 if tstat.kind == OK else None)

    # F1/R2: roots that count as "the candidate". The literal target plus, for a
    # cache candidate, a verified deepest containing non-primary worktree. The
    # cache's own parent is never silently treated as the registration: an
    # omitted containing context for a cache is unknown, and a supplied context
    # that does not contain the target is unknown.
    roots: dict[str, tuple | None] = {target_real: target_id}
    containing_real: str | None = None
    containing_ok = False
    containing_raw = containing_worktree
    containing_expected: str | None = None
    containing_missing = False
    target_is_cache = os.path.basename(target_real.rstrip("/")) in CACHE_BASENAMES
    registration_expected: tuple[str, str, tuple[int, int]] | None = None
    if target_is_cache:
        registered = proc.registered_worktrees(target_real, DEFAULT_MAX_WORKTREES)
        resolved = _deepest_non_primary_worktree(registered)
        supplied_real = (os.path.realpath(os.fspath(containing_raw))
                         if containing_raw is not None and admit() else None)
        if (resolved is None
                or (supplied_real is not None and supplied_real != resolved[1])):
            containing_missing = True
        else:
            primary_real, containing_real = resolved
            containing_expected = supplied_real or containing_real
            cstat = proc.stat_path(containing_real)
            containing_ok = cstat.kind == OK
            cid = ((getattr(cstat.value, "st_dev", None),
                    getattr(cstat.value, "st_ino", None))
                   if containing_ok else None)
            roots[containing_real] = cid
            if cid is not None:
                registration_expected = (primary_real, containing_real, cid)
    elif containing_raw is not None:
        if not admit():
            containing_missing = True
        else:
            containing_real = os.path.realpath(os.fspath(containing_raw))
            containing_expected = containing_real
        if containing_real == target_real:
            # Whole-worktree registration is enforced by the shipped action-time
            # gate; the scanner needs no second observation root.
            containing_real = None
            containing_expected = target_real
        else:
            containing_missing = True

    res.coverage = {
        "agent_uid": agent_uid, "self_pid": self_pid,
        "target_dev_ino": list(target_id) if target_id else None,
        "containing_worktree": containing_real,
        "containing_worktree_dev_ino": (
            list(roots[containing_real])
            if containing_real and roots.get(containing_real) else None),
        "target_present": tstat.kind == OK,
        "containing_worktree_present": containing_ok,
        "total_pids": 0, "same_user": 0, "root": 0, "other_user": 0,
        "exempt": 0, "scanned": 0, "exited": 0, "unreadable_same_user": 0,
        # B3: an unreadable identity of UNKNOWN uid is distinct from a known
        # other-user process that is simply out of scope.
        "unreadable_unknown_uid": 0, "identity_read_errors": 0,
        # seq185: name-only / role-only lookalikes that did NOT qualify.
        "role_mismatch": 0,
        "denied": 0, "vanished": 0, "errors": 0,
        "truncated": 0, "maps_truncated": 0, "fd_truncated": 0,
        "threads_truncated": 0, "new_pids_after": 0, "reused_pids": 0,
        "mnt_ns_differs": 0, "mnt_ns_path_unverified": 0,
    }
    if tstat.kind != OK:
        res.reasons.append(f"target_unavailable:{tstat.kind}")
        res.cycles.append({"phase": "target", "kind": tstat.kind})
        return res
    if containing_missing:
        # R2: a cache candidate must resolve to exactly one deepest registered
        # non-primary root; a supplied root must agree. Missing, ambiguous or
        # contradictory context is unknown, never a dirname fallback.
        res.reasons.append("containing_worktree_unresolved")
    if containing_real is not None and not containing_ok:
        # Missing/ambiguous containing registration is unknown, not a
        # literal-path fallback.
        res.reasons.append("containing_worktree_unavailable")

    hc = proc.host_context(self_pid)
    res.coverage["host_context"] = hc
    host_verified = False
    if not hc.get("ok"):
        lost = []
        if error := getattr(proc, "host_mount_error", None):
            lost.append(error)
        elif hc.get("stacked"):
            lost.append("stacked")
        if hc.get("pid1_comm") not in ("systemd", "init"):
            lost.append("pid1_not_host_init")
        res.reasons.append("host_context_unestablished:" + ",".join(lost))
        if failure := getattr(proc, "host_mount_failure", None):
            proc.gap_details(res, res.reasons[-1], self_pid, None, ("mountinfo", failure.errno))
    elif reason := _host_mount_issue(getattr(proc, "host_mount_rows", []), roots, expired):
        # Same-namespace threads share this table, regardless of membership
        # changes. Continue inspecting references so positive hits still win.
        res.reasons.append(reason)
    else:
        host_verified = True

    self_mnt = proc.readlink(self_pid, "ns/mnt")
    self_mnt = self_mnt.value if self_mnt.kind == OK else None

    records: dict[str, _Rec] = {}
    processed: set[str] = set()
    accounting = _TaskAccounting()
    mounts = _MountProof(self_pid, getattr(proc, "host_mount_digest", None), host_verified)

    def snapshot(pid: str) -> _Rec:
        st = proc.read_text(pid, "stat", 4096)
        if st.kind == VANISHED:
            rec = _Rec(pid=pid, stat_kind=VANISHED, status_kind=VANISHED)
            records[pid] = rec
            return rec
        status = proc.read_text(pid, "status", 8192)
        rec = _Rec(pid=pid, status_kind=status.kind, stat_kind=st.kind)
        rec.identity_failures = tuple((name, read.errno) for name, read in
                                      (("stat", st), ("status", status)) if read.kind != OK)
        if st.kind == OK:
            rec.starttime = _parse_starttime(st.value)
            if rec.starttime is not None:
                proc.remember(pid, pid, st.value, rec.starttime)
        elif st.kind == ERROR:
            res.coverage["identity_read_errors"] += 1
        if status.kind == OK:
            rec.uid = _parse_uid(status.value)
            rec.gid = _parse_gid(status.value)
            rec.groups = _parse_groups(status.value)
            rec.comm = _parse_status_field(status.value, "Name")
            if rec.comm and rec.starttime is None:
                proc.identities[pid, pid] = rec.comm[:64], None
            rec.ppid = _parse_status_field(status.value, "PPid")
        elif status.kind == ERROR:
            res.coverage["identity_read_errors"] += 1
        if st.kind == OK and status.kind == OK:
            rec.identity, _ = _task_identity(st.value, status.value, pid, pid)
            if rec.identity is not None and rec.identity.threads > bounds.max_threads:
                rec.identity = None
        records[pid] = rec
        return rec

    def parent_facts(ppid: str | None) -> tuple:
        if not ppid or ppid == "0":
            return None, None, None
        prec = records.get(ppid)
        if prec is None:
            return None, None, None
        cg = proc.read_text(ppid, "cgroup", 8192)
        return prec.comm, prec.uid, (cg.value if cg.kind == OK else None)

    def ensure_parents() -> None:
        """Snapshot parent records (e.g. a root sshd listener) so role evidence
        can use the parent chain. Bounded by the finite parent chain."""
        for _ in range(8):
            if expired():
                res.reasons.append("deadline_exceeded")
                res.coverage["truncated"] += 1
                return
            missing = sorted({r.ppid for r in list(records.values())
                              if r.ppid and r.ppid != "0" and r.ppid not in records},
                             key=int)
            if not missing:
                return
            for ppid in missing:
                processed.add(ppid)
                snapshot(ppid)

    def classify_pending() -> None:
        ensure_parents()
        for pid, rec in list(records.items()):
            if rec.handled or rec.uid is None:
                continue
            if rec.uid == (0, 0, 0, 0):
                rec.role = "root"
                rec.handled = True
            elif rec.uid != (agent_uid,) * 4:
                rec.role = ("credential_transition"
                            if (agent_uid in rec.uid or 0 in rec.uid) else "other")
                rec.handled = True
        for pid, rec in list(records.items()):
            if rec.uid is None or rec.role is not None or rec.ev is not None:
                continue
            # R3: identity gathering performs reads; admit each one against the
            # shared deadline. An unclassified record is unknown, not clean.
            if expired():
                res.reasons.append("deadline_exceeded")
                res.coverage["truncated"] += 1
                return
            if rec.uid == (agent_uid,) * 4:
                if rec.identity is not None and rec.identity.zombie:
                    cg = proc.read_text(pid, "cgroup", 8192)
                    ev = IdentityEvidence(
                        pid=pid, uid_quad=rec.uid, comm=rec.comm, ppid=rec.ppid,
                        exe_path=None, exe_stat=None, exe_verified_root_file=False,
                        gid_quad=rec.gid, groups=rec.groups, agent_uid=agent_uid,
                        cgroup=cg.value if cg.kind == OK else None)
                else:
                    ev = _gather_identity(proc, pid, rec, agent_uid)
                ev.parent_comm, ev.parent_uid, ev.parent_cgroup = parent_facts(rec.ppid)
                rec.ev = ev
        # classify every role except (sd-pam) first, then resolve its parent
        for pid, rec in list(records.items()):
            if rec.ev is None or rec.role is not None or rec.ev.comm == "(sd-pam)":
                continue
            role = classify_exception(rec.ev)
            rec.role = role if role in EXCEPTION_ROLES else "member"
        for pid, rec in list(records.items()):
            if rec.ev is None or rec.role is not None:
                continue
            parent = records.get(rec.ppid or "")
            rec.ev.parent_role = parent.role if parent else None
            role = classify_exception(rec.ev)
            rec.role = role if role in EXCEPTION_ROLES else "member"

    # ── bounded enumeration convergence ─────────────────────────────────────
    # Each pass re-lists and ingests every process that appeared since the last
    # ingest; a pass with no unprocessed process is the observation boundary.
    stable = False
    enum_pass = -1
    for enum_pass in range(bounds.max_enum_passes):
        if expired():
            res.reasons.append("deadline_exceeded")
            res.coverage["truncated"] += 1
            break
        listed = proc.list_pids(bounds.max_pids)
        if listed.kind != OK:
            if listed.kind == TRUNCATED:
                res.coverage["truncated"] += 1
            elif listed.kind == ERROR:
                res.coverage["errors"] += 1
            res.reasons.append(f"enumeration_{listed.kind}")
            res.cycles.append({"phase": "enumerate", "kind": listed.kind,
                               "detail": listed.detail, "errno": listed.errno})
            break
        res.coverage["total_pids"] = max(res.coverage["total_pids"], len(listed.value))
        new_pids = [p for p in listed.value if p not in processed]
        if not new_pids:
            stable = True
            break
        if enum_pass > 0:
            # B3: processes that appeared after the first ingest (bounded churn).
            res.coverage["new_pids_after"] += len(new_pids)
        deadline_hit = False
        for pid in new_pids:
            processed.add(pid)
            if expired():
                # R3: never admit another snapshot read after expiry.
                res.reasons.append("deadline_exceeded")
                res.coverage["truncated"] += 1
                deadline_hit = True
                continue
            if pid == self_pid:
                continue
            snapshot(pid)
        classify_pending()
        res.cycles.append({"phase": "enumerate_pass", "pass": enum_pass,
                           "new": len(new_pids)})
        if deadline_hit:
            break
    res.coverage["enum_passes"] = enum_pass + 1

    # ── tally identity classes for every examined record ────────────────────
    for rec in sorted(records.values(), key=lambda r: int(r.pid)):
        if rec.uid is None:
            if rec.stat_kind == VANISHED:
                accounting.exit(res, None, rec.pid, absent=True)
            else:
                # B3: identity itself is unreadable -> UNKNOWN uid. This is not
                # the same as a known other-user process, which is out of scope.
                kind = rec.stat_kind if rec.starttime is None else rec.status_kind
                proc.gap(res, f"identity_{kind}:{rec.pid}", rec.pid, None, *rec.identity_failures)
                res.coverage["unreadable_unknown_uid"] += 1
                if kind == ERROR:
                    res.coverage["errors"] += 1
            continue
        if (rec.uid == (agent_uid,) * 4 and rec.identity is None
                and rec.stat_kind != VANISHED):
            proc.gap(res, f"identity_malformed:{rec.pid}", rec.pid, None, *rec.identity_failures)
            res.coverage["unreadable_same_user"] += 1
        if rec.role == "member":
            res.coverage["same_user"] += 1
            # Classification may be the last successful read before group exit.
            if rec.ev is not None and _matches_any(rec.ev.exe_path, roots):
                res.hits.append({"pid": rec.pid, "tid": rec.pid, "kind": "exe",
                                 "evidence": rec.ev.exe_path})
            for failure in rec.exe_failures:
                _identity_gap(proc, res, rec.pid, failure.kind, None, ("exe", failure.errno))
            if rec.ev is not None and looks_exceptional(rec.ev):
                # Name-only or role-only lookalike: no exemption, ordinary scan.
                res.coverage["role_mismatch"] += 1
        elif rec.role in EXCEPTION_ROLES:
            res.coverage["same_user"] += 1
            res.coverage["exempt"] += 1
            ev = rec.ev
            res.exempt.append({"pid": rec.pid, "role": rec.role,
                               "basis": "name_and_cgroup_role",
                               "exe": ev.exe_path if ev else None,
                               "comm": (ev.comm if ev else rec.comm),
                               "unit": ev.unit if ev else "",
                               "gaps": sorted(set(ev.evidence_gaps)) if ev else []})
        elif rec.role == "root":
            res.coverage["root"] += 1
        elif rec.role == "other":
            # Known other-user process: out of scope, not a coverage hole.
            res.coverage["other_user"] += 1
        elif rec.role == "credential_transition":
            proc.gap(res, f"credential_transition:{rec.pid}", rec.pid)
            res.coverage["unreadable_same_user"] += 1
        else:
            proc.gap(res, f"unclassified_identity:{rec.pid}", rec.pid)
            res.coverage["unreadable_unknown_uid"] += 1

    # scan non-exempt members. F2: bracket each leader observation with PID
    # starttime plus all four UID credentials; a reuse or credential change is
    # unknown. F3: revalidate the target/containing identity with uncached reads
    # after collection. F6: enforce the shared deadline at every admission and
    # before claiming success.
    for pid, rec in records.items():
        if rec.role != "member" or rec.handled:
            continue
        if expired():
            res.reasons.append("deadline_exceeded")
            res.coverage["truncated"] += 1
            break
        rec.handled = True
        current, kind, failure = _read_task_identity(proc, pid)
        if kind == "gone":
            accounting.exit(res, rec.identity, pid, absent=True)
            res.coverage["scanned"] += 1
            if rec.identity is not None:
                _scan_member(proc, pid, rec, roots, bounds, res, self_mnt, expired,
                             accounting, mounts)
            else:
                _identity_gap(proc, res, pid, "leader_unbracketed")
            continue
        if (kind != "ok" or rec.identity is None
                or current.key != rec.identity.key
                or current.threads > bounds.max_threads):
            proc.gap(res, f"leader_identity_{kind}:{pid}", pid, None, failure)
            res.coverage["unreadable_same_user"] += 1
            if kind == "ok" and rec.identity is not None:
                res.coverage["reused_pids"] += 1
            continue
        res.coverage["scanned"] += 1
        _scan_member(proc, pid, rec, roots, bounds, res, self_mnt, expired,
                     accounting, mounts)

    # F3/R3: no final revalidation read is admitted after the shared deadline.
    def revalidate_target() -> None:
        if expired():
            res.reasons.append("deadline_exceeded")
            res.coverage["truncated"] += 1
            return
        # F3: the candidate AND the containing worktree must still resolve to
        # their observed identity after collection, read uncached. Replacement,
        # disappearance or changed resolution is unknown -- this is observation
        # coherence, not a fence against a later opener or an adversarial final
        # race.
        for root in list(roots):
            st = proc.stat_path_fresh(root)
            if st.kind != OK:
                res.reasons.append(f"target_identity_lost:{st.kind}:{root}")
                continue
            ident = (getattr(st.value, "st_dev", None),
                     getattr(st.value, "st_ino", None))
            expected = roots.get(root)
            if expected is not None and ident != expected:
                res.reasons.append(f"target_identity_changed:{root}")
        if registration_expected is not None:
            again = proc.registered_worktrees(target_real, DEFAULT_MAX_WORKTREES)
            resolved_again = _deepest_non_primary_worktree(again)
            if resolved_again != registration_expected[:2]:
                res.reasons.append("containing_registration_changed")
            else:
                rst = proc.stat_path_fresh(resolved_again[1])
                rid = ((getattr(rst.value, "st_dev", None),
                        getattr(rst.value, "st_ino", None))
                       if rst.kind == OK else None)
                if rid != registration_expected[2]:
                    res.reasons.append("containing_registration_identity_changed")
        if admit():
            try:
                if os.path.realpath(os.fspath(target)) != target_real:
                    res.reasons.append("target_resolution_changed")
            except OSError:
                res.reasons.append("target_resolution_changed")
        # R2: re-resolve the LITERAL supplied containing path too -- a containing
        # alias retargeted during the member reads must not leave a clear result
        # behind an unchanged cached root inode.
        if (containing_raw is not None and containing_expected is not None
                and admit()):
            try:
                if os.path.realpath(os.fspath(containing_raw)) != containing_expected:
                    res.reasons.append("containing_resolution_changed")
            except OSError:
                res.reasons.append("containing_resolution_changed")

    revalidate_target()
    mounts.finish(proc, roots, res, expired)

    # A peer can disappear as late as the last admission census, after
    # earlier groups have spent their pass budget. Prepare one inventory
    # before renewal so even apparently stable survivors can be checked.
    if (mounts.host_verified and mounts.inodes is None
            and any(rec.frontier_complete for rec in records.values())):
        try:
            mounts.inodes = _tree_inodes(roots, expired)
        except (OSError, ValueError, TypeError) as exc:
            proc.gap(res, "candidate_inodes_unverified", self_pid, None,
                     ("target", getattr(exc, "errno", None)))

    previous_exits = res.coverage["exited"]
    previous_absences = accounting.group_absences
    for pid, rec in records.items():
        if expired():
            break
        if (rec.frontier_complete and rec.frontier_passes + 4 <= bounds.max_enum_passes
                and self_mnt is not None and not rec.dead_refs
                and rec.views.keys() == rec.frontier.keys()
                and all(view[0] == self_mnt for view in rec.views.values())):
            _scan_member(proc, pid, rec, roots, bounds, res, self_mnt, expired,
                         accounting, mounts)

    # Every potentially clear observation takes this gate, regardless of
    # when membership changed. Keep collecting peer hits on renewal even
    # if another read already refused clearance.
    check_objects = not res.reasons or any(rec.renewed_objects for rec in records.values())
    if (check_objects and mounts.inodes is None
            and any(rec.frontier_complete for rec in records.values())):
        proc.gap(res, "candidate_inodes_unverified", self_pid, None, ("target", None))
    for pid, rec in records.items():
        if expired():
            break
        if rec.role != "member" or not rec.frontier_complete:
            continue
        if check_objects and not rec.renewed_objects and mounts.inodes is not None:
            _scan_member(proc, pid, rec, roots, bounds, res, self_mnt, expired,
                         accounting, mounts, final_objects=True)
        else:
            _validate_frontier(proc, pid, rec, bounds, res, accounting)

    # Compare against the same inventory even if the last group exited.
    if check_objects and mounts.inodes is not None:
        revalidate_target()
        mounts.finish(proc, roots, res, expired)
    # A reaped zombie was already counted as exited before this phase.
    elif accounting.group_absences != previous_absences or res.coverage["exited"] != previous_exits:
        mounts.host_unchanged(proc, res)

    # The last enumeration that contained no unprocessed process defines the
    # observation boundary. Processes that appear after that instant are later
    # openers (the disclosed snapshot residual). The loop re-listed after every
    # ingest, so anything that appeared during the window was ingested and
    # examined. Churn is unknown only when the bounded pass budget is exhausted
    # without ever reaching a boundary (unbounded churn).
    if not stable:
        res.reasons.append("enumeration_churn")

    # F6: a scan that exhausted its shared deadline never claims success.
    if not res.hits and expired():
        res.reasons.append("deadline_exceeded")

    if res.hits:
        res.state = "blocked"
    elif res.reasons:
        res.state = "unknown"
    else:
        res.state = "clear_observation"
    return res


def _gather_identity(proc, pid: str, rec: _Rec, agent_uid: int) -> IdentityEvidence:
    exe = proc.readlink(pid, "exe")
    exe_path = exe.value if exe.kind == OK else None
    exe_stat_out = proc.stat_link(pid, "exe")
    # Apply failures only after the exact name/cgroup exemptions are known.
    rec.exe_failures = tuple(out for out in (exe, exe_stat_out) if out.kind not in (OK, VANISHED))
    exe_stat = exe_stat_out.value if exe_stat_out.kind == OK else None
    verified = _exe_is_verified(exe_path, exe_stat)
    exe_readable = (exe.kind == OK) or (exe_stat_out.kind == OK)
    if verified:
        exe_status = "verified"
    elif exe_readable:
        # B1: the executable was observed but is not a verified root role binary
        # -> contrary evidence, never a fallback to weaker role claims.
        exe_status = "readable_unverified"
    else:
        exe_status = "unreadable"
    cg = proc.read_text(pid, "cgroup", 8192)
    cgroup = cg.value if cg.kind == OK else None
    ev = IdentityEvidence(
        pid=pid, uid_quad=rec.uid, comm=rec.comm, ppid=rec.ppid,
        exe_path=exe_path, exe_stat=exe_stat,
        exe_verified_root_file=verified, exe_status=exe_status,
        gid_quad=rec.gid, groups=rec.groups,
        cgroup=cgroup, agent_uid=agent_uid)
    if exe_status == "unreadable":
        ev.evidence_gaps.append("exe_unreadable")
    elif exe_status == "readable_unverified":
        ev.evidence_gaps.append("exe_unverified")
    if cgroup is None:
        ev.evidence_gaps.append("cgroup_unreadable")
    return ev


def _presence_stat(proc, pid: str, tid: str | None) -> Outcome:
    prefix = "" if tid is None else f"task/{tid}/"
    return proc.read_text(pid, prefix + "stat", 4096)


def _thread_bracket(proc, pid: str, tid: str) -> tuple[_TaskIdentity | None, str, _Failure | None]:
    return _read_task_identity(proc, pid, tid)


def _thread_frontier(
    proc, pid: str, bounds: Bounds,
) -> tuple[tuple[str, ...] | None, str, _Failure | None]:
    listed = proc.listdir(pid, "task", bounds.max_threads)
    if listed.kind != OK:
        return None, listed.kind, ("task", listed.errno)
    tids = listed.value
    if not isinstance(tids, list) or not tids:
        return None, "malformed", ("task", None)
    if len(tids) > bounds.max_threads:
        return None, TRUNCATED, ("task", None)
    valid = [tid for tid in tids if _decimal(tid, positive=True)]
    canonical = tuple(sorted(set(valid), key=lambda tid: (len(tid), tid)))
    kind = "ok" if len(canonical) == len(tids) else "malformed"
    # A malformed population cannot clear, but independently bracketable
    # canonical members can still supply a positive hit.
    return canonical, kind, None if kind == OK else ("task", None)


def _identity_gap(proc: _DeadlineProc, res: ScanResult, pid: str, detail: str,
                  tid: str | None = None, *failures: _Failure | None) -> None:
    proc.gap(res, f"thread_coverage_{detail}:{pid}", pid, tid, *failures)
    res.coverage["unreadable_same_user"] += 1
    if detail == TRUNCATED:
        res.coverage["threads_truncated"] += 1
        res.coverage["truncated"] += 1
    elif detail == "namespace_truncated":
        res.coverage["truncated"] += 1
    elif detail in (DENIED, "namespace_denied"):
        res.coverage["denied"] += 1
    elif detail in (ERROR, "namespace_error"):
        res.coverage["errors"] += 1


def _group_exited(proc: _DeadlineProc, rec: _Rec, res: ScanResult,
                  accounting: _TaskAccounting) -> bool:
    """After a missing task census, require independent absence of the TGID.

    A dead leader can leave live workers. Their group still has a proc
    directory, unless visibility is restricted. Never infer exit from a
    missing task directory, a failed read or a changed identity alone.
    """
    if rec.identity is None or not getattr(proc, "visible_proc", False):
        return False
    for rel in ("stat", ""):
        probe = proc.stat_link(rec.pid, rel)
        if probe.kind != VANISHED or probe.errno != errno.ENOENT:
            if probe.kind != OK:
                _identity_gap(proc, res, rec.pid, "group_probe_" + probe.kind, None,
                              (rel or "pid", probe.errno))
            return False
    accounting.group_absences += 1
    accounting.exit(res, rec.identity, rec.pid, absent=True)
    for task in rec.frontier.values():
        accounting.exit(res, task, rec.pid, absent=True)
    rec.frontier_complete = False
    return True


def _thread_view(proc, pid: str, tid: str) -> tuple[tuple[str, str, str] | None, list[_Failure]]:
    fields = ("ns/mnt", "ns/user", "root")
    values = [proc.readlink(pid, f"task/{tid}/{rel}") for rel in fields]
    failures = [(rel, v.errno) for rel, v in zip(fields, values) if v.kind != OK]
    return None if failures else tuple(v.value for v in values), failures


def _validate_frontier(proc, pid: str, rec: _Rec, bounds: Bounds,
                       res: ScanResult, accounting: _TaskAccounting,
                       check_objects: Callable[[_TaskIdentity], None] | None = None) -> None:
    leader, leader_kind, leader_error = _read_task_identity(proc, pid)
    if leader_kind == "gone":
        # Group census is still required: leader absence alone is task evidence.
        accounting.exit(res, rec.identity, pid, absent=True)
    elif leader_kind != "ok" or rec.identity is None or leader.key != rec.identity.key:
        _identity_gap(proc, res, pid, "leader_final_" + leader_kind, None, leader_error)
    if leader_kind == "ok" and pid in rec.dead_refs and not leader.zombie:
        _identity_gap(proc, res, pid, "leader_zombie_changed_final")
    tids, kind, census_error = _thread_frontier(proc, pid, bounds)
    if kind == VANISHED and leader_kind == "gone" and _group_exited(proc, rec, res, accounting):
        return
    if kind != "ok":
        _identity_gap(proc, res, pid, "final_" + kind, None, census_error,
                      leader_error if leader_kind == "gone" else None)
        return
    if (set(tids) != set(rec.frontier) or pid not in tids
            or leader is None or leader.threads != len(tids)):
        _identity_gap(proc, res, pid, "frontier_changed_final", None, leader_error)
    for tid in tids:
        current, state, failure = _thread_bracket(proc, pid, tid)
        previous = rec.frontier.get(tid)
        if state == "ok" and tid not in rec.dead_refs:
            if (previous is None or current.key != previous.key
                    or current.threads != len(tids)):
                _identity_gap(proc, res, pid, f"identity_before_final:{tid}", tid)
            view, failures = _thread_view(proc, pid, tid)
            if failures or view != rec.views.get(tid):
                _identity_gap(proc, res, pid, f"view_changed_final:{tid}", tid, *failures)
            if check_objects is not None:
                check_objects(current)
                after_view, failures = _thread_view(proc, pid, tid)
                if failures or after_view != view:
                    _identity_gap(proc, res, pid, f"view_changed_final:{tid}", tid, *failures)
            # Include view reads inside the final identity bracket.
            current, state, failure = _thread_bracket(proc, pid, tid)
        if state == "gone":
            if previous is not None:
                accounting.exit(res, previous, pid, absent=True)
            _identity_gap(proc, res, pid, "frontier_lost_final", tid, failure)
        elif (state != "ok" or previous is None or current.key != previous.key
              or current.threads != len(tids)
              or (tid in rec.dead_refs and not current.zombie)):
            _identity_gap(proc, res, pid, f"identity_final_{state}:{tid}", tid, failure)
            if state == "ok" and previous is not None and current.key != previous.key:
                res.coverage["reused_pids"] += 1

    final_tids, final_kind, census_error = _thread_frontier(proc, pid, bounds)
    final_leader, final_state, leader_error = _read_task_identity(proc, pid)
    if (final_kind == VANISHED and final_state == "gone"
            and _group_exited(proc, rec, res, accounting)):
        return
    if (final_kind != "ok" or final_tids != tids
            or final_state != "ok" or rec.identity is None
            or final_leader.key != rec.identity.key
            or final_leader.threads != len(tids)
            or (pid in rec.dead_refs and not final_leader.zombie)):
        _identity_gap(proc, res, pid, "frontier_changed_at_admission", None, census_error, leader_error)


@dataclass(frozen=True)
class _MountRow:
    ident: str
    device: str
    root: str
    point: str
    fstype: str


def _mount_rows(text: str, expired: Callable[[], bool], *, host: bool) -> list[_MountRow]:
    """Validate the mount tree before using filesystem roots for exclusion."""
    if not text.endswith("\n") or "\ufffd" in text or "\0" in text:
        raise ValueError
    rows = []
    parents = {}
    points = {}
    root_id = None
    for i, line in enumerate(io.StringIO(text)):
        if expired() or i >= 4096:
            raise ValueError
        left, separator, right = line[:-1].partition(" - ")
        fields = left.split(" ")
        tail = right.split(" ")
        if (not separator or len(fields) < 6 or not all(fields)
                or len(tail) != 3 or not all(tail) or not line[:-1].isprintable()
                or not _decimal(fields[0], positive=True) or not _decimal(fields[1])
                or not re.fullmatch(r"(0|[1-9][0-9]*):(0|[1-9][0-9]*)", fields[2])
                or fields[2] == "0:0" or fields[0] in parents
                or tail[0] == "-" or fields[5].split(",")[0] not in ("rw", "ro")
                or tail[2].split(",")[0] not in ("rw", "ro")
                or any(not re.fullmatch(r"(?:(?:shared|master|propagate_from):[1-9][0-9]*|unbindable)", tag)
                       for tag in fields[6:])):
            raise ValueError
        ident, parent, device, root, point = fields[:5]
        # Linux marks an unlinked mount root with one trailing //deleted.
        # It cannot be an ancestor of a live candidate. Still validate its
        # original path and compare containment both ways, never the marker.
        if root.startswith("/") and not root.startswith("//"):
            root = root.removesuffix("//deleted")
        major, minor = map(int, device.split(":"))
        if major >= 4096 or minor >= 1 << 20:
            raise ValueError
        for path in (root, point):
            if (host and path == root and path != point and tail[0] == "nsfs"
                    and device.startswith("0:") and re.fullmatch(r"mnt:\[[0-9]+\]", path)):
                continue
            if (not path.startswith("/") or path.startswith("//") or "\\" in path
                    or not path.isprintable() or os.path.normpath(path) != path):
                raise ValueError
        rows.append(_MountRow(ident, device, root, point, tail[0]))
        parents[ident] = parent
    # Check stack ancestry without collapsing any rows by mount point.
    seen_points = set()
    for row in rows:
        ident, point = row.ident, row.point
        if expired() or (point in seen_points and (
                not host or point == "/" or points.get(parents[ident]) != point)):
            raise ValueError
        seen_points.add(point)
        points[ident] = point
        if point == "/":
            root_id = ident
    if root_id is None or parents[root_id] in parents:
        raise ValueError
    connected = {root_id}
    for ident in parents:
        chain = set()
        while ident not in connected:
            if expired() or ident in chain or parents[ident] not in points:
                raise ValueError
            chain.add(ident)
            parent = parents[ident]
            if not _under(points[ident], points[parent]):
                raise ValueError
            ident = parent
        connected.update(chain)
    return rows


def _host_population(rows: list[_MountRow]) -> tuple[int, str | None]:
    """Count filesystems, never sources or distinct mount points."""
    procs = [row for row in rows if row.fstype == "proc"]
    if not procs:
        return 0, "proc_missing"
    if len(procs) != 1:
        return len(procs), "proc_multiple"
    proc = procs[0]
    if proc.point != "/proc":
        return 1, "proc_mountpoint"
    if proc.root != "/":
        return 1, "proc_root"
    # A submount such as binfmt_misc hides no process observations.
    for row in rows:
        if row is not proc and (row.point == "/proc" or re.match(
                r"/proc/(?:[0-9]+|self|thread-self)(?:/|$)", row.point)):
            return 1, "proc_overmount"
    return 1, None


def _host_mount_issue(rows: list[_MountRow], roots: dict, expired: Callable[[], bool]) -> str | None:
    # As in _disjoint_mounts, only a direct ext4 / with no intervening
    # remapping lets us compare canonical names to filesystem-relative roots.
    # Keep stacked rows: an FD through a covered bind can still be live.
    base = next((row for row in rows if row.point == "/"), None)
    if not base or base.fstype != "ext4" or base.root != "/" or base.device.startswith("0:"):
        return "host_mount_unverified"
    for path, identity in roots.items():
        if (not identity or not identity[1] or not path.isascii() or not path.isprintable()
                or f"{os.major(identity[0])}:{os.minor(identity[0])}" != base.device):
            return "host_mount_unverified"
        path = path.lower()
        for row in rows:
            if expired() or not row.point.isascii():
                return "host_mount_unverified"
            if row.device == base.device:
                if row.fstype != base.fstype or not row.root.isascii():
                    return "host_mount_unverified"
                if row.root == row.point:
                    continue
                root = row.root.lower()
                if _under(path, root) or _under(root, path):
                    return "host_mount_alias"
            point = row.point.lower()
            if _under(path, point) or _under(point, path):
                return "host_mount_unverified"
    return None


def _mount_table(text: str, expired: Callable[[], bool], *, host: bool = False) -> dict[str, tuple[str, str, str, str]]:
    rows = _mount_rows(text, expired, host=host)
    if host and _host_population(rows)[1] is not None:
        raise ValueError
    if any(row.fstype == "overlay" for row in rows):
        raise ValueError
    return {row.point: (row.device, row.root, row.fstype, row.ident) for row in rows}


def _disjoint_mounts(host: str, other: str, roots: dict,
                     expired: Callable[[], bool]) -> dict[str, tuple[str, str]]:
    # Deliberately narrow: ordinary ext4 mounted at / with no intervening
    # bind or nested mount. Thus canonical host paths ARE filesystem paths.
    local = _mount_table(host, expired, host=True)
    remote = _mount_table(other, expired)
    device, base, fs, _ = local["/"]
    if fs != "ext4" or base != "/" or device.startswith("0:"):
        raise ValueError
    for path, identity in roots.items():
        if not identity or not identity[1] or not path.isascii() or not path.isprintable():
            raise ValueError
        dev = identity[0]
        if f"{os.major(dev)}:{os.minor(dev)}" != device:
            raise ValueError
        path = path.lower()
        for point in local:
            if expired() or (point != "/" and (_under(path, point.lower()) or _under(point.lower(), path))):
                raise ValueError
        for dev_id, root, kind, _ in remote.values():
            if expired():
                raise ValueError
            if dev_id == device:
                if (kind != fs or not root.isascii() or _under(path, root.lower())
                        or _under(root.lower(), path)):
                    raise ValueError
            elif kind not in ("tmpfs", "devtmpfs", "devpts") or not dev_id.startswith("0:"):
                raise ValueError
    # An open directory can be renamed out of a bind subtree without
    # changing its mount ID. Do not infer its ancestry on the candidate device.
    return {ident: (dev_id, point) for point, (dev_id, _, _, ident) in remote.items()
            if dev_id != device}


def _tree_inodes(roots: dict, expired: Callable[[], bool]) -> set[tuple[int, int]]:
    """Include descendants and hard links. Never follow a child symlink."""
    path = min(roots, key=len)  # containing worktree for a cache
    device = roots[path][0]
    found = set()
    count = 0

    def visit(parent: int | None, name: str, expected: tuple[int, int], depth: int) -> None:
        nonlocal count
        if expired() or depth > 128:
            raise ValueError
        fd = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=parent)
        try:
            if expired():
                raise ValueError
            before = os.fstat(fd)
            if expired() or (before.st_dev, before.st_ino) != expected:
                raise ValueError
            found.add(expected)
            with os.scandir(fd) as entries:
                while not expired():
                    entry = next(entries, None)
                    if entry is None:
                        break
                    count += 1
                    if expired() or count >= 200000:
                        raise ValueError
                    st = entry.stat(follow_symlinks=False)
                    if st.st_dev != device or not st.st_ino:
                        raise ValueError
                    identity = (st.st_dev, st.st_ino)
                    found.add(identity)
                    if stat_mod.S_ISDIR(st.st_mode):
                        visit(fd, entry.name, identity, depth + 1)
            if expired() or os.fstat(fd).st_ctime_ns != before.st_ctime_ns:
                raise ValueError
        finally:
            os.close(fd)

    visit(None, path, roots[path], 0)
    if not found.issuperset(roots.values()):
        raise ValueError
    return found


@dataclass
class _MountProof:
    """Share one bounded candidate index across all groups."""
    host_pid: str
    host_digest: bytes | None
    host_verified: bool
    inodes: set[tuple[int, int]] | None = None
    tables: dict[tuple[str, str], bytes] = field(default_factory=dict)

    def host_unchanged(self, proc: _DeadlineProc, res: ScanResult) -> str | None:
        host = proc.read_text(self.host_pid, "mountinfo", 1 << 20)
        if host.kind != OK or hashlib.sha256(host.value.encode()).digest() != self.host_digest:
            reason = "host_mount_unverified"
            if reason not in res.reasons:
                res.reasons.append(reason)
            # A successful read cannot restore a missing initial digest.
            # The initial failure already carries its own field and errno.
            if host.kind != OK or self.host_digest is not None:
                proc.gap_details(res, reason, self.host_pid, None,
                                 ("mountinfo", host.errno if host.kind != OK else None))
            return None
        return host.value

    def begin(self, proc: _DeadlineProc, pid: str, tid: str, roots: dict,
              expired: Callable[[], bool], res: ScanResult) -> dict[str, tuple[str, str]] | None:
        host = self.host_unchanged(proc, res)
        other = proc.read_text(pid, f"task/{tid}/mountinfo", 1 << 20)
        if other.kind != OK:
            _unverified(proc, res, pid, tid, ("mountinfo", other.errno))
            return None
        try:
            if host is None:
                return None
            directories = _disjoint_mounts(host, other.value, roots, expired)
            digest = hashlib.sha256(other.value.encode()).digest()
        except (OSError, ValueError, OverflowError, TypeError):
            return None
        if self.inodes is None:
            try:
                self.inodes = _tree_inodes(roots, expired)
            except (OSError, ValueError, OverflowError, TypeError) as exc:
                _unverified(proc, res, pid, tid, ("target", getattr(exc, "errno", None)))
                return None
        self.tables[pid, tid] = digest
        return directories

    def finish(self, proc: _DeadlineProc, roots: dict, res: ScanResult, expired: Callable[[], bool]) -> None:
        failure = None
        try:
            stable = self.inodes is None or self.inodes == _tree_inodes(roots, expired)
        except (OSError, ValueError, TypeError) as exc:
            stable = False
            failure = getattr(exc, "errno", None)
        if not stable and not self.tables:
            proc.gap(res, "candidate_inodes_unverified", self.host_pid, None, ("target", failure))
        host = self.host_unchanged(proc, res)
        for (pid, tid), digest in self.tables.items():
            if not stable:
                _unverified(proc, res, pid, tid, ("target", failure))
            if expired():
                _unverified(proc, res, pid, tid)
                return
            other = proc.read_text(pid, f"task/{tid}/mountinfo", 1 << 20)
            if (host is None or other.kind != OK
                    or hashlib.sha256(other.value.encode()).digest() != digest):
                _unverified(proc, res, pid, tid, ("mountinfo", other.errno) if other.kind != OK else None)


def _unverified(proc: _DeadlineProc, res: ScanResult, pid: str, tid: str,
                failure: _Failure | None = None) -> None:
    reason = f"mnt_ns_path_unverified:{pid}:{tid}"
    if reason not in res.reasons:
        proc.gap(res, reason, pid, tid, failure)
        res.coverage["mnt_ns_path_unverified"] += 1
    elif failure is not None:
        proc.gap_details(res, reason, pid, tid, failure)


def _scan_member(proc, pid: str, rec: _Rec, roots: dict, bounds: Bounds,
                 res: ScanResult, self_mnt: str | None, expired,
                 accounting: _TaskAccounting, mounts: _MountProof, *, final_objects: bool = False) -> None:
    # Discover the group before attempting any leader namespace/reference.
    # Each reference resolves through the currently bracketed thread's root.
    observed: _TaskIdentity | None = None
    view = pid
    directory_mounts: dict[str, tuple[str, str]] | None = None

    def object_hit(rel: str, kind: str, tid: str, value: str) -> None:
        # A retained file may have no usable pathname in this namespace.
        st = proc.stat_link(pid, rel)
        if st.kind != OK or not getattr(st.value, "st_ino", None) or not getattr(st.value, "st_dev", None):
            failure = (rel.split("/", 2)[-1], st.errno)
            if directory_mounts is not None:
                _unverified(proc, res, pid, tid, failure)
            else:
                reason = f"fd_object_unverified:{pid}:{tid}"
                if reason not in res.reasons:
                    res.reasons.append(reason)
                    res.coverage["unreadable_same_user"] += 1
                proc.gap_details(res, reason, pid, tid, failure)
        elif (st.value.st_dev, st.value.st_ino) in mounts.inodes:
            res.hits.append({"pid": pid, "tid": tid, "kind": kind + "_inode", "evidence": value})
        elif directory_mounts is None:
            return
        elif stat_mod.S_ISDIR(st.value.st_mode):
            # A retained ancestor can resolve the candidate relative to the
            # handle. Only mounts in this thread's disjoint view are covered.
            mount_id = proc.directory_mount(pid, rel, st.value)
            mount = directory_mounts.get(mount_id.value)
            dev = st.value.st_dev
            if (mount is None or mount[0] != f"{os.major(dev)}:{os.minor(dev)}"
                    or (kind == "root" and mount[1] != "/")):
                _unverified(proc, res, pid, tid, (rel.split("/", 2)[-1], mount_id.errno))
        elif kind in ("root", "cwd"):
            _unverified(proc, res, pid, tid)

    def _inode_hit(value: str | None, tid: str | None, field: str) -> bool:
        if not value or not value.startswith("/"):
            return False
        st = proc.stat_through_root(view, value)
        # Absent paths and deliberately skipped pseudo-files yield VANISHED.
        # A failed lookup cannot exclude an alias.
        if st.kind not in (OK, VANISHED):
            reason = f"path_{st.kind}:{pid}:{tid}"
            if reason not in res.reasons:
                proc.gap(res, reason, pid, tid, (field, st.errno))
                res.coverage["unreadable_same_user"] += 1
                counter = {DENIED: "denied", TRUNCATED: "truncated"}.get(st.kind, "errors")
                res.coverage[counter] += 1
            else:
                proc.gap_details(res, reason, pid, tid, (field, st.errno))
            return False
        ident = _path_identity(st)
        return any(rid is not None and ident == rid for rid in roots.values())

    def vanished_ref(kind: str, tid: str | None, missing: Outcome) -> None:
        label = f"{pid}{':' + tid if tid else ''}"
        present = _presence_stat(proc, pid, tid)
        if present.kind != VANISHED:
            proc.gap(res, f"{kind}_vanished_but_present:{label}", pid, tid, (kind, missing.errno),
                     ("stat", present.errno) if present.kind != OK else None)
            res.coverage["unreadable_same_user"] += 1
        else:
            accounting.exit(res, observed, pid, absent=True)
            if refresh and kind in ("maps", "fd"):
                # An absent thread cannot supply the required live object
                # coverage, even if its identity appears again at the bracket.
                _identity_gap(proc, res, pid, f"{kind}_lost:{tid}", tid, (kind, missing.errno))

    def check(rel: str, kind: str, tid: str | None) -> None:
        link = proc.readlink(pid, rel)
        if link.kind == VANISHED:
            if directory_mounts is not None:
                _unverified(proc, res, pid, tid, (kind, link.errno))
            if kind == "exe":
                # F2 names cwd/maps/fd explicitly. An absent exe symlink (e.g. a
                # zombie/kernel task) is a closed reference, not a coverage hole.
                accounting.close(res, observed.key, rel)
                return
            vanished_ref(kind, tid, link)
            return
        if link.kind != OK:
            proc.gap(res, f"{kind}_{link.kind}:{pid}{':' + tid if tid else ''}", pid, tid, (kind, link.errno))
            if link.kind == DENIED:
                res.coverage["denied"] += 1
                res.coverage["unreadable_same_user"] += 1
            elif link.kind == TRUNCATED:
                res.coverage["truncated"] += 1
            else:
                res.coverage["errors"] += 1
                res.coverage["unreadable_same_user"] += 1
            return
        accounting.opened(observed.key, rel)
        if directory_mounts is not None:
            object_hit(rel, kind, tid, link.value)
        if kind == "root":
            rec.views[tid] = (mnt.value, usr.value, link.value)
        if _matches_any(link.value, roots):
            res.hits.append({"pid": pid, "tid": tid, "kind": kind, "evidence": link.value})
        elif _inode_hit(link.value, tid, kind):
            res.hits.append({"pid": pid, "tid": tid, "kind": kind + "_inode",
                             "evidence": link.value})

    def check_maps(rel: str, tid: str | None) -> None:
        mt = proc.read_text(pid, rel, bounds.max_maps_bytes)
        if mt.kind == VANISHED:
            vanished_ref("maps", tid, mt)
            return
        if mt.kind != OK:
            proc.gap(res, f"maps_{mt.kind}:{pid}{':' + tid if tid else ''}", pid, tid, ("maps", mt.errno))
            res.coverage["unreadable_same_user"] += 1
            if mt.kind == TRUNCATED:
                res.coverage["maps_truncated"] += 1
                res.coverage["truncated"] += 1
            elif mt.kind == DENIED:
                res.coverage["denied"] += 1
            else:
                res.coverage["errors"] += 1
            return
        # Stream the already byte-bounded observation and stop at the first
        # over-cap line. Never materialize every mapping before enforcing the
        # line cap.
        for index, line in enumerate(io.StringIO(mt.value)):
            # R3: every newly admitted maps-line iteration checks the shared
            # deadline; an in-flight read is never hard-preempted.
            if expired():
                proc.gap(res, "deadline_exceeded", pid, tid, ("maps", None))
                res.coverage["truncated"] += 1
                return
            if index >= bounds.max_maps_lines:
                proc.gap(res, f"maps_truncated:{pid}{':' + tid if tid else ''}", pid, tid, ("maps", None))
                res.coverage["maps_truncated"] += 1
                res.coverage["truncated"] += 1
                return
            parts = line.split(None, 5)
            # A partial record can hide a pathname even in our own namespace.
            try:
                if (not line.endswith("\n") or len(parts) < 5
                        or not re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", parts[0])
                        or not re.fullmatch(r"[r-][w-][x-][ps]", parts[1])
                        or not re.fullmatch(r"[0-9a-f]+", parts[2])
                        or not re.fullmatch(r"[0-9a-f]+:[0-9a-f]+", parts[3])
                        or not _decimal(parts[4])):
                    raise ValueError
                dev = os.makedev(*(int(x, 16) for x in parts[3].split(":")))
                ino = int(parts[4])
                if bool(dev) != bool(ino):
                    raise ValueError
                # Host rows still require a pathname even when rechecking identity.
                if (ino and directory_mounts is None and not (final_objects and (pid, tid) in mounts.tables)
                        and (len(parts) < 6 or not parts[5].startswith("/"))):
                    raise ValueError
                if ((directory_mounts is not None or refresh)
                        and mounts.inodes is not None and (dev, ino) in mounts.inodes):
                    res.hits.append({"pid": pid, "tid": tid, "kind": "maps",
                                     "evidence": parts[5] if len(parts) >= 6 else parts[4]})
            except (ValueError, OverflowError):
                reason = f"maps_malformed:{pid}:{tid}"
                if reason not in res.reasons:
                    proc.gap(res, reason, pid, tid, ("maps", None))
                    res.coverage["unreadable_same_user"] += 1
                if directory_mounts is not None:
                    _unverified(proc, res, pid, tid, ("maps", None))
            if len(parts) >= 6 and _matches_any(parts[5], roots):
                res.hits.append({"pid": pid, "tid": tid, "kind": "maps",
                                 "evidence": parts[5]})

    def check_fds(rel: str, tid: str | None) -> None:
        fds = proc.listdir(pid, rel, bounds.max_fds)
        if fds.kind == VANISHED:
            vanished_ref("fd", tid, fds)
            return
        if fds.kind != OK:
            proc.gap(res, f"fd_list_{fds.kind}:{pid}{':' + tid if tid else ''}", pid, tid, ("fd", fds.errno))
            res.coverage["unreadable_same_user"] += 1
            if fds.kind == TRUNCATED:
                res.coverage["fd_truncated"] += 1
                res.coverage["truncated"] += 1
            elif fds.kind == DENIED:
                res.coverage["denied"] += 1
            else:
                res.coverage["errors"] += 1
            return
        entries = fds.value or []
        if len(entries) > bounds.max_fds:
            proc.gap(res, f"fd_truncated:{pid}{':' + tid if tid else ''}", pid, tid, ("fd", None))
            res.coverage["fd_truncated"] += 1
            res.coverage["truncated"] += 1
            return
        for fd in entries:
            # R3: a newly admitted FD read is checked against the shared
            # deadline before it happens; the in-flight read is not preempted.
            if expired():
                proc.gap(res, "deadline_exceeded", pid, tid, ("fd", None))
                res.coverage["truncated"] += 1
                return
            link = proc.readlink(pid, f"{rel}/{fd}")
            if link.kind == VANISHED:
                # a single fd entry closing mid-iteration is a confirmed close
                accounting.close(res, observed.key, f"{rel}/{fd}")
                continue
            if link.kind != OK:
                proc.gap(res, f"fd_{link.kind}:{pid}{':' + tid if tid else ''}", pid, tid, (f"fd/{fd}", link.errno))
                if link.kind == DENIED:
                    res.coverage["denied"] += 1
                    res.coverage["unreadable_same_user"] += 1
                elif link.kind == TRUNCATED:
                    res.coverage["truncated"] += 1
                else:
                    res.coverage["errors"] += 1
                    res.coverage["unreadable_same_user"] += 1
                continue
            accounting.opened(observed.key, f"{rel}/{fd}")
            # A pipe or socket label names no file. For other renewed FDs,
            # stat the held object even when the reported pathname is gone.
            if directory_mounts is not None or (
                    refresh and mounts.inodes is not None
                    and not re.fullmatch(r"(?:pipe|socket):\[[0-9]+\]", link.value)):
                object_hit(f"{rel}/{fd}", "fd", tid, link.value)
            if _matches_any(link.value, roots):
                res.hits.append({"pid": pid, "tid": tid, "kind": "fd",
                                 "evidence": link.value})
            elif _inode_hit(link.value, tid, f"fd/{fd}"):
                res.hits.append({"pid": pid, "tid": tid, "kind": "fd_inode",
                                 "evidence": link.value})

    previous_tids = None
    refresh = rec.frontier_complete
    if final_objects:
        # Reuse the bounded readers inside the existing final identity and
        # view bracket. No additional census passes or stored FD lists.
        def check_objects(task: _TaskIdentity) -> None:
            nonlocal observed, view
            observed = task
            view = f"{pid}/task/{task.tid}"
            check_maps(f"task/{task.tid}/maps", task.tid)
            check_fds(f"task/{task.tid}/fd", task.tid)

        _validate_frontier(proc, pid, rec, bounds, res, accounting, check_objects)
        return

    # Reserve two bounded census reads for the final admission bracket.
    for _ in range(2 if refresh else max(0, bounds.max_enum_passes - 2)):
        if expired():
            _identity_gap(proc, res, pid, TRUNCATED)
            return
        rec.frontier_passes += 1
        leader, leader_kind, leader_error = _read_task_identity(proc, pid)
        if leader_kind != "gone" and (leader_kind != "ok" or rec.identity is None
                                      or leader.key != rec.identity.key):
            _identity_gap(proc, res, pid, "leader_" + leader_kind, None, leader_error)
        tids, kind, census_error = _thread_frontier(proc, pid, bounds)
        if leader_kind == "gone":
            if kind == VANISHED and _group_exited(proc, rec, res, accounting):
                return
            _identity_gap(proc, res, pid, "leader_gone", None, leader_error)
        if kind != "ok":
            _identity_gap(proc, res, pid, kind, None, census_error)
            if tids is None:
                return
        if leader is not None and pid in rec.dead_refs and not leader.zombie:
            _identity_gap(proc, res, pid, "leader_zombie_changed")
        if leader is not None and leader.threads > bounds.max_threads:
            _identity_gap(proc, res, pid, TRUNCATED)
        compatible = (kind == "ok" and leader is not None and leader_kind == "ok"
                      and 0 < leader.threads <= bounds.max_threads
                      and leader.threads == len(tids) and pid in tids)
        if refresh and previous_tids is None:
            if not compatible or leader.zombie or leader.key != rec.identity.key:
                _identity_gap(proc, res, pid, "refresh_inconsistent")
                return
            if set(tids) == set(rec.frontier):
                return
            rec.frontier_complete = False
            # Only previously bracketed nonleaders independently confirmed
            # absent can retire. A lost group census never proves group exit.
            for tid in rec.frontier.keys() - set(tids):
                presence = _presence_stat(proc, pid, tid)
                if presence.kind != VANISHED:
                    _identity_gap(proc, res, pid, f"refresh_missing:{tid}", tid,
                                  ("stat", presence.errno) if presence.kind != OK else None)
                    continue
                accounting.exit(res, rec.frontier.pop(tid), pid, absent=True)
        for tid in tids:
            if expired():
                _identity_gap(proc, res, pid, TRUNCATED, tid)
                return
            before, state, failure = _thread_bracket(proc, pid, tid)
            if state == "gone":
                previous = rec.frontier.get(tid)
                if previous is not None:
                    accounting.exit(res, previous, pid, absent=True)
                compatible = False
                continue
            if state != "ok":
                _identity_gap(proc, res, pid, f"identity_{state}:{tid}", tid, failure)
                compatible = False
                continue
            if before.threads > bounds.max_threads:
                _identity_gap(proc, res, pid, TRUNCATED, tid)
            if not 0 < before.threads <= bounds.max_threads or before.threads != len(tids):
                compatible = False
            prior = rec.frontier.get(tid)
            if ((prior is not None and prior.key != before.key)
                    or before.uid != rec.identity.uid
                    or (tid == pid and before.key != rec.identity.key)):
                _identity_gap(proc, res, pid, f"reuse_or_credentials:{tid}", tid)
                res.coverage["reused_pids"] += 1
                compatible = False
                continue
            if tid in rec.dead_refs and not before.zombie:
                _identity_gap(proc, res, pid, f"zombie_changed:{tid}", tid)
                compatible = False
            if before.key in accounting.exited and not before.zombie:
                _identity_gap(proc, res, pid, f"returned_after_exit:{tid}", tid)
                compatible = False
            observed = before
            if refresh and before.zombie:
                _identity_gap(proc, res, pid, f"refresh_zombie:{tid}", tid)
            # Repeated Z authorizes omission of THIS task's dead references.
            # No namespace, cwd/root/exe, maps or fd read is issued for it.
            if not before.zombie and (prior is None or refresh):
                view = f"{pid}/task/{tid}"
                mnt = proc.readlink(pid, f"task/{tid}/ns/mnt")
                usr = proc.readlink(pid, f"task/{tid}/ns/user")
                same_ns = self_mnt is not None and mnt.kind == OK and mnt.value == self_mnt
                prior_view = rec.views.get(tid)
                if refresh and not same_ns:
                    _identity_gap(proc, res, pid, f"refresh_namespace:{tid}", tid)
                if mnt.kind != OK or usr.kind != OK:
                    # Absence can explain a missing link, never a failed read.
                    namespace = (("ns/mnt", mnt), ("ns/user", usr))
                    for rel, outcome in namespace:
                        if outcome.kind not in (OK, VANISHED):
                            _identity_gap(proc, res, pid, "namespace_" + outcome.kind, tid, (rel, outcome.errno))
                    presence = _presence_stat(proc, pid, tid)
                    if presence.kind == VANISHED:
                        accounting.exit(res, before, pid, absent=True)
                        compatible = False
                        continue
                    if presence.kind != OK:
                        _identity_gap(proc, res, pid, "namespace_recheck_" + presence.kind, tid,
                                      ("stat", presence.errno))
                    for rel, outcome in namespace:
                        if outcome.kind == VANISHED:
                            _identity_gap(proc, res, pid, "namespace_vanished", tid, (rel, outcome.errno))
                directory_mounts = None
                prior_reasons = len(res.reasons)
                if not same_ns:
                    res.coverage["mnt_ns_differs"] += 1
                    unresolved = []
                    for root, rid in roots.items():
                        lookup = proc.stat_through_root(view, root)
                        if rid is not None and _path_identity(lookup) == rid:
                            continue
                        # Preserve the absence check before mount exclusion.
                        # Never retry a failed lookup into apparent absence.
                        if lookup.kind == VANISHED:
                            lookup = proc.stat_through_root(view, root)
                        if lookup.kind not in (OK, VANISHED):
                            _unverified(proc, res, pid, tid, ("root", lookup.errno))
                        unresolved.append(lookup)
                    if unresolved:
                        if (self_mnt is not None and mnt.kind == OK and usr.kind == OK
                                and all(lookup.kind == VANISHED for lookup in unresolved)):
                            directory_mounts = mounts.begin(proc, pid, tid, roots, expired, res)
                        if directory_mounts is None:
                            _unverified(proc, res, pid, tid)
                prefix = f"task/{tid}/"
                for rel, ref_kind in (("cwd", "cwd"), ("root", "root"), ("exe", "exe")):
                    check(prefix + rel, ref_kind, tid)
                check_maps(prefix + "maps", tid)
                check_fds(prefix + "fd", tid)
                if directory_mounts is not None and len(res.reasons) != prior_reasons:
                    _unverified(proc, res, pid, tid)
                post_view, failures = _thread_view(proc, pid, tid)
                if (post_view is None or mnt.kind != OK or usr.kind != OK
                        or (refresh and prior is not None and post_view != prior_view)
                        or post_view != rec.views.get(tid)):
                    _identity_gap(proc, res, pid, f"view_changed:{tid}", tid, *failures)
                else:
                    rec.views[tid] = post_view
            elif not before.zombie:
                post_view, failures = _thread_view(proc, pid, tid)
                if failures or post_view != rec.views.get(tid):
                    _identity_gap(proc, res, pid, f"view_changed:{tid}", tid, *failures)
            after, state, failure = _thread_bracket(proc, pid, tid)
            if state == "gone":
                accounting.exit(res, before, pid, absent=True)
                compatible = False
                continue
            if state != "ok" or after.key != before.key:
                _identity_gap(proc, res, pid, f"identity_after_{state}:{tid}", tid, failure)
                if state == "ok":
                    res.coverage["reused_pids"] += 1
                compatible = False
                continue
            if after.threads > bounds.max_threads:
                _identity_gap(proc, res, pid, TRUNCATED, tid)
            if not 0 < after.threads <= bounds.max_threads or after.threads != len(tids):
                compatible = False
            if before.zombie:
                if after.zombie:
                    accounting.exit(res, after, pid)
                    rec.dead_refs.add(tid)
                else:
                    _identity_gap(proc, res, pid, f"zombie_unconfirmed:{tid}", tid)
                    compatible = False
            rec.frontier[tid] = after
        after_leader, kind, failure = _read_task_identity(proc, pid)
        if (kind != "ok" or rec.identity is None
                or after_leader.key != rec.identity.key):
            _identity_gap(proc, res, pid, "leader_after_" + kind, None, failure)
            compatible = False
        elif pid in rec.dead_refs and not after_leader.zombie:
            _identity_gap(proc, res, pid, "leader_zombie_changed_after")
            compatible = False
        elif after_leader.threads != len(tids):
            if after_leader.threads > bounds.max_threads:
                _identity_gap(proc, res, pid, TRUNCATED)
            compatible = False
        if refresh and not compatible:
            _identity_gap(proc, res, pid, "refresh_inconsistent")
        if (compatible and previous_tids == tids
                and set(rec.frontier) == set(tids)):
            rec.frontier_complete = True
            rec.renewed_objects = refresh and mounts.inodes is not None
            return
        previous_tids = tids
    _identity_gap(proc, res, pid, "frontier_nonconvergent")


# ── CLI ───────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="bounded current-use scanner")
    ap.add_argument("--target", required=True, help="candidate path to check")
    ap.add_argument("--containing-worktree", default=None,
                    help="registered worktree containing a cache candidate "
                         "(node_modules/.venv); derived from Git registration "
                         "when omitted")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-pids", type=int, default=DEFAULT_MAX_PIDS)
    ap.add_argument("--deadline-seconds", type=float, default=DEFAULT_DEADLINE_SECONDS)
    ap.add_argument("--max-enum-passes", type=int, default=DEFAULT_MAX_ENUM_PASSES)
    args = ap.parse_args(argv)
    res = scan(args.target, bounds=Bounds(max_pids=args.max_pids,
                                          deadline_seconds=args.deadline_seconds,
                                          max_enum_passes=args.max_enum_passes),
               containing_worktree=args.containing_worktree)
    out = res.to_json()
    if args.json:
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        print(f"state={out['state']} target={out['target']}")
        for r in out["reasons"]:
            print(f"  reason: {r}")
        for h in out["hits"]:
            print(f"  hit: {h}")
    return 0 if out["state"] == "clear_observation" else (3 if out["state"] == "blocked" else 2)


if __name__ == "__main__":
    sys.exit(main())
