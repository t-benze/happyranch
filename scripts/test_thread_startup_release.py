"""THR-357 Fix 1: real startup sweep, synthetic persistent lifecycle evidence."""
from __future__ import annotations

from contextlib import contextmanager
import dataclasses
import inspect
import json
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import patch

from scripts.test_agent_retirement import fixture
from runtime.daemon import __main__ as entry
from runtime.daemon.lifetime_lock import LockProof
from runtime.daemon.thread_delivery_release_service import _StartupThreadReleases
from runtime.infrastructure.thread_admission import ThreadAttempt, ThreadLifecycle
from runtime.infrastructure.thread_delivery_release import (
    STARTUP_ACTION, Budget, PreviewRequest, ReleaseCommand, ReleaseReader, ReleaseUnavailable,
    Selection, digest, delivery_view, native_read, preview,
)
from runtime.models import ThreadMessageKind, ThreadRecord
from runtime.orchestrator.team_move import DeferredTeamMove

PROVEN = LockProof(True, False, "earlier_lock_holders_excluded", None)


class HostCleanupObservationTests(unittest.TestCase):
    """#1944 C01/C04/C02-format; native I/O only is synthetic."""

    @contextmanager
    def native(self, *, terminal_at: float = 0.0, active: str = "active",
               error: str = "", stderr: str = "") -> Any:
        from runtime.platform.linux_systemd import LinuxSystemdBackend, _LaunchState
        from runtime.platform.process_census import LinuxProcReader
        from runtime.platform.session_backend import RunningHandle

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            cg = root/"slice"/"happyranch-session-test.scope"
            cg.mkdir(parents=True)
            (cg/"cgroup.procs").write_text("")
            (cg/"cgroup.events").write_text("populated 0\nfrozen 0\n")
            (root/"proc").mkdir()
            clock, calls = [0.0], []
            unit = cg.name
            native = SimpleNamespace(root=root, cg=cg, clock=clock, calls=calls,
                generation="a"*32, group="/slice/"+unit, terminal_at=terminal_at,
                active=active, error=error, stderr=stderr, processes={}, stop_delays=[])

            def command(argv: list[str], **kwargs: Any) -> Any:
                calls.append((clock[0], tuple(argv), kwargs["timeout"]))
                if "show" in argv and native.error == "timeout":
                    clock[0] += kwargs["timeout"]
                    raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output="inactive")
                if "stop" in argv and native.stop_delays:
                    delay = native.stop_delays.pop(0)
                    clock[0] += min(delay, kwargs["timeout"])
                    if delay >= kwargs["timeout"]:
                        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
                else:
                    clock[0] += min(0.005, kwargs["timeout"])
                state = native.active if clock[0] < native.terminal_at else "inactive"
                absent = native.error == "absent"
                out = ("LoadState=" + ("not-found" if absent else "loaded")
                    + "\nActiveState=" + state + "\nSubState="
                    + ("dead" if state == "inactive" else "stop-sigterm" if state == "deactivating" else "running")
                    + "\nInvocationID=" + ("" if absent else native.generation)
                    + "\nControlGroup=" + ("" if absent else native.group) + "\n")
                return SimpleNamespace(returncode=1 if native.error == "error" else 0,
                    stdout=out if "show" in argv else state+"\n" if "is-active" in argv else "", stderr=native.stderr)

            reader = LinuxProcReader(root/"proc")
            native.backend = LinuxSystemdBackend(cgroup_root=root, monotonic=lambda: clock[0],
                sleep=lambda delay: clock.__setitem__(0, clock[0]+delay), proc_reader=reader)
            native.backend._launched[unit] = _LaunchState(unit, native.group, 123, 0.0)
            native.backend._launched[unit].invocation_id = "a"*32
            native.running = RunningHandle(native.backend.name, unit, "synthetic", 123, "1")
            with patch("runtime.platform.linux_systemd.subprocess.run", side_effect=command), patch.object(
                reader, "read_process", side_effect=lambda pid: native.processes.get(pid)
            ), patch.object(native.backend, "_boot_id", return_value="12345678-1234-1234-1234-123456789abc", create=True):
                yield native

    def target(self, native: Any) -> Any:
        from runtime.platform.process_census import ProcessObservation
        native.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
        try:
            with patch.object(native.backend, "_proc_cgroup", return_value=native.group):
                return native.backend.cleanup_target(native.running)
        finally:
            native.processes.pop(123, None)

    def finish(self, native: Any) -> Any:
        return native.backend.finish(native.running, "cancelled", 1.0)

    def budgets(self, native: Any) -> None:
        for at, argv, timeout in native.calls:
            self.assertIn(native.running.token, argv)
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, (1.0 if at < 1.0 else 2.0)-at+1e-9)
        self.assertLessEqual(native.clock[0], 2.0+1e-9)

    def test_empty_active_waits_for_terminal_unit(self) -> None:
        from runtime.platform.session_backend import CleanupStatus
        with self.native(terminal_at=0.20) as native:
            receipt = self.finish(native)
            self.assertEqual(receipt.cleanup_status, CleanupStatus.CLEAN)
            self.assertTrue(receipt.quiescent)
            self.assertGreaterEqual(native.clock[0], 0.20)
            self.assertLessEqual(native.clock[0], 0.25)
            self.assertFalse(any("kill" in argv for _, argv, _ in native.calls))
            self.budgets(native)

    def test_deactivating_empty_continues_through_kill_budget(self) -> None:
        from runtime.platform.session_backend import CleanupStatus
        for stop_consumes_term in (False, True):
            with self.subTest(stop_consumes_term=stop_consumes_term), self.native(
                terminal_at=1.20, active="deactivating"
            ) as native:
                if stop_consumes_term: native.stop_delays = [2.0]
                receipt = self.finish(native)
                self.assertEqual(receipt.cleanup_status, CleanupStatus.KILL)
                self.assertTrue(receipt.quiescent)
                self.assertGreaterEqual(native.clock[0], 1.20)
                self.assertLessEqual(native.clock[0], 1.25)
                kills = [(at, argv) for at, argv, _ in native.calls if "kill" in argv]
                self.assertEqual(len(kills), 1)
                self.assertGreaterEqual(kills[0][0], 1.0)
                self.assertIn("--kill-who=all", kills[0][1])
                self.budgets(native)

    def test_reason_matrix_published_summary_and_logs(self) -> None:
        from runtime.daemon.host_session_store import HostSessionStore
        from runtime.platform.process_census import ProcessObservation
        cases = (("terminal", "empty", "none", "ok"),
                 ("active", "empty", "unit_active", "ok"),
                 ("deactivating", "empty", "unit_active", "ok"),
                 ("error", "empty", "unit_active", "error"),
                 ("timeout", "unreadable", "members_unreadable,unit_active", "timeout"),
                 ("missing", "unreadable", "members_unreadable", "ok"),
                 ("malformed", "unreadable", "members_unreadable", "ok"),
                 ("unresolved", "unreadable", "members_unreadable", "ok"),
                 ("child", "present", "members_present", "ok"))
        for case, membership, reasons, result in cases:
            with self.subTest(case=case), self.native(
                terminal_at=10.0 if case in ("active", "deactivating") else 0.0,
                active=case if case == "deactivating" else "active",
                error=case if case in ("error", "timeout") else "",
                stderr="PRIVATE diagnostic inactive/failed") as native:
                if case == "missing":
                    (native.cg/"cgroup.procs").unlink()
                if case in ("malformed", "unresolved"):
                    (native.cg/"cgroup.procs").write_text("broken" if case == "malformed" else "456")
                if case == "child":
                    child = native.cg/"nested"
                    child.mkdir()
                    (child/"cgroup.procs").write_text("456")
                    native.processes[456] = ProcessObservation(456, 123, 123, "22", state="S")
                if case == "terminal":
                    receipt = self.finish(native)
                else:
                    with self.assertLogs("runtime.platform.linux_systemd", level="WARNING") as logs:
                        receipt = self.finish(native)
                    self.assertIn("reasons="+reasons, logs.output[0])
                    self.assertNotIn("PRIVATE", "".join(logs.output))
                store = HostSessionStore()
                store.publish(receipt)
                summary = store.snapshot()["recent"][0]
                self.assertEqual(summary["terminal_reason"], "cancelled")
                self.assertEqual(summary["quiescent"], case == "terminal")
                self.assertEqual(summary["cleanup_status"], "clean" if case == "terminal" else "incomplete")
                events = summary["enforcement_events"]
                self.assertEqual(len(events), 3)
                self.assertEqual(events[0], "cleanup_reason:"+reasons)
                self.assertTrue(events[1].endswith("/"+result), events)
                self.assertIn("cleanup_members:"+membership+"/", events[2])
                self.assertNotIn("PRIVATE", json.dumps(summary))
                self.assertEqual(receipt.cleanup_observation.membership, membership)
                self.budgets(native)

    def test_exact_target_identity_and_census_negatives(self) -> None:
        from runtime.platform.process_census import ProcessObservation
        for case in ("terminal", "generation", "boot", "group", "inode", "parent",
                     "live_original", "reused_member", "no_identity", "zombie", "unreadable",
                     "symlink", "bound_absent", "unbound_present", "unbound_absent", "budget",
                     "many_groups", "many_pids", "many_bytes", "process_unreadable", "root", "reused_outside", "populated"):
            with self.subTest(case=case), self.native(terminal_at=10.0) as native:
                target = self.target(native)
                native.terminal_at = 0.0
                if case == "generation": native.generation = "b"*32
                if case == "group": native.group = "/other/"+native.running.token
                if case == "boot": target = target.model_copy(update={"boot_id": "00000000-0000-0000-0000-000000000000"})
                if case == "inode": target = target.model_copy(update={"cgroup_inode": target.cgroup_inode+1})
                if case == "parent": target = target.model_copy(update={"parent_inode": target.parent_inode+1})
                if case == "root": target = target.model_copy(update={"root_inode": target.root_inode+1})
                if case in ("live_original", "zombie"):
                    native.processes[123] = ProcessObservation(123, 1, 123, "1", state="Z" if case == "zombie" else "S")
                if case in ("reused_member", "no_identity"):
                    (native.cg/"cgroup.procs").write_text("123")
                    native.processes[123] = ProcessObservation(123, 1, 123,
                        "2" if case == "reused_member" else None, state="S")
                if case == "reused_outside":
                    native.processes[123] = ProcessObservation(123, 1, 123, "2", state="S")
                if case == "unreadable": (native.cg/"cgroup.procs").unlink()
                if case == "populated": (native.cg/"cgroup.events").write_text("populated 1\n")
                if case == "many_groups":
                    for index in range(256):
                        child = native.cg/str(index)
                        child.mkdir()
                        (child/"cgroup.procs").write_text("")
                if case == "many_pids":
                    (native.cg/"cgroup.procs").write_text("456\n"*4097)
                    native.processes[456] = ProcessObservation(456, 1, 123, "22", state="Z")
                if case == "many_bytes": (native.cg/"cgroup.procs").write_bytes(b" "*1048577)
                if case == "process_unreadable": (native.root/"proc"/"123").mkdir()
                if case == "symlink":
                    (native.cg/"cgroup.procs").unlink()
                    (native.root/"empty").write_text("")
                    (native.cg/"cgroup.procs").symlink_to(native.root/"empty")
                if case.startswith("unbound"):
                    target = target.model_copy(update={"invocation_id": None, "cgroup_device": None,
                        "cgroup_inode": None, "original_processes": (), "prelaunch_absent": True})
                if case.endswith("absent"):
                    shutil.rmtree(native.cg)
                    native.error = "absent"
                observation = native.backend.inspect_cleanup(target, timeout=0.0 if case == "budget" else 2.0)
                self.assertEqual(observation.quiescent, case in ("terminal", "zombie", "bound_absent", "unbound_absent", "reused_outside"))
                self.assertFalse(any("kill" in argv or "stop" in argv for _, argv, _ in native.calls))
                if case == "generation":
                    with self.assertLogs("runtime.platform.linux_systemd", level="WARNING"):
                        self.assertFalse(self.finish(native).quiescent)
                    self.assertFalse(any("kill" in argv or "stop" in argv for _, argv, _ in native.calls))
        # The production launch boundary must retain its verified generation;
        # target inspection cannot authenticate an identity invented after exit.
        from runtime.platform.session_backend import BackendLaunchError, LaunchSpec, PendingHandle
        from runtime.platform.enforcement_policy import enforcement_policy_for
        from unittest.mock import Mock
        for valid in (True, False):
            with self.subTest(launch_binding=valid), self.native(terminal_at=10.0) as native:
                native.backend._launched.clear()
                native.generation = "a"*32 if valid else ""
                policy = enforcement_policy_for("thread")
                for filename, value in (("memory.high", policy.memory_high_bytes),
                                        ("memory.max", policy.memory_max_bytes), ("pids.max", policy.tasks_max)):
                    (native.cg/filename).write_text(str(value))
                proc = SimpleNamespace(pid=123, poll=lambda: None, kill=Mock())
                with patch.object(native.backend, "_systemd_run_scope", return_value=proc), patch.object(
                    native.backend, "_proc_cgroup", return_value=native.group
                ), patch.object(native.backend._census, "start_identity", return_value="1"), patch.object(
                    native.backend, "_start_exit_capture"
                ):
                    pending = PendingHandle(native.backend.name, native.running.token, "synthetic", invocation_kind="thread")
                    if valid:
                        running = native.backend.launch(pending, LaunchSpec(("synthetic-provider",)))
                        self.assertEqual(running.token, native.running.token)
                        self.assertEqual(native.backend._launched[running.token].invocation_id, "a"*32)
                        proc.kill.assert_not_called()
                    else:
                        with self.assertRaisesRegex(BackendLaunchError, "generation"):
                            native.backend.launch(pending, LaunchSpec(("synthetic-provider",)))
                        self.assertEqual(native.backend._launched, {})
                        proc.kill.assert_called_once()

    def test_store_format_roundtrip_and_failures(self) -> None:
        import os
        from runtime.infrastructure.host_cleanup_store import (
            CleanupCause, CleanupOwner, HostCleanupError, HostCleanupRecord, HostCleanupStore,
        )
        with self.native(terminal_at=10.0) as native:
            target = self.target(native)
            unbound = target.model_copy(update={"invocation_id": None, "cgroup_device": None,
                "cgroup_inode": None, "original_processes": (), "prelaunch_absent": True})
            owner = CleanupOwner(runtime=str(native.root), org="synthetic", database=str(native.root/"org.db"),
                agent_id="worker", session_id="sess-synthetic", preparation_id="prep", attempt_id="attempt",
                thread_id="THR-synthetic", invocation_id=1)
            record = HostCleanupRecord(record_id="c"*32, generation=1, phase="armed", owner=owner, target=unbound)
            store = HostCleanupStore(native.root, native.root)
            store.publish(record)
            self.assertEqual(HostCleanupStore(native.root, native.root).read(record.record_id), record)
            bound = record.model_copy(update={"generation": 2, "phase": "bound", "target": target.model_copy(update={"prelaunch_absent": True})})
            store.publish(bound, expected=record)
            original = native.backend.inspect_cleanup(bound.target)
            unresolved = bound.model_copy(update={"generation": 3, "phase": "unresolved",
                "causes": (CleanupCause(code="cleanup_incomplete", generation=1),), "original_observation": original})
            store.publish(unresolved, expected=bound)
            native.terminal_at = 0.0
            latest = native.backend.inspect_cleanup(bound.target)
            retry = unresolved.model_copy(update={"generation": 4, "latest_observation": latest})
            store.publish(retry, expected=unresolved)
            reopened = HostCleanupStore(native.root, native.root).read(record.record_id)
            self.assertEqual(reopened.original_observation.events()[0], "cleanup_reason:unit_active")
            self.assertTrue(reopened.latest_observation.quiescent)
            self.assertEqual(reopened.causes, unresolved.causes)
            with self.assertRaises(HostCleanupError): store.publish(retry, expected=unresolved)
            with self.assertRaises(HostCleanupError): HostCleanupStore(native.root, native.cg).read(record.record_id)
            for changed in (retry.model_copy(update={"generation": 7}),
                            retry.model_copy(update={"generation": 5, "original_observation": latest}),
                            retry.model_copy(update={"generation": 5, "owner": owner.model_copy(update={"session_id": "foreign"})}),
                            retry.model_copy(update={"generation": 5, "target": bound.target.model_copy(update={"invocation_id": "b"*32})})):
                with self.assertRaises(HostCleanupError): store.publish(changed, expected=retry)
                self.assertEqual(store.read(record.record_id), retry)
            data = retry.to_bytes()
            for raw in (data.replace(b'"version":1', b'"version":1,"version":1'),
                        data.replace(b'"version":1', b'"version":true'),
                        data.replace(b'"invocation_id":1,', b'"invocation_id":true,'),
                        data.replace(b'"invocation_id":1,', b'"invocation_id":"1",'),
                        data.replace(b'"session_id":"sess-synthetic"', b'"session_id":"sess-synthetic","extra":1'),
                        data+b' '*32768, b'{',
                        data.replace(b'"session_id":"sess-synthetic"', b'"session_id":"sess-synthetic","session_id":"other"')):
                with self.subTest(raw=raw[:20]), self.assertRaises(HostCleanupError): HostCleanupRecord.parse(raw)
            # The byte budget applies to actual ASCII-escaped JSON too.
            escaped = data.replace(b'"org":"synthetic"', b'"org":"'+b'\\u0061'*6000+b'"')
            with self.assertRaises(HostCleanupError): HostCleanupRecord.parse(escaped)
            path = native.root/"host-cleanup"/(record.record_id+".json")
            for mode in (0o644, 0o666):
                path.chmod(mode)
                with self.assertRaises(HostCleanupError): store.read(record.record_id)
            path.chmod(0o600)
            alias = path.with_name("alias")
            os.link(path, alias)
            with self.assertRaises(HostCleanupError): store.read(record.record_id)
            alias.unlink()
            saved = path.read_bytes()
            path.unlink()
            path.symlink_to(native.root/"absent")
            with self.assertRaises(HostCleanupError): store.read(record.record_id)
            path.unlink()
            path.write_bytes(saved)
            path.chmod(0o600)
            # File-fsync failure preserves the pending inode and old committed
            # bytes. A fresh reader refuses the ambiguous publication.
            update = retry.model_copy(update={"generation": 5})
            with patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=OSError("synthetic fsync")):
                with self.assertRaises(HostCleanupError): store.publish(update, expected=retry)
            self.assertEqual(path.read_bytes(), saved)
            self.assertTrue(path.with_name("."+path.name+".pending").exists())
            with self.assertRaises(HostCleanupError): HostCleanupStore(native.root, native.root).read(record.record_id)
            second = record.model_copy(update={"record_id": "d"*32})
            store.publish(second)
            second_update = second.model_copy(update={"generation": 2, "phase": "unresolved",
                "causes": (CleanupCause(code="publication_failure", generation=1),)})
            real_fsync = os.fsync

            def fail_parent(fd: int) -> None:
                import stat
                if stat.S_ISDIR(os.fstat(fd).st_mode): raise OSError("synthetic parent fsync")
                real_fsync(fd)

            with patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=fail_parent):
                with self.assertRaises(HostCleanupError): store.publish(second_update, expected=second)
            self.assertEqual(HostCleanupStore(native.root, native.root).read(second.record_id), second_update)


def seed(org: Any, name: str = "THR-recovery", *, settled: bool = True, quiescent: bool = True,
         producer: bool = True, prior: bool = True, extra: bool = False) -> Any:
    db = org.db
    db.insert_thread(ThreadRecord(id=name, subject="Synthetic startup recovery"))
    db.add_thread_participant(name, "worker", added_by="founder")
    db.record_conversational_arrival(thread_id=name, speaker="founder",
        kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic reply", recipients=["worker"])
    token = db.get_reply_delivery_state(name, "worker").queued_invocation_token
    admission = db._team_move_coordinator.threads
    owner = admission.reserve(token)
    owner.claim = db.peek_conversational_reply(token)
    owner.retry_schedule("host", ())
    owner.commit()
    inv = db.get_pending_invocation(token)
    store = admission.store
    state = owner.state
    def save(value: ThreadLifecycle) -> None:
        store.save_uncommitted(inv, value)
        db._conn.commit()
    attempt = state.attempts[-1].model_copy(update={"launched": True, "settled": settled, "quiescent": quiescent})
    state = state.model_copy(update={"attempts": (attempt,), "producer_settled": producer})
    if prior:
        save(state)
    if extra:
        state = state.model_copy(update={"attempts": state.attempts + (ThreadAttempt(
            attempt_id="extra", phase="initial", boundary="host", ordinal=0, possible_launch=True),)})
    state = state.model_copy(update={"failed_cleanup": True})
    save(state)
    # Simulated process exit: durable rows survive, in-memory owners do not.
    admission.live.clear()
    admission.controls.clear()
    return inv


def snapshot(db: Any, thread: str) -> dict[str, list[tuple]]:
    return {table: [tuple(r) for r in db.execute(f"SELECT * FROM {table} WHERE {key}=? ORDER BY 1", (thread,))]
            for table, key in (("thread_invocations", "thread_id"), ("audit_log", "task_id"),
                               ("thread_reply_delivery_state", "thread_id"))}


def sweep(org: Any, captured: _StartupThreadReleases) -> list[str]:
    # The same assertion runs against the actual pre-fix startup function too.
    kwargs = {"startup_releases": captured} if "startup_releases" in inspect.signature(entry._sweep_on_startup).parameters else {}
    return entry._sweep_on_startup(org.db, SimpleNamespace(enqueue=lambda *a, **k: None), org.slug, **kwargs)


class StartupReleaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_capture_all_before_contained_org_tails(self) -> None:
        # Exercise the real entry, release owner, sweep and persisted rows. The
        # first org's bind writes genuinely new lifecycle rows into the second
        # org, so interleaved capture would incorrectly release current-boot work.
        from runtime.config import Settings
        from runtime.daemon.org_state import OrgState
        from runtime.daemon import thread_delivery_release_service as releases
        from runtime.infrastructure.database import Database
        from runtime.infrastructure.workflow_schema import initialize_complete_org_schema
        from runtime.orchestrator._paths import OrgPaths
        from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
        from scripts.mac_native.suite_repo_refresh import git_environment
        from scripts.test_preparation_startup import (
            ACTION as PREPARATION_ACTION, capture as capture_preparation,
            journal as preparation_journal,
        )

        for case in ("success", "tail_failure", "capture_unavailable", "constructor_failure"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                async with fixture(Path(scratch)/"org") as (first, client):
                    state = client._transport.app.state.daemon
                    root = first.root.parent/"beta"
                    shutil.copytree(first.root/"org", root/"org")
                    db = Database(root/"happyranch.db")
                    try:
                        initialize_complete_org_schema(db, expected_org_slug="beta", layout="J")
                        initialize_fresh_reviewer_agents(OrgPaths(root), db)
                    finally:
                        db.close()
                    second = OrgState.load(slug="beta", root=root, settings=Settings())
                    # The existing fixture closes every original state attachment.
                    state.orgs[second.slug] = second
                    originals = {org.slug: seed(org, "THR-original") for org in (first, second)}
                    before_first = snapshot(first.db, "THR-original")
                    preparations = {}
                    with git_environment(Path(scratch)):
                        for org in (first, second):
                            (org.root/"workspaces"/"worker").mkdir(parents=True, exist_ok=True)
                            # Use the preparation suite's fresh-process receipt
                            # isolation; the original owning child exits before
                            # this parent captures the real persisted journal.
                            result = subprocess.run([sys.executable, "-B", "-c", """
from pathlib import Path
import asyncio
import sys
from scripts.test_preparation_startup import seed
from runtime.config import Settings
from runtime.daemon.state import DaemonState
from runtime.runtime import RuntimeDir
root = Path(sys.argv[1])
state = DaemonState.from_runtime(RuntimeDir.load(root.parent.parent), Settings())
try:
    seed(state.orgs[root.name], Path(sys.argv[2]))
finally:
    asyncio.run(state.close_all())
""", str(org.root), str(Path(scratch)/f"preparation-{org.slug}")],
                                capture_output=True, text=True, timeout=20)
                            self.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr[-8000:])
                            preparations[org.slug] = capture_preparation(org)
                            org.orchestrator._startup_preparations = preparations[org.slug]
                    preparation_before = {org.slug: preparation_journal(org) for org in (first, second)}
                    captures, events, current = {}, [], []
                    original_capture = _StartupThreadReleases.__init__
                    original_bind = OrgState.bind_authority_v2_owner
                    original_sweep = entry._sweep_on_startup
                    failure = OSError("PRIVATE original startup failure")

                    def capture(owner: Any, db: Any, slug: str, proof: Any) -> None:
                        events.append((slug, "capture"))
                        self.assertIs(proof, PROVEN)
                        self.assertEqual(db._conn.execute("PRAGMA busy_timeout").fetchone()[0], 0)
                        if slug == first.slug and case == "constructor_failure":
                            raise failure
                        if slug == first.slug and case == "capture_unavailable":
                            with self.assertLogs("happyranch.daemon", level="WARNING") as logs, patch.object(
                                releases, "native_read", side_effect=OSError("synthetic capture read unavailable")
                            ):
                                original_capture(owner, db, slug, proof)
                            self.assertTrue(any("capture_unavailable" in line for line in logs.output))
                            self.assertEqual(owner.records, ())
                        else:
                            original_capture(owner, db, slug, proof)
                        captures[slug] = owner

                    def bind(org: Any) -> None:
                        events.append((org.slug, "bind"))
                        if org is first:
                            current.append(seed(second, "THR-current-boot"))
                            if case == "tail_failure":
                                raise failure
                        original_bind(org)

                    def observed_sweep(db: Any, queue: Any, slug: str, orchestrator: Any,
                                       *, startup_releases: Any = None,
                                       startup_preparations: Any = None) -> list[str]:
                        events.append((slug, "sweep"))
                        self.assertIs(startup_releases, captures[slug])
                        if startup_preparations is not None:
                            self.assertIs(startup_preparations, preparations[slug])
                        tokens = original_sweep(db, queue, slug, orchestrator,
                                                startup_releases=startup_releases,
                                                startup_preparations=startup_preparations)
                        self.assertTrue(startup_releases.used)
                        return tokens

                    with patch.object(_StartupThreadReleases, "__init__", capture), patch.object(
                        OrgState, "bind_authority_v2_owner", bind
                    ), patch.object(entry, "_sweep_on_startup", side_effect=observed_sweep):
                        try:
                            entry._initialize_runnable_startup(state, lock_proof=PROVEN)
                        except Exception as exc:
                            self.fail(f"{case}: startup aborted instead of containing the org: {exc!r}")

                    self.assertIn((second.slug, "sweep"), events)
                    for org in (first, second):
                        held = org is first and case in ("tail_failure", "constructor_failure")
                        entries = preparation_journal(org)
                        closed = org.db.execute(
                            "SELECT COUNT(*) FROM audit_log WHERE action=? AND task_id=?",
                            (PREPARATION_ACTION, "TASK-stuck"),
                        ).fetchone()[0]
                        if held:
                            self.assertEqual(entries, preparation_before[org.slug])
                            self.assertEqual(closed, 0)
                            self.assertFalse(preparations[org.slug].used)
                        else:
                            self.assertEqual(entries, [], "healthy startup must close captured preparation")
                            self.assertEqual(closed, 1)
                            self.assertTrue(preparations[org.slug].used)
                    self.assertTrue(captures[second.slug].used)
                    self.assertEqual(second.db.execute(
                        "SELECT COUNT(*) FROM audit_log WHERE action=? AND task_id=?",
                        (STARTUP_ACTION, "THR-original")
                    ).fetchone()[0], 1)
                    replacement = second.db.get_reply_delivery_state("THR-original", "worker")
                    self.assertIsNone(replacement.running_invocation_token)
                    self.assertIn(replacement.queued_invocation_token, second._startup_recovered_thread_tokens)
                    if current:
                        self.assertEqual(second.db.get_reply_delivery_state(
                            "THR-current-boot", "worker"
                        ).running_invocation_token, current[0].invocation_token)
                        self.assertEqual(second.db.execute(
                            "SELECT COUNT(*) FROM audit_log WHERE action=? AND task_id=?",
                            (STARTUP_ACTION, "THR-current-boot")
                        ).fetchone()[0], 0)
                    self.assertEqual(events[:2], [(first.slug, "capture"), (second.slug, "capture")])
                    self.assertEqual([row["id"] for row in captures[second.slug].records], [originals[second.slug].id])
                    if case in ("tail_failure", "constructor_failure"):
                        self.assertIs(state._startup_held_orgs[first.slug], first)
                        self.assertNotIn(first.slug, state.orgs_snapshot())
                        self.assertTrue(first._runner_admission_closed and first._startup_publication_held)
                        self.assertIs(first._startup_authority_error, failure)
                        self.assertEqual(state.broken_orgs[first.slug], "org_filesystem_unavailable")
                        self.assertTrue(state.profile_coordinator._startup_unknown)
                        self.assertNotIn((first.slug, "sweep"), events)
                        if case == "constructor_failure":
                            self.assertNotIn((first.slug, "bind"), events)
                        self.assertEqual(snapshot(first.db, "THR-original"), before_first)
                        # A4 still conservatively holds the unknown profile scope
                        # AFTER the independent second tail has made progress.
                        self.assertIs(state._startup_held_orgs[second.slug], second)
                        self.assertEqual(state.broken_orgs[second.slug], "profile_consumer_changed")
                        self.assertEqual(second.db._conn.execute("PRAGMA busy_timeout").fetchone()[0], 0)
                    else:
                        self.assertFalse(state.broken_orgs)
                        self.assertIs(state.orgs_snapshot()[second.slug], second)
                        self.assertEqual(second.db._conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
                        self.assertIs(state.orgs_snapshot()[first.slug], first)
                        self.assertTrue(captures[first.slug].used)
                        if case == "capture_unavailable":
                            self.assertEqual(snapshot(first.db, "THR-original"), before_first)
                        else:
                            self.assertEqual(first.db.execute(
                                "SELECT COUNT(*) FROM audit_log WHERE action=?", (STARTUP_ACTION,)
                            ).fetchone()[0], 1)

    async def test_released_history_growth_is_thread_local(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            async with fixture(Path(scratch)/"org") as (org, _):
                released = []
                for n in range(3):
                    inv = seed(org, "THR-grown-" + str(n))
                    sweep(org, _StartupThreadReleases(org.db, org.slug, PROVEN))
                    self.assertEqual(org.db.execute(
                        "SELECT COUNT(*) FROM audit_log WHERE action=?", (STARTUP_ACTION,)
                    ).fetchone()[0], n + 1)
                    released.append(inv)
                fresh = seed(org, "THR-next-startup")
                # Real presentation writes AFTER each release committed. This
                # matches ordinary production histories, not fabricated evidence.
                for inv in released:
                    for n in range(4000):
                        self.assertTrue(org.db.set_thread_pinned_with_audit(
                            inv.thread_id, pinned=n % 2 == 0))
                    self.assertGreaterEqual(org.db.execute(
                        "SELECT COUNT(*) FROM audit_log WHERE task_id=?", (inv.thread_id,)
                    ).fetchone()[0], 4000)
                before = {inv.id: snapshot(org.db, inv.thread_id) for inv in released}
                org.db.insert_thread(ThreadRecord(id="THR-unrelated", subject="Unrelated"))
                org.db.add_thread_participant("THR-unrelated", "worker", added_by="founder")
                with self.subTest(boundary="unrelated_arrival"):
                    org.db.record_conversational_arrival(thread_id="THR-unrelated", speaker="founder",
                        kind=ThreadMessageKind.MESSAGE, body_markdown="Still deliver", recipients=["worker"])
                    self.assertIsNotNone(org.db.get_reply_delivery_state(
                        "THR-unrelated", "worker").queued_invocation_token)
                with self.subTest(boundary="subsequent_startup"):
                    sweep(org, _StartupThreadReleases(org.db, org.slug, PROVEN))
                    self.assertEqual(org.db.execute(
                        "SELECT COUNT(*) FROM audit_log WHERE action=?", (STARTUP_ACTION,)
                    ).fetchone()[0], 4)
                    self.assertIsNone(org.db.get_reply_delivery_state(
                        fresh.thread_id, "worker").running_invocation_token)
                for inv in released:
                    with self.subTest(boundary="exhausted_retained", thread=inv.thread_id):
                        from runtime.infrastructure.thread_delivery_release import pair_permission
                        with org.db._lock:
                            view = delivery_view(org.db, inv.thread_id)
                            self.assertIsNotNone(view)  # unavailable is never absence
                            self.assertFalse(view.released(inv.id))
                            self.assertFalse(pair_permission(view, inv.thread_id, "worker"))
                        self.assertEqual(snapshot(org.db, inv.thread_id), before[inv.id])

    async def test_previous_boot_release_and_next_reply_admits(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            async with fixture(Path(scratch)/"org") as (org, _):
                inv = seed(org)
                before = snapshot(org.db, inv.thread_id)
                captured = _StartupThreadReleases(org.db, org.slug, PROVEN)
                tokens = sweep(org, captured)
                current = org.db.get_reply_delivery_state(inv.thread_id, "worker")
                self.assertIsNone(current.running_invocation_token)
                self.assertIn(current.queued_invocation_token, tokens)
                release = org.db.execute("SELECT agent,payload FROM audit_log WHERE action=?", (STARTUP_ACTION,)).fetchall()
                self.assertEqual(len(release), 1)
                self.assertEqual(release[0]["agent"], "daemon")
                self.assertEqual(json.loads(release[0]["payload"])["principal"], "daemon")
                after = snapshot(org.db, inv.thread_id)
                self.assertEqual(after["audit_log"][:len(before["audit_log"])], before["audit_log"])
                raw = org.db._team_move_coordinator.threads.store.read_uncommitted(inv)
                self.assertTrue(raw.failed_cleanup and raw.unknown)
                with org.db._lock:
                    self.assertTrue(delivery_view(org.db, inv.thread_id).released(inv.id))
                owner = org.db._team_move_coordinator.threads.reserve(current.queued_invocation_token)
                self.assertIsNotNone(owner)
                owner.claim = org.db.peek_conversational_reply(current.queued_invocation_token)
                owner.retry_schedule("host", ())
                self.assertTrue(owner.commit())
                # No provider/process was launched; retain honest attempt state.
                owner.terminal(None)
                owner.finish(deferred=False, failed=False)
                original_count = org.db.execute("SELECT COUNT(*) FROM audit_log WHERE action=?", (STARTUP_ACTION,)).fetchone()[0]
                captured.run()
                self.assertEqual(original_count, org.db.execute("SELECT COUNT(*) FROM audit_log WHERE action=?", (STARTUP_ACTION,)).fetchone()[0])

    async def test_not_proof_cases_remain_byte_exact(self) -> None:
        cases = {
            "lock_unproven": ({}, dataclasses.replace(PROVEN, proven=False)),
            "transition_missing_pid": ({}, LockProof(False, True, "previous_pid_missing_or_invalid", None)),
            "transition_unclear_pid": ({}, LockProof(False, True, "previous_pid_probe_ambiguous", 123456)),
            "attempt_not_quiescent": ({"quiescent": False}, PROVEN),
            "attempt_not_settled": ({"settled": False, "quiescent": False}, PROVEN),
            "producer_not_settled": ({"producer": False}, PROVEN),
            "no_matching_prior": ({"prior": False}, PROVEN),
            "extra_uncertainty": ({"extra": True}, PROVEN),
        }
        for label, (options, proof) in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as scratch:
                async with fixture(Path(scratch)/"org") as (org, _):
                    inv = seed(org, **options)
                    captured = _StartupThreadReleases(org.db, org.slug, proof)
                    before = snapshot(org.db, inv.thread_id)
                    self.assertEqual(sweep(org, captured), [])
                    self.assertEqual(snapshot(org.db, inv.thread_id), before)

    async def test_current_boot_and_contradictory_evidence_stay_stuck(self) -> None:
        for case in ("new_invocation", "native_changed", "malformed_history", "late_history", "other_owner"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                async with fixture(Path(scratch)/"org") as (org, _):
                    if case == "new_invocation":
                        captured = _StartupThreadReleases(org.db, org.slug, PROVEN)
                        inv = seed(org)
                    else:
                        inv = seed(org)
                        captured = _StartupThreadReleases(org.db, org.slug, PROVEN)
                        if case == "native_changed":
                            org.db.execute("UPDATE thread_invocations SET session_id='contradiction' WHERE id=?", (inv.id,))
                        elif case == "malformed_history":
                            org.db.insert_audit_log_uncommitted(inv.thread_id, "worker", "thread_move_lifecycle", {"broken": True})
                        elif case == "late_history":
                            state = org.db._team_move_coordinator.threads.store.read_uncommitted(inv)
                            org.db.insert_audit_log_uncommitted(inv.thread_id, "worker", "thread_move_lifecycle", state.model_dump(mode="json"))
                        else:
                            token = org.db._mint_reply_invocation_uncommitted(inv.thread_id, "worker", 1)
                            other = org.db.get_pending_invocation(token)
                            state = ThreadLifecycle(org_slug=org.slug, invocation_id=other.id,
                                thread_id=inv.thread_id, agent_id="worker", session_id="sess-other",
                                preparation_id="prep-other", retry_initialized=False)
                            org.db._team_move_coordinator.threads.store.save_uncommitted(other, state)
                        org.db._conn.commit()
                    before = snapshot(org.db, inv.thread_id)
                    try:
                        tokens = sweep(org, captured)
                        self.assertEqual(tokens, [])
                    except (ValueError, DeferredTeamMove, ReleaseUnavailable):
                        # Existing strict recovery can refuse the entire startup
                        # on malformed input; it must not partially release it.
                        pass
                    self.assertEqual(snapshot(org.db, inv.thread_id), before)

    async def test_mid_release_failure_rolls_back_without_retry(self) -> None:
        for case in ("after_replacement", "timeout", "reader_error"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                async with fixture(Path(scratch)/"org") as (org, _):
                    inv = seed(org)
                    captured = _StartupThreadReleases(org.db, org.slug, PROVEN)
                    before = snapshot(org.db, inv.thread_id)
                    method = org.db._insert_thread_release_audit_uncommitted
                    def insert(*args: Any, **kwargs: Any) -> Any:
                        if args[3] == STARTUP_ACTION:
                            raise OSError("synthetic failure after replacement CAS/wake")
                        return method(*args, **kwargs)
                    if case == "after_replacement":
                        context = patch.object(org.db, "_insert_thread_release_audit_uncommitted", side_effect=insert)
                    elif case == "timeout":
                        context = patch("runtime.daemon.thread_delivery_release_service.Budget", side_effect=lambda: Budget(deadline=0))
                    else:
                        context = patch("runtime.infrastructure.thread_delivery_release.ReleaseReader.thread", side_effect=ValueError("synthetic reader"))
                    with context:
                        try:
                            sweep(org, captured)
                        except (ReleaseUnavailable, ValueError):
                            pass
                    self.assertEqual(snapshot(org.db, inv.thread_id), before)
                    self.assertFalse(org.db._conn.in_transaction)
                    captured.run()  # same boot never retries after failure
                    self.assertEqual(snapshot(org.db, inv.thread_id), before)

    async def test_human_replacement_default_and_serving_guard_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            async with fixture(Path(scratch)/"org") as (org, _):
                inv = seed(org)
                before = snapshot(org.db, inv.thread_id)
                with self.assertRaisesRegex(ReleaseUnavailable, "serving_owner_unavailable"):
                    org.db.release_exact_thread_delivery('{}')
                self.assertEqual(snapshot(org.db, inv.thread_id), before)
                # Exercise the changed shared leaf through its real human
                # default, without impersonating serving/founder authority.
                state = org.db._team_move_coordinator.threads.store.read_uncommitted(inv)
                selection = Selection(org_slug=org.slug, thread_id=inv.thread_id,
                    invocation_id=inv.id, agent_id=inv.agent_name, session_id=inv.session_id,
                    preparation_id=state.preparation_id, token_digest=digest(inv.invocation_token.encode()))
                with native_read(org.db, Budget()) as reader:
                    reader.execute("BEGIN IMMEDIATE").close()
                    try:
                        view = ReleaseReader(reader, org.slug)
                        view.inventory()
                        result = preview(view, PreviewRequest(version=1, operation_key="human-default",
                            mode="human_risk_override", selection=selection))
                        cmd = ReleaseCommand(**result["inputs"], confirmation={"confirmed": True,
                            "preview_digest": result["preview_digest"], "accepted_risks": tuple(result["accepted_risks"])})
                        evidence = view.thread(inv.thread_id)
                        original = next(row for row in evidence.invocations if row["id"] == inv.id)
                        replacement, wake_id, _ = org.db._replace_exact_running_reply_uncommitted(
                            reader, original, evidence, cmd, "2026-11-17T00:00:00+00:00")
                        source = reader.one("thread_invocations", "id=?", (inv.id,), "id")
                        wake = reader.one("audit_log", "id=?", (wake_id,), "id")
                        self.assertEqual(source["decline_reason"], "human_delivery_release")
                        self.assertEqual(json.loads(wake["payload"])["kind"], "human_delivery_release")
                        self.assertEqual(org.db.get_reply_delivery_state(inv.thread_id, inv.agent_name).queued_invocation_token,
                                         replacement["invocation_token"])
                    finally:
                        org.db._conn.rollback()
                self.assertEqual(snapshot(org.db, inv.thread_id), before)


if __name__ == "__main__":
    unittest.main()
