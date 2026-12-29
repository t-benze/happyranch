#!/usr/bin/env python3
"""Manual live-runtime copy QA. No copied daemon ever runs outside venue N.

The data-bearing capture, quarantine and private logs are deliberately separate
from --evidence, which receives a fixed, sanitized result only.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import time
import traceback
from typing import Callable, Iterator, TextIO
from urllib.parse import quote, unquote
from urllib.request import urlopen
import uuid

import yaml

if __package__:
    from . import runtime_copy_companion as companion, runtime_copy_integrity as integrity
    from .runtime_copy_evidence import CAPACITY, OBSERVATION, TRACE, evidence as report, project
else:
    import runtime_copy_companion as companion
    import runtime_copy_integrity as integrity
    from runtime_copy_evidence import CAPACITY, OBSERVATION, TRACE, evidence as report, project

OWNED_CGROUP = None
OWNED_SIGNALS = []


class QaRefusal(RuntimeError):
    """A fixed harness error code safe for the sanitized receipt."""

    def __init__(self, code: str, details: dict | None = None) -> None:
        super().__init__(code)
        self.details = details or {}


def require(condition: bool, code: str) -> None:
    if not condition:
        raise QaRefusal(code)


def contained(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def write_json(path: Path, value: object) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        require(os.fstat(stream.fileno()).st_nlink == 1, "evidence_multiply_linked")
        stream.truncate(0)
        stream.write(json.dumps(value, indent=2, sort_keys=True) + "\n")
        os.fchmod(stream.fileno(), 0o600)


def command(argv: list[str], timeout: float = 15) -> subprocess.CompletedProcess:
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_owned(process)
        process.communicate()
        raise
    return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


@contextmanager
def private_log(path: Path) -> Iterator[TextIO]:
    """Create an exclusive diagnostic file before any private child starts."""
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        yield stream


def private_command(argv: list[str], path: Path, timeout: float, manifest_path: Path) -> subprocess.CompletedProcess:
    global OWNED_CGROUP
    # Direct both streams to disk so a timeout or pre-observer failure cannot
    # discard the diagnostic. Nothing from this stream goes to --evidence.
    with private_log(path) as stream:
        receipt = {"argv": argv, "exit_code": None}
        receipt_path = path.with_suffix(".json")
        write_json(receipt_path, receipt)
        process = None
        try:
            process = subprocess.Popen(argv, stdout=stream, stderr=stream, text=True)
            code = process.wait(timeout=timeout)
            receipt["exit_code"] = code
            return subprocess.CompletedProcess(argv, code)
        except Exception as error:
            receipt["exception"] = type(error).__name__
            traceback.print_exc(file=stream)
            raise
        finally:
            if process is not None and process.poll() is None:
                cgroup = json.loads(manifest_path.read_text()).get("cgroup")
                require(isinstance(cgroup, str) and cgroup.startswith("/sys/fs/cgroup/"), "outer_signal_scope_unavailable")
                previous = OWNED_CGROUP
                try:
                    OWNED_CGROUP = Path(cgroup.removeprefix("/sys/fs/cgroup"))
                    stop_owned(process)
                finally:
                    OWNED_CGROUP = previous
            receipt["exit_code"] = process.returncode if process is not None else None
            receipt["owned_signal_audit"] = OWNED_SIGNALS
            receipt["scope_child_reaped"] = process is None or process.poll() is not None
            write_json(receipt_path, receipt)


def readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:" + quote(str(path), safe="/") + "?mode=ro", uri=True)


def redacted_scope_blocks(facts: dict | None) -> dict:
    """Export only public counts and registered reason codes, never identities."""
    kinds = ("host", "org", "agent", "session")
    scope = facts.get("scope_blocks") if facts is not None else None
    if scope is None or scope.get("unavailable"):
        return {"by_kind": None, "reason_codes": {}, "unavailable": True}
    from runtime.daemon.admission_causes import ADMISSION_CAUSES
    return {"by_kind": {kind: scope["by_kind"][kind] for kind in kinds},
            "reason_codes": {kind: sorted({detail["cause"] for detail in scope["details"]
                if detail["kind"] == kind and detail["cause"] in ADMISSION_CAUSES}) for kind in kinds},
            "truncated": scope["truncated"], "unavailable": False}


def capture_walk(source: Path) -> Iterator[tuple[Path, list[str], list[str], bool]]:
    """Use identical exclusions for the size estimate and both copies."""
    excluded = {"backups", ".git", "node_modules", ".venv", "__pycache__"}

    def walk_error(error: OSError) -> None:
        raise QaRefusal("capture_source_unreadable") from error

    for parent, dirs, files in os.walk(source, followlinks=False, onerror=walk_error):
        src = Path(parent)
        in_cleanup = src.relative_to(source).parts[:1] == ("host-cleanup",)
        for name in list(dirs):
            child = src / name
            workspace_payload = "workspaces" in child.relative_to(source).parts and name in {"output", "repos", "worktrees"}
            task_scratch = (src.name == ".happyranch" and name in {"task-tmp", "scratch"}
                            or src.parent.name == "workspaces" and name == "task-tmp")
            workspace_cache = "workspaces" in child.relative_to(source).parts and (
                name == ".task-cache" or src.name == ".happyranch" and name == "cache")
            pytest_scratch = (name.startswith("pytest-of-") and src.name == "tmp"
                              and len(src.relative_to(source).parts) in {1, 2})
            if not in_cleanup and (name in excluded or name == ".cache" or pytest_scratch
                                   or workspace_payload or task_scratch or workspace_cache):
                dirs.remove(name)
        # backup() owns WAL visibility; never raw-copy an orphan sidecar.
        selected_files = [name for name in files if in_cleanup or
                          name != "daemon.log" and not name.endswith(("-wal", "-shm"))]
        yield src, dirs, selected_files, in_cleanup


def capture_size(source: Path) -> int:
    """Conservative logical bytes, including WAL that backup() may materialize."""
    total = 0
    for src, dirs, files, in_cleanup in capture_walk(source):
        total += sum((src / name).lstat().st_size for name in dirs if (src / name).is_symlink())
        for name in files:
            path = src / name
            mode = path.lstat()
            if stat.S_ISREG(mode.st_mode) or stat.S_ISLNK(mode.st_mode):
                total += mode.st_size
            if not in_cleanup and stat.S_ISREG(mode.st_mode):
                wal = path.with_name(name + "-wal")
                if wal.is_file() and not wal.is_symlink():
                    total += wal.stat().st_size
    return total


def capacity_preflight(source: Path, target: Path) -> dict:
    """Read-only budget on the target filesystem, before even creating its root."""
    source_bytes = capture_size(source)
    adapter_bytes = 0
    store = source / "adapters.yaml"
    entries = yaml.safe_load(store.read_text()) if store.exists() else {}
    require(isinstance(entries, dict), "invalid_adapter_store")
    seen = set()
    for entry in entries.values():
        require(isinstance(entry, dict), "invalid_adapter_entry")
        for artifact in [entry, *entry.get("dependencies", [])]:
            require(isinstance(artifact, dict) and isinstance(artifact.get("executable"), str), "invalid_adapter_artifact")
            path = Path(artifact["executable"])
            require(path.is_absolute(), "adapter_executable_not_absolute")
            if not contained(path.resolve(), source) and str(path) not in seen:
                require(path.is_file(), "external_adapter_missing")
                adapter_bytes += path.stat().st_size
                seen.add(str(path))
    ancestor = target.parent
    while not ancestor.exists():
        ancestor = ancestor.parent
    usage = shutil.disk_usage(ancestor)
    filesystem = os.statvfs(ancestor)
    available = min(usage.free, filesystem.f_bavail * filesystem.f_frsize)
    filesystem_type = "unknown"
    longest = -1
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount, _, options = line.partition(" - ")
        fields = mount.split()
        mountpoint = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4]))
        if contained(ancestor, mountpoint) and len(str(mountpoint)) > longest:
            longest = len(str(mountpoint))
            filesystem_type = options.split()[0]
    copies = 2 * source_bytes + adapter_bytes
    margin = max(1024 ** 3, (copies + 4) // 5)
    report = {"source_bytes": source_bytes, "external_adapter_bytes": adapter_bytes,
              "margin_bytes": margin, "needed_bytes": copies + margin, "available_bytes": available,
              "target_is_tmpfs": filesystem_type == "tmpfs"}
    if filesystem_type == "tmpfs":
        report["warning"] = "tmpfs_target_quota_may_reduce_available_space"
    if report["needed_bytes"] > available:
        raise QaRefusal("insufficient_target_space", {"capacity_preflight": report})
    return report


def sqlite_failure(error: sqlite3.Error, relative: Path | None = None) -> dict:
    # SQLite can interpolate paths, identifiers or row values into other errors.
    # Keep only exact built-in messages and enum names, never free-form text.
    messages = {"database or disk is full", "unable to open database file", "disk I/O error",
                "database is locked", "database table is locked", "database schema is locked",
                "database disk image is malformed", "file is not a database",
                "attempt to write a readonly database", "out of memory", "interrupted", "query aborted"}
    name = getattr(error, "sqlite_errorname", None)
    detail = {"exception": type(error).__name__,
              "message": str(error) if str(error) in messages else "sqlite_error_message_redacted",
              "errorname": name if isinstance(name, str) and re.fullmatch(r"SQLITE_[A-Z0-9_]+", name) else None}
    if relative is not None:
        require(not relative.is_absolute() and ".." not in relative.parts, "unsafe_sqlite_error_path")
        detail["qa_relative_path"] = str(relative)
    return detail


def capture_details(error: QaRefusal) -> dict:
    """No arbitrary detail merge, even for a failed partial capture."""
    if str(error) == "insufficient_target_space":
        return {"capacity_preflight": project(error.details.get("capacity_preflight"), CAPACITY)}
    if str(error) != "sqlite_copy_failed":
        return {}
    info = error.details.get("sqlite_error")
    if not isinstance(info, dict):
        return {}
    kind = getattr(sqlite3, info.get("exception"), None) if type(info.get("exception")) is str else None
    if not isinstance(kind, type) or not issubclass(kind, sqlite3.Error):
        return {}
    relative = info.get("qa_relative_path")
    if type(relative) is not str or Path(relative).is_absolute() or ".." in Path(relative).parts:
        return {}
    sanitized = kind(info.get("message") if type(info.get("message")) is str else "")
    name = info.get("errorname")
    if type(name) is str and name.startswith("SQLITE_") and type(getattr(sqlite3, name, None)) is int:
        sanitized.sqlite_errorname = name
    return {"sqlite_error": sqlite_failure(sanitized, Path(relative))}


def copy_tree(source: Path, target: Path) -> int:
    """Independent files; SQLite snapshots include committed WAL via backup()."""
    databases = 0
    target.mkdir(mode=0o700)
    for src, dirs, files, in_cleanup in capture_walk(source):
        dst = target / src.relative_to(source)
        # Do not follow links while traversing; copied links resolve only in N.
        for name in list(dirs):
            child = src / name
            if child.is_symlink():
                (dst / name).symlink_to(os.readlink(child), target_is_directory=True)
                dirs.remove(name)
            else:
                (dst / name).mkdir(mode=0o700)
        for name in files:
            path = src / name
            dest = dst / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                dest.symlink_to(os.readlink(path))
                continue
            # Sockets/FIFOs are endpoints, never snapshot data.
            if not stat.S_ISREG(mode):
                require(not in_cleanup, "cleanup_spool_unsupported_entry")
                continue
            with path.open("rb") as stream:
                sqlite = stream.read(16) == b"SQLite format 3\x00"
            if sqlite or path.suffix in {".db", ".sqlite", ".sqlite3"}:
                require(not in_cleanup, "cleanup_spool_contains_database")
                deadline = time.monotonic() + 120

                def progress(status: int, remaining: int, total: int) -> None:
                    require(time.monotonic() < deadline, "sqlite_backup_deadline")

                try:
                    with closing(readonly(path)) as original, closing(sqlite3.connect(dest)) as backup:
                        original.backup(backup, pages=256, progress=progress, sleep=0.01)
                except sqlite3.Error as error:
                    relative = Path(target.name) / path.relative_to(source)
                    raise QaRefusal("sqlite_copy_failed", {"sqlite_error": sqlite_failure(error, relative)}) from error
                shutil.copystat(path, dest, follow_symlinks=False)
                databases += 1
            else:
                shutil.copy2(path, dest, follow_symlinks=False)
        shutil.copystat(src, dst, follow_symlinks=False)
    return databases


def copy_adapter_files(home: Path, live: Path, target: Path) -> list[dict]:
    """Capture declared external executables, never their credential directories."""
    store = home / "adapters.yaml"
    entries = yaml.safe_load(store.read_text()) if store.exists() else {}
    require(isinstance(entries, dict), "invalid_adapter_store")
    target.mkdir(mode=0o700)
    mounts = {}
    for entry in entries.values():
        require(isinstance(entry, dict), "invalid_adapter_entry")
        for artifact in [entry, *entry.get("dependencies", [])]:
            require(isinstance(artifact, dict) and isinstance(artifact.get("executable"), str), "invalid_adapter_artifact")
            path = Path(artifact["executable"])
            require(path.is_absolute(), "adapter_executable_not_absolute")
            if contained(path.resolve(), live):
                captured = home / path.resolve().relative_to(live)
                require(captured.is_file(), "adapter_not_captured")
                continue
            require(contained(path, Path("/home")), "external_adapter_outside_hidden_home")
            if str(path) in mounts:
                continue
            require(path.is_file(), "external_adapter_missing")
            dest = target / str(len(mounts))
            shutil.copy2(path, dest, follow_symlinks=True)
            require(dest.is_file() and not dest.is_symlink(), "external_adapter_copy_failed")
            with dest.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            expected = artifact.get("sha256", artifact.get("executable_hash"))
            require(expected == digest, "adapter_artifact_hash_changed")
            mounts[str(path)] = {"source": str(dest), "destination": str(path), "sha256": digest,
                                 "identity": [dest.stat().st_dev, dest.stat().st_ino]}
    return list(mounts.values())


def check_paths(home: Path, live: Path, adapter_mounts: list[dict] | None = None) -> int:
    registry = yaml.safe_load((home / "runtimes.yaml").read_text())
    require(isinstance(registry, dict) and bool(registry.get("active")), "registry_missing_active")
    registered = registry.get("registered")
    require(isinstance(registered, list) and bool(registered), "registry_missing_registered")
    require(registry["active"] in registered, "active_not_registered")
    archived_roots = []
    for value in registered:
        path = Path(value)
        require(path.is_absolute() and contained(path.resolve(), live), "runtime_outside_copy_view")
        captured_runtime = home / path.resolve().relative_to(live)
        require(captured_runtime.is_dir(), "registered_runtime_not_captured")
        archived_roots.append(captured_runtime / "tmp")
    # Absolute historical owner paths retain their spelling. Configuration must
    # not introduce a second /home tree after the LIVE home is hidden.
    def values(value: object, key: str = ""):
        if isinstance(value, dict):
            for name, item in value.items():
                yield from values(item, str(name))
        elif isinstance(value, list):
            for item in value:
                yield from values(item, key)
        elif isinstance(value, str) and value.startswith("/") and key != "project_root":
            yield key, Path(value)

    # Workspace and registered-runtime tmp archives/templates are not daemon
    # configuration consumers. Keep their bytes in the authentic capture.
    # Runtime config, profiles and org definitions remain checked; workspace
    # roots and fences are derived below the registered runtime (OrgPaths).
    for path in home.rglob("*.yaml"):
        if "workspaces" in path.relative_to(home).parts or any(contained(path, root) for root in archived_roots):
            continue
        if path.is_symlink():
            require(contained(path.resolve(), home), "configuration_symlink_escapes_capture")
        for key, reference in values(yaml.safe_load(path.read_text())):
            system_program = key in {"executable", "interpreter", "command"} and any(
                contained(reference.resolve(), Path(prefix)) for prefix in ("/usr", "/bin", "/lib", "/sbin"))
            captured_program = key == "executable" and any(str(reference) == item["destination"] for item in adapter_mounts or [])
            require(contained(reference.resolve(), live) or system_program or captured_program, "configuration_outside_copy_view")
    return len(registered)


def live_audit_marks(home: Path) -> dict[str, int]:
    registry = yaml.safe_load((home / "runtimes.yaml").read_text())
    marks = {}
    for runtime in registry["registered"]:
        for path in (Path(runtime) / "orgs").glob("*/happyranch.db"):
            require(contained(path.resolve(), home), "live_database_outside_home")
            with closing(readonly(path)) as db:
                marks[str(path)] = db.execute("SELECT COALESCE(max(id), 0) FROM audit_log").fetchone()[0]
    require(bool(marks), "live_audit_unavailable")
    return marks


def live_snapshot(home: Path) -> dict:
    started = datetime.now(timezone.utc).isoformat()
    audit_before = live_audit_marks(home)
    pid = int((home / "daemon.pid").read_text())
    port = int((home / "daemon.port").read_text())
    start = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19]
    units = command(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", "happyranch*"])
    require(units.returncode == 0, "live_unit_observation_failed")
    processes = command(["ps", "-eo", "pid=,ppid=,comm=,cgroup="])
    require(processes.returncode == 0, "live_process_observation_failed")
    sessions = sorted(line.strip() for line in processes.stdout.splitlines() if "happyranch-session-" in line)
    admission = None
    health_observation = "unavailable"
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as response:
            health = json.load(response)
        admission = health.get("host_sessions", {}).get("residue", {}).get("admission_blocked")
        health_observation = "observed" if isinstance(admission, bool) else "missing_admission"
    except Exception as error:
        health_observation = type(error).__name__
    audit_after = live_audit_marks(home)
    bindings = []
    logical_ids = set(re.findall(r"happyranch-session-([0-9a-f]{64})-[0-9a-f]{8}[.]scope",
                                "\n".join(units.stdout.splitlines() + sessions)))
    for path, upper in audit_after.items():
        with closing(readonly(Path(path))) as db:
            for logical_id in logical_ids:
                native_matches = live_task_bindings(db, logical_id)
                require(len(native_matches) <= 1, "live_native_binding_ambiguous")
                for task_id, session in native_matches:
                    task = db.execute("SELECT status,current_session_id FROM tasks WHERE id=?", (task_id,)).fetchone()
                    latest = db.execute("SELECT action,payload FROM audit_log WHERE task_id=? AND id<=? "
                        "AND action IN ('session_start','session_end') ORDER BY id DESC LIMIT 1", (task_id, upper)).fetchone()
                    active = bool(task == ("in_progress", session) and latest and latest[0] == "session_start"
                                  and json.loads(latest[1] or "{}").get("session_id") == session)
                    bindings.append({"database": path, "logical_id": logical_id, "task_id": task_id,
                                     "session_id": session, "active_at_snapshot": active})
    return {"pid": pid, "start": start, "health_observation": health_observation,
            "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
            "audit_before": audit_before, "audit_after": audit_after, "native_bindings": bindings,
            "admission": admission,
            "units": sorted(units.stdout.splitlines()), "processes": sessions}


def live_task_bindings(db: sqlite3.Connection, logical_id: str) -> list[tuple[str, str | None]]:
    if logical_id.startswith("TASK-"):
        return [(logical_id, None)]
    if re.fullmatch(r"[0-9a-f]{64}", logical_id) is None:
        return []
    # Sequential task native names hash the retained visit and invocation IDs.
    # Reconstruct that exact production key; a hex scope name alone is no proof.
    entries = db.execute("SELECT e.value FROM task_pause_controls c, "
        "json_each(c.admission_journal_json, '$.entries') e "
        "WHERE json_extract(e.value, '$.owner')='sequential' "
        "AND json_extract(e.value, '$.phase')='running' LIMIT 8193").fetchall()
    require(len(entries) <= 8192, "live_binding_entry_budget_exceeded")
    matches = []
    for (raw,) in entries:
        entry = json.loads(raw)
        visits = db.execute("SELECT id FROM workflow_seq_visits WHERE task_id=? LIMIT 2",
                            (entry["task_id"],)).fetchall()
        if len(visits) != 1:
            continue
        key = json.dumps({"visit_id": visits[0][0], "invocation_id": entry["id"]},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        if hashlib.sha256(key).hexdigest() == logical_id:
            matches.append((entry["task_id"], entry["session_id"]))
    return matches


def attribute_live_change(line: str, direction: str, before: dict, after: dict, kind: str) -> dict:
    """Conservative read-only attribution; names alone never establish PASS."""
    unit = re.search(r"happyranch-session-((?:TASK|THR)-[A-Za-z0-9_-]+|[0-9a-f]{64})-[0-9a-f]{8}[.]scope", line)
    safe = {"row_sha256": hashlib.sha256(line.encode()).hexdigest(), "direction": direction,
            "attributed": False}
    if unit is None:
        return safe
    scope = unit[1]
    candidates = []
    for path, lower in before["audit_before"].items():
        upper = after["audit_after"].get(path)
        if upper is None or upper < lower:
            continue
        with closing(readonly(Path(path))) as db:
            task_bindings = live_task_bindings(db, scope)
            captured = [binding for snapshot in (before, after) for binding in snapshot.get("native_bindings", [])
                        if binding["database"] == path and binding["logical_id"] == scope]
            for item in captured:
                binding = (item["task_id"], item["session_id"])
                if binding not in task_bindings:
                    task_bindings.append(binding)
            for task_scope, bound_session in task_bindings:
                rows = db.execute("SELECT id, action, payload FROM audit_log WHERE task_id=? AND id<=? "
                    "AND action IN ('session_start', 'session_end') ORDER BY id DESC LIMIT 128",
                    (task_scope, upper)).fetchall()[::-1]
                starts = [row for row in rows if row[1] == "session_start" and row[0] > lower]
                # Multiple starts could refer to different random native scopes.
                if len(starts) > 1:
                    continue
                events = [row for row in rows if row[0] > lower and row[1] ==
                          ("session_start" if direction == "added" else "session_end")]
                for event in events:
                    previous = [row for row in rows if row[1] == "session_start" and row[0] <= event[0]]
                    if len(events) != 1 or not previous:
                        continue
                    session = json.loads(previous[-1][2] or "{}").get("session_id")
                    if not isinstance(session, str) or not session or bound_session not in {None, session}:
                        continue
                    candidates.append({"scope_id": task_scope, "action": event[1], "audit_id": event[0],
                        "start_audit_id": previous[-1][0], "session_sha256": hashlib.sha256(session.encode()).hexdigest()})
                # A running task may spawn/reap children without a session end.
                # Require the same exact native unit in both snapshots and a
                # still-current, unended audited session. Terminal rows do not
                # establish liveness merely by retaining current_session_id.
                unchanged_unit = all(any(unit[0] in value for value in snapshot["units"])
                                     for snapshot in (before, after))
                if not events and kind == "process" and unchanged_unit and rows and rows[-1][1] == "session_start":
                    session = json.loads(rows[-1][2] or "{}").get("session_id")
                    task = db.execute("SELECT status,current_session_id FROM tasks WHERE id=?", (task_scope,)).fetchone()
                    captured_active = any(item["task_id"] == task_scope and item["session_id"] == session
                        and item["active_at_snapshot"] for item in after.get("native_bindings", [])
                        if item["database"] == path and item["logical_id"] == scope)
                    if (isinstance(session, str) and session and (task == ("in_progress", session) or captured_active)
                            and bound_session in {None, session}):
                        candidates.append({"scope_id": task_scope, "action": "active_session_process_churn",
                            "start_audit_id": rows[-1][0], "native_unit_unchanged": True,
                            "session_sha256": hashlib.sha256(session.encode()).hexdigest()})
            if scope.startswith("THR-"):
                rows = db.execute("SELECT id, session_id, started_at, consumed_at FROM thread_invocations "
                                  "WHERE thread_id=? AND started_at<=?", (scope, after["finished_at"])).fetchall()
                for row_id, session, started, consumed in rows:
                    stamp = started if direction == "added" else consumed
                    if session and stamp and before["started_at"] <= stamp <= after["finished_at"]:
                        candidates.append({"scope_id": scope, "action": "thread_started" if direction == "added"
                            else "thread_consumed", "invocation_row_id": row_id,
                            "session_sha256": hashlib.sha256(session.encode()).hexdigest()})
    if len(candidates) == 1:
        safe.update(candidates[0], attributed=True, source="read_only_live_lifecycle")
    return safe


def compare_live(before: dict, after: dict) -> dict:
    before_units = {" ".join(line.split()) for line in before["units"]}
    after_units = {" ".join(line.split()) for line in after["units"]}
    before_processes = {" ".join(line.split()) for line in before["processes"]}
    after_processes = {" ".join(line.split()) for line in after["processes"]}
    differences = []
    for kind, old, new in (("unit", before_units, after_units), ("process", before_processes, after_processes)):
        for direction, lines in (("removed", old - new), ("added", new - old)):
            for line in sorted(lines):
                attribution = attribute_live_change(line, direction, before, after, kind)
                attribution["kind"] = kind
                differences.append(attribution)
    return {"daemon_identity_unchanged": (before["pid"], before["start"]) == (after["pid"], after["start"]),
            "admission_observed": isinstance(before["admission"], bool) and isinstance(after["admission"], bool),
            "health_before": before["health_observation"], "health_after": after["health_observation"],
            "admission_before": before["admission"], "admission_after": after["admission"],
            "unit_set_unchanged": before_units == after_units,
            "session_process_set_unchanged": before_processes == after_processes,
            "units_added": len(after_units - before_units),
            "units_removed": len(before_units - after_units),
            "differences": differences,
            "all_differences_attributed": all(item["attributed"] for item in differences),
            "changed_session_attribution": "not_needed" if not differences else
                "normal_live_lifecycle" if all(item["attributed"] for item in differences) else "FAIL_unattributed",
            "session_processes_before": len(before["processes"]),
            "session_processes_after": len(after["processes"])}


def observe_integrity_lifecycle(path: Path) -> dict:
    """Read fixed events before deletion; copied log contents stay private."""
    require(path.is_file() and not path.is_symlink(), 'integrity_log_unavailable')
    boots = []
    closes, shutdowns = [], []
    premature_attach = False
    for index, line in enumerate(path.read_text(errors='replace').splitlines()):
        loaded = re.fullmatch(r'private_integrity_org_load_complete pending=(\d+)', line)
        attached = re.search(r'\bworkflow_logical_audit_attached org=([a-z0-9-]+)\s*$', line)
        if loaded:
            boots.append(dict(load=index, pending=int(loaded[1]), attachments=[]))
        if attached:
            if boots:
                boots[-1]['attachments'].append((index, attached[1]))
            else:
                premature_attach = True
        if 'workflow_integrity_monitor_closed cleared=' in line:
            closes.append(index if line.endswith('workflow_integrity_monitor_closed cleared=True') else -1)
        if line.endswith('Application shutdown complete.'):
            shutdowns.append(index)
    summaries = [dict(pending=boot['pending'], attached=len(boot['attachments']),
        load_before_light_attach=bool(not premature_attach and boot['pending'] > 0
            and len(boot['attachments']) == boot['pending']
            and len({slug for _, slug in boot['attachments']}) == boot['pending']
            and all(at > boot['load'] for at, _ in boot['attachments']))) for boot in boots]
    closed = bool(len(boots) == 2 and len(closes) == len(shutdowns) == 1
        and boots[-1]['load'] < closes[0] < shutdowns[0]
        and all(at < closes[0] for at, _ in boots[-1]['attachments']))
    passed = bool(len(boots) == 2 and not premature_attach and closed
        and all(boot['load_before_light_attach'] for boot in summaries))
    return dict(status='PASS' if passed else 'FAIL', boots=summaries,
                monitor_clear_close_before_shutdown_complete=closed, raw_log_exported=False)


def socket_identity(path: str) -> list[int]:
    info = os.stat(path)
    return [info.st_dev, info.st_ino]


def system_manager_endpoints_hidden() -> dict[str, str]:
    """Prove system-manager transports cannot connect in the private view."""
    targets = [("systemd_private", "/run/systemd/private"),
               ("system_bus_socket", "/run/dbus/system_bus_socket")]
    address = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
    if address is not None:
        require(bool(address), "system_bus_address_invalid")
        for index, entry in enumerate(address.split(";")):
            transport, separator, options = entry.partition(":")
            # Never execute unixexec/autolaunch or guess an unknown transport.
            require(separator == ":" and transport == "unix", "system_bus_transport_unsupported")
            fields = {}
            for option in options.split(","):
                key, separator, value = option.partition("=")
                require(separator == "=" and key not in fields and bool(value), "system_bus_address_invalid")
                require(re.search(r"%(?![0-9A-Fa-f]{2})", value) is None, "system_bus_address_invalid")
                fields[key] = unquote(value, errors="strict")
            require(set(fields) <= {"path", "abstract", "guid"} and
                    ("path" in fields) != ("abstract" in fields), "system_bus_address_invalid")
            endpoint = fields.get("path")
            if endpoint is not None:
                require(endpoint.startswith("/") and "\x00" not in endpoint, "system_bus_address_invalid")
            else:
                require("\x00" not in fields["abstract"], "system_bus_address_invalid")
                endpoint = "\x00" + fields["abstract"]
            targets.append(("system_bus_address_" + str(index), endpoint))
    proof = {"system_bus_address": "unset" if address is None else "checked"}
    for label, endpoint in targets:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(0.5)
            try:
                client.connect(endpoint)
            except OSError as error:
                # Permission/timeouts/unknown errors are not absence proof.
                require(error.errno in {errno.ENOENT, errno.ENOTDIR, errno.ECONNREFUSED},
                        "system_manager_endpoint_check_unavailable")
                proof[label] = "absent" if error.errno in {errno.ENOENT, errno.ENOTDIR} else "unconnectable"
            else:
                raise QaRefusal("host_system_manager_reachable")
    return proof


def qualification_query(manager: str, result: dict, timeout: float = 15) -> subprocess.CompletedProcess:
    """Keep complete per-query streams in the outer 0600 launch log."""
    argv = ["systemctl", "--" + manager, "is-system-running"]
    receipt = {"qualification_query": manager, "argv": argv, "stdout": "", "stderr": "", "exit_code": None}
    try:
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Reap this exact query child and drain both pipes before recording
            # the timeout; retain its actual exit rather than losing the tail.
            signal_owned(process, "kill")
            stdout, stderr = process.communicate()
            receipt.update(stdout=stdout, stderr=stderr, exit_code=process.returncode, exception="TimeoutExpired")
            raise
        receipt.update(stdout=stdout, stderr=stderr, exit_code=process.returncode)
        return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
    except Exception as error:
        receipt.setdefault("exception", type(error).__name__)
        raise
    finally:
        for key in ("stdout", "stderr"):
            if isinstance(receipt[key], bytes):
                receipt[key] = receipt[key].decode("utf-8", errors="replace")
        print(json.dumps(receipt), flush=True)
        allowed = {"offline", "running", "degraded", "starting", "initializing", "maintenance", "stopping", "unknown",
                   "Failed to connect to bus: No such file or directory", "Failed to connect to bus: Connection refused",
                   "Failed to connect to bus: No medium found", "Failed to connect to bus: No data available",
                   "Failed to connect to system scope bus via local transport: No such file or directory"}
        sanitized = {"manager": manager, "exit_code": receipt["exit_code"]}
        for key in ("stdout", "stderr"):
            sanitized[key + "_excerpt"] = "\n".join(
                line if line in allowed else "[redacted]" for line in receipt[key].splitlines()[:4])
        if "exception" in receipt:
            sanitized["exception"] = receipt["exception"]
        result.setdefault("systemctl_qualification_queries", []).append(sanitized)


def signal_owned(process: subprocess.Popen, operation: str) -> None:
    if process.poll() is not None:
        return
    require(OWNED_CGROUP is not None, "signal_scope_unqualified")
    try:
        current = Path("/proc") / str(process.pid) / "cgroup"
        relative = current.read_text().strip().removeprefix("0::")
    except FileNotFoundError:
        require(process.poll() is not None, "signal_child_identity_unavailable")
        return
    require(relative.startswith("/") and contained(Path(relative), OWNED_CGROUP), "signal_outside_owned_scope")
    require(operation in {"terminate", "kill"}, "invalid_owned_signal")
    OWNED_SIGNALS.append({"operation": operation, "direct_popen_child": True,
                          "within_owned_cgroup": True})
    getattr(process, operation)()


def stop_owned(process: subprocess.Popen | None) -> None:
    if process is not None and process.poll() is None:
        signal_owned(process, "terminate")
        try:
            process.wait(timeout=70)
        except subprocess.TimeoutExpired:
            signal_owned(process, "kill")
            process.wait(timeout=10)


def cgroup_diagnostic(backend: object, cg: str, phase: str) -> dict:
    """Read the private manager's exact path; raw topology stays private."""
    root = Path(backend._cgroup_root)
    require(root == Path("/sys/fs/cgroup"), "diagnostic_cgroup_root_unexpected")
    relative = Path(cg.lstrip("/"))
    require(".." not in relative.parts and len(relative.parts) <= 32, "diagnostic_cgroup_path_invalid")

    def read(path: Path) -> dict:
        try:
            return {"exists": True, "value": path.read_text().strip(), "errno": None}
        except OSError as error:
            return {"exists": path.exists(), "value": None, "errno": error.errno}

    raw = {"phase": phase, "backend_root": str(root), "scope_path": str(root / relative),
           "proc_self_cgroup": Path("/proc/self/cgroup").read_text(),
           "cgroup_mounts": [line for line in Path("/proc/self/mountinfo").read_text().splitlines()
                             if line.split(" - ")[1].split()[0] == "cgroup2"], "levels": []}
    paths = [root]
    for part in relative.parts:
        paths.append(paths[-1] / part)
    for path in paths:
        raw["levels"].append({"path": str(path), "files": {name: read(path / name) for name in
            ("cgroup.controllers", "cgroup.subtree_control", "memory.high", "memory.max", "pids.max")}})
    unit = relative.name
    require(unit.endswith(".scope"), "diagnostic_scope_name_invalid")
    query = command(["systemctl", "--user", "show", unit, "--property=" +
                     "ControlGroup,MemoryHigh,MemoryMax,TasksMax,Delegate,DelegateControllers"])
    raw["systemctl"] = {"stdout": query.stdout, "stderr": query.stderr, "exit_code": query.returncode}
    print(json.dumps({"private_cgroup_diagnostic": raw}), flush=True)
    # Export only controller tokens, numeric limit values, existence and errno.
    # Paths, unit names and unreviewed manager text remain in private logs.
    safe = {"phase": phase, "backend_root": str(root), "levels": [],
            "systemctl_exit_code": query.returncode,
            "proc_self_cgroup_observed": bool(raw["proc_self_cgroup"]),
            "cgroup2_mount_count": len(raw["cgroup_mounts"])}
    controllers = {"cpu", "cpuset", "io", "memory", "pids", "hugetlb", "rdma", "misc", "dmem"}
    for index, level in enumerate(raw["levels"]):
        files = {}
        for name, item in level["files"].items():
            value = item["value"]
            if value is not None:
                if name.startswith("cgroup."):
                    value = " ".join(sorted(set(value.split()) & controllers))
                elif not (value == "max" or re.fullmatch(r"[0-9]{1,20}", value)):
                    value = "[redacted]"
            files[name] = dict(item, value=value)
        safe["levels"].append({"depth": index, "files": files})
    properties = {}
    for line in query.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator and key in {"MemoryHigh", "MemoryMax", "TasksMax"}:
            properties[key] = value if value == "infinity" or re.fullmatch(r"[0-9]{1,20}", value) else "[redacted]"
        elif separator and key == "Delegate":
            properties[key] = value if value in {"yes", "no"} else "[redacted]"
        elif separator and key == "DelegateControllers":
            properties[key] = " ".join(sorted(set(value.split()) & controllers))
        elif separator and key == "ControlGroup":
            properties["control_group_matches_requested"] = value == cg
    safe["systemctl_properties"] = properties
    return safe


def install_cgroup_diagnostics(records: list[dict]) -> None:
    """Observe readbacks in N without substituting an enforcement decision."""
    from runtime.platform.linux_systemd import LinuxSystemdBackend

    probe_limits = LinuxSystemdBackend._applied_limits
    session_limits = LinuxSystemdBackend._session_limits_applied

    def capture(backend: object, cg: str, phase: str) -> dict:
        try:
            record = cgroup_diagnostic(backend, cg, phase)
        except Exception as error:
            traceback.print_exc()  # Private process log only.
            record = {"phase": phase, "diagnostic_failure": type(error).__name__}
        require(len(records) < 16, "diagnostic_scope_budget_exceeded")
        records.append(record)
        return record

    def observed_probe(self, cg: str) -> dict:
        capture(self, cg, "native_probe_before_smoke")
        return probe_limits(self, cg)

    def observed_session(self, cg: str, policy: object) -> tuple[bool, str]:
        phase = "task" if str(policy.policy_class) == "task" else "light"
        record = capture(self, cg, phase)
        record["expected"] = {"memory.high": policy.memory_high_bytes,
                              "memory.max": policy.memory_max_bytes, "pids.max": policy.tasks_max}
        outcome = session_limits(self, cg, policy)
        record["envelope_applied"] = outcome[0]
        allowed_detail = r"(?:memory[.](?:high|max)|pids[.]max)=(?:None|'[0-9]{1,20}'|'max') [(]want [0-9]{1,20}[)]"
        record["enforcement_detail"] = outcome[1] if (outcome[1] == "envelope-applied" or
            re.fullmatch(allowed_detail + r"(?:; " + allowed_detail + r")*", outcome[1])) else "[redacted]"
        return outcome

    LinuxSystemdBackend._applied_limits = observed_probe
    LinuxSystemdBackend._session_limits_applied = observed_session


def select_backend_diagnostic(result: dict) -> object:
    """Observe the real factory probes; keep free-form reports private."""
    from runtime.platform.backend_factory import select_session_backend
    from runtime.platform.linux_systemd import LinuxSystemdBackend
    from runtime.platform.macos_process_group import MacOSProcessGroupBackend
    from runtime.platform.session_backend import Capability, CapabilityLevel, CapabilityReport, SessionBackend

    records = result["backend_probe_reports"] = []

    def observed(factory: type[SessionBackend]) -> Callable[[], SessionBackend]:
        def create() -> SessionBackend:
            backend = factory()
            original = backend.probe

            def probe() -> CapabilityReport:
                phase = "qualification" if "selected_backend_class" in result else "factory"
                record = {"phase": phase, "backend_class": factory.__name__}
                records.append(record)
                try:
                    report = original()
                except Exception:
                    record["outcome"] = "probe_raised"
                    traceback.print_exc()  # Private process log only.
                    raise
                print(json.dumps({"private_backend_probe_report": {
                    "backend_class": factory.__name__, "healthy": report.healthy,
                    "reason": report.reason, "evidence": report.evidence}}), flush=True)
                detail = report.reason or report.evidence
                reason = "healthy" if report.healthy else "unclassified_private_detail"
                for prefix, code in (("systemd user manager unreachable", "user_manager_unreachable"),
                                     ("cgroup v2 not mounted/readable", "cgroup_v2_unreadable"),
                                     ("cgroup v2 controllers missing:", "controllers_missing"),
                                     ("probe scope failed:", "scope_probe_failed"),
                                     ("probe failed:", "probe_failed")):
                    if detail.startswith(prefix):
                        reason = code
                        break
                if re.fullmatch(r"probe scope [a-z0-9-]+[.]scope never materialized", detail):
                    reason = "scope_not_materialized"
                record.update(outcome="report", healthy=report.healthy, reason=reason,
                              capabilities={str(key): str(value) for key, value in report.capabilities.items()
                                            if key in Capability and value in CapabilityLevel})
                if reason == "controllers_missing":
                    record["missing_controllers"] = sorted({"cpu", "memory", "pids"} &
                                                           set(re.findall(r"'([a-z]+)'", detail)))
                return report

            backend.probe = probe
            return backend
        return create

    backend = select_session_backend(linux_backend=observed(LinuxSystemdBackend),
                                     macos_backend=observed(MacOSProcessGroupBackend))
    result["selected_backend_class"] = type(backend).__name__
    return backend


def inner_preflight(manifest: dict) -> dict:
    require(Path("/proc/1/comm").read_text().strip() == "bwrap", "not_bwrap_pid_namespace")
    proof = {}
    for name, host in manifest["namespaces"].items():
        proof[name + "_private"] = os.readlink("/proc/self/ns/" + name) != host
    require(all(proof.values()), "namespace_not_private")
    for mount, kind in (("/run", "tmpfs"), ("/home", "tmpfs"), ("/proc", "proc")):
        require(any(line.split()[4] == mount and line.split(" - ")[1].split()[0] == kind
                    for line in Path("/proc/self/mountinfo").read_text().splitlines()), "unsafe_mount_view")
    host_pid = manifest["host_pid"]
    require(not Path(f"/proc/{host_pid}").exists(), "host_pid_visible")
    try:
        os.kill(host_pid, 0)
    except ProcessLookupError as exc:
        require(exc.errno == errno.ESRCH, "host_pid_check_unavailable")
    else:
        raise QaRefusal("host_pid_signalable")
    proof["host_pid_invisible"] = True
    for path in ("/run/user/%d/bus" % os.getuid(), "/run/user/%d/systemd/private" % os.getuid(),
                 "/run/systemd/private", "/run/dbus/system_bus_socket"):
        require(not Path(path).exists(), "host_manager_endpoint_visible")
    return proof


def confirmed(observed: dict) -> bool:
    """Recheck the complete private decision before the existing containment gate."""
    sample = observed.get('unfinished_observation', {})
    trace = sample.get('trace', {})
    proof = observed.get('unfinished_session', {})
    return (not observed.get('failure') and proof.get('started_in_copy') is True
            and proof.get('status_before_crash') == sample.get('status') == 'in_progress'
            and proof.get('native_scope') is True and type(proof.get('stub_pid')) is int and proof['stub_pid'] > 1
            and bool(proof.get('task_id')) and bool(proof.get('session_sha256'))
            and trace.get('joined') is True and trace.get('refusal') is trace.get('missing') is None
            and all(trace.get('steps', {}).get(key) is True for key in TRACE['steps'])
            and all(sample.get(key) is True for key, kind in OBSERVATION.items() if kind is bool))


def inside() -> int:
    global OWNED_CGROUP
    manifest = json.loads(Path("/tmp/qa-control/manifest.json").read_text())
    bus = manager = daemon = None
    result = {"safety": "QUARANTINE-REQUIRED", "preflight": {}, "boot_seconds": None,
              "admission_open_seconds": None, "max_loop_gap_seconds": None,
              "orgs_loaded": None, "orgs_held": None, "thread_reply": "NOT RUN", "task_launch": "NOT RUN"}
    try:
        write_json(Path("/tmp/qa-results/setup-stage.private.json"), {"stage": "inner_entered"})
        proof = inner_preflight(manifest)
        home = Path(manifest["live"])
        require([home.stat().st_dev, home.stat().st_ino] == manifest["copy_identity"], "copy_mount_identity_mismatch")
        cgroup = Path("/sys/fs/cgroup")
        require([cgroup.stat().st_dev, cgroup.stat().st_ino] == manifest["cgroup_identity"], "delegated_root_mismatch")
        OWNED_CGROUP = Path("/")  # N's verified root is the fresh owned scope.
        result["preflight"] = proof
        # Establish N before the outer launcher evacuates its own scope root.
        # Invisible outer bwrap/launcher members cannot be moved by the user
        # manager in this PID namespace. Keep the namespace and mount root here;
        # moving before unshare would instead root N at the supervisor leaf.
        result["controller_setup_phase"] = "namespace_root_check"
        require(Path("/proc/self/cgroup").read_text().strip() == "0::/", "namespace_root_not_delegated_root")
        pending = Path("/tmp/qa-results/cgroup-namespace-ready.pending")
        write_json(pending, {"identity": manifest["cgroup_identity"]})
        pending.rename(pending.with_suffix(".json"))
        deadline = time.monotonic() + 15
        ready = Path("/tmp/qa-results/cgroup-root-evacuated.json")
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        result["controller_setup_phase"] = "root_evacuation_readback"
        require(ready.exists() and json.loads(ready.read_text())["root_empty"], "delegated_root_not_evacuated")
        require(Path("/proc/self/cgroup").read_text().strip() == "0::/init.scope", "supervisor_leaf_mismatch")
        available = set((cgroup / "cgroup.controllers").read_text().split())
        result["delegated_controllers"] = sorted(available & {"memory", "pids", "cpu"})
        require({"cpu", "memory", "pids"} <= available, "required_controllers_not_delegated")
        require(not (cgroup / "cgroup.procs").read_text().strip(), "delegated_root_occupied")
        result["controller_setup_phase"] = "enable_owned_root_subtree_control"
        (cgroup / "cgroup.subtree_control").write_text("+cpu +memory +pids")
        result["controller_setup_phase"] = "subtree_control_readback"
        enabled = set((cgroup / "cgroup.subtree_control").read_text().split())
        require({"cpu", "memory", "pids"} <= enabled, "required_subtree_controllers_unavailable")
        proof["controller_setup"] = {"root_empty": True, "cpu_enabled": True, "memory_enabled": True, "pids_enabled": True,
                                     "owned_members_moved": json.loads(ready.read_text())["members_moved"]}
        result["controller_setup_phase"] = "complete"
        write_json(Path("/tmp/qa-results/setup-stage.private.json"), {"stage": "controllers_enabled"})
        require(not home.is_symlink() and home.stat().st_mode & 0o022 == 0 and home.stat().st_uid == os.getuid()
                and stat.S_IMODE(home.stat().st_mode) == manifest["home_mode"], "unsafe_copy_home")
        require(not (home / "host-cleanup").is_symlink() and stat.S_IMODE((home / "host-cleanup").stat().st_mode) == 0o700
                and not any((home / "host-cleanup").iterdir()), "quarantine_not_complete")
        require(not any((home / name).exists() or (home / name).is_symlink() for name in
                ("daemon.pid", "daemon.port", "daemon.lock", "daemon.lock.pid", "daemon.token")), "copied_endpoint_present")
        for artifact in manifest["adapter_mounts"]:
            path = Path(artifact["destination"])
            require(path.is_file() and not path.is_symlink(), "private_adapter_missing")
            require([path.stat().st_dev, path.stat().st_ino] == artifact["identity"], "private_adapter_mount_mismatch")
            with path.open("rb") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == artifact["sha256"], "private_adapter_hash_changed")
        check_paths(home, home, manifest["adapter_mounts"])
        binaries = json.loads((home / "executors.json").read_text())
        require(all(value == "/tmp/hr-source/scripts/qa/runtime_copy_stub.py" or
                    contained(Path(value).resolve(), home) for value in binaries.values()), "binary_registry_outside_copy_view")
        proof.update(copy_mount_verified=True, quarantine_verified=True, delegated_cgroup_verified=True)
        with socket.socket(socket.AF_INET) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            with socket.create_connection(listener.getsockname(), timeout=1):
                proof["private_loopback_ready"] = True
        run = Path("/run/hr-qa")
        run.mkdir(mode=0o700)
        user = Path(f"/run/user/{os.getuid()}")
        user.mkdir(parents=True, mode=0o700)
        user.chmod(0o700)
        units = run / "units"
        units.mkdir()
        (units / "default.target").write_text("[Unit]\nDescription=Private runtime-copy QA target\n")
        env = dict(os.environ, XDG_RUNTIME_DIR=str(user), DBUS_SESSION_BUS_ADDRESS=f"unix:path={user}/bus",
                   SYSTEMD_UNIT_PATH=str(units), SYSTEMD_LOG_LEVEL="warning",
                   XDG_CONFIG_HOME=str(run / "config"), XDG_CONFIG_DIRS=str(run / "no-config"),
                   XDG_DATA_HOME=str(run / "data"))
        os.environ.update(env)
        write_json(Path("/tmp/qa-results/setup-stage.private.json"), {"stage": "copy_path_validated"})
        with private_log(Path("/tmp/qa-results/private.log")) as log:
            require(not Path("/run/systemd/system").exists(), "system_manager_marker_preexists")
            proof["system_manager_endpoints_before_marker"] = system_manager_endpoints_hidden()
            status = qualification_query("system", result)
            result["system_systemctl_exit_code"] = status.returncode
            require(status.stdout.strip() == "offline", "host_system_manager_visible")
            # systemctl's not-booted measurement must precede this marker,
            # which is needed only to start our private user manager.
            Path("/run/systemd/system").mkdir(parents=True)
            bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address=unix:path={user}/bus"],
                                   stdout=log, stderr=log, env=env)
            deadline = time.monotonic() + 10
            while not (user / "bus").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            require(bus.poll() is None and (user / "bus").exists(), "private_bus_failed")
            manager = subprocess.Popen(["/usr/lib/systemd/systemd", "--user", "--unit=default.target",
                                        "--log-target=console"], stdout=log, stderr=log, env=env)
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                status = qualification_query("user", result, timeout=2)
                result["private_systemctl_exit_code"] = status.returncode
                if status.returncode == 0:
                    break
                require(manager.poll() is None, "private_manager_failed")
                time.sleep(0.1)
            require(status.returncode == 0, "private_manager_not_running")
            for suffix in ("bus", "systemd/private"):
                endpoint = str(user / suffix)
                require(socket_identity(endpoint) != manifest["sockets"][suffix], "host_manager_socket_reused")
                with socket.socket(socket.AF_UNIX) as client:
                    client.connect(endpoint)
                    import struct
                    peer = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    require(peer[0] > 0 and Path(f"/proc/{peer[0]}").exists(), "manager_peer_not_private")
            proof["system_manager_endpoints_after_user_manager"] = system_manager_endpoints_hidden()
            proof.update(private_manager=True, private_bus=True, host_system_manager_hidden=True)
            # A writable subtree alone must not be reported as controller proof.
            result["qualification_cgroup_diagnostics"] = []
            install_cgroup_diagnostics(result["qualification_cgroup_diagnostics"])
            backend = select_backend_diagnostic(result)
            require(type(backend).__name__ == "LinuxSystemdBackend", "native_backend_unavailable")
            probe = backend.probe()
            require(probe.healthy, "native_probe_failed")
            proof["native_backend"] = type(backend).__name__
            proof["native_capabilities"] = sorted(str(key) for key in probe.capabilities)
            print(json.dumps({"preflight": proof}), flush=True)
            log_info = os.fstat(log.fileno())
            proof = dict(log=[log_info.st_dev, log_info.st_ino], phases=[], challenge=manifest['challenge'])
            for phase in ("unfinished", "recovery"):
                start = log.tell()
                manifest["scenario_phase"] = phase
                manifest["daemon_start_monotonic"] = time.monotonic()
                write_json(run / "qualified.json", manifest)
                daemon = subprocess.Popen([sys.executable, "/tmp/hr-source/scripts/qa/runtime_copy_daemon.py"],
                                          stdout=log, stderr=log, env=env)
                # Cover bounded admission, deferred validation and the smoke
                # action without changing their separate acceptance limits.
                deadline = time.monotonic() + 210
                observations = run / "observations.json"
                while daemon.poll() is None and time.monotonic() < deadline and not observations.exists():
                    time.sleep(0.2)
                require(observations.is_file(), "daemon_observations_unavailable")
                observed = json.loads(observations.read_text(), object_pairs_hook=companion.unique)
                record = dict(start=start, pid=daemon.pid, facts=observed.pop('integrity_private', None))
                proof['phases'].append(record)
                if phase == "recovery":
                    setup = result["unfinished_session_setup"]
                    result.update(observed, unfinished_session_setup=setup)
                    setup_gap = project(setup.get("max_loop_gap_seconds"), float)
                    recovery_gap = project(observed.get("max_loop_gap_seconds"), float)
                    result["max_loop_gap_seconds"] = (
                        max(setup_gap, recovery_gap) if setup_gap is not None and recovery_gap is not None else None
                    )
                    break
                result["unfinished_session_setup"] = observed
                require(confirmed(observed), "unfinished_session_setup_failed")
                manifest["unfinished_session"] = observed["unfinished_session"]
                signal_owned(daemon, "kill")
                daemon.wait(timeout=10)
                record.update(end=log.tell(), exit=daemon.returncode)
                result["copy_crash_exit_code"] = daemon.returncode
                require(daemon.returncode == -9, "copy_crash_not_sigkill")
                daemon = None
                deadline = time.monotonic() + 15
                provider = Path("/proc") / str(manifest["unfinished_session"]["stub_pid"])
                while provider.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                require(not provider.exists(), "unfinished_executor_still_present")
                observations.unlink()
            stop_owned(daemon)
            result["daemon_exit_code"] = daemon.returncode
            log.flush()
            record.update(end=log.tell(), exit=daemon.returncode)
            if (run / 'shutdown.json').exists():
                proof['final'] = companion.read_private(run / 'shutdown.json')
            write_json(Path('/tmp/qa-results/integrity.private.json'), proof)
            daemon = None
            remaining = command(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", "happyranch*"])
            result["active_private_units_before_manager_exit"] = len([line for line in remaining.stdout.splitlines()
                                                                       if " active " in line or " activating " in line])
    except Exception as exc:
        traceback.print_exc()
        result["failure"] = str(exc) if isinstance(exc, QaRefusal) else type(exc).__name__
        if isinstance(exc, OSError):
            result["failure_errno"] = exc.errno
        return 1
    finally:
        stop_owned(daemon)
        stop_owned(manager)
        stop_owned(bus)
        result["private_manager_exit_code"] = manager.returncode if manager is not None else None
        result["private_bus_exit_code"] = bus.returncode if bus is not None else None
        result["private_manager_reaped"] = manager is None or manager.poll() is not None
        result["private_bus_reaped"] = bus is None or bus.poll() is not None
        result["owned_signal_audit"] = OWNED_SIGNALS
        result["daemon_reaped"] = daemon is None or daemon.poll() is not None
        write_json(Path("/tmp/qa-results/observations.json"), report(result, local=True))
    return 0


def venue(manifest_path: Path) -> int:
    global OWNED_CGROUP
    manifest = json.loads(manifest_path.read_text())
    relative = Path("/proc/self/cgroup").read_text().strip().removeprefix("0::")
    require(relative.endswith("/" + manifest["unit"]), "not_exact_delegated_scope")
    OWNED_CGROUP = Path(relative)
    cgroup = Path("/sys/fs/cgroup") / relative.lstrip("/")
    require(cgroup.is_dir() and os.access(cgroup / "cgroup.procs", os.W_OK), "delegation_unavailable")
    manifest["cgroup"] = str(cgroup)
    manifest["cgroup_identity"] = [cgroup.stat().st_dev, cgroup.stat().st_ino]
    write_json(manifest_path, manifest)
    # Only this delegated subtree is writable. The inherited host root is RO;
    # all host homes, sockets and temporary directories are hidden first.
    # New mount destinations belong under private tmpfs, not the RO host root.
    argv = ["bwrap", "--die-with-parent", "--new-session", "--unshare-user", "--uid", str(os.getuid()),
            "--gid", str(os.getgid()), "--unshare-pid", "--unshare-cgroup", "--unshare-ipc", "--unshare-net",
            "--unshare-uts", "--ro-bind", "/", "/", "--tmpfs", "/home", "--tmpfs", "/run",
            "--tmpfs", "/tmp", "--proc", "/proc", "--dev", "/dev", "--bind", str(cgroup), "/sys/fs/cgroup",
            "--bind", manifest["copy"], manifest["live"], "--ro-bind", manifest["source"], "/tmp/hr-source",
            "--ro-bind", str(manifest_path.parent), "/tmp/qa-control", "--bind", manifest["results"], "/tmp/qa-results"]
    for path in manifest["python_roots"]:
        argv += ["--ro-bind", path, path]
    for artifact in manifest["adapter_mounts"]:
        argv += ["--ro-bind", artifact["source"], artifact["destination"]]
    argv += ["--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", manifest["user_home"],
             "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONPATH", "/tmp/hr-source",
             "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", "HAPPYRANCH_DAEMON_HOME", manifest["live"],
             "--setenv", "HAPPYRANCH_PROJECT_ROOT", "/tmp/hr-source", "--setenv", "HAPPYRANCH_DAEMON_PORT", "0",
             "--setenv", "HAPPYRANCH_DAEMON_BIND_HOST", "127.0.0.1", "--chdir", "/tmp/hr-source",
             sys.executable, "/tmp/hr-source/scripts/qa/runtime_copy.py", "_inside"]
    receipt = {"argv": argv, "bwrap_exit_code": None}
    receipt_path = Path(manifest["results"]) / "bwrap-launch.private.json"
    write_json(receipt_path, receipt)
    child = None
    try:
        child = subprocess.Popen(argv)
        ready = Path(manifest["results"]) / "cgroup-namespace-ready.json"
        deadline = time.monotonic() + 60
        while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        require(ready.exists() and child.poll() is None, "private_cgroup_namespace_not_ready")
        require(json.loads(ready.read_text())["identity"] == manifest["cgroup_identity"], "private_cgroup_identity_changed")
        # Only members of this fresh, exact delegated scope may move. Validate
        # the complete bounded set before writing any cgroup membership file.
        members = {int(value) for value in (cgroup / "cgroup.procs").read_text().split()}
        require(os.getpid() in members and 1 <= len(members) <= 16, "owned_scope_members_unavailable")
        for member in members:
            pid = member
            for _ in range(32):
                if pid == os.getpid():
                    break
                pid = int((Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[1])
                require(pid > 1, "foreign_scope_member")
            require(pid == os.getpid(), "foreign_scope_member")
        supervisor = cgroup / "init.scope"
        supervisor.mkdir()
        for member in members:
            (supervisor / "cgroup.procs").write_text(str(member))
        require(not (cgroup / "cgroup.procs").read_text().strip(), "owned_scope_root_still_occupied")
        pending = Path(manifest["results"]) / "cgroup-root-evacuated.pending"
        write_json(pending, {"root_empty": True, "members_moved": len(members)})
        pending.rename(pending.with_suffix(".json"))
        receipt["bwrap_exit_code"] = child.wait(timeout=420)
        return receipt["bwrap_exit_code"]
    except Exception as error:
        receipt["exception"] = type(error).__name__
        if isinstance(error, QaRefusal):
            receipt["refusal"] = str(error)
        if isinstance(error, OSError):
            receipt["failure_errno"] = error.errno
        traceback.print_exc()
        raise
    finally:
        stop_owned(child)
        receipt["bwrap_exit_code"] = child.returncode if child is not None else None
        receipt["owned_signal_audit"] = OWNED_SIGNALS
        receipt["bwrap_reaped"] = child is None or child.poll() is not None
        write_json(receipt_path, receipt)


def qa_target(path: Path) -> Path:
    """Only a direct, unaliased child of the founder's QA directory is allowed."""
    parent = Path.home().resolve() / ".happyranch-qa"
    target = path.expanduser().absolute()
    try:
        valid = target.parent == parent and parent.resolve() == parent and target.resolve() == target
    except (OSError, RuntimeError):
        valid = False
    require(valid, "target_outside_qa_root")
    return target


def target_free_bytes(target: Path) -> int:
    ancestor = target.parent
    while not ancestor.exists():
        ancestor = ancestor.parent
    filesystem = os.statvfs(ancestor)
    return min(shutil.disk_usage(ancestor).free, filesystem.f_bavail * filesystem.f_frsize)


def delete_runtime_tree(target: Path, identity: tuple[int, int], result: dict) -> None:
    """Measure then unlink through no-follow directory FDs on one filesystem."""
    qa_target(target)
    # st_dev alone cannot detect a same-filesystem bind mount. Refuse all
    # nested mounts before making any directory writable or unlinking bytes.
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = line.partition(" - ")[0].split()[4]
        mountpoint = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), mount))
        require(not contained(mountpoint, target), "runtime_tree_contains_mount")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

    def walk(descriptor: int, remove: bool) -> None:
        info = os.fstat(descriptor)
        require(info.st_dev == identity[0], "runtime_tree_crosses_filesystem")
        if not remove:
            os.fchmod(descriptor, stat.S_IMODE(info.st_mode) | stat.S_IWUSR)
        for name in os.listdir(descriptor):
            entry = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            require(entry.st_dev == identity[0], "runtime_tree_crosses_filesystem")
            if stat.S_ISDIR(entry.st_mode):
                child = os.open(name, flags, dir_fd=descriptor)
                try:
                    opened = os.fstat(child)
                    require((opened.st_dev, opened.st_ino) == (entry.st_dev, entry.st_ino),
                            "runtime_tree_identity_changed")
                    walk(child, remove)
                    current = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                    require((current.st_dev, current.st_ino) == (entry.st_dev, entry.st_ino),
                            "runtime_tree_identity_changed")
                    if remove:
                        os.rmdir(name, dir_fd=descriptor)
                finally:
                    os.close(child)
            else:
                if remove:
                    os.unlink(name, dir_fd=descriptor)

    parent = os.open(target.parent, flags)
    try:
        root = os.open(target.name, flags, dir_fd=parent)
        try:
            info = os.fstat(root)
            require((info.st_dev, info.st_ino) == identity, "runtime_tree_identity_changed")
            walk(root, False)
            size = command(["du", "-sb", "--one-file-system", "--", str(target)], timeout=120)
            value = size.stdout.split(maxsplit=1)[0] if size.stdout.strip() else ""
            require(size.returncode == 0 and re.fullmatch(r"[0-9]+", value) is not None,
                    "runtime_tree_size_unavailable")
            result["runtime_tree_bytes_before_delete"] = int(value)
            walk(root, True)
            current = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
            require((current.st_dev, current.st_ino) == identity, "runtime_tree_identity_changed")
            os.rmdir(target.name, dir_fd=parent)
        finally:
            os.close(root)
    finally:
        os.close(parent)
    require(not os.path.lexists(target), "runtime_tree_still_present")
    result["runtime_tree_deleted"] = True
    result["bytes_freed"] = result["runtime_tree_bytes_before_delete"]


def teardown_runtime_tree(target: Path, identity: tuple[int, int] | None,
                          launched: bool, retain: bool, result: dict) -> None:
    result.update(runtime_tree_deleted=False, runtime_tree_bytes_before_delete=None, bytes_freed=0,
                  retained_path=None, retained_reason=None)
    proofs = ("owned_scope_inactive", "owned_cgroup_absent", "daemon_reaped",
              "private_manager_reaped", "private_bus_reaped", "bwrap_reaped", "scope_child_reaped")
    missing = [key for key in proofs if result.get(key) is not True] if launched else []
    reason = None
    if identity is None:
        reason = "runtime_tree_not_owned"
    elif missing:
        reason = "unsafe_teardown:" + ",".join(missing)
    elif retain:
        reason = "retained_for_diagnosis"
    else:
        try:
            delete_runtime_tree(target, identity, result)
        except Exception as error:
            reason = str(error) if isinstance(error, QaRefusal) else "runtime_tree_deletion_failed"
            result.setdefault("failure", "runtime_tree_deletion_failed")
            if isinstance(error, OSError):
                result["runtime_tree_deletion_errno"] = error.errno
    if os.path.lexists(target):
        result["retained_path"] = str(target)
        result["retained_reason"] = reason
    if not result["runtime_tree_deleted"]:
        result["end_to_end"] = "FAIL"
    try:
        result["target_free_bytes_after"] = target_free_bytes(target)
    except OSError as error:
        result["target_free_bytes_after"] = None
        result["teardown_space_observation_failure"] = type(error).__name__
        result["end_to_end"] = "FAIL"


def main() -> int:
    global OWNED_CGROUP
    # Outer read-only query children belong to this invocation's launcher
    # cgroup. N separately qualifies its fresh delegated root before signals.
    OWNED_CGROUP = Path(Path("/proc/self/cgroup").read_text().strip().removeprefix("0::"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qa_task_id")
    parser.add_argument("--live-home", type=Path, default=Path.home() / ".happyranch")
    parser.add_argument("--target", type=Path, help="new direct child of ~/.happyranch-qa; default TASK-ID")
    parser.add_argument("--evidence", type=Path, help="sanitized JSON only; keep runtime trees elsewhere")
    parser.add_argument("--org", required=True, help="existing copied org for independent smoke")
    parser.add_argument("--agent", required=True, help="existing eligible built-in-executor agent")
    retention = parser.add_mutually_exclusive_group()
    retention.add_argument("--delete", action="store_true", help="delete this invocation's QA root (the default)")
    retention.add_argument("--retain-for-diagnosis", action="store_true",
                           help="keep private diagnostics under a written manager hold; reports incomplete QA")
    args = parser.parse_args()
    require(re.fullmatch(r"TASK-[0-9]+", args.qa_task_id) is not None, "invalid_qa_task_id")
    require(all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", value) is not None for value in (args.org, args.agent)),
            "invalid_smoke_identity")
    live = args.live_home.expanduser().resolve(strict=True)
    target = qa_target(args.target or Path.home() / ".happyranch-qa" / args.qa_task_id)
    require(not contained(target, live) and not contained(live, target), "target_overlaps_live")
    require(not os.path.lexists(target), "target_already_exists")
    mode = live.stat()
    require(mode.st_uid == os.getuid() and mode.st_mode & 0o022 == 0, "unsafe_live_home_mode_owner")
    require(args.evidence is None or not contained(args.evidence.resolve(), target), "evidence_inside_runtime_tree")
    if args.evidence is not None:
        evidence = args.evidence.resolve()
        args.evidence = evidence
        require(evidence.suffix == ".json", "evidence_requires_json")
        if contained(evidence, live):
            parts = evidence.relative_to(live).parts
            require("workspaces" in parts and "output" in parts and args.qa_task_id in parts
                    and parts[parts.index("output") + 1] == args.qa_task_id, "evidence_overlaps_live_state")
    source = Path(__file__).resolve().parents[2]
    # No target creation or daemon startup occurs before these read-only probes.
    before = live_snapshot(live)
    require(isinstance(before["admission"], bool), "live_admission_observation_unavailable")
    result = {"safety": "QUARANTINE-REQUIRED", "end_to_end": "NOT RUN", "quarantine_implemented": False,
              "boot_seconds": None, "admission_open_seconds": None, "max_loop_gap_seconds": None,
              "orgs_loaded": None, "orgs_held": None, "thread_reply": "NOT RUN", "task_launch": "NOT RUN"}
    result.update(runtime_tree_path=str(target), retain_for_diagnosis=args.retain_for_diagnosis,
                  delete_requested=not args.retain_for_diagnosis, target_free_bytes_before=None)
    control = target / "control"
    results = target / "results"
    unit = "hrqa-" + uuid.uuid4().hex + ".scope"
    cgroup = None
    launched = False
    root_identity = None
    parent_receipt = challenge = manifest = None
    try:
        result["phase"] = "companion"
        challenge = dict(build=companion.build(), attempt=uuid.uuid4().hex)
        try:
            parent_receipt = companion.run_companion(challenge)
        except companion.CleanupUnresolved as error:
            raise QaRefusal('integrity_companion_cleanup_unresolved') from error
        except Exception as error:
            raise QaRefusal('integrity_companion_failed') from error
        require(companion.grade_companion(parent_receipt, challenge)['status'] == 'PASS'
                and companion.build() == challenge['build'], 'integrity_companion_failed')
        result["phase"] = "capacity_preflight"
        result["target_free_bytes_before"] = target_free_bytes(target)
        result["capacity_preflight"] = capacity_preflight(live, target)
        target.mkdir(parents=True, mode=0o700)
        root_mode = target.lstat()
        root_identity = (root_mode.st_dev, root_mode.st_ino)
        target.chmod(0o700)
        control.mkdir(mode=0o700)
        results.mkdir(mode=0o700)
        write_json(results / "live-before.private.json", before)
        result["phase"] = "capture"
        result["database_backups"] = copy_tree(live, target / "capture")
        result["capture_bytes"] = capture_size(target / "capture")
        result["phase"] = "adapter_capture"
        adapter_mounts = copy_adapter_files(target / "capture", live, target / "adapter-files")
        result["external_adapter_files"] = len(adapter_mounts)
        result["phase"] = "capture_path_validation"
        check_paths(target / "capture", live, adapter_mounts)
        # The authentic capture is never mounted into the running venue.
        result["phase"] = "working_copy"
        copy_tree(target / "capture", target / "home")
        copy = target / "home"
        quarantine = target / "quarantine"
        quarantine.mkdir(mode=0o700)
        if (copy / "host-cleanup").exists():
            require(not (copy / "host-cleanup").is_symlink(), "cleanup_spool_symlink")
            (copy / "host-cleanup").rename(quarantine / "host-cleanup")
        (copy / "host-cleanup").mkdir(mode=0o700)
        for name in ("daemon.pid", "daemon.port", "daemon.lock", "daemon.lock.pid", "daemon.token"):
            if (copy / name).exists() or (copy / name).is_symlink():
                (copy / name).rename(quarantine / name)
        for path in copy.glob(".daemon.lock.pid-*"):
            path.rename(quarantine / path.name)
        result["quarantine_implemented"] = True
        # Replace provider binaries only in the disposable operational registry.
        # Custom adapter bytes/approved registrations remain authentic for load.
        binary_file = copy / "executors.json"
        require(not binary_file.is_symlink() and binary_file.stat().st_nlink == 1, "unsafe_copy_binary_registry")
        binaries = json.loads(binary_file.read_text())
        for name in ("claude", "codex", "opencode", "pi"):
            if name in binaries:
                binaries[name] = "/tmp/hr-source/scripts/qa/runtime_copy_stub.py"
        write_json(binary_file, binaries)
        registry = yaml.safe_load((copy / "runtimes.yaml").read_text())
        active = Path(registry["active"])
        active_copy = copy / active.relative_to(live)
        org_config = active_copy / "orgs" / args.org / "org" / "agents" / (args.agent + ".md")
        require(org_config.is_file(), "smoke_agent_missing")
        raw = yaml.safe_load(org_config.read_text().split("---", 2)[1])
        require(raw.get("executor", "claude") in {"claude", "codex", "opencode", "pi"}, "smoke_requires_builtin_executor")
        require(not raw.get("repos"), "smoke_requires_agent_without_repos")
        roster = integrity.configured(active_copy)
        manifest = {"challenge": challenge, "roster": roster, "live": str(live), "copy": str(copy), "source": str(source), "unit": unit,
                    "results": str(results), "host_pid": before["pid"], "org": args.org, "agent": args.agent,
                    "active_runtime": str(active), "configured_orgs": len(roster),
                    "copy_identity": [copy.stat().st_dev, copy.stat().st_ino],
                    "home_mode": stat.S_IMODE(mode.st_mode),
                    "nonce": "runtime-copy-" + uuid.uuid4().hex, "user_home": str(Path.home()),
                    "namespaces": {key: os.readlink("/proc/self/ns/" + key) for key in ("pid", "user", "cgroup", "ipc", "net", "uts")},
                    "sockets": {key: socket_identity(f"/run/user/{os.getuid()}/" + key) for key in ("bus", "systemd/private")},
                    "python_roots": sorted({sys.prefix, sys.base_prefix}), "adapter_mounts": adapter_mounts}
        manifest_path = control / "manifest.json"
        write_json(manifest_path, manifest)
        result["phase"] = "private_venue"
        launched = True
        launch = private_command(["systemd-run", "--user", "--scope", "--unit=" + unit, "--property=Delegate=cpu memory pids", "--",
                                  sys.executable, str(Path(__file__).resolve()), "_venue", str(manifest_path)],
                                 results / "launch.private.log", timeout=440, manifest_path=manifest_path)
        result["venue_exit_code"] = launch.returncode
        result["systemd_scope_exit_code"] = launch.returncode
        # Do not print raw subprocess stderr: it may include runtime log text.
        cgroup = json.loads(manifest_path.read_text()).get("cgroup")
        observations = results / "observations.json"
        if observations.exists():
            inner = report(json.loads(observations.read_text(), object_pairs_hook=companion.unique), local=True)
            # Inner observations cannot qualify the producers or prove either launcher's reap.
            for key in ("integrity_lifecycle", "scope_child_reaped", "bwrap_reaped"):
                inner.pop(key, None)
            result.update(inner)
        else:
            result["failure"] = "venue_failed_before_observations"
        result["end_to_end"] = "PASS" if (launch.returncode == 0 and result.get("thread_reply") == "PASS"
            and result.get("task_launch") == "PASS" and result.get("smoke_org_nonheld") is True
            and result.get("admission_open_seconds") is not None and result["admission_open_seconds"] <= 60
            and result.get("max_loop_gap_seconds") is not None and result["max_loop_gap_seconds"] <= 2
            and all(boot.get("orgs_loaded") == manifest["configured_orgs"]
                    and boot.get("orgs_loaded_after_validation") == manifest["configured_orgs"]
                    and boot.get("orgs_held") == 0 and boot.get("orgs_held_after_validation") == 0
                    and boot.get("admission_open_seconds") is not None and boot["admission_open_seconds"] <= 60
                    for boot in (result.get("unfinished_session_setup", {}), result))
            and result.get("unfinished_session_recovery", {}).get("outcome") == "PASS") else "FAIL"
    except Exception as exc:
        # Fixed classifications plus explicitly sanitized SQLite/space details.
        result["failure"] = str(exc) if isinstance(exc, QaRefusal) else type(exc).__name__
        if isinstance(exc, QaRefusal):
            result.update(capture_details(exc))
        elif isinstance(exc, sqlite3.Error):
            result["sqlite_error"] = sqlite_failure(exc)
        result["end_to_end"] = "FAIL"
    finally:
        try:
            bwrap_receipt = results / "bwrap-launch.private.json"
            result["bwrap_exit_code"] = json.loads(bwrap_receipt.read_text())["bwrap_exit_code"] if bwrap_receipt.exists() else None
            stage_path = results / "setup-stage.private.json"
            if stage_path.exists():
                stage = json.loads(stage_path.read_text()).get("stage")
                if stage in {"inner_entered", "controllers_enabled", "copy_path_validated"}:
                    result["last_setup_checkpoint"] = stage
            if bwrap_receipt.exists():
                receipt = json.loads(bwrap_receipt.read_text())
                if receipt.get("refusal") in {"private_cgroup_namespace_not_ready", "private_cgroup_identity_changed",
                        "owned_scope_members_unavailable", "foreign_scope_member", "owned_scope_root_still_occupied"}:
                    result["venue_refusal"] = receipt["refusal"]
                if "failure_errno" in receipt:
                    result["venue_failure_errno"] = receipt["failure_errno"]
            try:
                after = live_snapshot(live)
                if results.is_dir():
                    write_json(results / "live-after.private.json", after)
                result["live_comparison"] = compare_live(before, after)
            except Exception as error:
                result["live_comparison"] = {"failure": type(error).__name__}
            result["owned_scope_inactive"] = not launched
            result["owned_unit_absent"] = not launched
            if launched:
                try:
                    show = command(["systemctl", "--user", "show", unit, "-p", "LoadState", "-p", "ActiveState"])
                    listing = command(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", unit])
                    result["owned_unit_absent"] = listing.returncode == 0 and not listing.stdout.strip()
                    result["owned_scope_inactive"] = ("ActiveState=inactive" in show.stdout and (
                        show.returncode == 0 or "LoadState=not-found" in show.stdout))
                except Exception as error:
                    result["scope_observation_failure"] = type(error).__name__
            if cgroup is None and (control / "manifest.json").exists():
                cgroup = json.loads((control / "manifest.json").read_text()).get("cgroup")
            deadline = time.monotonic() + 2
            while cgroup is not None and Path(cgroup).exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            result["owned_cgroup_absent"] = not launched or cgroup is not None and not Path(cgroup).exists()
            result["namespace_processes_quiescent"] = bool(result["owned_scope_inactive"] and result["owned_cgroup_absent"])
            comparison = result["live_comparison"]
            if bwrap_receipt.exists():
                receipt = companion.read_private(bwrap_receipt)
                result["outer_owned_signal_audit"] = receipt.get("owned_signal_audit", [])
                result["bwrap_reaped"] = receipt.get("bwrap_reaped", False)
            scope_receipt = results / "launch.private.json"
            if scope_receipt.exists():
                receipt = companion.read_private(scope_receipt)
                result["outer_owned_signal_audit"] = result.get("outer_owned_signal_audit", []) + receipt.get("owned_signal_audit", [])
                result["scope_child_reaped"] = receipt.get("scope_child_reaped", False)
            result["no_outside_owned_scope_signal"] = bool(result.get("preflight", {}).get("delegated_cgroup_verified")
                and all(item.get("within_owned_cgroup") for item in
                        result.get("owned_signal_audit", []) + result.get("outer_owned_signal_audit", []) + OWNED_SIGNALS))
            result["launcher_owned_signal_audit"] = OWNED_SIGNALS
            if not all((comparison.get("daemon_identity_unchanged"), result["owned_scope_inactive"], result["owned_unit_absent"], result["owned_cgroup_absent"],
                        comparison.get("all_differences_attributed"), result["no_outside_owned_scope_signal"],
                        result.get("daemon_reaped"), result.get("private_manager_reaped"), result.get("private_bus_reaped"), result.get("bwrap_reaped"), result.get("scope_child_reaped"),
                        comparison.get("admission_observed"), comparison.get("admission_before") == comparison.get("admission_after"))):
                result["end_to_end"] = "FAIL"
        except Exception as error:
            result["teardown_observation_failure"] = type(error).__name__
            result["end_to_end"] = "FAIL"
        finally:
            grade = result['integrity_lifecycle'] = dict(status='FAIL', copy=False, shutdown=False,
                                                         copy_build_match=False)
            try:
                grade['companion'] = companion.grade_companion(parent_receipt, challenge)
                path = results / 'private.log'
                order = observe_integrity_lifecycle(path)
                grade.update({k: v for k, v in order.items() if k != 'status'})
                if (manifest and all(result.get(key) is True for key in (
                        'daemon_reaped', 'private_manager_reaped', 'private_bus_reaped',
                        'bwrap_reaped', 'scope_child_reaped', 'namespace_processes_quiescent'))
                        and result.get('daemon_exit_code') == 0
                        and result.get('copy_crash_exit_code') == -9):
                    proof = companion.read_private(results / 'integrity.private.json')
                    integrity.grade_copy(grade, path, proof, manifest)
                if (grade['copy'] and grade['shutdown'] and grade['companion']['status'] == 'PASS'
                        and companion.build() == challenge['build']):
                    grade['status'] = 'PASS'
            except Exception as error:
                grade['error_class'] = type(error).__name__
            if grade['status'] != 'PASS':
                result['end_to_end'] = 'FAIL'
            teardown_runtime_tree(target, root_identity, launched, args.retain_for_diagnosis, result)
        if args.evidence is not None:
            args.evidence.parent.mkdir(parents=True, exist_ok=True)
            restricted = report(result, local=True)
            # These originate only in the outer launcher and its finalizer.
            for key in ("runtime_tree_path", "retained_reason", "retained_path", "sqlite_error"):
                if key in result:
                    restricted[key] = result[key]
            write_json(args.evidence, restricted)
        print(json.dumps(report(result, local=False), indent=2, sort_keys=True), flush=True)
    return 0 if result["end_to_end"] == "PASS" else 1


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2 and sys.argv[1] == "_inside":
            try:
                raise SystemExit(inside())
            except Exception as error:
                # Namespace/mount/manager qualification can fail before the
                # inner observer exists. Export only the fixed refusal code.
                traceback.print_exc()
                write_json(Path("/tmp/qa-results/observations.json"), {
                    "failure": str(error) if isinstance(error, QaRefusal) else type(error).__name__,
                    "inner_observation": "unavailable"})
                raise SystemExit(1)
        if len(sys.argv) == 3 and sys.argv[1] == "_venue":
            raise SystemExit(venue(Path(sys.argv[2])))
        raise SystemExit(main())
    except QaRefusal as error:
        print("runtime-copy refused: " + str(error), file=sys.stderr)
        raise SystemExit(2)
