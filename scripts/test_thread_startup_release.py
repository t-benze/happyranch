"""THR-357 Fix 1: real startup sweep, synthetic persistent lifecycle evidence."""
from __future__ import annotations

from contextlib import ExitStack, asynccontextmanager, contextmanager, nullcontext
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
from unittest.mock import call, patch

from scripts.test_agent_retirement import fixture
from runtime.daemon import __main__ as entry
from runtime.daemon.lifetime_lock import LockProof
from runtime.daemon.thread_delivery_release_service import _StartupThreadReleases
from runtime.infrastructure.thread_admission import ThreadAttempt, ThreadLifecycle
from runtime.infrastructure.thread_delivery_release import (
    STARTUP_ACTION, Budget, PreviewRequest, ReleaseCommand, ReleaseReader, ReleaseUnavailable,
    Selection, digest, delivery_view, native_read, preview,
)
from runtime.models import ThreadMessageKind, ThreadRecord, ThreadInvocationStatus
from runtime.orchestrator.team_move import DeferredTeamMove

PROVEN = LockProof(True, False, "earlier_lock_holders_excluded", None)


class ProbeSliceCleanupTests(unittest.TestCase):
    """Probe cleanup observes the systemctl boundary without native I/O."""

    def test_cleanup_stops_only_probe_chain(self) -> None:
        from runtime.platform.linux_systemd import LinuxSystemdBackend

        leaf = "happyranch-probe-123-abcd.slice"
        parent = "happyranch-probe-123.slice"
        root = "happyranch-probe.slice"
        chain = [leaf, parent, root]
        cases = (
            ("default", {}, leaf, chain),
            ("custom", {"slice_name": "happyranch-qa.slice"}, leaf, chain),
            ("unrelated", {"slice_name": "unrelated.slice"}, leaf, chain),
            ("non_probe", {}, "unrelated.slice", []),
            ("shared_parent", {}, "happyranch.slice", []),
            ("prefix_lookalike", {}, "happyranch-probes-123-abcd.slice", []),
            ("wrong_suffix", {}, "happyranch-probe-123-abcd.scope", []),
            ("probe_root", {"slice_name": "unrelated.slice"}, root, [root]),
            ("probe_parent", {"slice_name": "happyranch-qa.slice"}, parent, [parent, root]),
            ("own_leaf", {"slice_name": leaf}, leaf, []),
            ("own_parent", {"slice_name": parent}, leaf, [leaf]),
            ("own_root", {"slice_name": root}, leaf, [leaf, parent]),
            ("configured_under_root", {"slice_name": "happyranch-probe-live.slice"},
             leaf, [leaf, parent]),
            ("configured_under_parent", {"slice_name": "happyranch-probe-123-live.slice"},
             leaf, [leaf]),
            ("configured_under_leaf", {"slice_name": "happyranch-probe-123-abcd-live.slice"},
             leaf, []),
            ("configured_part_lookalike", {"slice_name": "happyranch-probe-12-live.slice"},
             leaf, [leaf, parent]),
        )
        for case, config, target, expected in cases:
            with self.subTest(case=case), patch(
                "runtime.platform.linux_systemd.subprocess.run",
                return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
            ) as command, patch(
                "runtime.platform.linux_systemd.subprocess.Popen",
                side_effect=AssertionError("probe cleanup must not launch a process"),
            ):
                backend = LinuxSystemdBackend(**config)
                backend._cleanup_probe_slice(target)
                self.assertEqual(command.call_args_list, [
                    call(["systemctl", "--user", "stop", unit],
                        capture_output=True, text=True, timeout=5)
                    for unit in expected
                ], f"recorded systemctl calls: {command.call_args_list!r}")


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

    def test_bound_preparation_stop(self) -> None:
        """Only pinned, still-owned members may receive TERM and then KILL."""
        import os
        import signal
        from runtime.platform.process_census import ProcessObservation
        from runtime.platform.session_backend import BackendError, CleanupIdentity

        for case in (
            "cooperative", "resistant", "residue", "late_child", "no_claim", "transfer",
            "revoke_at_send", "revoke_force", "wrong_reservation", "unarmed", "unbound",
            "boot", "parent", "root", "inode", "generation", "birth", "partial",
            "mixed", "escaped", "prior", "unknown", "overflow", "limit", "deadline",
            "slow_authority", "unsupported", "query_failure", "send_failure", "post_term_reuse",
            "post_term_generation", "lost_child", "post_term_deadline", "remembered_foreign",
            "replace_at_send",
        ):
            with self.subTest(case=case), self.native(terminal_at=100) as n, ExitStack() as stack:
                backend = n.backend
                stop = getattr(backend, "stop_preparation", None)
                self.assertIsNotNone(stop, "no guarded stop after producer loss")
                n.cg = n.cg.rename(n.cg.with_name("happyranch-session-prep-abcdef01.scope"))
                n.group = "/slice/" + n.cg.name
                state = backend._launched.pop(n.running.token)
                state.unit, state.cgroup = n.cg.name, n.group
                backend._launched[n.cg.name] = state
                n.running = dataclasses.replace(n.running, token=n.cg.name)
                target = self.target(n).model_copy(update={"prelaunch_absent": True})
                backend._launched.clear()
                n.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
                if case in ("mixed", "remembered_foreign", "late_child", "lost_child"):
                    n.processes[456] = ProcessObservation(456, 123 if case in ("late_child", "lost_child") else 1,
                                                         456, "22", state="S")

                def census() -> None:
                    (n.cg/"cgroup.procs").write_text("".join(f"{pid}\n" for pid in n.processes))
                    (n.cg/"cgroup.events").write_text(f"populated {int(bool(n.processes))}\n")
                    if not n.processes:
                        n.terminal_at = 0

                census()
                remembered = ()
                if case == "remembered_foreign":
                    remembered = (CleanupIdentity(pid=456, start_identity="22"),)
                if case == "prior":
                    remembered = (CleanupIdentity(pid=789, start_identity="3"),)
                    n.processes[789] = ProcessObservation(789, 1, 789, "3", state="S")
                if case in ("limit", "overflow"):
                    remembered = tuple(CleanupIdentity(pid=i, start_identity="4")
                                       for i in range(1000, 2023 + int(case == "overflow")))
                changes = {
                    "boot": dict(boot_id="00000000-0000-0000-0000-000000000000"),
                    "parent": dict(parent_inode=1), "root": dict(root_device=0),
                    "inode": dict(cgroup_inode=1), "unarmed": dict(prelaunch_absent=False),
                    "unbound": dict(invocation_id=None, cgroup_device=None, cgroup_inode=None,
                                    original_processes=()),
                }
                target = target.model_copy(update=changes.get(case, {}))
                if case == "partial":
                    (n.cg/"cgroup.procs").write_text("123\ninvalid\n")
                if case == "query_failure":
                    n.error = "error"
                containment = []

                def group(pid: int) -> str:
                    containment.append(pid)
                    return "/other" if case == "escaped" else n.group

                stack.enter_context(patch.object(backend, "_proc_cgroup", side_effect=group))
                real_query = backend._cleanup_unit

                def query(unit: str, deadline: float) -> Any:
                    result = real_query(unit, deadline)
                    if unit == "happyranch.slice":
                        return dataclasses.replace(result, cgroup="/slice", active="active")
                    return result

                stack.enter_context(patch.object(backend, "_cleanup_unit", side_effect=query))
                pinned, effects = {}, []

                def pin(pid: int) -> int:
                    if case == "unsupported":
                        raise OSError()
                    fd = os.open(os.devnull, os.O_RDONLY)
                    pinned[fd] = pid
                    if case == "generation":
                        n.generation = "b"*32
                    if case == "birth":
                        n.processes[pid] = dataclasses.replace(n.processes[pid], start_identity="9")
                    return fd

                def send(fd: int, sig: int) -> None:
                    pid = pinned[fd]
                    effects.append((pid, sig, n.clock[0]))
                    if case == "send_failure":
                        raise OSError()
                    if case == "post_term_reuse":
                        n.processes[pid] = dataclasses.replace(n.processes[pid], start_identity="9")
                    if case == "post_term_generation":
                        n.generation = "b"*32
                    if case == "post_term_deadline":
                        n.clock[0] = 2
                    if case == "lost_child":
                        (n.cg/"cgroup.procs").write_text("123\n")
                    if case in ("cooperative", "limit", "late_child") or (
                            sig == signal.SIGKILL and case != "residue"):
                        del n.processes[pid]
                        census()

                stack.enter_context(patch.object(os, "pidfd_open", side_effect=pin, create=True))
                stack.enter_context(patch.object(signal, "pidfd_send_signal", side_effect=send, create=True))
                stack.enter_context(patch.object(os, "kill", side_effect=AssertionError("numeric fallback")))

                def authorized() -> bool:
                    if case == "slow_authority":
                        n.clock[0] = 4
                    if case == "replace_at_send" and len(containment) >= 2:
                        n.generation = "b"*32
                    return not (case == "no_claim" or case == "revoke_at_send" and len(containment) >= 3
                                or case == "transfer" and effects
                                or case == "revoke_force" and effects and len(containment) >= 5)

                def attempt() -> Any:
                    return stop(target, reserved_unit="other" if case == "wrong_reservation" else target.unit,
                                remembered_processes=remembered, remembered_complete=case != "unknown",
                                authorized=authorized, deadline=0 if case == "deadline" else 2)

                if case in ("cooperative", "resistant", "limit", "late_child"):
                    observed = attempt()
                    self.assertTrue(observed.quiescent)
                    self.assertEqual(len(observed.survivor_checks), len(remembered) + int(case == "late_child"))
                else:
                    with self.assertRaises(BackendError):
                        attempt()
                expected = {
                    "cooperative": [123], "limit": [123], "late_child": [456, 123],
                    "resistant": [123, 123], "residue": [123, 123], "transfer": [123],
                    "revoke_force": [123], "send_failure": [123],
                    "post_term_reuse": [123], "post_term_generation": [123],
                    "post_term_deadline": [123], "lost_child": [456],
                }.get(case, [])
                self.assertEqual([pid for pid, _, _ in effects], expected)
                force = case in ("resistant", "residue")
                self.assertEqual([sig for _, sig, _ in effects],
                    [signal.SIGTERM, signal.SIGKILL] if force else [signal.SIGTERM]*len(expected))
                if force:
                    self.assertGreaterEqual(effects[1][2] - effects[0][2], .25)
                self.assertFalse(any("stop" in cmd or "kill" in cmd for _, cmd, _ in n.calls))

    def test_live_binding_retains_descendant_identity_outside_scope(self) -> None:
        from runtime.platform.process_census import ProcessObservation
        with self.native(terminal_at=0.0) as native:
            native.processes[456] = ProcessObservation(456, 1, 456, "22", state="S")
            (native.cg/"cgroup.procs").write_text("456\n")
            (native.cg/"cgroup.events").write_text("populated 1\n")
            target = self.target(native)
            (native.cg/"cgroup.procs").write_text("")
            (native.cg/"cgroup.events").write_text("populated 0\n")
            self.assertFalse(native.backend.inspect_cleanup(target).quiescent,
                "launch binding must retain authenticated descendants that escape before recovery")
            self.assertIn((456, "22"), [(p.pid, p.start_identity) for p in target.original_processes])
            @contextmanager
            def delayed_acquisition() -> Any:
                native.clock[0] += 0.75  # Bounded original capture still owns the lock.
                yield

            started = native.clock[0]
            with patch.object(native.backend, "_launched_lock", delayed_acquisition()):
                receipt = self.finish(native)
            self.assertFalse(receipt.quiescent,
                "original teardown must check every authenticated launch-bound descendant too")
            self.assertLessEqual(native.clock[0] - started, 2.0 + 1e-9,
                "launch-state transfer wait must consume the existing TERM/KILL budget")

    def test_finish_retains_descendant_seen_before_scope_empties(self) -> None:
        from runtime.platform import linux_systemd
        from runtime.platform.process_census import ProcessObservation
        with self.native(terminal_at=0.2) as native:
            native.processes[456] = ProcessObservation(456, 1, 456, "22", state="S")
            (native.cg/"cgroup.procs").write_text("456\n")
            (native.cg/"cgroup.events").write_text("populated 1\n")
            original = linux_systemd.subprocess.run.side_effect

            def command(argv: list[str], **kwargs: Any) -> Any:
                if native.clock[0] >= 0.1:
                    (native.cg/"cgroup.procs").write_text("")
                    (native.cg/"cgroup.events").write_text("populated 0\n")
                return original(argv, **kwargs)

            with patch.object(linux_systemd.subprocess, "run", side_effect=command):
                receipt = self.finish(native)
            self.assertFalse(receipt.quiescent,
                "teardown cannot forget a live identity between its own census samples")
            self.assertEqual([(p.pid, p.start_identity) for p in receipt.survivors], [(456, "22")])
            self.budgets(native)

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


class HostCleanupRecoveryTests(unittest.TestCase):
    """C05/C08/C07 org publication; original runner and SQLite own proof."""

    def test_discovery_queue(self) -> None:
        self._private_queue("posix")

    def test_discovery_arm(self) -> None:
        self._private_queue("linux")

    def test_discovery_breadth(self) -> None:
        self._private_queue("breadth")

    def _private_queue(self, case: str) -> None:
        # Sanitize before imports, including the environment inherited by
        # process-group launches. Child diagnostics contain no prompt or token.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            binary = root / "bin" / "claude"
            binary.parent.mkdir()
            binary.write_text("#!/bin/sh\nexec /bin/sleep 20\n")
            binary.chmod(0o700)
            env = dict(HOME=str(root), PATH=str(binary.parent), TMPDIR=str(root),
                       TMP=str(root), TEMP=str(root), HAPPYRANCH_CLAUDE_CLI_PATH=str(binary),
                       HAPPYRANCH_DAEMON_HOME=str(root / "private"),
                       XDG_CONFIG_HOME=str(root / "config"), XDG_DATA_HOME=str(root / "data"),
                       XDG_CACHE_HOME=str(root / "cache"))
            subprocess.run([sys.executable, "-I", "-B", "-c",
                "import sys; sys.path.insert(0,sys.argv[1]); "
                "from scripts.cleanup_queue_evidence import check; check()",
                str(Path(__file__).resolve().parents[1]), case], cwd=root, env=env, check=True)
        self.assertFalse(root.exists())

    def test_queued_reply_after_spawn_cleanup_clears(self) -> None:
        import asyncio
        import time
        from runtime.daemon import thread_breaker_scheduler as scheduler, thread_runner
        from runtime.daemon.state import DaemonState
        from runtime.daemon.thread_queue import ThreadJob
        from runtime.orchestrator.executors import ExecutorResult
        from runtime.orchestrator.host_supervisor import AdmissionRequest, AdmissionScope
        from runtime.platform.session_backend import LaunchSpec, PendingHandle

        async def tick(state: Any) -> None:
            async def end_tick(seconds: float) -> None:
                raise asyncio.CancelledError

            timer = SimpleNamespace(to_thread=asyncio.to_thread, sleep=end_tick)
            with patch.object(scheduler, "asyncio", timer), self.assertNoLogs(
                scheduler.logger, "ERROR"
            ), self.assertRaises(asyncio.CancelledError):
                await scheduler.thread_breaker_scheduler_loop(state)

        async def run(root: Path, case: str) -> None:
            predecessor = case == "abort"
            async with self.scenario(root, collected=not predecessor, hold_return=predecessor,
                                     cancel_pair=predecessor) as c:
                thread = c.inv.thread_id
                db = c.org.db
                if predecessor:
                    seq = db.get_reply_delivery_state(thread, "worker").required_through_seq
                    c.native.terminal_at = float("inf")
                else:
                    seq, _ = db.record_conversational_arrival(thread_id=thread, speaker="founder",
                        kind=ThreadMessageKind.MESSAGE, body_markdown="Next reply", recipients=["worker"])
                token = db.get_reply_delivery_state(thread, "worker").queued_invocation_token
                inv = db.get_pending_invocation(token)
                if case in ("lost", "race"):
                    # Shutdown cancels a reserved waiter before any provider work.
                    async with thread_runner._invocation_lock(c.org, thread, "worker"):
                        waiter = asyncio.create_task(thread_runner.run_invocation(org_state=c.org,
                            invocation_token=token, settings=c.state.settings, host_supervisor=c.supervisor))
                        await asyncio.sleep(0)
                        self.assertIn(inv.id, c.admission.live)
                        control = c.admission.controls[inv.id]
                        c.state._stop_runner_admission()
                        c.supervisor.shutdown()
                        waiter.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await waiter
                    with db._lock:
                        prior = c.admission.store.read_uncommitted(inv)
                    self.assertTrue(control.token.cancelled)
                    self.assertTrue(prior.producer_settled)
                    self.assertFalse(prior.unknown or prior.attempts)

                runtime, settings = c.state.runtime, c.state.settings
                await c.state.close_all()
                proof = LockProof(True, False, "earlier_lock_holders_gone", None)
                state = DaemonState.from_runtime(runtime, settings, startup_lock_proof=proof)
                try:
                    recovery = state.host_cleanup_recovery
                    recovery.monotonic = lambda: c.native.clock[0]
                    # Fresh proof can narrow discovery's host cause to this agent.
                    c.native.clock[0] = time.monotonic() + 61
                    recovery.turn()
                    request = AdmissionRequest(org="alpha", agent_id="worker", invocation_kind="thread",
                        logical_id=thread, executor_profile="synthetic")
                    residue = state.host_supervisor._residue
                    expected = AdmissionScope("host") if predecessor else AdmissionScope("agent", "alpha", "worker")
                    self.assertEqual(residue.evaluate(request).blocking_scopes, (expected,))
                    entry._initialize_runnable_startup(state, lock_proof=proof)
                    org = state.orgs["alpha"]
                    db = org.db
                    queue = org.thread_queue
                    for recovered in org._startup_recovered_thread_tokens:
                        await queue.put(ThreadJob(org.slug, recovered))
                    startup_size = queue.size
                    if case != "race" and startup_size:
                        first = await queue.get()
                        self.assertEqual(first.invocation_token, token)
                        if predecessor:
                            from runtime.orchestrator.team_move import DeferredTeamMove
                            with self.assertRaisesRegex(DeferredTeamMove, "thread_abort_predecessor_unsettled"):
                                await asyncio.wait_for(thread_runner.run_invocation(org_state=org,
                                    invocation_token=token, settings=settings, host_supervisor=state.host_supervisor), 8)
                            self.assertIsNone(db.get_pending_invocation(token).started_at)
                            with db._lock:
                                store = db._team_move_coordinator.threads.store
                                self.assertFalse(store.read_uncommitted(inv).attempts)
                                (_, closure), = store.no_launch_closures_uncommitted(inv)
                                self.assertEqual(closure.workers, ())
                        queue.release_once(first)  # Lost notification, require a fresh tick.
                    starts = []

                    def clear() -> None:
                        if predecessor:
                            c.native.terminal_at = 0.0
                        for _ in range(1 if predecessor else 2):
                            self.assertFalse(residue.evaluate(request).admit)
                            self.assertIsNone(db.get_pending_invocation(token).started_at)
                            self.assertEqual(starts, [])
                            c.native.clock[0] += 61
                            recovery.turn()
                        self.assertTrue(residue.evaluate(request).admit)
                        action = "thread_abort_predecessor_quiescent" if predecessor else "thread_spawn_failure_quiescent"
                        self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action=?", (action,)).fetchone()[0], 1)
                        if predecessor:
                            self.assertEqual(db.get_invocation_any_status(c.token).decline_reason, "founder_aborted")

                    if case != "race":
                        clear()
                        if predecessor:
                            await tick(state)
                            self.assertEqual(queue.size, 1, "no wake after abort predecessor cleared")
                        seq, arrivals = db.record_conversational_arrival(thread_id=thread, speaker="founder",
                            kind=ThreadMessageKind.MESSAGE, body_markdown="Still waiting", recipients=["worker"])
                        arrival, = arrivals
                        self.assertTrue(arrival.coalesced)
                        self.assertIsNone(arrival.invocation_token)
                    else:
                        self.assertEqual(startup_size, 1, "no new message during the hold")
                    delivery = db.get_reply_delivery_state(thread, "worker")
                    self.assertEqual((delivery.queued_invocation_token, delivery.required_through_seq), (token, seq))
                    await tick(state)
                    self.assertEqual(queue.size, 1,
                        f"queued reply unreachable (startup size={startup_size})")
                    self.assertEqual(startup_size, 1)
                    job = await queue.get()
                    self.assertEqual(job.invocation_token, token)
                    await tick(state)
                    self.assertEqual(queue.size, 0, "get must retain queue ownership")

                    def provider(**kwargs: Any) -> Any:
                        slot = db.get_reply_delivery_state(thread, "worker")
                        starts.append((slot.running_invocation_token == token, slot.running_from_seq,
                            slot.running_through_seq))
                        db.settle_conversational_reply(token=token, outcome="decline")
                        c.native.processes.clear()
                        c.native.terminal_at = 0.0
                        return ExecutorResult(success=True, duration_seconds=0.0)

                    executor = SimpleNamespace(build_launch_spec=lambda **kw: LaunchSpec(("synthetic-provider",)),
                        run=provider)
                    unit = "happyranch-session-successor.scope"
                    pending = PendingHandle(c.native.backend.name, unit, "synthetic", invocation_kind="thread")

                    def prepare_successor(*args: Any, **kwargs: Any) -> Any:
                        # The successor has its own uncreated unit even after a real predecessor launch.
                        c.native.error = "absent"
                        c.native.group = "/slice/" + unit
                        c.native.cg = c.native.root / "slice" / unit
                        return pending

                    with patch.object(c.native.backend, "prepare", side_effect=prepare_successor) as prepare, patch.object(
                        c.native.backend, "_proc_cgroup", side_effect=lambda pid: c.native.group
                    ), patch.object(
                        thread_runner, "_build_executor_for_provider", return_value=executor
                    ):
                        worker = asyncio.create_task(thread_runner.run_invocation(org_state=org,
                            invocation_token=job.invocation_token, settings=settings, host_supervisor=state.host_supervisor))
                        try:
                            if case == "race":
                                fifo = state.host_supervisor._admission
                                for _ in range(200):
                                    if fifo.queue_depth() or worker.done():
                                        break
                                    await asyncio.sleep(0.025)
                                self.assertEqual(fifo.queue_depth(), 1)
                                prepare.assert_not_called()
                                clear()
                            await asyncio.wait_for(worker, 8)
                        finally:
                            worker.cancel()
                            await asyncio.gather(worker, return_exceptions=True)
                    queue.acknowledge_once(job)
                    result = db.get_invocation_any_status(token)
                    self.assertEqual(starts, [(True, delivery.acknowledged_through_seq + 1, seq)], result.decline_reason)
                    self.assertIsNotNone(result.started_at)
                    self.assertEqual(result.status, ThreadInvocationStatus.DECLINED)
                    self.assertEqual(db.get_reply_delivery_state(thread, "worker").acknowledged_through_seq, seq)
                    with db._lock:
                        final = db._team_move_coordinator.threads.store.read_uncommitted(result)
                    self.assertEqual(len(final.attempts), 1)
                    self.assertTrue(final.attempts[0].launched and final.producer_settled)
                    await tick(state)
                    self.assertEqual(queue.size, 0)
                finally:
                    await state.close_all()

        for case in ("fresh", "lost", "race", "abort"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), case))

    def test_collected_scope_spawn_failure_retires_after_fresh_absence(self) -> None:
        import asyncio

        async def run(root: Path) -> None:
            async with self.scenario(root, collected=True) as c:
                self.assertEqual(c.inv.status, ThreadInvocationStatus.FAILED)
                self.assertIsNotNone(c.inv.consumed_at)
                self.assertTrue(c.inv.decline_reason.startswith("session spawn_failure before launch:"))
                self.assertIn("scope already collected", c.inv.decline_reason)
                self.assertIsNone(c.record.target.invocation_id)
                self.assertTrue(c.record.target.prelaunch_absent)
                self.assertFalse(c.record.prelaunch_closed)
                self.assertTrue(c.record.remembered_complete)
                self.assertTrue(c.final[1].producer_settled)
                self.assertTrue(c.final[1].attempts[-1].settled)
                self.assertEqual(c.record.owner.attempt_id, c.final[1].attempts[-1].attempt_id)

                def observe(error: str) -> Any:
                    c.native.error = error
                    c.native.clock[0] += 61
                    c.recovery.turn()
                    self.assertFalse(c.supervisor._residue.evaluate().admit)
                    self.assertEqual(c.admission.store.spawn_failure_evidence_uncommitted(c.inv), [])
                    return c.recovery.store.read(c.record.record_id).latest_observation

                self.assertTrue(observe("absent").quiescent)
                self.assertTrue(observe("absent").quiescent)
                self.assertFalse(observe("timeout").quiescent)
                self.assertTrue(observe("absent").quiescent)
                self.assertTrue(observe("absent").quiescent)
                with patch.object(c.native.backend, "_boot_id", return_value=""):
                    self.assertFalse(observe("absent").identity_matches)
                self.assertTrue(observe("absent").quiescent)
                self.assertTrue(observe("absent").quiescent)
                from runtime.platform.process_census import ProcessObservation
                c.native.cg.mkdir()
                (c.native.cg/"cgroup.procs").write_text("456\n")
                (c.native.cg/"cgroup.events").write_text("populated 1\n")
                c.native.processes[456] = ProcessObservation(456, 1, 456, "22", state="S")
                self.assertEqual(observe("").membership, "present")
                shutil.rmtree(c.native.cg)
                c.native.processes.clear()
                first, second = observe("absent"), observe("absent")
                c.native.clock[0] += 61
                c.recovery.turn()
                self.assertEqual([r for page in c.recovery.store.discover() for r in page.records], [])
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertNotIn(c.inv.id, c.admission.live)
                self.assertNotIn(c.inv.id, c.admission.controls)
                self.assertEqual(c.admission.store.cleanup_evidence_uncommitted(c.inv), [])
                (_, fact), = c.admission.store.spawn_failure_evidence_uncommitted(c.inv)
                self.assertEqual(fact.rule, "thread_spawn_failure_before_launch")
                self.assertEqual(fact.ruling, "THR-407 seq88")
                self.assertEqual(fact.owner, c.record.owner)
                self.assertEqual(fact.lifecycle_audit_id, c.final[0])
                self.assertEqual(len(fact.observations), 3)
                self.assertEqual(fact.observations[:2], (first, second))
                self.assertGreaterEqual(fact.observations[2].started_at, second.finished_at + 1)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_collected_retry_after_clean_429_retires_without_restart(self) -> None:
        import asyncio
        import sqlite3
        from contextlib import closing

        async def run(root: Path) -> None:
            async with self.scenario(root, collected=True, rate_limit_first=True) as c:
                first, retry = c.final[1].attempts
                self.assertEqual((first.ordinal, first.launched, first.settled, first.quiescent),
                                 (0, True, True, True))
                self.assertEqual((retry.ordinal, retry.launched, retry.settled, retry.quiescent),
                                 (1, False, True, False))
                self.assertEqual(c.record.owner.attempt_id, retry.attempt_id)
                self.assertEqual(c.inv.status, ThreadInvocationStatus.FAILED)
                self.assertIn("scope already collected", c.inv.decline_reason)
                path = c.recovery.store.home/"host-cleanup"/(c.record.record_id+".json")
                query = "SELECT payload FROM audit_log WHERE action='thread_spawn_failure_quiescent'"
                with closing(sqlite3.connect(c.org.db.db_path)) as reader:
                    for _ in range(2):
                        c.native.clock[0] += 61
                        c.recovery.turn()
                        self.assertTrue(path.exists())
                        self.assertTrue(c.recovery.store.read(c.record.record_id).latest_observation.quiescent)
                        self.assertFalse(c.supervisor._residue.evaluate().admit)
                        self.assertEqual(reader.execute(query).fetchall(), [])
                    c.native.clock[0] += 61
                    c.recovery.turn()
                    self.assertTrue(c.supervisor._residue.evaluate().admit,
                                    "a clean earlier launch must not strand the collected retry")
                    self.assertFalse(path.exists())
                    (payload,), = reader.execute(query).fetchall()
                    fact = json.loads(payload)
                    self.assertEqual(fact["owner"], c.record.owner.model_dump())
                    self.assertIsNone(fact["daemon_exclusion"])
                    samples = fact["observations"]
                    self.assertEqual(len(samples), 3)
                    for earlier, later in zip(samples, samples[1:]):
                        self.assertEqual(earlier["boot_id"], later["boot_id"])
                        self.assertGreaterEqual(later["started_at"], earlier["finished_at"] + 1)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_spawn_failure_requires_exact_inactive_terminal_owner(self) -> None:
        import asyncio

        async def run(root: Path) -> None:
            async with self.scenario(root, collected=True, hold_return=True) as c:
                db, admission, key = c.org.db, c.admission, c.inv.id

                def blocked(case: str = "live owner or control") -> None:
                    for _ in range(3):
                        c.native.clock[0] += 61
                        c.recovery.turn()
                    self.assertFalse(c.supervisor._residue.evaluate().admit, f"unsafe admission for {case}")
                    self.assertEqual(admission.store.spawn_failure_evidence_uncommitted(c.inv), [])
                    self.assertTrue(c.recovery.store.read(c.record.record_id).latest_observation.quiescent)

                with patch.object(c.owner, "owner_live", True):
                    blocked()
                with patch.object(c.owner.abort_control, "worker_running", True):
                    blocked()
                for field, value in (("status", "pending"), ("consumed_at", None),
                                     ("decline_reason", "founder_aborted"),
                                     ("decline_reason", "runner_crash: other"),
                                     ("decline_reason", "session spawn_failure before launch: durable cleanup binding unavailable"),
                                     ("decline_reason", c.inv.decline_reason.replace(c.record.unit, "another.scope")),
                                     ("session_id", "different-session")):
                    original = db.execute(f"SELECT {field} FROM thread_invocations WHERE id=?", (key,)).fetchone()[0]
                    db.execute(f"UPDATE thread_invocations SET {field}=? WHERE id=?", (value, key))
                    db.commit()
                    blocked(f"{field}={value}")
                    db.execute(f"UPDATE thread_invocations SET {field}=? WHERE id=?", (original, key))
                    db.commit()
                for status in ("pending", "running"):
                    db.execute("INSERT INTO thread_invocations(thread_id,agent_name,invocation_token,"
                        "triggering_seq,purpose,status,enqueued_at,session_id) SELECT thread_id,agent_name,"
                        "'synthetic-other',triggering_seq,purpose,?,enqueued_at,session_id "
                        "FROM thread_invocations WHERE id=?", (status, key))
                    db.commit()
                    blocked(status)
                    db.execute("DELETE FROM thread_invocations WHERE invocation_token='synthetic-other'")
                    db.commit()
                with patch.dict(admission.live, clear=True):
                    blocked()  # Orphaned control.
                with patch.dict(admission.live, clear=True), patch.dict(admission.controls, clear=True):
                    blocked()  # No previous-daemon exclusion in this fixture.
                c.native.clock[0] += 61
                c.recovery.turn()
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(admission.store.spawn_failure_evidence_uncommitted(c.inv)), 1)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_large_thread_history_progresses_with_full_family_and_final_binding(self) -> None:
        import asyncio

        async def run(root: Path, negative: str | None) -> None:
            async with self.scenario(root) as c:
                db, store = c.org.db, c.admission.store
                sibling = ThreadLifecycle(org_slug=c.org.slug, thread_id=c.inv.thread_id,
                    invocation_id=c.inv.id+1000, agent_id="worker", session_id="sibling-session",
                    preparation_id="sibling-preparation", retry_initialized=False)
                for _ in range(2951):
                    db.insert_audit_log_uncommitted(task_id=c.inv.thread_id, agent="worker",
                        action="thread_move_lifecycle", payload=json.loads(sibling.model_dump_json()))
                if negative == "foreign_tail":
                    db.insert_audit_log_uncommitted(task_id=c.inv.thread_id, agent="worker",
                        action="thread_move_lifecycle", payload=json.loads(sibling.model_copy(
                            update={"org_slug": "foreign"}).model_dump_json()))
                db._conn.commit()
                before = [tuple(r) for r in db.execute("SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")]
                self.assertGreater(len(before), 2951)
                if negative is None:
                    self.assertEqual(store.read_final_uncommitted(c.inv), c.final)
                try:
                    first = store.cleanup_final_uncommitted(c.inv)
                except ValueError as exc:
                    self.fail(f"valid first page must checkpoint rather than reject the family: {exc}")
                self.assertIsNone(first, "a partial family cannot authorize a final-row binding")
                if negative == "new_final":
                    # A legal appended terminal row invalidates the old closure.
                    db.insert_audit_log_uncommitted(task_id=c.inv.thread_id, agent="worker",
                        action="thread_move_lifecycle", payload=json.loads(c.final[1].model_copy(
                            update={"failed_cleanup": True}).model_dump_json()))
                    db._conn.commit()
                c.native.terminal_at = 0.0
                for _ in range(16):
                    c.native.clock[0] += 61
                    c.recovery.turn()
                    if c.supervisor._residue.evaluate().admit:
                        break
                facts = db.execute("SELECT payload FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchall()
                self.assertEqual(c.supervisor._residue.evaluate().admit, negative is None)
                self.assertEqual(len(facts), 1 if negative is None else 0)
                if facts:
                    self.assertEqual(json.loads(facts[0][0])["lifecycle_audit_id"], c.final[0])
                self.assertEqual([tuple(r) for r in db.execute(
                    "SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle' AND id<=?", (before[-1][0],))], before)

        for negative in (None, "foreign_tail", "new_final"):
            with self.subTest(negative=negative), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), negative))

    @asynccontextmanager
    async def scenario(self, root: Path, *, hold_return: bool = False, collected: bool = False,
                       cancel_pair: bool = False, rate_limit_first: bool = False, two_attempts: bool = False,
                       final_members: tuple[int, ...] = ()) -> Any:
        import asyncio
        import threading
        from runtime.daemon import thread_runner as runner
        from runtime.orchestrator.executors import ExecutorResult
        from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
        from runtime.org_secrets.keyring import OSKeyring
        from runtime.platform.enforcement_policy import enforcement_policy_for
        from runtime.platform.process_census import ProcessObservation
        from runtime.platform.session_backend import CapabilityReport, LaunchSpec, PendingHandle
        from runtime.platform import linux_systemd
        from runtime.orchestrator.thread_move import ThreadPreparation

        with HostCleanupObservationTests().native(terminal_at=0.0, error="absent") as native, patch(
            "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
        ), patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")), patch.object(
            OSKeyring, "read", return_value=b"x"*32
        ):
            async with fixture(root/"org") as (org, client):
                state = client._transport.app.state.daemon
                recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                recovery.monotonic = lambda: native.clock[0]
                recovery.store.home.chmod(0o700)
                recovery.turn()
                self.assertTrue(supervisor._residue.evaluate().admit)
                write_canonical_instruction_pair(org.root/"workspaces/worker", "Synthetic original runner.\n")
                db = org.db
                db.insert_thread(ThreadRecord(id="THR-auto", subject="Automatic exact-unit recovery"))
                db.add_thread_participant("THR-auto", "worker", added_by="founder")
                db.record_conversational_arrival(thread_id="THR-auto", speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic first", recipients=["worker"])
                token = db.get_reply_delivery_state("THR-auto", "worker").queued_invocation_token
                entered, release = threading.Event(), threading.Event()
                final_entered, final_release = threading.Event(), threading.Event()
                original_finish = ThreadPreparation.finish
                original_commit = ThreadPreparation.commit
                original_acknowledge = getattr(ThreadPreparation, "acknowledge_runner_return", None)

                def commit(owner: Any, ctx: Any = None) -> bool:
                    if two_attempts and not owner.state.attempts:
                        # Adversarial prelaunch-interruption input: use the real
                        # append/arm/settle paths before the actual contained
                        # attempt. No native launch or producer return is faked.
                        self.assertTrue(original_commit(owner, ctx))
                        from runtime.orchestrator.host_supervisor import AdmissionRequest
                        prior = PendingHandle(native.backend.name, "happyranch-session-prior.scope",
                            "synthetic", invocation_kind="thread")
                        record = recovery.arm(AdmissionRequest(org=org.slug, agent_id="worker",
                            invocation_kind="thread", logical_id="THR-auto", executor_profile="synthetic"),
                            prior, owner)
                        recovery.finished(record, None)
                        owner.terminal(None)
                        recovery.returned(record)
                    return original_commit(owner, ctx)

                def acknowledge(owner: Any) -> None:
                    self.assertNotIn(asyncio.current_task(), org._runner_tasks,
                        "org runner lifetime must exit before original-return acknowledgement")
                    original_acknowledge(owner)

                def finish(owner: Any, **kwargs: Any) -> Any:
                    result = original_finish(owner, **kwargs)
                    if hold_return:
                        final_entered.set()
                        if not final_release.wait(10):
                            raise AssertionError("original finalizer not released")
                    return result
                pending = PendingHandle(native.backend.name, native.running.token, "synthetic", invocation_kind="thread")
                collected_unit = "happyranch-session-retry.scope" if rate_limit_first else pending.token
                session_command = linux_systemd.subprocess.run.side_effect
                original_returned = recovery.returned

                def prepare(*args: Any, **kwargs: Any) -> Any:
                    if rate_limit_first and entered.is_set():
                        native.error = "absent"
                        return PendingHandle(native.backend.name, collected_unit, "synthetic", invocation_kind="thread")
                    return pending

                def returned(record: Any, **kwargs: Any) -> None:
                    original_returned(record, **kwargs)
                    if record.unit == collected_unit:
                        final_entered.set()
                        if not final_release.wait(10):
                            raise AssertionError("retry worker not released")

                def command(argv: list[str], **kwargs: Any) -> Any:
                    if collected and argv[-1] == collected_unit:
                        if "stop" in argv:
                            return SimpleNamespace(returncode=5, stderr="Unit not loaded", stdout="")
                        if "--value" in argv:
                            return SimpleNamespace(returncode=0, stderr="", stdout="")
                    if argv[-1] == "happyranch-session-prior.scope":
                        return SimpleNamespace(returncode=0, stderr="", stdout=
                            "LoadState=not-found\nActiveState=inactive\nSubState=dead\nInvocationID=\nControlGroup=\n")
                    if argv[-1] != native.backend._slice_name:
                        return session_command(argv, **kwargs)
                    return SimpleNamespace(returncode=0, stderr="", stdout=
                        "LoadState=loaded\nActiveState=active\nSubState=active\nInvocationID="+"b"*32+"\nControlGroup=/slice\n")

                def launch(*args: Any, **kwargs: Any) -> Any:
                    if collected and args[0] == collected_unit:
                        return SimpleNamespace(pid=123, poll=lambda: 1, kill=lambda: None)
                    native.cg.mkdir()
                    (native.cg/"cgroup.procs").write_text("")
                    (native.cg/"cgroup.events").write_text("populated 0\n")
                    policy = enforcement_policy_for("thread")
                    for name, value in (("memory.high", policy.memory_high_bytes),
                            ("memory.max", policy.memory_max_bytes), ("pids.max", policy.tasks_max)):
                        (native.cg/name).write_text(str(value))
                    native.error, native.terminal_at = "", native.clock[0] + 100000.0
                    native.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
                    return SimpleNamespace(pid=123, poll=lambda: None, kill=lambda: None)

                def provider(**kwargs: Any) -> Any:
                    native.processes.pop(123, None)
                    entered.set()
                    if rate_limit_first:
                        native.terminal_at = 0.0
                        return ExecutorResult(session_id=kwargs["session_id"], success=False,
                            rate_limited=True, returncode=1, duration_seconds=0.1)
                    if not release.wait(10):
                        raise AssertionError("original provider not released")
                    return ExecutorResult(success=True, duration_seconds=0.0)

                executor = SimpleNamespace(build_launch_spec=lambda **kw: LaunchSpec(("synthetic-provider",)), run=provider)
                shutil.rmtree(native.cg)
                with patch.object(native.backend, "prepare", side_effect=prepare), (
                    patch.object(recovery, "returned", returned) if rate_limit_first else nullcontext()
                ), patch.object(
                    linux_systemd.subprocess, "run", side_effect=command
                ), patch.object(native.backend, "_systemd_run_scope", side_effect=launch), patch.object(
                    native.backend, "_proc_cgroup", return_value=native.group
                ), patch.object(native.backend._census, "start_identity", return_value="1"), patch.object(
                    native.backend, "_start_exit_capture"
                ), patch.object(runner, "_build_executor_for_provider", return_value=executor), patch.object(
                    ThreadPreparation, "finish", finish
                ), patch.object(ThreadPreparation, "commit", commit
                ), (patch.object(ThreadPreparation, "acknowledge_runner_return", acknowledge)
                    if original_acknowledge is not None else nullcontext()
                ):
                    running = asyncio.create_task(runner.run_invocation(org_state=org, invocation_token=token,
                        settings=state.settings, host_supervisor=supervisor))
                    try:
                        if collected:
                            if rate_limit_first:
                                # The supervisor has handed off the retry record, but the
                                # invocation and its original worker are still pending.
                                self.assertTrue(await asyncio.to_thread(final_entered.wait, 15))
                                current = db.get_invocation_any_status(token)
                                self.assertEqual(current.status, ThreadInvocationStatus.PENDING)
                                store = db._team_move_coordinator.threads.store
                                for _ in range(3):
                                    native.clock[0] += 61
                                    recovery.turn()
                                self.assertEqual(store.spawn_failure_evidence_uncommitted(current), [])
                                self.assertFalse(running.done())
                                self.assertFalse(supervisor._residue.evaluate().admit)
                                # Break the streak before testing the post-return threshold.
                                native.error = "timeout"
                                native.clock[0] += 61
                                recovery.turn()
                                native.error = "absent"
                                final_release.set()
                            if hold_return:
                                self.assertTrue(await asyncio.to_thread(final_entered.wait, 6))
                                for _ in range(3):
                                    native.clock[0] += 61
                                    recovery.turn()
                                self.assertFalse(supervisor._residue.evaluate().admit)
                                self.assertFalse(running.done())
                                final_release.set()
                            await asyncio.wait_for(running, 6)
                            self.assertEqual(entered.is_set(), rate_limit_first)
                            admission = db._team_move_coordinator.threads
                            inv = db.get_invocation_any_status(token)
                            record, = (r for page in recovery.store.discover() for r in page.records)
                            yield SimpleNamespace(native=native, org=org, state=state, recovery=recovery, supervisor=supervisor,
                                admission=admission, owner=admission.live[inv.id], inv=inv, record=record,
                                final=admission.store.read_final_uncommitted(inv))
                            return
                        reached = await asyncio.to_thread(entered.wait, 6)
                        if not reached and running.done():
                            await running
                        self.assertTrue(reached, "shipping runner must reach contained provider")
                        admission = db._team_move_coordinator.threads
                        inv = db.get_invocation_any_status(token)
                        owner = admission.live[inv.id]
                        response = await client.post("/api/v1/orgs/alpha/threads/THR-auto/abort-replies")
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertFalse(running.done(), "abort cannot manufacture original callable return")
                        release.set()
                        if hold_return:
                            self.assertTrue(await asyncio.to_thread(final_entered.wait, 3))
                            with db._lock:
                                self.assertTrue(admission.store.read_final_uncommitted(db.get_invocation_any_status(token))[1].producer_settled)
                            if cancel_pair:
                                # A still holds the pair during its DB-only finish. Abort freed the slot for B.
                                db.record_conversational_arrival(thread_id=inv.thread_id, speaker="founder",
                                    kind=ThreadMessageKind.MESSAGE, body_markdown="Next reply", recipients=["worker"])
                                successor = db.get_reply_delivery_state(inv.thread_id, "worker").queued_invocation_token
                                waiter = asyncio.create_task(runner.run_invocation(org_state=org, invocation_token=successor,
                                    settings=state.settings, host_supervisor=supervisor))
                                await asyncio.sleep(0)
                                self.assertTrue(runner._invocation_lock(org, inv.thread_id, "worker").locked())
                                self.assertIn(db.get_pending_invocation(successor).id, admission.live)
                                state._stop_runner_admission()
                                supervisor.shutdown()
                                running.cancel()
                                waiter.cancel()
                            self.assertTrue(any(not w.returned.is_set() for w in owner._invocation_workers))
                            native.terminal_at = 0.0
                            recovery.turn()
                            self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0], 0)
                            self.assertFalse(supervisor._residue.evaluate().admit)
                            self.assertIs(admission.controls[inv.id], owner.abort_control)
                            native.terminal_at = 100000.0
                            final_release.set()
                        if cancel_pair:
                            for task in (running, waiter):
                                with self.assertRaises(asyncio.CancelledError):
                                    await asyncio.wait_for(task, 6)
                        else:
                            await asyncio.wait_for(running, 6)
                        record = next(r for page in recovery.store.discover() for r in page.records
                                      if r.target.unit == native.running.token)
                        self.assertFalse(record.original_observation.quiescent)
                        self.assertEqual(tuple(p.pid for p in record.original_observation.members), final_members)
                        self.assertFalse(supervisor._residue.evaluate().admit)
                        final = admission.store.read_final_uncommitted(db.get_invocation_any_status(token))
                        self.assertTrue(final[1].producer_settled)
                        self.assertTrue(final[1].attempts[-1].settled)
                        self.assertFalse(final[1].attempts[-1].quiescent)
                        self.assertFalse(final[1].failed_cleanup)
                        yield SimpleNamespace(native=native, org=org, state=state, recovery=recovery,
                            supervisor=supervisor, admission=admission, owner=owner, token=token, inv=inv,
                            final=final, record=record)
                    finally:
                        release.set()
                        final_release.set()
                        await asyncio.gather(running, return_exceptions=True)

    def test_original_finish_query_failure_retains_authenticated_survivor(self) -> None:
        import asyncio
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.platform.process_census import ProcessObservation

        original_native = HostCleanupObservationTests.native

        async def run(root: Path, final_query: str) -> None:
            authenticated = []

            @contextmanager
            def native_with_finish_fault(test: Any, **kwargs: Any) -> Any:
                with original_native(test, **kwargs) as native:
                    original_finish = native.backend.finish

                    def finish(*args: Any, **finish_kwargs: Any) -> Any:
                        original_observe = native.backend._observe_cleanup

                        def observe(*args: Any, **observe_kwargs: Any) -> Any:
                            if not authenticated:
                                native.processes[456] = ProcessObservation(456, 1, 456, "22", state="S")
                                (native.cg/"cgroup.procs").write_text("456\n")
                                (native.cg/"cgroup.events").write_text("populated 1\n")
                            value = original_observe(*args, **observe_kwargs)
                            if not authenticated:
                                self.assertTrue(value.identity_matches)
                                self.assertEqual([(p.pid, p.start_identity) for p in value.members], [(456, "22")])
                                authenticated.append(value)
                                # 456 escapes; only later native queries fail or
                                # identify a foreign scope with its own member.
                                if final_query == "foreign":
                                    native.generation = "b"*32
                                    native.processes[789] = ProcessObservation(789, 1, 789, "33", state="S")
                                    (native.cg/"cgroup.procs").write_text("789\n")
                                else:
                                    native.error = "error"
                                    (native.cg/"cgroup.procs").write_text("")
                                    (native.cg/"cgroup.events").write_text("populated 0\n")
                                    if final_query == "boot_unknown":
                                        native.backend._boot_id.return_value = ""
                            return value

                        with patch.object(native.backend, "_observe_cleanup", side_effect=observe):
                            return original_finish(*args, **finish_kwargs)

                    with patch.object(native.backend, "finish", side_effect=finish):
                        yield native

            with patch.object(HostCleanupObservationTests, "native", native_with_finish_fault):
                async with self.scenario(root, final_members=(789,) if final_query == "foreign" else ()) as c:
                    original = c.record.original_observation
                    self.assertFalse(original.identity_matches)
                    self.assertEqual([(p.original.pid, p.original.start_identity) for p in original.survivor_checks],
                        [(456, "22")])
                    history = [tuple(r) for r in c.org.db.execute(
                        "SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")]
                    c.native.error, c.native.generation, c.native.terminal_at = "", "a"*32, 0.0
                    c.native.backend._boot_id.return_value = authenticated[0].boot_id
                    (c.native.cg/"cgroup.procs").write_text("")
                    (c.native.cg/"cgroup.events").write_text("populated 0\n")
                    for _ in range(5):
                        c.native.clock[0] += 61
                        c.recovery.turn()
                    self.assertFalse(c.supervisor._residue.evaluate().admit,
                        "original finish's earlier authenticated live survivor must keep the host blocked")
                    self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE "
                        "action='thread_abort_predecessor_quiescent'").fetchone()[0], 0)
                    saved = c.recovery.store.read(c.record.record_id)
                    self.assertEqual([(p.pid, p.start_identity) for p in saved.remembered_processes],
                        [(123, "1"), (456, "22")], "foreign final membership must not become remembered provenance")
                    # Reconstruction preserves ownership, but fresh process
                    # reads still decide clearance; disk checks are no proof.
                    await c.recovery.close()
                    recovery = HostCleanupRecovery(c.recovery.store, c.supervisor,
                        monotonic=lambda: c.native.clock[0])
                    recovery.bind_orgs(c.state, LockProof(False, False, "synthetic reconstruction", None))
                    c.state.host_cleanup_recovery = recovery
                    recovery.turn()
                    self.assertFalse(c.supervisor._residue.evaluate().admit)
                    self.assertEqual(c.native.processes[456].state, "S")
                    c.native.processes.pop(456)
                    for _ in range(5):
                        c.native.clock[0] += 61
                        recovery.turn()
                    self.assertTrue(c.supervisor._residue.evaluate().admit,
                        "fresh absence must automatically clear the remembered escaped process")
                    self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE "
                        "action='thread_abort_predecessor_quiescent'").fetchone()[0], 1)
                    self.assertEqual([tuple(r) for r in c.org.db.execute(
                        "SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")], history)
                    self.assertFalse(any(page.records or page.pending for page in recovery.store.discover()))
                    if final_query == "foreign":
                        self.assertEqual(c.native.processes[789].state, "S")
                    c.org.db.record_conversational_arrival(thread_id=c.inv.thread_id, speaker="founder",
                        kind=ThreadMessageKind.MESSAGE, body_markdown="Private successor", recipients=["worker"])
                    token = c.org.db.get_reply_delivery_state(c.inv.thread_id, "worker").queued_invocation_token
                    successor = c.admission.reserve(token)
                    successor.before_fifo()
                    successor.finish(deferred=True, failed=False)

        for final_query in ("error", "foreign", "boot_unknown"):
            with self.subTest(final_query=final_query), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), final_query))

    def test_escaped_remembered_survivor_blocks_until_identity_safe_death(self) -> None:
        import asyncio
        from runtime.platform.process_census import ProcessObservation

        async def run(root: Path, exit_kind: str) -> None:
            async with self.scenario(root) as c:
                c.native.terminal_at = 0.0
                c.native.processes[456] = ProcessObservation(456, 1, 456, "22", state="S")
                (c.native.cg/"cgroup.procs").write_text("456\n")
                (c.native.cg/"cgroup.events").write_text("populated 1\n")
                c.native.clock[0] += 61
                c.recovery.turn()
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                # The same authenticated identity escapes the now-empty scope.
                (c.native.cg/"cgroup.procs").write_text("")
                (c.native.cg/"cgroup.events").write_text("populated 0\n")
                calls = len(c.native.calls)
                c.native.clock[0] += 61
                c.recovery.turn()
                self.assertFalse(c.supervisor._residue.evaluate().admit,
                    "a known live survivor outside the empty scope must keep admission closed")
                self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE "
                    "action='thread_abort_predecessor_quiescent'").fetchone()[0], 0)
                self.assertEqual(c.native.processes[456].state, "S")
                # Reconstruct from durable ownership; no previous observation is proof.
                from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
                from runtime.daemon.lifetime_lock import LockProof
                await c.recovery.close()
                recovery = HostCleanupRecovery(c.recovery.store, c.supervisor,
                    monotonic=lambda: c.native.clock[0])
                recovery.bind_orgs(c.state, LockProof(proven=False, transition_boot=False,
                    reason="synthetic reconstruction", previous_pid=None))
                c.state.host_cleanup_recovery = recovery
                recovery.turn()
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                saved = recovery.store.read(c.record.record_id)
                self.assertIn((456, "22"), [(p.pid, p.start_identity) for p in saved.remembered_processes])
                with patch.object(c.native.backend._reader, "read_process", side_effect=OSError("synthetic unreadable")):
                    c.native.clock[0] += 61
                    recovery.turn()
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                if exit_kind == "absent":
                    c.native.processes.pop(456)
                else:
                    c.native.processes[456] = ProcessObservation(456, 1, 456,
                        "23" if exit_kind == "different_process" else "22",
                        state="S" if exit_kind == "different_process" else "Z")
                for _ in range(5):
                    c.native.clock[0] += 61
                    recovery.turn()
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE "
                    "action='thread_abort_predecessor_quiescent'").fetchone()[0], 1)
                self.assertFalse(any("stop" in argv or "kill" in argv for _, argv, _ in c.native.calls[calls:]))

        for exit_kind in ("absent", "dead", "different_process"):
            with self.subTest(exit_kind=exit_kind), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), exit_kind))

    def test_identity_byte_exhaustion_stays_unknown_after_reconstruction(self) -> None:
        import asyncio
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.daemon.lifetime_lock import LockProof
        from runtime.platform.process_census import ProcessObservation

        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                # Below both PID-count caps; duplication in the remembered set
                # and observation crosses the existing 32-KiB record budget.
                for pid in range(456, 556):
                    c.native.processes[pid] = ProcessObservation(pid, 1, pid, "2"*128, state="S")
                (c.native.cg/"cgroup.procs").write_text("".join(f"{pid}\n" for pid in range(456, 556)))
                (c.native.cg/"cgroup.events").write_text("populated 1\n")
                c.native.terminal_at = 0.0
                c.native.clock[0] += 61
                c.recovery.turn()
                (c.native.cg/"cgroup.procs").write_text("")
                (c.native.cg/"cgroup.events").write_text("populated 0\n")
                await c.recovery.close()
                recovery = HostCleanupRecovery(c.recovery.store, c.supervisor,
                    monotonic=lambda: c.native.clock[0])
                recovery.bind_orgs(c.state, LockProof(False, False, "synthetic reconstruction", None))
                c.state.host_cleanup_recovery = recovery
                for _ in range(3):
                    c.native.clock[0] += 61
                    recovery.turn()
                self.assertFalse(c.supervisor._residue.evaluate().admit,
                    "an oversized identity snapshot must leave durable UNKNOWN before reconstruction")
                record = recovery.store.read(c.record.record_id)
                self.assertFalse(record.remembered_complete)
                self.assertLessEqual(len(record.to_bytes()), 32768)
                self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE "
                    "action='thread_abort_predecessor_quiescent'").fetchone()[0], 0)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_incomplete_zero_survivors_automatically_reopens_same_instance(self) -> None:
        import asyncio
        from runtime.daemon.thread_breaker_scheduler import thread_breaker_scheduler_loop
        from runtime.orchestrator.host_supervisor import AdmissionRequest

        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                db, admission = c.org.db, c.admission
                before = [tuple(row) for row in db.execute("SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")]
                from runtime.platform.process_census import ProcessObservation
                for negative in ("survivor", "unreadable", "replacement"):
                    with self.subTest(native=negative):
                        c.native.clock[0] += 61
                        c.native.terminal_at = 0.0
                        if negative == "survivor":
                            c.native.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
                            (c.native.cg/"cgroup.procs").write_text("123\n")
                        elif negative == "unreadable":
                            (c.native.cg/"cgroup.procs").write_text("not-an-integer\n")
                        else:
                            c.native.generation = "f"*32
                        c.recovery.turn()
                        self.assertFalse(c.supervisor._residue.evaluate().admit)
                        self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0], 0)
                        self.assertIs(admission.controls[c.inv.id], c.owner.abort_control)
                        c.native.processes.clear()
                        (c.native.cg/"cgroup.procs").write_text("")
                        c.native.generation = "a"*32
                db.record_conversational_arrival(thread_id="THR-auto", speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic successor", recipients=["worker"])
                delivery = db.get_reply_delivery_state("THR-auto", "worker")
                next_token = delivery.queued_invocation_token
                # The real runner defers B at the predecessor veto, preserving
                # its initialized retry/range/token for the normal publisher.
                from runtime.daemon.thread_runner import run_invocation
                with self.assertRaises(DeferredTeamMove):
                    await run_invocation(org_state=c.org, invocation_token=next_token,
                        settings=c.state.settings, host_supervisor=c.supervisor)
                successor = db.get_invocation_any_status(next_token)
                successor_before = admission.store.read_final_uncommitted(successor)
                waiter_request = AdmissionRequest(org="other-org", agent_id="other", invocation_kind="thread",
                    logical_id="THR-other", executor_profile="synthetic")
                waiter = asyncio.create_task(asyncio.to_thread(c.supervisor._admission.acquire, waiter_request, 8))
                await asyncio.sleep(0.05)
                self.assertFalse(waiter.done())
                c.native.error, c.native.terminal_at = "absent", 0.0
                c.native.clock[0] += 61
                shutil.rmtree(c.native.cg)
                # Shipping scheduled owner, no direct clearance or manual API.
                c.recovery.start()
                publisher = asyncio.create_task(thread_breaker_scheduler_loop(c.state))
                try:
                    for _ in range(60):
                        count = db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0]
                        if count:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(count, 1, "fresh absent proof must append one durable companion")
                    lease = await asyncio.wait_for(waiter, 3)
                    self.assertIsNotNone(lease)
                    lease.release()
                    for _ in range(120):
                        if c.org.thread_queue.size:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(c.org.thread_queue.size, 1)
                    job = await c.org.thread_queue.get()
                    self.assertEqual(job.invocation_token, next_token)
                    c.org.thread_queue.acknowledge_once(job)
                    facts = db.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchall()
                    self.assertEqual(len(facts), 1, "fresh absent proof must append one durable companion")
                    self.assertEqual((facts[0]["task_id"], facts[0]["agent"]), ("THR-auto", "worker"))
                    self.assertTrue(c.supervisor._residue.evaluate().admit)
                    self.assertEqual([r for page in c.recovery.store.discover() for r in page.records], [])
                    self.assertNotIn(c.inv.id, admission.live)
                    self.assertNotIn(c.inv.id, admission.controls)
                    self.assertEqual(admission.store.read_final_uncommitted(successor), successor_before)
                    after = {row["id"]: row["payload"] for row in db.execute("SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")}
                    self.assertTrue(all(after[key] == value for key, value in before))
                    self.assertEqual(db.get_reply_delivery_state("THR-auto", "worker"), delivery)
                    # Real reservation and final predecessor revalidation admit B.
                    next_owner = admission.reserve(next_token)
                    next_owner.before_fifo()
                    next_owner.finish(deferred=True, failed=False)
                finally:
                    publisher.cancel()
                    await asyncio.gather(publisher, return_exceptions=True)
                    waiter_request.cancellation.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_original_return_is_required_before_publication(self) -> None:
        import asyncio
        async def run(root: Path) -> None:
            async with self.scenario(root, hold_return=True) as c:
                c.native.terminal_at = 0.0
                c.native.clock[0] += 61
                c.recovery.turn()
                self.assertEqual(c.org.db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0], 1)
                self.assertTrue(c.supervisor._residue.evaluate().admit)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_two_uncertain_attempts_require_both_fresh_proofs(self) -> None:
        import asyncio

        async def run(root: Path) -> None:
            async with self.scenario(root, two_attempts=True) as c:
                db, admission = c.org.db, c.admission
                final = admission.store.read_final_uncommitted(db.get_invocation_any_status(c.token))
                self.assertEqual(len(final[1].attempts), 2)
                self.assertTrue(all(a.possible_launch and a.settled and not a.quiescent
                                    for a in final[1].attempts))
                self.assertTrue(final[1].producer_settled)
                self.assertFalse(final[1].failed_cleanup)
                before = [tuple(row) for row in db.execute(
                    "SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle' ORDER BY id")]
                db.record_conversational_arrival(thread_id="THR-auto", speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic C08 successor", recipients=["worker"])
                delivery = db.get_reply_delivery_state("THR-auto", "worker")
                next_token = delivery.queued_invocation_token
                facts_sql = "SELECT task_id,agent,payload FROM audit_log WHERE action='thread_abort_predecessor_quiescent' ORDER BY id"

                # The armed prior target is positively absent, while the real
                # contained attempt is still empty-but-active. Exercise both
                # turns so the missing proof is observed, not merely unvisited.
                for _ in range(2):
                    c.recovery.turn()
                    c.native.clock[0] += 61
                self.assertEqual(db.execute(facts_sql).fetchall(), [],
                    "one proved attempt must not publish a partial companion")
                records = [r for page in c.recovery.store.discover() for r in page.records]
                self.assertEqual(len(records), 2)
                self.assertEqual(sum(bool(r.latest_observation and r.latest_observation.quiescent)
                                     for r in records), 1)
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                self.assertIs(admission.live[c.inv.id], c.owner)
                self.assertIs(admission.controls[c.inv.id], c.owner.abort_control)
                from runtime.daemon.thread_runner import run_invocation
                with self.assertRaises(DeferredTeamMove):
                    await run_invocation(org_state=c.org, invocation_token=next_token,
                        settings=c.state.settings, host_supervisor=c.supervisor)
                successor = db.get_invocation_any_status(next_token)
                successor_before = admission.store.read_final_uncommitted(successor)

                c.native.terminal_at = 0.0
                for _ in range(6):
                    c.recovery.turn()
                    c.native.clock[0] += 61
                facts = db.execute(facts_sql).fetchall()
                self.assertEqual(len(facts), 2)
                self.assertEqual({(r["task_id"], r["agent"]) for r in facts}, {("THR-auto", "worker")})
                payloads = [json.loads(r["payload"]) for r in facts]
                self.assertEqual({p["lifecycle_audit_id"] for p in payloads}, {final[0]})
                self.assertTrue(all(type(p["lifecycle_audit_id"]) is int for p in payloads))
                self.assertEqual({p["owner"]["attempt_id"] for p in payloads},
                    {a.attempt_id for a in final[1].attempts})
                self.assertEqual(len({p["cleanup_record_id"] for p in payloads}), 2)
                from runtime.infrastructure.thread_admission import ThreadCleanupEvidence
                self.assertTrue(all(ThreadCleanupEvidence.model_validate_json(r["payload"], strict=True)
                                    .observation.quiescent for r in facts))
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual([r for page in c.recovery.store.discover() for r in page.records], [])
                self.assertNotIn(c.inv.id, admission.live)
                self.assertNotIn(c.inv.id, admission.controls)
                self.assertEqual(admission.store.read_final_uncommitted(db.get_invocation_any_status(c.token)), final)
                after = {r["id"]: r["payload"] for r in db.execute(
                    "SELECT id,payload FROM audit_log WHERE action='thread_move_lifecycle'")}
                self.assertTrue(all(after[key] == value for key, value in before))
                self.assertEqual(db.get_reply_delivery_state("THR-auto", "worker"), delivery)
                self.assertEqual(admission.store.read_final_uncommitted(successor), successor_before)
                next_owner = admission.reserve(next_token)
                next_owner.before_fifo()
                next_owner.finish(deferred=True, failed=False)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_transaction_rollback_commit_readback_and_retirement_retry(self) -> None:
        import asyncio
        async def run(root: Path, window: str) -> None:
            async with self.scenario(root) as c:
                db = c.org.db
                c.native.terminal_at = 0.0
                original_insert, original_retire = db.insert_audit_log_uncommitted, c.recovery.store.retire
                connection = db._conn

                class Connection:
                    def __getattr__(self, name: str) -> Any:
                        return getattr(connection, name)
                    def commit(self) -> None:
                        if window == "rollback":
                            raise OSError("synthetic before commit")
                        connection.commit()
                        if window == "uncertain_commit":
                            raise OSError("synthetic after commit")

                def insert(*args: Any, **kwargs: Any) -> Any:
                    if kwargs.get("action") == "thread_abort_predecessor_quiescent" and window == "before_insert":
                        raise OSError("synthetic before companion")
                    return original_insert(*args, **kwargs)

                def retire(record: Any) -> None:
                    if window == "retire":
                        raise OSError("synthetic before unlink")
                    original_retire(record)

                with patch.object(db, "_conn", Connection()), patch.object(db, "insert_audit_log_uncommitted", side_effect=insert), patch.object(
                    c.recovery.store, "retire", side_effect=retire
                ):
                    c.recovery.turn()
                count = db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0]
                self.assertEqual(count, 0 if window in ("before_insert", "rollback") else 1)
                self.assertEqual(c.supervisor._residue.evaluate().admit, window == "uncertain_commit")
                if window != "uncertain_commit":
                    c.native.clock[0] += 61
                    c.recovery.turn()
                self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0], 1)
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual([r for page in c.recovery.store.discover() for r in page.records], [])
                self.assertEqual(c.admission.store.read_final_uncommitted(db.get_invocation_any_status(c.token)), c.final)
        for window in ("before_insert", "rollback", "uncertain_commit", "retire"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), window))

    def test_changed_final_row_before_unlink_keeps_veto_and_host_block(self) -> None:
        import asyncio
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                original = c.recovery.store.publish
                def publish(record: Any, **kwargs: Any) -> None:
                    original(record, **kwargs)
                    if record.phase == "retiring":
                        c.admission.write(c.owner, failed_cleanup=True)
                c.native.terminal_at = 0.0
                with patch.object(c.recovery.store, "publish", side_effect=publish):
                    c.recovery.turn()
                inv = c.org.db.get_invocation_any_status(c.token)
                final = c.admission.store.read_final_uncommitted(inv)
                self.assertNotEqual(final[0], c.final[0])
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                self.assertFalse(c.admission._attested_settled_uncommitted(inv, None, final))
                self.assertEqual(len([r for page in c.recovery.store.discover() for r in page.records]), 1)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_corrupt_companions_cannot_satisfy_veto(self) -> None:
        import asyncio
        async def run(root: Path, case: str) -> None:
            async with self.scenario(root) as c:
                db = c.org.db
                c.native.terminal_at = 0.0
                c.recovery.turn()
                inv = db.get_invocation_any_status(c.token)
                self.assertTrue(c.admission._attested_settled_uncommitted(inv, None, c.final))
                raw = db.execute("SELECT payload FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0]
                payload = json.loads(raw)
                if case in ("org", "session_id", "preparation_id", "database", "runtime", "attempt_id"):
                    payload["owner"][case] = "/foreign" if case in ("database", "runtime") else "foreign"
                elif case == "record":
                    payload["cleanup_record_id"] = "f"*32
                elif case == "final_bool":
                    payload["lifecycle_audit_id"] = True
                elif case == "invocation_string":
                    payload["owner"]["invocation_id"] = str(inv.id)
                elif case == "missing_checks":
                    payload["observation"]["original_checks"] = []
                elif case == "extra":
                    payload["extra"] = True
                elif case == "conflicting_duplicate":
                    # Both facts are individually valid; only their identical
                    # dedupe key with conflicting evidence must reject them.
                    payload["observation"]["finished_at"] += 1.0
                if case == "duplicate_keys":
                    raw = '{"version":1,' + raw[1:]
                elif case == "oversized_ascii":
                    payload["owner"]["runtime"] = "/"+"界"*3000
                    raw = json.dumps(payload)
                    self.assertGreater(len(raw.encode()), 16384)
                else:
                    raw = json.dumps(payload)
                # Inject corrupt historical input; no existing row is rewritten.
                with db._lock:
                    db._conn.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?)",
                        (inv.thread_id, inv.agent_name, "thread_abort_predecessor_quiescent", raw, c.admission.now()))
                    db._conn.commit()
                try:
                    accepted = c.admission._attested_settled_uncommitted(inv, None, c.final)
                except DeferredTeamMove:
                    accepted = False
                self.assertFalse(accepted, "corrupt companion must retain the predecessor veto")
        cases = ("org", "session_id", "preparation_id", "database", "runtime", "attempt_id", "record",
                 "final_bool", "invocation_string", "missing_checks", "extra", "conflicting_duplicate",
                 "duplicate_keys", "oversized_ascii")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), case))

    def test_actual_ascii_audit_bytes_are_bounded_on_write(self) -> None:
        import asyncio
        from runtime.infrastructure.thread_admission import ThreadCleanupEvidence, QUIESCENT_ACTION
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                db = c.org.db
                c.native.terminal_at = 0.0
                c.recovery.turn()
                raw = db.execute("SELECT payload FROM audit_log WHERE action=?", (QUIESCENT_ACTION,)).fetchone()[0]
                payload = json.loads(raw)
                payload["owner"]["runtime"] = "/"+"界"*3000
                fact = ThreadCleanupEvidence.model_validate_json(json.dumps(payload), strict=True)
                self.assertLess(len(fact.model_dump_json().encode()), 16384)
                self.assertGreater(len(json.dumps(payload).encode()), 16384)
                before = db.execute("SELECT count(*) FROM audit_log WHERE action=?", (QUIESCENT_ACTION,)).fetchone()[0]
                with db._lock:
                    db._conn.execute("BEGIN IMMEDIATE")
                    try:
                        with self.assertRaisesRegex(ValueError, "audit writer representation bound"):
                            c.admission.store.append_fact_uncommitted(db.get_invocation_any_status(c.token), QUIESCENT_ACTION, fact)
                    finally:
                        db._conn.rollback()
                self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action=?", (QUIESCENT_ACTION,)).fetchone()[0], before)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_native_and_inventory_io_leave_move_and_db_available(self) -> None:
        import asyncio
        import threading
        from runtime.orchestrator import workspace_adapters
        async def run(root: Path, stage: str) -> None:
            async with self.scenario(root) as c:
                entered, release = threading.Event(), threading.Event()
                native_probe = c.native.backend.inspect_cleanup
                inventory = workspace_adapters._repo_effect_inventory
                def hold(*args: Any, **kwargs: Any) -> Any:
                    entered.set()
                    if not release.wait(5):
                        raise AssertionError("native I/O hold not released")
                    return (native_probe if stage == "probe" else inventory)(*args, **kwargs)
                def write() -> None:
                    with c.admission.move.gate, c.org.db._lock:
                        c.org.db.insert_audit_log("THR-auto", "worker", "synthetic_independent_writer", {"closed": True})
                c.native.terminal_at = 0.0
                context = (patch.object(c.native.backend, "inspect_cleanup", side_effect=hold) if stage == "probe"
                    else patch.object(workspace_adapters, "_repo_effect_inventory", side_effect=hold))
                with context:
                    checking = asyncio.create_task(asyncio.to_thread(c.recovery.turn))
                    writer = None
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                        writer = asyncio.create_task(asyncio.to_thread(write))
                        done, _ = await asyncio.wait((writer,), timeout=1)
                        self.assertIn(writer, done, "native I/O must not hold move/DB locks")
                        await writer
                    finally:
                        release.set()
                        await asyncio.gather(checking, *([writer] if writer else []), return_exceptions=True)
                self.assertTrue(c.supervisor._residue.evaluate().admit)
        for stage in ("probe", "inventory"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), stage))

    def test_child_crash_org_commit_windows_and_lock_only_refusal(self) -> None:
        import asyncio
        import errno
        import os
        import select
        import sqlite3
        from runtime.config import Settings
        from runtime.daemon.lifetime_lock import acquire_daemon_lock
        from runtime.daemon.state import DaemonState
        from runtime.infrastructure.host_cleanup_store import HostCleanupStore
        from runtime.platform.session_backend import CapabilityReport
        from runtime.runtime import RuntimeDir

        child_code = '''
import asyncio, json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from scripts.test_thread_startup_release import HostCleanupRecoveryTests
from runtime.daemon.state import DaemonState
from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
from runtime.orchestrator.thread_move import ThreadPreparation
from runtime.runtime import daemon_home
root, window = Path(sys.argv[1]), sys.argv[2]
tempfile.tempdir = str(root)
construct = DaemonState.from_runtime
locks = []
def build(*args, **kwargs):
    lock = acquire_daemon_lock(daemon_home())
    locks.append(lock)
    record_daemon_pid(daemon_home())
    print(json.dumps(dict(pid=os.getpid())), flush=True)
    if sys.stdin.readline() != "GO\\n": os._exit(74)
    return construct(*args, startup_lock_proof=lock.proof, **kwargs)
acknowledge = ThreadPreparation.acknowledge_runner_return
def returned(owner):
    if window == "no_closure": os._exit(73)
    return acknowledge(owner)
async def run():
    async with HostCleanupRecoveryTests().scenario(root, collected=window == "spawn") as c:
        if window == "spawn":
            for _ in range(2):
                c.native.clock[0] += 61
                c.recovery.turn()
            os._exit(73)
        c.native.terminal_at = 0.0
        if window == "native_clear": os._exit(73)
        connection = c.org.db._conn
        class Connection:
            def __getattr__(self, name): return getattr(connection, name)
            def commit(self):
                if window == "rollback": os._exit(73)
                connection.commit()
                if window == "committed": os._exit(73)
        def retire(record): os._exit(73)
        with patch.object(c.org.db, "_conn", Connection()), patch.object(c.recovery.store, "retire", side_effect=retire):
            c.recovery.turn()
        raise AssertionError("org crash window not reached")
with patch.object(DaemonState, "from_runtime", side_effect=build), patch.object(ThreadPreparation, "acknowledge_runner_return", returned):
    asyncio.run(run())
'''

        async def reconstruct(root: Path, proof: Any, window: str) -> None:
            runtime = RuntimeDir.load(root/"org/runtime")
            home = root/"org/home"
            records = [r for page in HostCleanupStore(home, runtime.root).discover() for r in page.records]
            self.assertEqual(len(records), 1)
            record = records[0]
            with sqlite3.connect("file:"+record.owner.database+"?mode=ro", uri=True) as source:
                before = source.execute("SELECT id,timestamp,agent,payload FROM audit_log WHERE action='thread_move_lifecycle' ORDER BY id").fetchall()
                count_before = source.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0]
            self.assertEqual(count_before, 1 if window in ("committed", "unlink") else 0)
            with HostCleanupObservationTests().native(terminal_at=0.0, error="absent") as native, patch.dict(
                os.environ, {"HAPPYRANCH_DAEMON_HOME": str(home)}
            ), patch("runtime.platform.backend_factory.select_session_backend", return_value=native.backend), patch.object(
                native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")
            ):
                # Preserve the original authenticated root/parent inode; only
                # the exact recorded session path and unit are now absent.
                native.backend._cgroup_root = record.target.cgroup_root
                path = Path(record.target.cgroup_root)/record.target.expected_cgroup.lstrip("/")
                if path.exists():
                    shutil.rmtree(path)
                state = DaemonState.from_runtime(runtime, Settings(), startup_lock_proof=proof)
                try:
                    recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                    self.assertFalse(supervisor._residue.evaluate().admit)
                    entry._initialize_runnable_startup(state, lock_proof=proof)
                    recovery.monotonic = lambda: native.clock[0]
                    db = state.orgs["alpha"].db
                    for index in range(3):
                        recovery.turn()
                        if window == "spawn" and index < 2:
                            self.assertFalse(supervisor._residue.evaluate().admit)
                            self.assertTrue(recovery.store.read(record.record_id).latest_observation.quiescent)
                        native.clock[0] += 61
                    count = db.execute("SELECT count(*) FROM audit_log WHERE action='thread_abort_predecessor_quiescent'").fetchone()[0]
                    self.assertEqual(count, 0 if window in ("no_closure", "spawn") else 1)
                    facts = db.execute("SELECT payload FROM audit_log WHERE action='thread_spawn_failure_quiescent'").fetchall()
                    self.assertEqual(len(facts), int(window == "spawn"))
                    if window == "spawn":
                        fact = json.loads(facts[0][0])
                        self.assertTrue(fact["daemon_exclusion"]["proven"])
                        self.assertEqual(fact["observations"][0]["started_at"], 0)
                        self.assertEqual(fact["owner"], record.owner.model_dump())
                    self.assertEqual(supervisor._residue.evaluate().admit, window != "no_closure")
                    after = [tuple(row) for row in db.execute("SELECT id,timestamp,agent,payload FROM audit_log WHERE action='thread_move_lifecycle' ORDER BY id")]
                    self.assertEqual(after, before)
                    remaining = [r for page in recovery.store.discover() for r in page.records]
                    self.assertEqual(len(remaining), 1 if window == "no_closure" else 0)
                    if window == "no_closure":
                        self.assertTrue(remaining[0].latest_observation.quiescent)
                        inv = db.get_invocation_any_status(next(v.invocation_token for v in db.list_thread_invocations("THR-auto")))
                        final = db._team_move_coordinator.threads.store.read_final_uncommitted(inv)[1]
                        self.assertTrue(final.producer_settled)
                        self.assertTrue(all(a.settled for a in final.attempts))
                        self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action='thread_original_producer_closed'").fetchone()[0], 0)
                    self.assertFalse(any("stop" in argv or "kill" in argv for _, argv, _ in native.calls))
                finally:
                    await state.close_all()

        for window in ("spawn", "no_closure", "native_clear", "rollback", "committed", "unlink"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                child = subprocess.Popen([sys.executable, "-B", "-c", child_code, str(root), window],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    env=dict(os.environ, XDG_CONFIG_HOME=str(root/"config"), XDG_CACHE_HOME=str(root/"cache")))
                try:
                    self.assertTrue(select.select([child.stdout], [], [], 10)[0], "child lock readiness")
                    ready = json.loads(child.stdout.readline())
                    self.assertEqual(ready["pid"], child.pid)
                    home = root/"org/home"
                    with self.assertRaises(OSError) as held:
                        acquire_daemon_lock(home)
                    self.assertIn(held.exception.errno, (errno.EACCES, errno.EAGAIN))
                    stdout, stderr = child.communicate("GO\n", timeout=15)
                    self.assertEqual(child.returncode, 73, stdout+stderr)
                    lock = acquire_daemon_lock(home)
                    try:
                        self.assertTrue(lock.proof.proven)
                        self.assertEqual(lock.proof.previous_pid, child.pid)
                        asyncio.run(reconstruct(root, lock.proof, window))
                    finally:
                        os.close(lock.fd)
                finally:
                    if child.poll() is None:
                        child.kill()
                    child.communicate(timeout=5)


class HostCleanupProjectionTests(unittest.TestCase):
    """C12: shipping ASGI composers + real coordinator, synthetic native I/O."""

    def test_discovery_cli(self) -> None:
        import gc
        import io
        import os
        from contextlib import redirect_stderr, redirect_stdout

        import httpx
        from cli.main import main

        def invoke(response, no_open):
            calls = []

            def receive(request):
                calls.append((request.method, str(request.url), request.extensions["timeout"]["read"]))
                if isinstance(response, Exception):
                    raise response
                return response

            out, err = io.StringIO(), io.StringIO()
            args = ["happyranch", "web"] + (["--no-open"] if no_open else [])
            with (patch.object(sys, "argv", args), patch("webbrowser.open") as browser,
                  patch("socket.gethostname", return_value="fixture"),
                  patch.object(httpx.Client, "_transport_for_url", return_value=httpx.MockTransport(receive)),
                  redirect_stdout(out), redirect_stderr(err)):
                code = 0
                try:
                    main()
                except SystemExit as exc:
                    code = exc.code
            url = "http://127.0.0.1:12345/"
            self.assertEqual(calls, [("GET", url + "api/v1/health", 5.0)])
            self.assertEqual(browser.call_args_list, [] if no_open or code else [call(url)])
            if code == 0:
                self.assertEqual(out.getvalue(), f"happyranch web → {url}\n" + (
                    "remote access: ssh -L 12345:127.0.0.1:12345 fixture\n"
                    "               then open http://127.0.0.1:12345/ locally\n" if no_open else ""))
            return code, err.getvalue()

        def health(reason, *, state="checking", wired=True, blocked=True):
            recovery = {"state": state, "discovery_reason": reason, "cause_count": None}
            residue = {"admission_blocked": blocked, "cleanup_recovery": recovery}
            return {"host_sessions": {"wired": wired, "residue": residue}}

        # Flush earlier fixtures' SQLite ResourceWarnings to the test runner
        # before capturing the CLI's exact stderr. Keep all warnings enabled.
        gc.collect()
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HAPPYRANCH_DAEMON_HOME": home}):
            Path(home, "daemon.port").write_text("12345")
            Path(home, "daemon.token").write_text("synthetic")
            for reason, guidance in {
                "home_mode": "group and other write", "home_owner": "service account",
                "spool_mode": "mode must be 0700", "spool_owner": "service account",
                "directory_unsafe": "path", "directory_unavailable": "storage",
                "foreign_record": "ownership review", "invalid_record": "invalid",
                "unknown_entry": "Unknown", "read_unavailable": "access",
                "persistent_pending": "verification",
            }.items():
                for no_open in (True, False):
                    with self.subTest(reason=reason, no_open=no_open):
                        code, err = invoke(httpx.Response(200, json=health(reason)), no_open)
                        self.assertEqual(code, 0)
                        self.assertIn("New tasks and replies cannot start across all orgs", err)
                        self.assertIn(guidance, err)
                        self.assertLessEqual(len(err.encode()), 512)
                        self.assertEqual(err.count("\n"), 1)
            code, err = invoke(httpx.Response(200, json=health("home_mode", state="unavailable")), True)
            self.assertEqual(code, 0)
            self.assertIn("Last known", err)
            self.assertNotIn("retry", err)
            for body in ([], {}, {"host_sessions": []}, health(["home_mode"]), health("raw-error"),
                         health("home_mode", blocked=False), health("home_mode", wired=False)):
                self.assertEqual(invoke(httpx.Response(200, json=body), True), (0, ""))
            self.assertEqual(invoke(httpx.Response(200, content=b"{"), False), (0, ""))
            self.assertEqual(invoke(httpx.Response(503, json={"detail": "offline"}), True)[0], 1)
            self.assertEqual(invoke(httpx.ConnectError("fixture"), False)[0], 2)

    def test_discovery_io_barriers(self) -> None:
        import asyncio
        import threading
        from runtime.daemon.runtime_health import RuntimeHealthMonitor
        from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
        from runtime.infrastructure.host_cleanup_store import CleanupOwner
        from runtime.platform.session_backend import CapabilityReport

        async def run(stage, root):
            with HostCleanupObservationTests().native(terminal_at=10000) as native, patch(
                "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
            ), patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
                async with fixture(root/"org") as (org, client):
                    state = client._transport.app.state.daemon
                    recovery = state.host_cleanup_recovery
                    store = recovery.store
                    store.home.chmod(0o700)
                    owner = CleanupOwner(runtime=store.runtime, org=org.slug,
                        database=str(Path(org.db.db_path).resolve()), agent_id="worker",
                        session_id="sess-barrier", preparation_id="prep", attempt_id="attempt",
                        thread_id="THR-barrier", invocation_id=1)
                    record = HostCleanupServiceTests().record(native, store=store, owner=owner,
                        bound_only=stage == "finish")
                    if stage == "finish":
                        recovery._live[record.record_id] = record
                    (store.home/"host-cleanup"/"unrecognized").touch()
                    recovery._due[record.record_id] = recovery.monotonic()+1000
                    recovery.turn()
                    recovery.turn()
                    self.assertEqual(recovery.discovery_reason, "unknown_entry")
                    if stage == "inspect":
                        recovery._due[record.record_id] = 0
                    elif stage == "capture":
                        with patch.object(TaskCleanupPublisher, "capture_boundary", side_effect=OSError):
                            recovery.bind_orgs(state, LockProof(True, False, "earlier_lock_holders_gone", None))
                        self.assertIsNotNone(recovery.accountant.cause_snapshot("task_cleanup_capture:"+org.slug))

                    target, name = {"inspect": (native.backend, "inspect_cleanup"),
                        "read": (store, "_read_at"), "finish": (store, "publish"),
                        "capture": (TaskCleanupPublisher, "capture_boundary")}[stage]
                    entered, release = threading.Event(), threading.Event()
                    original, events = getattr(target, name), []

                    def stall(*args, **kwargs):
                        if not entered.is_set():
                            entered.set()
                            if not release.wait(10):
                                events.append("timeout")
                        result = original(*args, **kwargs)
                        events.append("returned")
                        return result

                    async def reads():
                        monitor = RuntimeHealthMonitor()
                        monitor.bind(state)
                        started = asyncio.get_running_loop().time()
                        await asyncio.to_thread(monitor.sample)
                        self.assertIsNotNone(state.admission_health_snapshot())
                        for route in ("health", "metrics"):
                            response = await client.get("/api/v1/"+route,
                                headers={"Authorization": ""} if route == "health" else {})
                            self.assertEqual(response.status_code, 200)
                            view = response.json()["host_sessions"]["residue"]["cleanup_recovery"]
                            self.assertEqual((view["state"], view.get("discovery_reason")), ("checking", "unknown_entry"))
                            for field in ("cause_count", "outstanding_count", "last_checked_at", "next_check_at"):
                                self.assertIsNone(view[field])
                            events.append(route)
                            elapsed = asyncio.get_running_loop().time()-started
                            print(f"{stage} watchdog through {route} {elapsed:.4f}s before release")
                        self.assertEqual((await client.get("/api/v1/metrics", headers={"Authorization": ""})).status_code, 401)

                    with patch.object(target, name, stall):
                        finish = closing = None
                        try:
                            if stage == "finish":
                                finish = asyncio.create_task(asyncio.to_thread(recovery.finished, record, None, failed=True))
                                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                            recovery.start()
                            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                            await asyncio.wait_for(reads(), 4)
                            closing = asyncio.create_task(recovery.close())
                            await asyncio.sleep(0)
                            self.assertTrue(recovery._closed)
                            self.assertFalse(closing.done())
                            self.assertEqual(events, ["health", "metrics"])
                        finally:
                            release.set()
                            if finish:
                                await finish
                            await (closing or recovery.close())
                        self.assertEqual(events[2], "returned")
                        after = store.read(record.record_id)
                        recovery.turn()
                        self.assertEqual(store.read(record.record_id), after)
                        if stage in ("inspect", "finish"):
                            self.assertGreater(after.generation, record.generation)
                        if stage == "capture":
                            self.assertIsNone(recovery.accountant.cause_snapshot("task_cleanup_capture:"+org.slug))
                        view = state.host_supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                        self.assertEqual((view["state"], view.get("discovery_reason")), ("unavailable", "unknown_entry"))
                        self.assertEqual(view["outstanding_count"], 1)
                        self.assertIsNone(view["next_check_at"])

        for stage in ("read", "inspect", "finish", "capture"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(stage, Path(scratch)))

    def test_discovery_watchdog(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        with HostCleanupObservationTests().native() as native, HostCleanupServiceTests().service(native) as service:
            supervisor = service.supervisor
            admission, gate = supervisor._admission, supervisor._residue
            with ThreadPoolExecutor(max_workers=1) as worker:
                for lock in (admission._cv, gate._lock):
                    with lock:
                        self.assertIsNone(worker.submit(supervisor.admission_observation).result(timeout=1))
            with patch.object(gate, "_wake"):
                service.recovery.turn()
                self.assertIsNone(supervisor.admission_observation())
            admission.wake()
            self.assertEqual(supervisor.admission_observation()["scope_blocks"]["by_kind"]["host"], 0)

    def test_discovery_routes(self) -> None:
        import asyncio
        from runtime.platform.session_backend import CapabilityReport

        async def run():
            with HostCleanupObservationTests().native() as native, tempfile.TemporaryDirectory() as scratch, patch(
                "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
            ), patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
                async with fixture(Path(scratch)/"org") as (org, client):
                    recovery = client._transport.app.state.daemon.host_cleanup_recovery
                    recovery.store.home.chmod(0o775)
                    recovery.turn()
                    recovery.start()

                    async def read(state, busy=False):
                        from contextlib import closing
                        from runtime.daemon.metrics_store import MetricsStore
                        for route in ("metrics", "health"):
                            response = await client.get("/api/v1/"+route, headers={"Authorization": ""} if route=="health" else {})
                            self.assertEqual(response.status_code, 200)
                            view = response.json()["host_sessions"]["residue"]["cleanup_recovery"]
                            self.assertEqual(view.get("discovery_reason"), "home_mode")
                            self.assertEqual(view["state"], state)
                            self.assertEqual(set(view), {"state", "reason", "outstanding_count", "cause_count",
                                "last_checked_at", "next_check_at", "host_cause", "discovery_reason"})
                            self.assertNotIn(str(recovery.store.home), json.dumps(view))
                            if route == "metrics":
                                with closing(MetricsStore(None)) as store:
                                    store.append_snapshot("2026-01-01T00:00:00Z", response.json())
                                    row, = store.query()
                                    persisted = json.loads(row["snapshot_json"])["host_sessions"]["residue"]
                                    self.assertEqual(persisted["cleanup_recovery"], view)
                                    self.assertNotIn("scope_blocks", persisted)
                                    history = store.history("2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z", 1)
                                    self.assertNotIn("discovery_reason", json.dumps(history))
                                    self.assertNotIn(str(recovery.store.home), json.dumps(history))
                            if busy:
                                self.assertIsNone(view["cause_count"])
                            self.assertIsNone(view["next_check_at"])

                    try:
                        with recovery._io:
                            await asyncio.wait_for(read("checking", True), 3)
                        await read("checking")
                    finally:
                        await recovery.close()
                    await read("unavailable")
        asyncio.run(run())

    def test_coordinator_routes_and_privacy(self) -> None:
        import asyncio
        from runtime.infrastructure.host_cleanup_store import CleanupOwner
        from runtime.platform.session_backend import CapabilityReport, Capability, SurvivorRecord
        from runtime.orchestrator import host_supervisor as host

        async def run() -> None:
            with HostCleanupObservationTests().native(terminal_at=10000) as native, tempfile.TemporaryDirectory() as scratch, patch(
                "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
            ), patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
                async with fixture(Path(scratch)/"org") as (org, client):
                    state = client._transport.app.state.daemon
                    recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                    recovery.monotonic = lambda: native.clock[0]
                    recovery.store.home.chmod(0o700)
                    recovery.turn()
                    owner = CleanupOwner(runtime=recovery.store.runtime, org=org.slug,
                        database=str(Path(org.db.db_path).resolve()), agent_id="worker",
                        session_id="sess-private", preparation_id="private-prep", attempt_id="private-attempt",
                        thread_id="THR-private", invocation_id=1)
                    record = HostCleanupServiceTests().record(native, store=recovery.store, owner=owner)
                    recovery.turn()
                    # Scheduled shipping coroutine is real; the injected clock
                    # holds the next turn in the future while ASGI reads it.
                    recovery.start()
                    try:
                        async def read(expected: str, reason: str) -> dict:
                            for _ in range(20):
                                authed = await client.get("/api/v1/metrics")
                                public = await client.get("/api/v1/health", headers={"Authorization": ""})
                                self.assertEqual((authed.status_code, public.status_code), (200, 200))
                                view = authed.json()["host_sessions"]["residue"]["cleanup_recovery"]
                                safe = public.json()["host_sessions"]["residue"]["cleanup_recovery"]
                                if view["state"] == safe["state"] == expected:
                                    break
                                await asyncio.sleep(0.02)
                            self.assertEqual((view["state"], view["reason"]), (expected, reason))
                            self.assertEqual((safe["state"], safe["reason"]), (expected, reason))
                            self.assertEqual(set(safe), {"state", "reason", "outstanding_count", "cause_count",
                                "last_checked_at", "next_check_at", "host_cause"})
                            for forbidden in ("alpha", "THR-private", "sess-private", "private-prep", record.target.unit,
                                              "raw-publication-secret", "pid", "org", "unit"):
                                self.assertNotIn(forbidden, json.dumps(safe))
                            self.assertNotIn("survivors", public.json()["host_sessions"]["residue"])
                            self.assertNotIn("evidence", public.json()["host_sessions"]["backend"])
                            return view

                        with patch.object(host, "_inotify_watch_pressure", return_value=False):
                            view = await read("retrying", "checking")
                            self.assertEqual((view["outstanding_count"], view["cause_count"]), (1, 1))
                            self.assertIsNotNone(view["last_checked_at"])
                            self.assertIsNotNone(view["next_check_at"])
                            self.assertLessEqual(view["last_checked_at"], view["next_check_at"])
                            with patch.object(native.backend, "_boot_id", return_value="different-boot"):
                                stale = await read("retrying", "checking")
                                self.assertIsNone(stale["last_checked_at"], "old-boot monotonic time is not a current check")
                            self.assertEqual((await client.get("/api/v1/metrics", headers={"Authorization": ""})).status_code, 401)
                            # In-flight native observation cannot stall a health read.
                            recovery._io.acquire()
                            try:
                                busy = await read("checking", "checking")
                                self.assertIsNone(busy["outstanding_count"])
                            finally:
                                recovery._io.release()
                            receipt = dataclasses.replace(HostCleanupObservationTests().finish(native),
                                survivors=(SurvivorRecord(123, "private-start", native.backend.name, 0, 0),))
                            supervisor._residue.account(receipt, (Capability.KILLS_TREE_GUARANTEED,), cause_id=record.record_id)
                            await read("retrying", "survivors_present")
                            supervisor._residue.handle_survivor_exit(123, "private-start")
                            recovery.turn()
                            with patch.object(host, "_inotify_watch_pressure", return_value=True):
                                self.assertEqual((await read("retrying", "checking"))["host_cause"], "inotify_watch_pressure")
                            self.assertFalse(supervisor._residue.evaluate().admit, "advisory pressure cannot clear admission")
                            # Real native observation succeeds, actual publisher fails.
                            native.terminal_at = 0
                            native.clock[0] += 61
                            with patch.object(recovery, "publish_evidence", side_effect=OSError("raw-publication-secret")):
                                recovery.turn()
                            view = await read("publishing_evidence", "evidence_pending")
                            self.assertEqual(view["outstanding_count"], 1)
                            self.assertFalse(supervisor._residue.evaluate().admit)
                    finally:
                        await recovery.close()
                    view = await read("unavailable", "coordinator_unavailable")
                    self.assertIsNone(view["next_check_at"])
                    self.assertEqual(view["outstanding_count"], 1)
        asyncio.run(run())

    def test_clear_unrelated_missing_and_inventory_bounds(self) -> None:
        from runtime.daemon.host_session_store import compose_host_sessions_block
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000) as native, HostCleanupServiceTests().service(native) as service:
            supervisor, recovery = service.supervisor, service.recovery
            recovery.turn()
            import asyncio
            async def run() -> None:
                recovery.start()
                try:
                    view = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual((view["state"], view["outstanding_count"], view["reason"]), ("idle", 0, "clear"))
                    supervisor._residue.note_measurement_failure("raw-unrelated-private", cause_id="independent")
                    view = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual((view["state"], view["outstanding_count"], view["reason"]), ("idle", 0, "unrelated_block"))
                    self.assertIsNone(view["next_check_at"])
                    self.assertNotIn("raw-unrelated-private", json.dumps(view))
                    from runtime.platform.session_backend import Capability, SurvivorRecord, Receipt, CleanupStatus
                    receipt = Receipt(backend=native.backend.name, terminal_reason="cancelled",
                        cleanup_status=CleanupStatus.INCOMPLETE, cleanup_duration_seconds=1,
                        quiescent=False, wall_time_seconds=1,
                        survivors=(SurvivorRecord(321, "legacy-private", native.backend.name, 0, 0),))
                    supervisor._residue.account(receipt, (Capability.KILLS_TREE_GUARANTEED,), cause_id="legacy")
                    unrelated = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual((unrelated["state"], unrelated["reason"]), ("idle", "unrelated_block"),
                        "an active coordinator cannot promise retry for an unowned legacy survivor")
                    # Real spool discovery, including a page beyond the detail cap.
                    for index in range(65):
                        HostCleanupServiceTests().record(native, record_id=f"{index:032x}")
                    recovery.turn()
                    recovery.turn()
                    view = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual(view["outstanding_count"], 65, "all records count beyond the detail cap")
                    self.assertEqual(view["state"], "checking")
                finally:
                    await recovery.close()
            asyncio.run(run())
            state = SimpleNamespace(host_session_store=None, host_supervisor=supervisor)
            supervisor._cleanup_recovery = None
            self.assertEqual(compose_host_sessions_block(state, public=True)["residue"]["cleanup_recovery"]["state"], "unavailable")
            old = supervisor.health_snapshot()
            old["residue"].pop("cleanup_recovery")
            with patch.object(supervisor, "health_snapshot", return_value=old):
                self.assertNotIn("cleanup_recovery", compose_host_sessions_block(state, public=True)["residue"])
            with patch.object(supervisor, "health_snapshot", side_effect=RuntimeError("synthetic")):
                fallback = compose_host_sessions_block(state, public=True)["residue"]["cleanup_recovery"]
                self.assertEqual(fallback["state"], "unavailable")
                self.assertIsNone(fallback["next_check_at"])

    def test_inotify_positive_lower_bound_and_bounds(self) -> None:
        from runtime.orchestrator import host_supervisor as host
        import os
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            limit, proc = root/"limit", root/"proc"
            limit.write_text("1024")
            (proc/"123"/"fd").mkdir(parents=True)
            (proc/"123"/"fdinfo").mkdir()
            for fd in ("3", "4"):
                (proc/"123"/"fd"/fd).symlink_to("anon_inode:inotify")
                (proc/"123"/"fdinfo"/fd).write_text("inotify wd:1\n" * 500)
            original_open, original_scan = Path.open, os.scandir
            def opened(path: Path, *args: Any, **kwargs: Any) -> Any:
                return original_open(limit if str(path) == "/proc/sys/fs/inotify/max_user_watches" else path, *args, **kwargs)
            with patch.object(Path, "open", opened), patch.object(os, "scandir", side_effect=lambda path: original_scan(proc if path == "/proc" else path)):
                self.assertFalse(host._inotify_watch_pressure(), "never sum duplicate/inherited inotify instances")
                (proc/"123"/"fdinfo"/"3").write_text("inotify wd:1\n" * 973)
                self.assertTrue(host._inotify_watch_pressure(), "one instance positively proves >=95% usage")
                with patch.object(os, "getuid", return_value=os.getuid()+1):
                    self.assertFalse(host._inotify_watch_pressure(), "other users have separate watch allowances")
                with patch.object(host.time, "monotonic", side_effect=[0, 1]):
                    self.assertFalse(host._inotify_watch_pressure(), "deadline yields unknown, never a guessed cause")
                limit.write_text("1000000")
                self.assertFalse(host._inotify_watch_pressure(), "watch count above scan cap is unknown")
                limit.write_text("unreadable")
                self.assertFalse(host._inotify_watch_pressure())


class HostCleanupServiceTests(unittest.TestCase):
    """#1944 C02/C03/C06/C07 host-side service boundaries."""

    def test_repository_refresh_carries_original_preparation_through_durable_arm(self) -> None:
        import asyncio
        from runtime.infrastructure.memory_collection import CollectionObserver
        from runtime.models import TaskRecord
        from runtime.orchestrator.task_pause import TaskInvocation
        from runtime.orchestrator import workspace_adapters as adapters
        from runtime.platform.enforcement_policy import enforcement_policy_for
        from runtime.platform.process_census import ProcessObservation
        from runtime.platform.session_backend import Capability, CapabilityLevel, CapabilityReport, PendingHandle
        from scripts.mac_native.suite_repo_refresh import git_environment, stale_clone

        async def run(root: Path) -> None:
            with git_environment(root):
                generated, _, _ = stale_clone(root)
                helper = HostCleanupObservationTests()
                with helper.native(error="absent") as native:
                    report = CapabilityReport(native.backend.name, "0.1",
                        {Capability.KILLS_TREE_GUARANTEED: CapabilityLevel.GUARANTEED})
                    with patch("runtime.platform.backend_factory.select_session_backend", return_value=native.backend), patch.object(
                        native.backend, "probe", return_value=report
                    ):
                        async with fixture(root/"org") as (org, client):
                            state = client._transport.app.state.daemon
                            recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                            recovery.store.home.chmod(0o700)
                            recovery.turn()
                            workspace = org.root/"workspaces/worker"
                            (generated/"repos").rename(workspace/"repos")
                            db = org.db
                            db.insert_task(TaskRecord(id="TASK-refresh", brief="Synthetic Linux refresh",
                                assigned_agent="worker", team="retiring"))
                            db._memory_collection_context = SimpleNamespace(db=db,
                                memory_collection=CollectionObserver(org=org.slug, root=org.root, db=db))
                            owner = TaskInvocation(org.orchestrator, db.get_task("TASK-refresh"), "worker", "refresh-session")
                            owner.prepare()
                            children, armed = [], []
                            command_io = subprocess.run.side_effect

                            def command(argv: list[str], **kwargs: Any) -> Any:
                                if argv[-1] == native.backend._slice_name:
                                    return SimpleNamespace(returncode=0, stderr="", stdout=
                                        "LoadState=loaded\nActiveState=active\nSubState=active\nInvocationID="+"b"*32+"\nControlGroup=/slice\n")
                                if children and children[-1].poll() is not None:
                                    native.terminal_at = 0.0
                                return command_io(argv, **kwargs)

                            def prepare(request: Any, policy: Any) -> Any:
                                if native.cg.exists():
                                    shutil.rmtree(native.cg)
                                native.error = "absent"
                                return PendingHandle(native.backend.name, native.running.token, request.logical_id,
                                    invocation_kind="repository_preparation", executor_profile="repository_preparation")

                            def launch(unit: str, slice_name: str, argv: tuple, **kwargs: Any) -> Any:
                                records = [r for page in recovery.store.discover() for r in page.records]
                                self.assertEqual(len(records), 1)
                                record = records[0]
                                self.assertEqual(record.phase, "armed", "every Git child must durably arm before launch")
                                self.assertEqual((record.owner.preparation_id, record.owner.attempt_id,
                                    record.owner.session_id), (owner.identity, owner.refusal_attempt_id, owner.session_id))
                                armed.append(record.record_id)
                                native.cg.mkdir()
                                (native.cg/"cgroup.procs").write_text("")
                                (native.cg/"cgroup.events").write_text("populated 0\n")
                                policy = enforcement_policy_for("repository_preparation")
                                for name, value in (("memory.high", policy.memory_high_bytes),
                                        ("memory.max", policy.memory_max_bytes), ("pids.max", policy.tasks_max)):
                                    (native.cg/name).write_text(str(value))
                                process = subprocess.Popen(argv, cwd=kwargs["spec_cwd"], stdin=kwargs["spec_stdin"],
                                    stdout=kwargs["spec_stdout"], stderr=kwargs["spec_stderr"], text=kwargs["spec_text"])
                                children.append(process)
                                native.error, native.terminal_at = "", 100000.0
                                return process

                            def process(pid: int) -> Any:
                                return ProcessObservation(pid, 1, pid, "1", state="S") if any(
                                    p.pid == pid and p.poll() is None for p in children) else None

                            try:
                                with patch("runtime.platform.linux_systemd.subprocess.run", side_effect=command), patch.object(
                                    native.backend, "prepare", side_effect=prepare
                                ), patch.object(native.backend, "_systemd_run_scope", side_effect=launch), patch.object(
                                    native.backend, "_proc_cgroup", return_value=native.group
                                ), patch.object(native.backend._census, "start_identity", return_value="1"), patch.object(
                                    native.backend._census._reader, "read_process", side_effect=process
                                ), patch.object(native.backend, "_start_exit_capture",
                                    side_effect=lambda state, proc: state.capture_done.set()
                                ), patch.object(recovery, "arm", wraps=recovery.arm) as arming:
                                    try:
                                        result = adapters.refresh_workspace_repos(workspace, preparation=owner, host_supervisor=supervisor)
                                    except RuntimeError as exc:
                                        self.assertGreater(arming.call_count, 0)
                                        self.fail("shipping repository refresh failed after durable arm received "
                                            f"{type(arming.call_args.args[2]).__name__}: {exc}")
                                    evidence = next(iter(owner._repository_preparations.values()))
                                    self.assertTrue(all(call.args[2] is evidence for call in arming.call_args_list))
                                self.assertEqual(result, {"sample": True})
                                self.assertEqual((workspace/"repos/sample/value.txt").read_text(), "second\n")
                                self.assertGreater(len(armed), 1, "production probes and mutation children must use the same ownership seam")
                                self.assertTrue(all(p.poll() is not None for p in children))
                                self.assertTrue(all(e.closed for e in owner._repository_preparations.values()))
                                self.assertTrue(supervisor._residue.evaluate().admit, supervisor._residue._cleanup_causes)
                                self.assertEqual([r for page in recovery.store.discover() for r in page.records], [])
                            finally:
                                for p in children:
                                    if p.poll() is None:
                                        p.kill()
                                    p.wait(timeout=2)

        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_interrupted_initial_link_is_owned_pending_and_requires_fresh_proof(self) -> None:
        import os
        from runtime.infrastructure.host_cleanup_store import (
            CleanupOwner, HostCleanupError, HostCleanupRecord, HostCleanupStore,
        )
        helper = HostCleanupObservationTests()
        for alias in ("owned_pair", "foreign_alias", "extra_alias", "foreign_content"):
            with self.subTest(alias=alias), helper.native() as native:
                target = helper.target(native).model_copy(update={"prelaunch_absent": True,
                    "invocation_id": None, "cgroup_device": None, "cgroup_inode": None, "original_processes": ()})
                owner = CleanupOwner(runtime=str(native.root), org="synthetic", database=str(native.root/"org.db"),
                    agent_id="worker", session_id="sess-repository", preparation_id="prep", attempt_id="attempt")
                record = HostCleanupRecord(record_id="c"*32, generation=1, phase="armed", owner=owner, target=target)
                store = HostCleanupStore(native.root, native.root)
                with patch("runtime.infrastructure.host_cleanup_store.os.unlink", side_effect=OSError("interrupted unlink")):
                    with self.assertRaises(HostCleanupError):
                        store.publish(record)
                committed = native.root/"host-cleanup"/(record.record_id+".json")
                pending = committed.with_name("."+committed.name+".pending")
                self.assertEqual(committed.stat().st_ino, pending.stat().st_ino)
                self.assertEqual(committed.stat().st_nlink, 2)
                if alias == "foreign_alias":
                    pending.rename(native.root/"foreign-alias")
                elif alias == "extra_alias":
                    os.link(committed, native.root/"foreign-alias")
                elif alias == "foreign_content":
                    committed.write_bytes(record.model_copy(update={"owner": owner.model_copy(
                        update={"runtime": "/foreign-runtime"})}).to_bytes())
                pages = list(store.discover())
                found = [r for page in pages for r in page.pending]
                self.assertEqual(bool(found), alias == "owned_pair", "only the authentic two expected names are reconcilable")
                self.assertFalse(pages[-1].complete)
                if alias != "owned_pair":
                    continue
                # Both names survive while native evidence is unavailable.
                native.error = "error"
                with self.service(native) as service:
                    service.recovery.turn()
                    self.assertTrue(pending.exists())
                    self.assertFalse(service.supervisor._residue.evaluate().admit)
                    native.error = "absent"
                    shutil.rmtree(native.cg)
                    service.clock[0] += 61
                    calls = len(native.calls)
                    service.recovery.turn()
                    self.assertGreater(len(native.calls), calls, "reconciliation requires a new native check")
                    self.assertFalse(pending.exists(), "same-inode rename must finish the original unlink")
                    self.assertEqual(committed.stat().st_nlink, 1)
                    self.assertEqual(store.read(record.record_id), record)
                    for _ in range(5):
                        service.clock[0] += 61
                        service.recovery.turn()
                    self.assertFalse(service.supervisor._residue.evaluate().admit,
                        "recognizing publication never invents missing original-producer closure")

    @contextmanager
    def service(self, native: Any) -> Any:
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.infrastructure.host_cleanup_store import HostCleanupStore
        from runtime.orchestrator.host_supervisor import HostSessionSupervisor, canary_policy
        from runtime.platform.session_backend import CapabilityReport
        with patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
            supervisor = HostSessionSupervisor(backend=native.backend, policy=canary_policy(), publisher=lambda receipt: None)
            clock = [0.0]
            recovery = HostCleanupRecovery(HostCleanupStore(native.root, native.root), supervisor,
                                           monotonic=lambda: clock[0])
            try:
                yield SimpleNamespace(recovery=recovery, supervisor=supervisor, clock=clock)
            finally:
                import asyncio
                asyncio.run(recovery.close())

    def record(self, native: Any, *, record_id: str = "c"*32, store: Any = None, owner: Any = None,
               bound_only: bool = False) -> Any:
        from runtime.infrastructure.host_cleanup_store import CleanupCause, CleanupOwner, HostCleanupRecord, HostCleanupStore
        target = HostCleanupObservationTests().target(native).model_copy(update={"prelaunch_absent": True})
        unbound = target.model_copy(update={"invocation_id": None, "cgroup_device": None,
                                           "cgroup_inode": None, "original_processes": ()})
        owner = owner or CleanupOwner(runtime=str(native.root), org="synthetic", database=str(native.root/"org.db"),
            agent_id="worker", session_id="sess-synthetic", preparation_id="prep", attempt_id="attempt",
            thread_id="THR-synthetic", invocation_id=1)
        store = store or HostCleanupStore(native.root, native.root)
        armed = HostCleanupRecord(record_id=record_id, generation=1, phase="armed", owner=owner, target=unbound)
        store.publish(armed)
        bound = armed.model_copy(update={"generation": 2, "phase": "bound", "target": target})
        store.publish(bound, expected=armed)
        if bound_only:
            return bound
        observation = native.backend.inspect_cleanup(target)
        unresolved = bound.model_copy(update={"generation": 3, "phase": "unresolved",
            "causes": (CleanupCause(code="cleanup_incomplete", generation=3),), "original_observation": observation})
        store.publish(unresolved, expected=bound)
        return unresolved

    def test_unscoped_reprobe_preserves_independent_failure(self) -> None:
        from runtime.orchestrator.host_supervisor import ResidueAccountant, canary_policy
        accountant = ResidueAccountant(policy=canary_policy())
        accountant.note_measurement_failure("independent_sample")
        result = accountant.handle_successful_reprobe()
        self.assertTrue(result.blocked, "an unscoped recheck cannot erase sampling uncertainty")
        self.assertFalse(accountant.evaluate().admit)

    async def _owner_scenario(self, native: Any, root: Path, *, fail_arm: bool = False,
                              parent_failure: str | None = None, race: str | None = None,
                              recover_parent: bool = False, abandon_failure: bool = False,
                              arm_publication_failure: str | None = None) -> None:
        import asyncio
        import os
        import threading
        from runtime.daemon.host_cleanup_recovery import logger as cleanup_logger
        from runtime.platform.enforcement_policy import enforcement_policy_for
        from runtime.platform.process_census import ProcessObservation
        from runtime.platform.session_backend import CapabilityReport, LaunchSpec, PendingHandle
        from runtime.orchestrator.host_supervisor import AdmissionRequest, LaunchResult
        # Patch the factory BEFORE fixture enters DaemonState.from_runtime.
        report = CapabilityReport(native.backend.name, "0.1")
        with patch("runtime.platform.backend_factory.select_session_backend", return_value=native.backend), patch.object(
            native.backend, "probe", return_value=report
        ):
            async with fixture(root/"org") as (org, client):
                state = client._transport.app.state.daemon
                recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                if arm_publication_failure is not None:
                    recovery.monotonic = lambda: native.clock[0]
                recovery.store.home.chmod(0o700)  # Private synthetic home, regardless of host umask.
                self.assertTrue(list(recovery.store.discover())[-1].complete)
                recovery.turn()
                self.assertTrue(supervisor._residue.evaluate().admit, supervisor._residue._cleanup_causes)
                db = org.db
                db.insert_thread(ThreadRecord(id="THR-arm", subject="Synthetic cleanup arming"))
                db.add_thread_participant("THR-arm", "worker", added_by="founder")
                db.record_conversational_arrival(thread_id="THR-arm", speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic", recipients=["worker"])
                token = db.get_reply_delivery_state("THR-arm", "worker").queued_invocation_token
                owner = db._team_move_coordinator.threads.reserve(token)
                owner.claim = db.peek_conversational_reply(token)
                owner.last_spec = LaunchSpec(("synthetic-provider",))
                pending = PendingHandle(native.backend.name, native.running.token, "synthetic", invocation_kind="thread")
                request = AdmissionRequest(org=org.slug, agent_id="worker", invocation_kind="thread",
                    logical_id="THR-arm", executor_profile="synthetic", move_reservation=owner,
                    on_started=lambda pid: owner.on_started(), cancellation=owner.abort_control.token)
                original_command = subprocess.run
                launches, gate_during_write, parent_commands = [], [], []
                body_entered, body_release = threading.Event(), threading.Event()
                publication_entered, publication_release = threading.Event(), threading.Event()
                waiter_entered = threading.Event()
                publications, terminals = [], []
                original_publish = supervisor._publisher
                from runtime.infrastructure.host_cleanup_store import HostCleanupStore
                store_publish, armed_faults = HostCleanupStore.publish, []

                def publish_record(store: Any, record: Any, **kwargs: Any) -> None:
                    if record.phase != "armed" or armed_faults or arm_publication_failure is None:
                        return store_publish(store, record, **kwargs)
                    import stat
                    real_fsync = os.fsync
                    self.assertEqual(store.read(record.record_id), kwargs["expected"])
                    self.assertEqual((kwargs["expected"].phase, kwargs["expected"].generation), ("preparing", 1))

                    def fault(fd: int) -> None:
                        directory = stat.S_ISDIR(os.fstat(fd).st_mode)
                        if not armed_faults and directory == (arm_publication_failure == "directory_fsync"):
                            armed_faults.append(arm_publication_failure)
                            raise OSError("synthetic armed publication failure")
                        real_fsync(fd)

                    with patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=fault):
                        return store_publish(store, record, **kwargs)

                def publish(receipt: Any) -> None:
                    publications.append(receipt)
                    publication_entered.set()
                    if not publication_release.wait(5):
                        raise AssertionError("receipt publication was not released")
                    if race == "publish_error":
                        raise RuntimeError("synthetic publisher error")
                    original_publish(receipt)

                def fail_fsync(fd: int) -> None:
                    gate_during_write.append(supervisor._residue.evaluate().admit)
                    raise OSError("synthetic arm fsync failure")

                def command(argv: list[str], **kwargs: Any) -> Any:
                    if argv[-1] != native.backend._slice_name:
                        return original_command(argv, **kwargs)
                    parent_commands.append(tuple(argv))
                    self.assertGreater(kwargs["timeout"], 0)
                    self.assertLessEqual(kwargs["timeout"], 2.0)
                    self.assertEqual(argv[1], "--user")
                    if argv[2] == "start":
                        if parent_failure == "start":
                            return SimpleNamespace(returncode=1, stdout="", stderr="synthetic start failure")
                        (native.root/"slice").mkdir(exist_ok=True)
                        return SimpleNamespace(returncode=0, stdout="", stderr="")
                    self.assertEqual(argv[2], "show", "parent preparation must only start/query its slice")
                    present = (native.root/"slice").exists()
                    parent_generation = "c" if parent_failure == "changed" and sum(a[2] == "show" for a in parent_commands) > 1 else "b"
                    return SimpleNamespace(returncode=1 if parent_failure == "query" else 0,
                        stdout=("LoadState=" + ("loaded" if present else "not-found")
                            + "\nActiveState=" + ("active" if present else "inactive")
                            + "\nSubState=" + ("active" if present else "dead")
                            + "\nInvocationID=" + (parent_generation*32 if present else "")
                            + "\nControlGroup=" + (("/missing" if parent_failure == "path" else "/slice") if present else "") + "\n"), stderr="")

                def launch(*args: Any, **kwargs: Any) -> Any:
                    launches.append(True)
                    records = [record for page in recovery.store.discover() for record in page.records]
                    self.assertEqual(len(records), 1)
                    self.assertEqual(records[0].phase, "armed")
                    self.assertEqual(records[0].owner.attempt_id, owner.state.attempts[-1].attempt_id)
                    self.assertEqual(records[0].owner.invocation_id, owner.inv.id)
                    self.assertTrue(any(argv[2] == "start" for argv in parent_commands))
                    self.assertEqual(records[0].target.parent_cgroup, "/slice")
                    self.assertEqual(records[0].target.expected_cgroup, native.group)
                    native.cg.mkdir()
                    (native.cg/"cgroup.procs").write_text("")
                    (native.cg/"cgroup.events").write_text("populated 0\n")
                    policy = enforcement_policy_for("thread")
                    for name, value in (("memory.high", policy.memory_high_bytes),
                                        ("memory.max", policy.memory_max_bytes), ("pids.max", policy.tasks_max)):
                        (native.cg/name).write_text(str(value))
                    native.error = ""
                    native.terminal_at = 10000.0
                    native.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
                    return SimpleNamespace(pid=123, poll=lambda: None, kill=lambda: None)

                def body(running: Any) -> Any:
                    records = [record for page in recovery.store.discover() for record in page.records]
                    self.assertEqual(records[0].phase, "bound")
                    self.assertEqual(records[0].target.invocation_id, "a"*32)
                    self.assertTrue(records[0].target.prelaunch_absent)
                    native.processes.pop(123)
                    native.terminal_at = 0.0
                    if race is not None:
                        body_entered.set()
                        if not body_release.wait(5):
                            raise AssertionError("native body was not released")
                    return LaunchResult(success=True, duration_seconds=0.0)

                shutil.rmtree(native.cg)
                (native.root/"slice").rmdir()  # Fresh host: aggregate slice is absent.
                native.error = "absent"
                native.terminal_at = 0.0
                try:
                    with patch.object(native.backend, "prepare", return_value=pending), patch(
                        "runtime.platform.linux_systemd.subprocess.run", side_effect=command
                    ), patch.object(native.backend, "_systemd_run_scope", side_effect=launch), patch.object(
                        native.backend, "_proc_cgroup", return_value=native.group
                    ), patch.object(native.backend._census, "start_identity", return_value="1"), patch.object(
                        native.backend, "_start_exit_capture"
                    ), (patch.object(native.backend, "abandon", side_effect=OSError("synthetic abandon failure"))
                        if abandon_failure else nullcontext()
                    ), (patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=fail_fsync) if fail_arm else nullcontext()), (
                        patch.object(cleanup_logger, "warning", wraps=cleanup_logger.warning) if parent_failure else nullcontext()
                    ) as why, patch.object(HostCleanupStore, "publish", publish_record):
                        if race is None:
                            outcome = supervisor.run(request, launch_spec=owner.last_spec, launch_body=body,
                                                     final_prelaunch_validator=owner)
                        else:
                            with patch.object(supervisor, "_publisher", side_effect=publish), patch.object(
                                native.backend, "finish", wraps=native.backend.finish
                            ) as finish:
                                def produce() -> Any:
                                    try:
                                        return supervisor.run(request, launch_spec=owner.last_spec,
                                            launch_body=body, final_prelaunch_validator=owner,
                                            on_terminal=lambda outcome: terminals.append(outcome))
                                    finally:
                                        owner.finish(deferred=False, failed=False)

                                running = asyncio.create_task(asyncio.to_thread(produce))
                                cancelling = None
                                try:
                                    self.assertTrue(await asyncio.to_thread(body_entered.wait, 2))
                                    cancelling = asyncio.create_task(asyncio.to_thread(request.cancellation.cancel))
                                    self.assertTrue(await asyncio.to_thread(publication_entered.wait, 2))
                                    ctx = request.cancellation._control._ctx
                                    original_wait = ctx._cond.wait

                                    def wait(timeout: float | None = None) -> Any:
                                        waiter_entered.set()
                                        return original_wait(timeout)

                                    with patch.object(ctx._cond, "wait", side_effect=wait):
                                        body_release.set()
                                        waited = await asyncio.to_thread(waiter_entered.wait, 1)
                                        self.assertFalse(running.done(), "run must await held receipt publication")
                                        self.assertTrue(waited, "competing finalizer must wait for its owner")
                                        self.assertFalse(cancelling.done())
                                        self.assertEqual(supervisor.active_count(), 1)
                                        self.assertFalse(owner.state.attempts[-1].settled)
                                        self.assertIs(owner.admission.controls[owner.inv.id], owner.abort_control)
                                        self.assertEqual(terminals, [])
                                        records = [r for page in recovery.store.discover() for r in page.records]
                                        self.assertEqual(len(records), 1, "no retirement before terminal tail")
                                        self.assertEqual(records[0].phase, "retiring")
                                        publication_release.set()
                                        outcome = await asyncio.wait_for(running, 2)
                                        self.assertTrue(await asyncio.wait_for(cancelling, 2))
                                    self.assertEqual(finish.call_count, 1)
                                    self.assertEqual(len(publications), 1)
                                    self.assertEqual(len(terminals), 1)
                                    self.assertEqual(outcome.terminal_reason.value, "cancelled")
                                    self.assertIsNone(outcome.cleanup_error)
                                    self.assertTrue(owner.state.attempts[-1].settled)
                                    self.assertNotIn(owner.inv.id, owner.admission.controls)
                                    self.assertNotIn(owner.inv.id, owner.admission.live)
                                finally:
                                    body_release.set()
                                    publication_release.set()
                                    await asyncio.gather(running, *([cancelling] if cancelling else []), return_exceptions=True)
                    if arm_publication_failure is not None:
                        self.assertEqual(armed_faults, [arm_publication_failure])
                        self.assertIsNone(outcome.receipt)
                        self.assertEqual(launches, [], "failed arming must exclude native launch")
                        self.assertFalse(supervisor._residue.evaluate().admit)
                        pages = list(recovery.store.discover())
                        if arm_publication_failure == "file_fsync":
                            # Both names can report the same pending obligation.
                            self.assertEqual({(r.phase, r.generation) for p in pages for r in p.pending}, {("armed", 2)})
                            self.assertEqual(len({r.record_id for p in pages for r in p.pending}), 1)
                        else:
                            self.assertEqual([(r.phase, r.generation) for p in pages for r in p.records], [("armed", 2)])
                    elif parent_failure is not None:
                        self.assertIsNone(outcome.receipt)
                        self.assertEqual(launches, [], "unproven parent must never launch")
                        self.assertFalse(supervisor._residue.evaluate().admit)
                        if not recover_parent:
                            records = [r for page in recovery.store.discover() for r in page.records]
                            self.assertEqual(len(records), 1, "failed parent resolution must retain a durable owner")
                            self.assertEqual(records[0].phase, "preparing")
                        expected_reason = {"start": "cleanup parent start failed", "query": "cleanup parent unresolved",
                            "path": "cleanup parent identity unproven", "changed": "cleanup prelaunch absence unproven"}[parent_failure]
                        self.assertEqual([call.args[0] % call.args[1:] for call in why.call_args_list],
                            ["Cleanup prelaunch preparation refused: " + expected_reason])
                    elif fail_arm:
                        self.assertIsNone(outcome.receipt)
                        self.assertEqual(launches, [])
                        self.assertEqual(gate_during_write, [False])
                        self.assertFalse(supervisor._residue.evaluate().admit)
                        self.assertTrue(list(recovery.store.discover())[-1].unavailable)
                    else:
                        self.assertIsNotNone(outcome.receipt, outcome.error)
                        self.assertTrue(outcome.receipt.quiescent, outcome.error)
                        self.assertEqual(outcome.terminal_reason.value, "cancelled" if race else "success")
                        self.assertEqual([record for page in recovery.store.discover() for record in page.records], [])
                    self.assertEqual(supervisor.active_count(), 0)
                    self.assertEqual(supervisor._admission.released_total(), 1)
                finally:
                    if owner.owner_live:
                        owner.finish(deferred=False, failed=False)
                if arm_publication_failure is not None:
                    from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
                    history = [tuple(row) for row in db._conn.execute("SELECT * FROM audit_log ORDER BY id")]
                    before = len(native.calls)
                    with patch("runtime.platform.linux_systemd.subprocess.run", side_effect=command):
                        native.error = "error"
                        for _ in range(3):
                            native.clock[0] += 61
                            recovery.turn()
                            self.assertFalse(supervisor._residue.evaluate().admit,
                                "no-launch acknowledgement cannot replace fresh native proof")
                        native.error = "absent"
                        for _ in range(12):
                            native.clock[0] += 61
                            recovery.turn()
                        self.assertEqual(supervisor._residue.evaluate().admit, not abandon_failure,
                            "armed publication must recover automatically only with original no-launch acknowledgement")
                        self.assertGreater(len(native.calls), before)
                        pages = list(recovery.store.discover())
                        self.assertTrue(pages[-1].complete)
                        records = [r for p in pages for r in p.records]
                        self.assertEqual(len(records), 1 if abandon_failure else 0)
                        if abandon_failure:
                            self.assertFalse(records[0].prelaunch_closed)
                        self.assertEqual([tuple(row) for row in db._conn.execute("SELECT * FROM audit_log ORDER BY id")], history)
                        await recovery.close()
                        recovery = HostCleanupRecovery(recovery.store, supervisor, monotonic=lambda: native.clock[0])
                        state.host_cleanup_recovery = recovery
                        for _ in range(3):
                            native.clock[0] += 61
                            recovery.turn()
                        self.assertEqual(supervisor._residue.evaluate().admit, not abandon_failure,
                            "reconstruction must preserve the no-launch acknowledgement requirement")
                    self.assertEqual(launches, [])
                if recover_parent:
                    from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
                    await recovery.close()
                    recovery = HostCleanupRecovery(recovery.store, supervisor, monotonic=lambda: native.clock[0])
                    state.host_cleanup_recovery = recovery
                    parent_failure = None
                    before = len(native.calls)
                    with patch("runtime.platform.linux_systemd.subprocess.run", side_effect=command):
                        for _ in range(5):
                            native.clock[0] += 61
                            recovery.turn()
                    self.assertEqual(supervisor._residue.evaluate().admit, not abandon_failure,
                        "fresh absence needs the original positive no-launch abandon/return")
                    self.assertGreater(len(native.calls), before)
                    records = [r for page in recovery.store.discover() for r in page.records]
                    self.assertEqual(len(records), 1 if abandon_failure else 0)
                    if abandon_failure:
                        self.assertFalse(records[0].prelaunch_closed)
                    self.assertEqual(launches, [])

    def test_real_owner_arms_before_native_launch_and_binds_before_body(self) -> None:
        import asyncio
        for fail_arm in (False, True):
            with self.subTest(fail_arm=fail_arm), HostCleanupObservationTests().native(terminal_at=10000.0) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch), fail_arm=fail_arm))

    def test_unproven_prelaunch_parent_refuses_without_launch(self) -> None:
        import asyncio
        for failure in ("start", "query", "path", "changed"):
            with self.subTest(failure=failure), HostCleanupObservationTests().native(terminal_at=10000.0) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch), parent_failure=failure))

    def test_prelaunch_parent_failure_retries_after_original_no_launch_return(self) -> None:
        import asyncio
        for abandon_failure in (False, True):
            with self.subTest(abandon_failure=abandon_failure), HostCleanupObservationTests().native(
                terminal_at=10000.0
            ) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch), parent_failure="query",
                    recover_parent=True, abandon_failure=abandon_failure))

    def test_armed_file_fsync_failure_recovers_only_after_no_launch_acknowledgement(self) -> None:
        import asyncio
        for abandon_failure in (False, True):
            with self.subTest(abandon_failure=abandon_failure), HostCleanupObservationTests().native(
                terminal_at=10000.0
            ) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch),
                    arm_publication_failure="file_fsync", abandon_failure=abandon_failure))

    def test_armed_directory_fsync_failure_recovers_only_after_no_launch_acknowledgement(self) -> None:
        import asyncio
        for abandon_failure in (False, True):
            with self.subTest(abandon_failure=abandon_failure), HostCleanupObservationTests().native(
                terminal_at=10000.0
            ) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch),
                    arm_publication_failure="directory_fsync", abandon_failure=abandon_failure))

    def test_cancel_finalizer_waits_for_held_receipt_publication(self) -> None:
        import asyncio
        for race in ("publish", "publish_error"):
            with self.subTest(race=race), HostCleanupObservationTests().native(terminal_at=10000.0) as native, tempfile.TemporaryDirectory() as scratch:
                asyncio.run(self._owner_scenario(native, Path(scratch), race=race))

    def test_exact_cause_generation_does_not_clear_other_records(self) -> None:
        from runtime.orchestrator.host_supervisor import ResidueAccountant, canary_policy
        accountant = ResidueAccountant(policy=canary_policy())
        a = accountant.note_measurement_failure(cause_id="A")
        b = accountant.note_measurement_failure(cause_id="B")
        newer = accountant.note_measurement_failure(cause_id="A")
        self.assertFalse(accountant.handle_successful_reprobe(cause_id="A", generation=a).accepted)
        self.assertTrue(accountant.handle_successful_reprobe(cause_id="A", generation=newer).blocked)
        self.assertFalse(accountant.evaluate().admit)
        self.assertFalse(accountant.handle_successful_reprobe(cause_id="B", generation=b).blocked)
        self.assertTrue(accountant.evaluate().admit)

    def test_infinite_capped_retry_retains_why_and_publication_block(self) -> None:
        from runtime.daemon.host_cleanup_recovery import BACKOFF
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000.0) as native:
            original = self.record(native)
            with self.service(native) as service:
                recovery = service.recovery
                expected = (1, 2, 5, 10, 30, 60, 60, 60)
                for delay in expected:
                    recovery.turn()
                    self.assertFalse(service.supervisor._residue.evaluate().admit)
                    self.assertEqual(recovery._due[original.record_id] - service.clock[0], delay)
                    current = recovery.store.read(original.record_id)
                    self.assertEqual(current.original_observation, original.original_observation)
                    self.assertEqual(current.causes, original.causes)
                    service.clock[0] += delay
                self.assertEqual(BACKOFF[-1], 60)
                native.error = "error"
                recovery.turn()
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                service.clock[0] += 60
                native.error, native.terminal_at = "", 0.0
                from runtime.platform.process_census import ProcessObservation
                native.processes[123] = ProcessObservation(123, 1, 123, "1", state="S")
                recovery.turn()
                self.assertFalse(recovery.store.read(original.record_id).latest_observation.quiescent)
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                native.processes.pop(123)
                service.clock[0] += 60
                recovery.turn()
                current = recovery.store.read(original.record_id)
                self.assertTrue(current.latest_observation.quiescent)
                self.assertEqual(current.phase, "publish_pending")
                self.assertEqual(current.original_observation.events()[0], "cleanup_reason:unit_active")
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                self.assertFalse(any("stop" in call[1] or "kill" in call[1] for call in native.calls))

    def test_pending_publication_reopens_only_after_fresh_matching_absence(self) -> None:
        from runtime.infrastructure.host_cleanup_store import HostCleanupError, HostCleanupStore
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000.0) as native:
            original = self.record(native)
            store = HostCleanupStore(native.root, native.root)
            pending = original.model_copy(update={"generation": 4})
            with patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=OSError("synthetic write failure")):
                with self.assertRaises(HostCleanupError):
                    store.publish(pending, expected=original)
            with self.assertRaises(HostCleanupError):
                store.read(original.record_id)
            native.terminal_at, native.generation = 0.0, "b"*32
            with self.service(native) as service:
                service.recovery.turn()
                with self.assertRaises(HostCleanupError):
                    store.read(original.record_id)
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                native.generation = "a"*32
                service.clock[0] = 1.0
                service.recovery.turn()
                self.assertEqual(store.read(original.record_id), pending)
                service.recovery.turn()
                self.assertEqual(store.read(original.record_id).original_observation, original.original_observation)
                self.assertFalse(service.supervisor._residue.evaluate().admit)

    def test_discovery_episodes(self) -> None:
        from runtime.orchestrator.host_supervisor import AdmissionRequest
        with HostCleanupObservationTests().native() as native, self.service(native) as service, patch(
            "runtime.daemon.host_cleanup_recovery.logger.warning"
        ) as warn:
            supervisor, recovery = service.supervisor, service.recovery
            for mode, delta in ((0o775, 1), (0o777, 1), (0o755, 0), (0o775, 1), (0o755, 0)):
                native.root.chmod(mode)
                before = warn.call_count
                for _ in range(101):
                    recovery.turn()
                    for org in ("a", "b"):
                        for kind in ("task", "thread_reply"):
                            request = AdmissionRequest(org, kind, "queued", "test", agent_id="worker")
                            self.assertEqual(supervisor._residue.evaluate(request).admit, mode == 0o755)
                    view = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual(view.get("discovery_reason"), "home_mode" if delta else None)
                    self.assertEqual(warn.call_count - before, delta)
                spool = native.root/"host-cleanup"
                if before == 0:
                    self.assertFalse(spool.exists())
                if not delta:
                    self.assertEqual(spool.stat().st_mode & 0o7777, 0o700)

    def test_discovery_exhaustion(self) -> None:
        for fault in ("home", "spool", "epoch", "signature", "replace_home", "replace_spool", "uid", "stat"):
            with self.subTest(fault=fault), HostCleanupObservationTests().native() as native, self.service(native) as service:
                recovery = service.recovery
                original = recovery.store.discover
                home, spool = native.root, native.root/"host-cleanup"

                def mutate(**kwargs):
                    cursor = original(**kwargs)
                    page = next(cursor)
                    self.assertTrue(page.complete)
                    yield page
                    if fault == "home":
                        home.chmod(0o775)
                    elif fault == "spool":
                        spool.chmod(0o755)
                    elif fault == "epoch":
                        recovery.store._inventory_generation += 1
                    elif fault == "signature":
                        (spool/"unseen").touch()
                    elif fault.startswith("replace"):
                        path = home if fault == "replace_home" else spool
                        old = path.with_name(path.name + "-saved")
                        path.rename(old)
                        try:
                            path.mkdir(mode=0o700)
                            return (yield from cursor)
                        finally:
                            path.rmdir()
                            old.rename(path)
                    elif fault == "uid":
                        with patch("os.getuid", return_value=-1):
                            return (yield from cursor)
                    else:
                        with patch("os.stat", side_effect=PermissionError):
                            return (yield from cursor)
                    return (yield from cursor)

                with patch.object(recovery.store, "discover", mutate):
                    recovery.turn()
                self.assertFalse(recovery.accountant.evaluate().admit)
                self.assertFalse(recovery._inventory_complete)
                if fault == "signature":
                    (spool/"unseen").rename(home/"preserved")
                home.chmod(0o755)
                spool.chmod(0o700)
                recovery.turn()
                self.assertTrue(recovery.accountant.evaluate().admit)

    def test_discovery_order(self) -> None:
        import os
        from itertools import pairwise
        scan = os.scandir
        reasons = ("foreign_record", "invalid_record", "unknown_entry", "read_unavailable", "persistent_pending")
        for stronger, weaker in pairwise(reasons):
            for reverse in (False, True):
                for split in (False, True):
                    with self.subTest(pair=(stronger, weaker), reverse=reverse, split=split), \
                            HostCleanupObservationTests().native(terminal_at=10000) as native, self.service(native) as service:
                        recovery = service.recovery
                        record = self.record(native)
                        spool = native.root/"host-cleanup"
                        good = spool/(record.record_id+".json")
                        recovery._due[record.record_id] = 1000
                        names = {}
                        for i, reason in enumerate((stronger, weaker)):
                            key = f"{i:032x}"
                            path = spool/(key+".json")
                            item = record.model_copy(update={"record_id":key})
                            if reason == "persistent_pending":
                                path = spool/("."+path.name+".pending")
                            elif reason == "foreign_record":
                                item = item.model_copy(update={"owner":item.owner.model_copy(update={"runtime":"/elsewhere"})})
                            elif reason == "unknown_entry":
                                path = spool/"unknown"
                            path.write_bytes(b'{"a":0,"a":1}' if reason == "invalid_record" else item.to_bytes())
                            path.chmod(0o600)
                            names[reason] = path.name
                            recovery._due[key] = 1000
                        order = list(names.values())[::(-1 if reverse else 1)]
                        if split:
                            for number in range(2, 65):
                                filler = record.model_copy(update={"record_id": f"{number:032x}"})
                                path = spool/(filler.record_id+".json")
                                path.write_bytes(filler.to_bytes())
                                path.chmod(0o600)
                                recovery._due[filler.record_id] = 1000
                                order.insert(1, path.name)
                        order.append(good.name)
                        read = recovery.store._read_at

                        def controlled(directory, name):
                            if name == names.get("read_unavailable"):
                                raise PermissionError("raw-private")
                            return read(directory, name)

                        @contextmanager
                        def listing(directory):
                            with scan(directory) as entries:
                                by_name = {e.name:e for e in entries}
                            yield (by_name[key] for key in order)

                        def reason():
                            return service.supervisor.health_snapshot()["residue"]["cleanup_recovery"].get("discovery_reason")

                        with patch("os.scandir", listing), patch.object(recovery.store, "_read_at", controlled), patch(
                            "runtime.daemon.host_cleanup_recovery.logger.warning"
                        ) as warn:
                            if "persistent_pending" in names:
                                both = order
                                order = [names[weaker]]
                                recovery.turn()
                                recovery.turn()
                                order = both
                                service.clock[0] = 60
                            recovery.turn()
                            self.assertEqual(reason(), weaker if split and reverse else stronger)
                            for _ in range(5 if split else 3):
                                recovery.turn()
                                self.assertFalse(recovery.accountant.evaluate().admit)
                            self.assertEqual(reason(), stronger)
                            self.assertEqual(warn.call_count, 1 + int(split and reverse))
                            self.assertIn(record.record_id, recovery._records)
                            order.remove(names[stronger])
                            for _ in range(6):
                                recovery.turn()
                                self.assertFalse(recovery.accountant.evaluate().admit)
                            self.assertEqual(reason(), weaker)
                            self.assertEqual(warn.call_count, 2 + int(split and reverse))
                            self.assertTrue(all((spool/name).exists() for name in names.values()))

    def test_discovery_intermittent_read(self) -> None:
        for mixed in (False, True):
            with self.subTest(mixed=mixed), HostCleanupObservationTests().native(terminal_at=10000) as native, \
                    self.service(native) as service, patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                recovery = service.recovery
                item = self.record(native)
                spool = native.root/"host-cleanup"
                foreign = spool/(item.record_id+".json")
                foreign.write_bytes(item.model_copy(update={"owner": item.owner.model_copy(
                    update={"runtime": "/elsewhere"})}).to_bytes())
                if mixed:
                    (spool/"unknown").touch()
                read = recovery.store._read_at

                def intermittent(directory, name):
                    if unavailable and name == foreign.name:
                        raise PermissionError
                    return read(directory, name)

                with patch.object(recovery.store, "_read_at", intermittent):
                    for unavailable in (False, True, False, True):
                        recovery.turn()
                        recovery.turn()
                        self.assertFalse(recovery.accountant.evaluate().admit)
                        self.assertEqual(recovery.discovery_reason, "foreign_record")
                        warn.assert_called_once()
                    # Preserve the foreign bytes outside the fixture inventory.
                    foreign.rename(native.root/"preserved")
                    (spool/"unknown").touch()
                    recovery.turn()
                    self.assertEqual(recovery.discovery_reason, "foreign_record")
                    recovery.turn()
                    self.assertEqual(recovery.discovery_reason, "unknown_entry")
                    self.assertFalse(recovery.accountant.evaluate().admit)
                    self.assertEqual(warn.call_count, 2)

    def test_discovery_shadowed_predecessor(self) -> None:
        import os
        from runtime.infrastructure.host_cleanup_store import HostCleanupPending

        scan = os.scandir
        for reason in ("foreign_record", "invalid_record", "read_unavailable"):
            for committed_first in (False, True):
                with self.subTest(reason=reason, committed_first=committed_first), \
                        HostCleanupObservationTests().native(terminal_at=10000) as native, self.service(native) as service:
                    recovery = service.recovery
                    record = self.record(native)
                    key = record.record_id
                    suffix = self.record(native, record_id="d"*32)
                    recovery._due.update({key: 1000, suffix.record_id: 1000})
                    spool = native.root/"host-cleanup"
                    committed = spool/(key+".json")
                    pending = spool/("."+key+".json.pending")
                    successor = record.model_copy(update={"generation": 4})
                    pending.write_bytes(successor.to_bytes())
                    pending.chmod(0o600)
                    if reason == "foreign_record":
                        committed.write_bytes(record.model_copy(update={"owner": record.owner.model_copy(
                            update={"runtime": "/elsewhere"})}).to_bytes())
                    elif reason == "invalid_record":
                        committed.write_bytes(b"invalid")
                    before = committed.read_bytes()
                    order = [committed.name, pending.name] if committed_first else [pending.name, committed.name]
                    order.append(suffix.record_id+".json")
                    read = recovery.store._read_at

                    @contextmanager
                    def listing(directory):
                        with scan(directory) as entries:
                            yield iter(sorted(entries, key=lambda entry: order.index(entry.name)))

                    def controlled(directory, name):
                        if name == committed.name and reason == "read_unavailable":
                            raise PermissionError
                        return read(directory, name)

                    with (
                        patch("os.scandir", listing),
                        patch.object(recovery.store, "_read_at", side_effect=controlled) as reads,
                        patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn,
                        patch.object(recovery, "_inspect") as inspect_target,
                    ):
                        for now in (0, 60, 120):
                            service.clock[0] = now
                            reads.reset_mock()
                            recovery.turn()
                            self.assertEqual(recovery.discovery_reason, reason)
                            self.assertEqual([call.args[1] for call in reads.call_args_list], order)
                            recovery.turn()
                            self.assertFalse(recovery.accountant.evaluate().admit)
                            self.assertIsNone(recovery.accountant.cause_snapshot(key))
                            self.assertIsNotNone(recovery.accountant.cause_snapshot(suffix.record_id))
                            warn.assert_called_once()
                        inspect_target.assert_not_called()
                    with self.assertRaises(HostCleanupPending) as caught:
                        recovery.store.read(key)
                    self.assertEqual(caught.exception.record, successor)
                    self.assertEqual(committed.read_bytes(), before)
                    self.assertEqual(pending.read_bytes(), successor.to_bytes())

    def test_discovery_pending_page_delay(self) -> None:
        import os

        scan = os.scandir
        for slow_first in (True, False):
            with self.subTest(slow_first=slow_first), HostCleanupObservationTests().native(terminal_at=10000) as native, \
                    self.service(native) as service:
                recovery = service.recovery
                record = self.record(native)
                pending = native.root/"host-cleanup"/("."+record.record_id+".json.pending")
                pending.write_bytes(record.model_copy(update={"generation": 4}).to_bytes())
                pending.chmod(0o600)
                recovery._due[record.record_id] = 1000

                @contextmanager
                def listing(directory):
                    def delayed(entries):
                        yield entries[0]
                        service.clock[0] = delivered
                        yield entries[1]

                    with scan(directory) as entries:
                        yield delayed(sorted(entries, key=lambda entry: entry.name))

                with patch("os.scandir", listing), patch.object(recovery, "_inspect") as inspect_target, \
                        patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                    # A late first page cannot postpone qualification, and
                    # a late second page cannot promote a pre-threshold read.
                    for sight, delivered in (
                        (0, 0.05 if slow_first else 0),
                        (59.99, 59.99 if slow_first else 60),
                        (60, 60),
                    ):
                        service.clock[0] = sight
                        recovery.turn()
                        recovery.turn()
                        self.assertFalse(recovery.accountant.evaluate().admit)
                        self.assertEqual(recovery.discovery_reason, "persistent_pending" if sight == 60 else None)
                        self.assertEqual(warn.call_count, int(sight == 60))
                    inspect_target.assert_not_called()

    def test_discovery_pending_unreadable(self) -> None:
        with HostCleanupObservationTests().native(terminal_at=10000) as native, self.service(native) as service:
            recovery = service.recovery
            record = self.record(native)
            pending = native.root/"host-cleanup"/("."+record.record_id+".json.pending")
            pending.write_bytes(record.model_copy(update={"generation": 4}).to_bytes())
            pending.chmod(0o600)
            recovery._due[record.record_id] = 1000
            with patch.object(recovery, "_inspect") as inspect_target, patch(
                "runtime.daemon.host_cleanup_recovery.logger.warning"
            ) as warn:
                recovery.turn()
                recovery.turn()
                service.clock[0] = 59
                with patch.object(recovery.store, "_read_at", side_effect=PermissionError):
                    recovery.turn()
                    recovery.turn()
                self.assertEqual(recovery.discovery_reason, "read_unavailable")
                service.clock[0] = 60
                recovery.turn()
                self.assertEqual(recovery.discovery_reason, "read_unavailable")
                recovery.turn()
                self.assertEqual(recovery.discovery_reason, "persistent_pending")
                self.assertEqual(warn.call_count, 2)
                self.assertFalse(recovery.accountant.evaluate().admit)
                inspect_target.assert_not_called()

    def test_discovery_pending_age(self) -> None:
        for threshold in (60, 60.001, 95):
            with self.subTest(threshold=threshold), HostCleanupObservationTests().native(terminal_at=10000) as native, \
                    self.service(native) as service, patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                recovery = service.recovery
                record = self.record(native)
                name = native.root/"host-cleanup"/("."+record.record_id+".json.pending")
                name.write_bytes(record.model_copy(update={"generation":4}).to_bytes())
                name.chmod(0o600)
                recovery._due[record.record_id] = 1000
                with patch.object(recovery, "_inspect") as inspect_target:
                    recovery.turn()
                    recovery.turn()
                    # Replace with identical bytes on a distinct inode just
                    # before the threshold. The old age cannot transfer.
                    replacement = native.root/"replacement"
                    replacement.write_bytes(name.read_bytes())
                    replacement.chmod(0o600)
                    replacement.replace(name)
                    for age in (0, 1, 30, 59.999, threshold, 120):
                        service.clock[0] = 59 + age
                        recovery.turn()
                        recovery.turn()
                        self.assertFalse(recovery.accountant.evaluate().admit)
                        view = service.supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                        self.assertEqual(view.get("discovery_reason"), "persistent_pending" if age >= threshold else None)
                        self.assertEqual(warn.call_count, int(age >= threshold))
                    inspect_target.assert_not_called()

    def test_discovery_pending_alias(self) -> None:
        import os
        from itertools import count
        from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupError, HostCleanupRecord

        helper = HostCleanupObservationTests()
        scan = os.scandir
        for phase in ("preparing", "armed"):
            for committed_first in (True, False):
                with self.subTest(phase=phase, committed_first=committed_first), helper.native() as native, \
                        self.service(native) as service:
                    recovery = service.recovery
                    target = helper.target(native).model_copy(update={"prelaunch_absent": True,
                        "invocation_id": None, "cgroup_device": None, "cgroup_inode": None, "original_processes": ()})
                    owner = CleanupOwner(runtime=str(native.root), org="synthetic", database=str(native.root/"org.db"),
                        agent_id="worker", session_id="sess-synthetic", preparation_id="prep", attempt_id="attempt")
                    record = HostCleanupRecord(record_id="c"*32, generation=1, phase=phase, owner=owner,
                        reserved_unit=target.unit, target=target if phase == "armed" else None)
                    with patch("os.unlink", side_effect=OSError("interrupted link")), self.assertRaises(HostCleanupError):
                        recovery.store.publish(record)
                    committed = native.root/"host-cleanup"/(record.record_id+".json")
                    pending = committed.with_name("."+committed.name+".pending")
                    self.assertTrue(committed.samefile(pending))
                    recovery._due[record.record_id] = 1000

                    @contextmanager
                    def listing(directory):
                        with scan(directory) as entries:
                            yield iter(sorted(entries, key=lambda entry: entry.name, reverse=committed_first))

                    # A slow entry forces one name per page, including the
                    # committed name of the interrupted link pair.
                    with patch("os.scandir", listing), patch("runtime.infrastructure.host_cleanup_store.time",
                            SimpleNamespace(monotonic=count().__next__)), patch.object(recovery, "_inspect") as inspect_target, \
                            patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                        recovery.turn()
                        service.clock[0] = 60
                        for _ in range(3):  # alias, terminal page, iterator exit
                            recovery.turn()
                            self.assertFalse(recovery.accountant.evaluate().admit)
                            self.assertIsNone(recovery.discovery_reason)
                            warn.assert_not_called()
                        for _ in range(5):  # first qualifying sight, through the next scan
                            recovery.turn()
                            view = service.supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                            self.assertEqual(view["discovery_reason"], "persistent_pending")
                            self.assertFalse(recovery.accountant.evaluate().admit)
                            warn.assert_called_once()
                        # Finish the current scan. Neither name can be read
                        # next time. One later fresh pair still has its old age.
                        for _ in range(3):
                            recovery.turn()
                        with patch.object(recovery.store, "_read_at", side_effect=PermissionError):
                            for _ in range(4):
                                recovery.turn()
                        self.assertEqual(recovery.discovery_reason, "read_unavailable")
                        service.clock[0] = 61
                        for _ in range(4):
                            recovery.turn()
                        self.assertEqual(recovery.discovery_reason, "persistent_pending")
                        self.assertEqual(warn.call_count, 3)
                        inspect_target.assert_not_called()
                        self.assertTrue(committed.samefile(pending))

    def test_discovery_pending_reconciliation(self) -> None:
        import os
        from runtime.infrastructure.host_cleanup_store import HostCleanupError

        for failure in ("rename", "fsync", "readback", "none"):
            with self.subTest(failure=failure), HostCleanupObservationTests().native(terminal_at=10000) as native, \
                    self.service(native) as service:
                recovery = service.recovery
                original = self.record(native, store=recovery.store)
                successor = original.model_copy(update={"generation": 4})
                with patch("os.replace", side_effect=OSError), self.assertRaises(HostCleanupError):
                    recovery.store.publish(successor, expected=original)
                committed = native.root/"host-cleanup"/(original.record_id+".json")
                pending = committed.with_name("."+committed.name+".pending")
                self.assertEqual(pending.read_bytes(), successor.to_bytes())
                native.terminal_at = 0
                read = recovery.store._read_at

                def readback(directory, name):
                    if failure == "readback" and name == committed.name and not pending.exists():
                        raise OSError("readback")
                    return read(directory, name)

                with patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                    with patch("os.replace", wraps=os.replace) as rename, patch("os.fsync", wraps=os.fsync) as sync, \
                            patch.object(recovery.store, "_read_at", readback):
                        if failure == "rename":
                            rename.side_effect = OSError
                        if failure == "fsync":
                            sync.side_effect = OSError
                        recovery.turn()
                        rename.assert_called_once()
                        self.assertEqual(sync.call_count, int(failure != "rename"))
                    self.assertEqual(pending.exists(), failure == "rename")
                    self.assertEqual(committed.read_bytes(), (original if pending.exists() else successor).to_bytes())
                    self.assertEqual(original.record_id in recovery._pending, failure != "none")
                    self.assertFalse(recovery.accountant.evaluate().admit)
                    # Freeze retries. Only a fresh observation on disk can
                    # establish persistence, even if reconciliation raised.
                    recovery._due[original.record_id] = 1000
                    service.clock[0] = 61
                    for _ in range(4):
                        recovery.turn()
                        self.assertFalse(recovery.accountant.evaluate().admit)
                    view = service.supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    self.assertEqual(view.get("discovery_reason"), "persistent_pending" if pending.exists() else None)
                    self.assertEqual(warn.call_count, int(pending.exists()))
                    if not pending.exists():
                        self.assertEqual(recovery.store.read(original.record_id), successor)
                        self.assertIsNotNone(recovery.accountant.cause_snapshot(original.record_id))

    def test_discovery_masking(self) -> None:
        import io
        import logging
        from runtime.daemon.host_cleanup_recovery import logger
        from runtime.org_secrets import output
        with HostCleanupObservationTests().native() as native, self.service(native) as service, patch.object(
            logging.Handler, "format", logging.Handler.format
        ), patch.object(output, "_ORG_ROOTS", lambda: (native.root,)), patch.object(
            output, "_PUBLISHED", {native.root:output.Snapshot(1, "available", (b"synthetic-canary",))}
        ):
            output.install_closed_secret_logging()
            home = native.root/'synthetic-canary\r\n\x1b\u202e"$(cmd)'
            for _ in range(8):
                home /= "测"*70
            home.mkdir(parents=True)
            home.chmod(0o775)
            service.recovery.store.home = home
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            logger.addHandler(handler)
            try:
                service.recovery.turn()
                self.assertEqual(len(stream.getvalue().splitlines()), 1)
                line, = stream.getvalue().splitlines()
                message = line.split(f" WARNING {logger.name} ")[1]
                self.assertLessEqual(len(message.encode()), 1024)
                for value in (output.MARKER, "0775", "tasks", "replies", "all orgs", "group", "other"):
                    self.assertIn(value, message)
                for value in ("synthetic-canary", "\x1b", "\u202e", "$(cmd)"):
                    self.assertNotIn(value, message)
                with patch.object(output, "_PUBLISHED", {}):
                    home.chmod(0o777)
                    service.recovery.turn()
                    self.assertEqual(stream.getvalue().splitlines()[1], "org_secret_diagnostic_unavailable")
            finally:
                logger.removeHandler(handler)

    def test_discovery_pages(self) -> None:
        from runtime.infrastructure.host_cleanup_store import HostCleanupStore
        with HostCleanupObservationTests().native(terminal_at=10000) as native:
            store = HostCleanupStore(native.root, native.root)
            spool = native.root/"host-cleanup"
            with patch("runtime.infrastructure.host_cleanup_store.time.monotonic", return_value=0):
                self.assertEqual([len(p.records) for p in store.discover()], [0])
                record = self.record(native)
                for n in range(1, 130):
                    if n > 1:
                        item = record.model_copy(update={"record_id":f"{n:032x}"})
                        path = spool/(item.record_id+".json")
                        path.write_bytes(item.to_bytes())
                        path.chmod(0o600)
                    if n in (1, 63, 64, 65, 128, 129):
                        pages = list(store.discover())
                        self.assertEqual([len(p.records) for p in pages], [64]*(n//64)+[n%64])
                        self.assertTrue(pages[-1].complete)
            for elapsed, expected in ((0.09999, 64), (0.1, 1), (0.10001, 1)):
                with patch("runtime.infrastructure.host_cleanup_store.time.monotonic", side_effect=[0]+[elapsed]*200):
                    self.assertEqual(len(list(store.discover())[0].records), expected)
            for length in (32767, 32768, 32769):
                data = item.to_bytes().ljust(length)
                path.write_bytes(data)
                pages = list(store.discover())
                self.assertEqual(pages[-1].complete, length <= 32768)
                self.assertEqual(sum(len(p.records) for p in pages), 128+int(length <= 32768))

        # Reach the actual serialized limit, independently of input whitespace.
        from runtime.platform.session_backend import CleanupIdentity
        with HostCleanupObservationTests().native(terminal_at=10000) as native:
            store = HostCleanupStore(native.root, native.root)
            record = self.record(native)
            spool = native.root/"host-cleanup"
            remembered = []
            for pid in range(1, 1025):
                identity = CleanupIdentity(pid=pid, start_identity="a")
                candidate = record.model_copy(update={"remembered_processes": (*remembered, identity)})
                room = 32768 - len(candidate.to_bytes())
                remembered.append(identity.model_copy(update={"start_identity": "a"*min(128, room+1)}))
                if room < 128:
                    break
            full = record.model_copy(update={"remembered_processes": tuple(remembered)})
            for i in range(64):
                key = record.record_id if not i else f"{i:032x}"
                path = spool/(key+".json")
                data = full.model_copy(update={"record_id": key}).to_bytes()
                self.assertEqual(len(data), 32768)
                path.write_bytes(data)
                path.chmod(0o600)
            with patch("runtime.infrastructure.host_cleanup_store.time.monotonic", return_value=0):
                first, last = store.discover()
            self.assertEqual(sum(len(r.to_bytes()) for r in first.records[:63]), 2064384)
            self.assertEqual(sum(len(r.to_bytes()) for r in first.records), 2097152)
            self.assertFalse(first.complete)
            self.assertTrue(last.complete)
            self.assertEqual(last.records, ())

    def test_discovery_directories(self) -> None:
        import os
        with HostCleanupObservationTests().native() as native, self.service(native) as service:
            recovery = service.recovery
            recovery.turn()
            spool = native.root/"host-cleanup"
            def check(expected):
                recovery.turn()
                view = service.supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                self.assertEqual(view.get("discovery_reason"), expected)
                self.assertEqual(recovery.accountant.evaluate().admit, expected is None)
            native.root.chmod(0o775)
            with patch("os.getuid", return_value=-1):
                check("home_owner")
            check("home_mode")
            native.root.chmod(0o755)
            spool.chmod(0o755)
            with patch("os.getuid", side_effect=[os.getuid(), -1]):
                check("spool_owner")
            with patch("runtime.daemon.host_cleanup_recovery.logger.warning") as warn:
                for mode in (0o755, 0o500):
                    spool.chmod(mode)
                    check("spool_mode")
                    message = warn.call_args.args[0]
                    self.assertIn(f"Mode {mode:04o}", message)
                    self.assertIn("mode must be 0700", message)
                    self.assertIn("Verify ownership", message)
            spool.chmod(0o700)
            check(None)
            with patch("os.scandir", side_effect=PermissionError("private")):
                check("directory_unavailable")
            check(None)
            saved = native.root/"saved"
            spool.rename(saved)
            spool.symlink_to(saved)
            check("directory_unsafe")

    def test_inventory_past_64_and_corrupt_tail_remains_blocked(self) -> None:
        import os
        from runtime.infrastructure.host_cleanup_store import HostCleanupError, HostCleanupStore
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000.0) as native:
            for index in range(66):
                self.record(native, record_id=f"{index:032x}")
            store = HostCleanupStore(native.root, native.root)
            pages = list(store.discover())
            self.assertFalse(pages[0].complete)
            self.assertEqual(sum(len(page.records) for page in pages), 66)
            self.assertTrue(pages[-1].complete)
            tail = native.root/"host-cleanup"/(f"{65:032x}" + ".json")
            tail.write_text("partial")
            bad_pages = list(store.discover())
            self.assertFalse(bad_pages[-1].complete)
            self.assertTrue(bad_pages[-1].unavailable)
            original_scan = os.scandir

            @contextmanager
            def ordered_scan(directory: Any) -> Any:
                # Native directory order is deliberately controlled so the
                # corrupt entry is beyond the first 64, independent of ext4.
                with original_scan(directory) as entries:
                    ordered = sorted(entries, key=lambda item: item.name)
                yield iter(ordered)

            with patch("runtime.infrastructure.host_cleanup_store.os.scandir", side_effect=ordered_scan), self.service(native) as service:
                for _ in range(5):
                    service.recovery.turn()
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                self.assertGreaterEqual(len(service.recovery._records), 64)
                self.assertTrue(any("show" in argv for _, argv, _ in native.calls))

    def test_startup_ignores_old_retry_deadline_and_generation_change_never_signals(self) -> None:
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000.0) as native:
            original = self.record(native)
            from runtime.infrastructure.host_cleanup_store import HostCleanupStore
            store = HostCleanupStore(native.root, native.root)
            old = original.model_copy(update={"generation": 4, "retry_index": 5, "last_checked_at": 999999.0})
            store.publish(old, expected=original)
            native.generation = "b"*32
            before = len(native.calls)
            with self.service(native) as service:
                service.recovery.turn()
                current = store.read(old.record_id)
                self.assertEqual(current.generation, 5)
                self.assertFalse(current.latest_observation.identity_matches)
                self.assertFalse(service.supervisor._residue.evaluate().admit)
                self.assertGreater(len(native.calls), before)
                self.assertFalse(any("stop" in argv or "kill" in argv for _, argv, _ in native.calls[before:]))

    def test_shipping_lifespan_drains_native_io_before_database_close(self) -> None:
        import asyncio
        import threading
        from runtime.infrastructure.host_cleanup_store import CleanupOwner
        from runtime.platform.session_backend import CapabilityReport

        async def scenario(native: Any, root: Path) -> None:
            report = CapabilityReport(native.backend.name, "0.1")
            with patch("runtime.platform.backend_factory.select_session_backend", return_value=native.backend), patch.object(
                native.backend, "probe", return_value=report
            ):
                async with fixture(root/"org") as (org, client):
                    app = client._transport.app
                    state = app.state.daemon
                    recovery = state.host_cleanup_recovery
                    recovery.store.home.chmod(0o700)
                    owner = CleanupOwner(runtime=recovery.store.runtime, org=org.slug,
                        database=str(Path(org.db.db_path).resolve()), agent_id="worker", session_id="sess-lifespan",
                        preparation_id="prep", attempt_id="attempt", thread_id="THR-lifespan", invocation_id=1)
                    self.record(native, store=recovery.store, owner=owner)
                    entered, release, returned = threading.Event(), threading.Event(), threading.Event()
                    closing_entered = asyncio.Event()
                    events = []
                    original_inspect, original_close = native.backend.inspect_cleanup, recovery.close
                    original_db_close = org.db.close

                    def inspect_target(target: Any, timeout: float = 2.0) -> Any:
                        entered.set()
                        if not release.wait(5):
                            raise AssertionError("native I/O was not released")
                        result = original_inspect(target, timeout)
                        events.append("native_return")
                        returned.set()
                        return result

                    async def close_recovery() -> None:
                        closing_entered.set()
                        await original_close()

                    def close_db() -> None:
                        events.append("db_close")
                        self.assertTrue(returned.is_set(), "database closed before original native I/O returned")
                        original_db_close()

                    async def dormant(*args: Any, **kwargs: Any) -> None:
                        await asyncio.Event().wait()

                    # Isolate unrelated periodic/native work. The shipping
                    # lifespan, recovery task, queue shutdown and DB close run.
                    loops = ("thread_queue.thread_worker_loop", "thread_breaker_scheduler.thread_breaker_scheduler_loop",
                        "dream_queue.dream_worker_loop", "dream_scheduler.dream_scheduler_loop",
                        "wake_queue.wake_worker_loop", "work_hours_scheduler.work_hours_scheduler_loop",
                        "schedule_queue.schedule_worker_loop", "schedule_scheduler.schedule_scheduler_loop",
                        "zombie_reaper.zombie_reaper_loop", "disk_sweeper.disk_sweeper_loop",
                        "exchange_reaper.exchange_reaper_loop", "direct_connect_projection_sweep.direct_connect_projection_sweep_loop",
                        "workspace_cleanup_scheduler.workspace_cleanup_scheduler_loop",
                        "shared_artifacts_scheduler.shared_artifacts_scheduler_loop")
                    with ExitStack() as stack:
                        for name in loops:
                            stack.enter_context(patch("runtime.daemon." + name, side_effect=dormant))
                        # Restore process-global job routing after this isolated lifespan.
                        for name in ("_RESUME_MAIN_LOOP", "_ORCH_RESOLVER", "_JOBS_SHUTTING_DOWN"):
                            from runtime.daemon import jobs_runner
                            stack.enter_context(patch.object(jobs_runner, name, getattr(jobs_runner, name)))
                        stack.enter_context(patch.object(native.backend, "inspect_cleanup", side_effect=inspect_target))
                        stack.enter_context(patch.object(recovery, "close", side_effect=close_recovery))
                        stack.enter_context(patch.object(org.db, "close", side_effect=close_db))
                        lifespan = app.router.lifespan_context(app)
                        await lifespan.__aenter__()
                        closing = None
                        try:
                            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                            closing = asyncio.create_task(lifespan.__aexit__(None, None, None))
                            try:
                                await asyncio.wait_for(closing_entered.wait(), 2)
                            except TimeoutError:
                                await closing  # Surface a premature real DB-close failure.
                                raise
                            self.assertFalse(closing.done())
                            self.assertNotIn("db_close", events)
                            self.assertEqual(org.db.execute("SELECT 1").fetchone()[0], 1)
                            release.set()
                            await asyncio.wait_for(closing, 3)
                            self.assertLess(events.index("native_return"), events.index("db_close"))
                            self.assertTrue(recovery._task.done())
                            self.assertEqual(state.orgs_snapshot(), {})
                        finally:
                            release.set()
                            if closing is None:
                                await lifespan.__aexit__(None, None, None)
                            else:
                                await asyncio.gather(closing, return_exceptions=True)

        with HostCleanupObservationTests().native(terminal_at=10000.0) as native, tempfile.TemporaryDirectory() as scratch:
            asyncio.run(scenario(native, Path(scratch)))

    def test_child_crash_reconstructs_under_newly_acquired_daemon_lock(self) -> None:
        import asyncio
        import errno
        import os
        import select
        import sqlite3
        from runtime.config import Settings
        from runtime.daemon.lifetime_lock import acquire_daemon_lock
        from runtime.daemon.state import DaemonState
        from runtime.infrastructure.host_cleanup_store import HostCleanupStore
        from runtime.platform.session_backend import CapabilityReport
        from runtime.runtime import RuntimeDir

        child_code = '''
import asyncio, json, os, stat, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from scripts.test_thread_startup_release import HostCleanupObservationTests, HostCleanupServiceTests
from runtime.daemon.state import DaemonState
from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
from runtime.infrastructure.host_cleanup_store import HostCleanupStore
from runtime.runtime import daemon_home

root, window = Path(sys.argv[1]), sys.argv[2]
tempfile.tempdir = str(root)
construct, publish, sync = DaemonState.from_runtime, HostCleanupStore.publish, os.fsync
locks = []
def build(*args, **kwargs):
    lock = acquire_daemon_lock(daemon_home())
    locks.append(lock)
    record_daemon_pid(daemon_home())
    print(json.dumps(dict(pid=os.getpid(), proven=lock.proof.proven)), flush=True)
    if sys.stdin.readline() != "GO\\n":
        os._exit(74)
    return construct(*args, startup_lock_proof=lock.proof, **kwargs)
def crash_fsync(fd):
    sync(fd)
    if stat.S_ISREG(os.fstat(fd).st_mode):
        os._exit(73)
def write(store, record, **kwargs):
    if window == "native_clear_before_update" and record.phase == "retiring":
        os._exit(73)
    if window == "pending_binding" and record.phase == "bound":
        with patch("runtime.infrastructure.host_cleanup_store.os.fsync", side_effect=crash_fsync):
            return publish(store, record, **kwargs)
    result = publish(store, record, **kwargs)
    if (window == "armed" and record.phase == "armed"
            or window == "bound" and record.phase == "bound"):
        os._exit(73)
    return result
with patch.object(DaemonState, "from_runtime", side_effect=build), patch.object(HostCleanupStore, "publish", write):
    with HostCleanupObservationTests().native(terminal_at=10000.0) as native:
        asyncio.run(HostCleanupServiceTests()._owner_scenario(native, root))
raise AssertionError("crash window was not reached")
'''

        async def reconstruct(native: Any, root: Path, proof: Any, window: str) -> None:
            runtime = RuntimeDir.load(root/"org"/"runtime")
            home = root/"org"/"home"
            store = HostCleanupStore(home, runtime.root)
            inventory = list(store.discover())
            records = [r for page in inventory for r in (*page.records, *page.pending)]
            self.assertTrue(records)
            target = records[-1].target
            native.backend._cgroup_root = target.cgroup_root
            if window == "pending_binding":
                shutil.rmtree(Path(target.cgroup_root)/target.expected_cgroup.lstrip("/"))
            source = sqlite3.connect("file:" + records[-1].owner.database + "?mode=ro", uri=True)
            try:
                original_rows = source.execute("SELECT id,timestamp,agent,payload FROM audit_log "
                    "WHERE action='thread_move_lifecycle' ORDER BY id").fetchall()
            finally:
                source.close()
            self.assertTrue(original_rows, "child must own a real committed producer")
            # Only native observations change after the crash. The child has
            # exited; no synthetic process remains. The original journal and
            # org lifecycle bytes remain owned by the production readers.
            native.active, native.terminal_at = "inactive", 0.0
            native.error = "absent" if window in ("armed", "pending_binding") else ""
            with patch.dict(os.environ, {"HAPPYRANCH_DAEMON_HOME": str(home)}), patch(
                "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
            ), patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
                state = DaemonState.from_runtime(runtime, Settings(), startup_lock_proof=proof)
                try:
                    self.assertIn("alpha", state.orgs)
                    recovery, supervisor = state.host_cleanup_recovery, state.host_supervisor
                    self.assertFalse(supervisor._residue.evaluate().admit, "discovery must block before startup")
                    entry._initialize_runnable_startup(state, lock_proof=proof)
                    before = len(native.calls)
                    clock = [0.0]
                    recovery.monotonic = lambda: clock[0]
                    for _ in range(5):
                        recovery.turn()
                        clock[0] += 60.0
                    current = [r for page in recovery.store.discover() for r in page.records]
                    self.assertEqual(len(current), 1)
                    self.assertIsNotNone(current[0].latest_observation, "restart must obtain fresh native proof")
                    self.assertTrue(current[0].latest_observation.quiescent)
                    self.assertEqual(current[0].phase, "publish_pending")
                    self.assertTrue(current[0].causes)
                    self.assertFalse(supervisor._residue.evaluate().admit, "slice 3 producer evidence is still required")
                    self.assertTrue(callable(recovery.publish_evidence))
                    retained = state.orgs["alpha"].db.execute("SELECT id,timestamp,agent,payload FROM audit_log "
                        "WHERE action='thread_move_lifecycle' ORDER BY id").fetchall()
                    self.assertEqual([tuple(row) for row in retained[:len(original_rows)]], original_rows)
                    self.assertTrue(any("show" in argv for _, argv, _ in native.calls[before:]))
                    self.assertFalse(any("stop" in argv or "kill" in argv for _, argv, _ in native.calls[before:]))
                finally:
                    await state.close_all()

        for window in ("armed", "bound", "native_clear_before_update", "pending_binding"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                child_env = dict(os.environ, XDG_CONFIG_HOME=str(root/"config"), XDG_CACHE_HOME=str(root/"cache"))
                child = subprocess.Popen([sys.executable, "-B", "-c", child_code, str(root), window],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=child_env)
                try:
                    self.assertTrue(select.select([child.stdout], [], [], 10)[0], "child lock readiness timed out")
                    ready = json.loads(child.stdout.readline())
                    self.assertEqual(ready["pid"], child.pid)
                    self.assertFalse(ready["proven"], "a first transition boot is not fabricated proof")
                    home = root/"org"/"home"
                    with self.assertRaises(OSError) as held:
                        acquire_daemon_lock(home)
                    self.assertIn(held.exception.errno, (errno.EACCES, errno.EAGAIN))
                    stdout, stderr = child.communicate("GO\n", timeout=15)
                    self.assertEqual(child.returncode, 73, stdout + stderr)
                    lock = acquire_daemon_lock(home)
                    try:
                        self.assertTrue(lock.proof.proven)
                        self.assertTrue(lock.proof.transition_boot)
                        self.assertEqual(lock.proof.previous_pid, child.pid)
                        self.assertEqual(lock.proof.reason, "previous_pid_confirmed_dead")
                        with HostCleanupObservationTests().native(terminal_at=0.0) as native:
                            asyncio.run(reconstruct(native, root, lock.proof, window))
                    finally:
                        os.close(lock.fd)  # This test's private lifetime has ended.
                finally:
                    if child.poll() is None:
                        child.kill()
                    child.communicate(timeout=5)

    def test_shutdown_joins_original_native_check_before_returning(self) -> None:
        import asyncio
        import threading
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.infrastructure.host_cleanup_store import HostCleanupStore
        from runtime.orchestrator.host_supervisor import HostSessionSupervisor, canary_policy
        from runtime.platform.session_backend import CapabilityReport
        helper = HostCleanupObservationTests()
        with helper.native(terminal_at=10000.0) as native:
            self.record(native)
            entered, release = threading.Event(), threading.Event()
            original = native.backend.inspect_cleanup

            def inspect_target(target: Any, timeout: float = 2.0) -> Any:
                entered.set()
                if not release.wait(2):
                    raise AssertionError("native observation was not released")
                return original(target, timeout)

            async def scenario() -> None:
                with patch.object(native.backend, "probe", return_value=CapabilityReport(native.backend.name, "0.1")):
                    supervisor = HostSessionSupervisor(backend=native.backend, policy=canary_policy(), publisher=lambda receipt: None)
                recovery = HostCleanupRecovery(HostCleanupStore(native.root, native.root), supervisor)
                with patch.object(native.backend, "inspect_cleanup", side_effect=inspect_target):
                    recovery.start()
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                        closing = asyncio.create_task(recovery.close())
                        await asyncio.sleep(0)
                        self.assertFalse(closing.done())
                        release.set()
                        await asyncio.wait_for(closing, 2)
                        count = len(native.calls)
                        recovery.turn()
                        self.assertEqual(len(native.calls), count)
                        self.assertFalse(supervisor._residue.evaluate().admit)
                    finally:
                        release.set()
                        await recovery.close()
            asyncio.run(scenario())


class ThreadQueuedDrainTests(unittest.IsolatedAsyncioTestCase):
    """Real queue/runner/preparation/host admission; synthetic provider only."""

    @asynccontextmanager
    async def drain_case(self, root: Path, window: str, *, crash: bool = False) -> Any:
        import asyncio
        from runtime.daemon import thread_runner as runner
        from runtime.daemon.thread_queue import ThreadJob, thread_worker_loop
        from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
        from runtime.org_secrets.keyring import OSKeyring
        from runtime.platform.session_backend import LaunchSpec, PendingHandle
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.orchestrator.thread_move import ThreadPreparation
        try:
            from runtime.orchestrator.thread_move import ThreadDrainDeferred
        except ImportError:  # Exercise observable contracts against the pre-fix code.
            ThreadDrainDeferred = DeferredTeamMove
        from runtime.models import ThreadInvocationPurpose

        with patch.object(OSKeyring, "read", return_value=b"x"*32), patch(
            "runtime.platform.backend_factory.select_session_backend", return_value=PassthroughBackend()
        ):
            async with fixture(root/"org") as (org, client):
                state = client._transport.app.state.daemon
                state.host_cleanup_recovery.store.home.chmod(0o700)
                state.host_cleanup_recovery.turn()
                write_canonical_instruction_pair(org.root/"workspaces/worker", "Synthetic drain.\n")
                db = org.db
                db.insert_thread(ThreadRecord(id="THR-drain", subject="Queued drain"))
                db.add_thread_participant("THR-drain", "worker", added_by="founder")
                db.record_conversational_arrival(thread_id="THR-drain", speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic followup", recipients=[])
                inv = db.mint_thread_invocation(thread_id="THR-drain", agent_name="worker",
                    triggering_seq=1, purpose=ThreadInvocationPurpose.TASK_FOLLOWUP)
                before = db.get_invocation_any_status(inv.invocation_token)
                acquired, owners = [], []
                original_acquire = org._acquire_native_task
                original_fifo = state.host_supervisor._admission.acquire
                def acquire(worker: Any) -> bool:
                    owners.append(worker.owner)
                    if window == "submission":
                        org._runner_admission_closed = True
                    acquired.append(original_acquire(worker))
                    return acquired[-1]
                def fifo(*args: Any, **kwargs: Any) -> Any:
                    if window != "lifespan":
                        state.host_supervisor._admission.shutdown()
                    return original_fifo(*args, **kwargs)
                original_finish = ThreadPreparation.finish
                def finish(owner: Any, **kwargs: Any) -> Any:
                    if crash and owner._drain_mode:
                        raise RuntimeError("synthetic crash after certificate commit")
                    return original_finish(owner, **kwargs)
                def prepare_failure(*args: Any, **kwargs: Any) -> Any:
                    if window == "prepare_failure":
                        raise OSError("synthetic backend preparation failed")
                    if window == "abandon_failure":
                        return PendingHandle(state.host_supervisor._backend.name, "synthetic", "synthetic", invocation_kind="thread")
                    raise AssertionError("no backend prepare")
                executor = SimpleNamespace(build_launch_spec=lambda **kw: LaunchSpec(("synthetic-provider",)),
                    run=lambda **kw: self.fail("drain must never reach provider"))
                with patch.object(org, "_acquire_native_task", side_effect=acquire), patch.object(
                    runner, "_build_executor_for_provider", return_value=executor
                ), patch.object(state.host_supervisor._backend, "prepare", side_effect=prepare_failure) as prepare, patch.object(
                    ThreadPreparation, "finish", finish
                ), (patch.object(runner, "materialize_workspace_skills", side_effect=RuntimeError("synthetic materialization failure"))
                    if window == "materialization" else nullcontext()
                ), (patch.object(ThreadPreparation, "_thread_move_commit", side_effect=ThreadDrainDeferred("synthetic prelaunch refusal"))
                    if window == "abandon_failure" else nullcontext()
                ), (patch.object(state.host_supervisor._backend, "abandon", side_effect=OSError("synthetic abandon failure"))
                    if window == "abandon_failure" else nullcontext()
                ), (
                    patch.object(state.host_supervisor._admission, "acquire", side_effect=fifo)
                    if window in ("fifo", "lifespan") else nullcontext()
                ):
                    if window == "lifespan":
                        state.host_supervisor._residue.note_measurement_failure("measurement_unhealthy")
                    job = ThreadJob(org.slug, inv.invocation_token)
                    await org.thread_queue.put_once(job)
                    worker = asyncio.create_task(thread_worker_loop(state, state.settings))
                    try:
                        for _ in range(160):
                            if window == "lifespan" and state.host_supervisor._admission.queue_depth():
                                break
                            if owners and inv.invocation_token not in org.thread_queue._published_once_tokens:
                                break
                            await asyncio.sleep(0.025)
                        if window != "lifespan":
                            self.assertNotIn(inv.invocation_token, org.thread_queue._published_once_tokens,
                                "queue must release original deferral")
                        else:
                            self.assertEqual(state.host_supervisor._admission.queue_depth(), 1)
                        yield SimpleNamespace(org=org, state=state, db=db, inv=inv, before=before,
                            app=client._transport.app, worker=worker,
                            owner=owners[0],
                            acquired=acquired, prepare=prepare)
                    finally:
                        worker.cancel()
                        await asyncio.gather(worker, return_exceptions=True)
                        org._runner_admission_closed = False

    async def test_pair_waiter_shutdown_proof(self) -> None:
        import asyncio
        import threading
        from runtime.daemon import thread_runner as runner
        from runtime.org_secrets.keyring import OSKeyring
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair

        for case in ("shutdown", "unfenced", "founder", "submitted", "dispatch", "readback"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch, patch.object(
                OSKeyring, "read", return_value=b"x"*32
            ), patch("runtime.platform.backend_factory.select_session_backend", return_value=PassthroughBackend()):
                async with fixture(Path(scratch)/"org") as (org, client):
                    state = client._transport.app.state.daemon
                    write_canonical_instruction_pair(org.root/"workspaces/worker", "Synthetic waiter.\n")
                    db = org.db
                    admission = db._team_move_coordinator.threads
                    thread = "THR-wait"
                    db.insert_thread(ThreadRecord(id=thread, subject="Pair lock"))
                    db.add_thread_participant(thread, "worker", added_by="founder")
                    db.record_conversational_arrival(thread_id=thread, speaker="founder",
                        kind=ThreadMessageKind.MESSAGE, body_markdown="Wake", recipients=["worker"])
                    token = db.get_reply_delivery_state(thread, "worker").queued_invocation_token
                    inv = db.get_pending_invocation(token)
                    entered, release = threading.Event(), threading.Event()

                    def hold(*args: Any, **kwargs: Any) -> None:
                        entered.set()
                        if not release.wait(8):
                            raise AssertionError("test barrier timed out")
                        if case == "dispatch":
                            raise RuntimeError("synthetic stop failure")

                    pair = runner._invocation_lock(org, thread, "worker")
                    with ExitStack() as stack:
                        if case == "submitted":
                            stack.enter_context(patch.object(runner, "refresh_session_instructions", side_effect=hold))
                        if case == "readback":
                            stack.enter_context(patch.object(admission.store, "no_launch_closures_uncommitted",
                                side_effect=ValueError("synthetic readback failure")))
                        async with pair if case != "submitted" else nullcontext():
                            waiter = asyncio.create_task(runner.run_invocation(org_state=org,
                                invocation_token=token, settings=state.settings, host_supervisor=state.host_supervisor))
                            await asyncio.sleep(0)
                            owner = admission.live[inv.id]
                            if case == "submitted":
                                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                                self.assertTrue(org._native_task_users)
                            if case == "founder":
                                result = await client.post(f"/api/v1/orgs/alpha/threads/{thread}/abort-replies")
                                self.assertEqual(result.status_code, 200)
                            if case == "dispatch":
                                stack.enter_context(patch.object(owner.abort_control.token, "cancel", side_effect=hold))
                            if case != "unfenced":
                                state._stop_runner_admission()
                                state.host_supervisor.shutdown()
                            waiter.cancel()
                        try:
                            if case == "dispatch":
                                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                            await asyncio.sleep(0)
                            if case in ("dispatch", "submitted"):
                                self.assertFalse(waiter.done())
                                with db._lock:
                                    self.assertFalse(admission.store.read_uncommitted(inv).producer_settled)
                                    self.assertEqual(admission.store.no_launch_closures_uncommitted(inv), [])
                        finally:
                            release.set()
                        with self.assertRaises(asyncio.CancelledError):
                            await asyncio.wait_for(waiter, 8)
                    current = db.get_invocation_any_status(token)
                    with db._lock:
                        row, final = admission.store.read_final_uncommitted(current)
                        facts = admission.store.no_launch_closures_uncommitted(current)
                    self.assertTrue(owner.abort_control.token.cancelled)
                    self.assertFalse(final.attempts)
                    self.assertIsNone(current.started_at)
                    if case == "shutdown":
                        self.assertTrue(final.deferred and final.producer_settled and not final.unknown)
                        (audit_id, fact), = facts
                        self.assertLess(fact.lifecycle_audit_id, audit_id)
                        self.assertLess(audit_id, row)
                        self.assertEqual((fact.closure, fact.workers), ("refused_before_submit", ()))
                        self.assertIs(admission.controls[inv.id], owner.abort_control)
                    else:
                        self.assertFalse(final.deferred)
                        self.assertEqual(facts, [])
                        self.assertNotIn(token, admission.runnable_tokens())
                        if case == "founder":
                            self.assertEqual(current.decline_reason, "founder_aborted")
                        elif case == "dispatch":
                            self.assertTrue(final.failed_cleanup)
                        elif case == "readback":
                            self.assertFalse(final.producer_settled)
                            self.assertIs(admission.live[inv.id], owner)
                        else:
                            self.assertTrue(final.producer_settled)

    async def test_both_drain_windows_preserve_followup_and_defer(self) -> None:
        for window in ("submission", "fifo"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as scratch:
                async with self.drain_case(Path(scratch), window) as case:
                    inv = case.db.get_invocation_any_status(case.inv.invocation_token)
                    state = case.db._team_move_coordinator.threads.store.read_uncommitted(inv)
                    self.assertEqual(inv.status.value, "pending", "clean drain must preserve TASK_FOLLOWUP")
                    self.assertTrue(state.deferred and state.producer_settled,
                        "clean drain must persist real deferral")
                    self.assertFalse(state.unknown)
                    self.assertEqual(state.attempts, ())
                    self.assertEqual((inv.invocation_token, inv.triggering_seq, inv.purpose, inv.session_id),
                        (case.before.invocation_token, case.before.triggering_seq, case.before.purpose, case.before.session_id))
                    self.assertTrue(case.db._thread_release_pair_permitted_uncommitted(inv.thread_id, inv.agent_name))
                    self.assertFalse(case.org._native_task_users)
                    self.assertEqual(case.acquired, [False] if window == "submission" else [True, True, True],
                        "DB-only finish must not reenter native admission")
                    facts = case.db._team_move_coordinator.threads.store.no_launch_closures_uncommitted(inv)
                    self.assertEqual(len(facts), 1)
                    self.assertEqual(facts[0][1].closure, "refused_before_submit" if window == "submission" else "joined_before_backend_prepare")
                    if window == "fifo":
                        self.assertTrue(facts[0][1].inventory.intervals)
                        self.assertTrue(all(v.closed for v in facts[0][1].inventory.intervals))
                    case.prepare.assert_not_called()
                    admission = case.db._team_move_coordinator.threads
                    self.assertNotIn(inv.id, admission.live)
                    self.assertIn(inv.invocation_token, sweep(case.org, _StartupThreadReleases(case.db, case.org.slug, PROVEN)))
                    self.assertIn(inv.invocation_token, sweep(case.org, _StartupThreadReleases(case.db, case.org.slug, PROVEN)))
                    import asyncio
                    from runtime.daemon.thread_breaker_scheduler import thread_breaker_scheduler_loop
                    case.worker.cancel()
                    await asyncio.gather(case.worker, return_exceptions=True)
                    published = asyncio.Event()
                    original_put = case.org.thread_queue.put_once
                    publications = []
                    async def put_once(job: Any) -> None:
                        publications.append(job.invocation_token)
                        await original_put(job)
                        if len(publications) >= 2:
                            published.set()
                    with patch.object(case.org.thread_queue, "put_once", side_effect=put_once):
                        publisher = asyncio.create_task(thread_breaker_scheduler_loop(case.state))
                        try:
                            await asyncio.wait_for(published.wait(), 6)
                        finally:
                            publisher.cancel()
                            await asyncio.gather(publisher, return_exceptions=True)
                    self.assertEqual(set(publications), {inv.invocation_token})
                    self.assertEqual(case.org.thread_queue.size, 1, "publisher polls must dedupe the same followup")
                    job = await case.org.thread_queue.get()
                    self.assertEqual(job.invocation_token, inv.invocation_token)
                    later = admission.reserve(inv.invocation_token)
                    self.assertIsNotNone(later)
                    with self.assertRaises(DeferredTeamMove):
                        admission.reserve(inv.invocation_token)
                    later.finish(deferred=True, failed=False)

    async def test_real_lifespan_closes_queued_owner_before_database(self) -> None:
        import asyncio
        from runtime.daemon import jobs_runner
        async def dormant(*args: Any, **kwargs: Any) -> None:
            await asyncio.Event().wait()
        loops = ("thread_queue.thread_worker_loop", "thread_breaker_scheduler.thread_breaker_scheduler_loop",
            "dream_queue.dream_worker_loop", "dream_scheduler.dream_scheduler_loop", "wake_queue.wake_worker_loop",
            "work_hours_scheduler.work_hours_scheduler_loop", "schedule_queue.schedule_worker_loop",
            "schedule_scheduler.schedule_scheduler_loop", "zombie_reaper.zombie_reaper_loop", "disk_sweeper.disk_sweeper_loop",
            "exchange_reaper.exchange_reaper_loop", "direct_connect_projection_sweep.direct_connect_projection_sweep_loop",
            "workspace_cleanup_scheduler.workspace_cleanup_scheduler_loop", "shared_artifacts_scheduler.shared_artifacts_scheduler_loop")
        with tempfile.TemporaryDirectory() as scratch:
            async with self.drain_case(Path(scratch), "lifespan") as case:
                observed = []
                original_close = case.db.close
                def close_db() -> None:
                    inv = case.db.get_invocation_any_status(case.inv.invocation_token)
                    state = case.db._team_move_coordinator.threads.store.read_uncommitted(inv)
                    self.assertTrue(state.deferred and state.producer_settled,
                        "lifespan must persist queued deferral before database close")
                    self.assertFalse(state.unknown)
                    self.assertEqual(inv.status.value, "pending")
                    self.assertFalse(case.org._runner_tasks or case.org._native_task_users)
                    self.assertTrue(case.org._runner_admission_closed)
                    case.prepare.assert_not_called()
                    observed.append("closed")
                    original_close()
                with ExitStack() as stack:
                    for name in loops:
                        stack.enter_context(patch("runtime.daemon."+name, side_effect=dormant))
                    for name in ("_RESUME_MAIN_LOOP", "_ORCH_RESOLVER", "_JOBS_SHUTTING_DOWN"):
                        stack.enter_context(patch.object(jobs_runner, name, getattr(jobs_runner, name)))
                    stack.enter_context(patch.object(case.db, "close", side_effect=close_db))
                    lifespan = case.app.router.lifespan_context(case.app)
                    await lifespan.__aenter__()
                    closing = asyncio.create_task(lifespan.__aexit__(None, None, None))
                    try:
                        done, _ = await asyncio.wait({closing}, timeout=4)
                        self.assertIn(closing, done,
                            "lifespan must join the original queued consumer before DB close")
                        await closing
                    finally:
                        # Test hygiene only: a failing bounded join still reports
                        # its timeout; release the original consumer before exit.
                        if not closing.done():
                            case.worker.cancel()
                            await asyncio.wait_for(closing, 4)
                self.assertEqual(observed, ["closed"])

    async def test_preparation_errors_remain_sticky_without_certificate(self) -> None:
        for window in ("materialization", "prepare_failure", "abandon_failure"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as scratch:
                async with self.drain_case(Path(scratch), window) as case:
                    inv = case.db.get_invocation_any_status(case.inv.invocation_token)
                    admission = case.db._team_move_coordinator.threads
                    state = admission.store.read_uncommitted(inv)
                    self.assertTrue(state.failed_cleanup, "pre-arm preparation error must stay sticky")
                    if window == "materialization":
                        case.prepare.assert_not_called()
                    else:
                        case.prepare.assert_called_once()
                    self.assertEqual(admission.store.no_launch_closures_uncommitted(inv), [])
                    self.assertEqual(admission.capture_no_launch_drains(PROVEN), ())
                    self.assertNotIn(inv.invocation_token, admission.runnable_tokens())

    @asynccontextmanager
    async def crashed_drain(self, root: Path, *, opened: bool = False) -> Any:
        """A real exited producer; parent takes its lock before construction."""
        import os
        from runtime.config import Settings
        from runtime.daemon.state import DaemonState
        from runtime.daemon.lifetime_lock import acquire_daemon_lock
        from runtime.org_secrets.keyring import OSKeyring
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.runtime import RuntimeDir
        script = r'''
import asyncio, os, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from scripts.test_thread_startup_release import ThreadQueuedDrainTests
from runtime.daemon.state import DaemonState
from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
original = DaemonState.from_runtime
locks = []
def construct(*args, **kwargs):
    home = Path(os.environ['HAPPYRANCH_DAEMON_HOME'])
    locks.append(acquire_daemon_lock(home))
    record_daemon_pid(home)
    return original(*args, **kwargs)
async def stage():
    with patch.object(DaemonState, 'from_runtime', side_effect=construct):
        async with ThreadQueuedDrainTests().drain_case(Path(sys.argv[1]), 'fifo', crash=True) as case:
            if sys.argv[2] == 'opened':
                from runtime.orchestrator.workspace_adapters import _RepoPreparationEvidence
                from runtime.infrastructure.memory_collection import CollectionObserver
                from runtime.infrastructure.db.tasks import repository_preparation_event
                case.db._memory_collection_context = SimpleNamespace(db=case.db,
                    memory_collection=CollectionObserver(org=case.org.slug, root=case.org.root, db=case.db))
                repository = Path(sys.argv[1])/'opened-repository'
                repository.mkdir()
                info = repository.stat()
                evidence = _RepoPreparationEvidence(case.owner, case.state.host_supervisor,
                    {'path': str(repository), 'device': info.st_dev, 'inode': info.st_ino},
                    lambda **kwargs: None, time.monotonic()+10, None)
                case.db.append_repository_preparation_uncommitted(repository_preparation_event(
                    evidence.binding, evidence.repository, evidence.obligation, 0, 'opened'))
                case.db._conn.commit()
asyncio.run(stage())
'''
        result = subprocess.run([sys.executable, "-B", "-c", script, str(root), "opened" if opened else "closed"],
            capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout[-4000:]+result.stderr[-8000:])
        home = root/"org/home"
        lock = acquire_daemon_lock(home)
        state = None
        try:
            self.assertTrue(lock.proof.proven)
            with patch.dict(os.environ, {"HAPPYRANCH_DAEMON_HOME": str(home)}), patch.object(
                OSKeyring, "read", return_value=b"x"*32
            ), patch("runtime.platform.backend_factory.select_session_backend", return_value=PassthroughBackend()):
                state = DaemonState.from_runtime(RuntimeDir.load(root/"org/runtime"), Settings(), startup_lock_proof=lock.proof)
                org = state.orgs["alpha"]
                inv = next(v for v in org.db.list_thread_invocations("THR-drain") if v.purpose.value == "task_followup")
                yield SimpleNamespace(org=org, db=org.db, state=state, inv=inv, proof=lock.proof)
        finally:
            if state is not None:
                await state.close_all()
            os.close(lock.fd)

    async def test_certificate_crash_window_and_startup_negatives(self) -> None:
        for negative in ("none", "startup", "unproven", "missing", "open_preparation", "revoked", "changed", "terminal", "hold"):
            with self.subTest(negative=negative), tempfile.TemporaryDirectory() as scratch:
                async with self.crashed_drain(Path(scratch), opened=negative == "open_preparation") as case:
                    admission = case.db._team_move_coordinator.threads
                    inv = case.inv
                    state = admission.store.read_uncommitted(inv)
                    self.assertFalse(state.producer_settled)
                    self.assertEqual(len(getattr(admission.store, "no_launch_closures_uncommitted", lambda inv: [])(inv)), 1,
                        "drain crash window needs a durable positive no-launch certificate")
                    self.assertFalse(admission.live or admission.controls, "new process attachment must have no original owner")
                    captured = admission.capture_no_launch_drains(case.proof)
                    self.assertEqual(len(captured), 1)
                    if negative == "missing":
                        captured = ()
                    if negative == "revoked":
                        case.db.remove_thread_participant(inv.thread_id, inv.agent_name)
                    if negative == "terminal":
                        case.db.fail_invocation(inv.invocation_token, status=ThreadInvocationStatus.FAILED,
                            decline_reason="synthetic terminal followup")
                    if negative == "changed":
                        # Genuine append writer, same captured owner identity; no DB edit.
                        candidate = state.model_copy(update={"phase": "fallback", "retry_initialized": False,
                            "schedule": (), "ordinal": 0})
                        admission.store.save_uncommitted(inv, candidate)
                        case.db._conn.commit()
                    before = snapshot(case.db, inv.thread_id)
                    proof = LockProof(False, True, "synthetic unproven", None) if negative == "unproven" else case.proof
                    with (patch.object(admission, "check_agent_uncommitted", side_effect=DeferredTeamMove("team_move_thread_held"))
                        if negative == "hold" else nullcontext()
                    ):
                        if negative == "startup":
                            entry._initialize_runnable_startup(case.state, lock_proof=proof)
                        else:
                            admission.recover_no_launch_drains(proof, captured)
                    final = admission.store.read_uncommitted(case.db.get_invocation_any_status(inv.invocation_token))
                    if negative in ("none", "startup"):
                        self.assertTrue(final.deferred and final.producer_settled,
                            "certified no-launch crash must recover as a real deferral")
                        after = snapshot(case.db, inv.thread_id)
                        admission.recover_no_launch_drains(proof, captured)
                        self.assertEqual(snapshot(case.db, inv.thread_id), after)
                        self.assertIn(inv.invocation_token, admission.runnable_tokens())
                    else:
                        self.assertEqual(snapshot(case.db, inv.thread_id), before,
                            "negative no-launch evidence must append nothing")
                        self.assertFalse(final.producer_settled)
        # Adversarial capture of a genuinely still-owned current turn: even a
        # supplied prior-boot proof cannot substitute for original-owner return.
        with self.subTest(negative="live"), tempfile.TemporaryDirectory() as scratch:
            async with self.drain_case(Path(scratch), "fifo", crash=True) as case:
                admission = case.db._team_move_coordinator.threads
                self.assertEqual(len(getattr(admission.store, "no_launch_closures_uncommitted", lambda inv: [])(case.inv)), 1,
                    "drain crash window needs a durable positive no-launch certificate")
                captured = admission.capture_no_launch_drains(PROVEN)
                before = snapshot(case.db, case.inv.thread_id)
                admission.recover_no_launch_drains(PROVEN, captured)
                self.assertEqual(snapshot(case.db, case.inv.thread_id), before,
                    "negative no-launch evidence must append nothing")


class ArchivedReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_followup_ticks_archive_race_and_resume(self) -> None:
        from runtime.daemon import thread_breaker_scheduler as scheduler, thread_runner
        from runtime.daemon.routes.threads import resume_thread_endpoint
        from runtime.models import ThreadInvocationPurpose
        from runtime.orchestrator.executors import ExecutorResult
        from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
        from runtime.org_secrets.keyring import OSKeyring
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.platform.session_backend import LaunchSpec

        # The supervisor reads backend.name when cleanup recovery is attached.
        backend = PassthroughBackend()
        with tempfile.TemporaryDirectory() as scratch, patch.object(OSKeyring, "read", return_value=b"x"*32), patch(
            "runtime.platform.backend_factory.select_session_backend", return_value=backend
        ), patch.object(backend, "name", backend.probe().backend, create=True):
            async with fixture(Path(scratch)/"org") as (org, client):
                state = client._transport.app.state.daemon
                state.host_cleanup_recovery.store.home.chmod(0o700)
                state.host_cleanup_recovery.turn()
                write_canonical_instruction_pair(org.root/"workspaces/worker", "Synthetic followup.\n")
                db, queue = org.db, org.thread_queue
                admission = db._team_move_coordinator.threads

                def deferred(thread: str) -> Any:
                    db.insert_thread(ThreadRecord(id=thread, subject="Followup replay"))
                    db.add_thread_participant(thread, "worker", added_by="founder")
                    db.record_conversational_arrival(thread_id=thread, speaker="founder",
                        kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic followup", recipients=[])
                    inv = db.mint_thread_invocation(thread_id=thread, agent_name="worker",
                        triggering_seq=1, purpose=ThreadInvocationPurpose.TASK_FOLLOWUP)
                    owner = admission.reserve(inv.invocation_token)
                    owner.retry_schedule("host", ())
                    self.assertTrue(owner.commit())
                    owner.defer_selflaunch()
                    owner.terminal(None)
                    owner.finish(deferred=True, failed=False)
                    saved = db.get_pending_invocation(inv.invocation_token)
                    self.assertIsNotNone(saved.started_at)
                    self.assertIn(inv.invocation_token, admission.runnable_tokens())
                    return saved

                def archive(inv: Any) -> None:
                    db.archive_thread_and_reset_sessions(inv.thread_id, summary="Archived",
                        audit_scope_id=inv.thread_id, audit_agent="founder")
                    self.assertEqual(db.get_thread(inv.thread_id).status, "archived")

                async def tick() -> None:
                    # End at the next snapshot, after a complete producer pass.
                    with patch.object(state, "orgs_snapshot", side_effect=[{org.slug: org}, StopAsyncIteration]), patch.object(
                        db, "mint_due_thread_reply_breaker_probes", wraps=db.mint_due_thread_reply_breaker_probes
                    ) as probes:
                        with self.assertRaises(StopAsyncIteration):
                            await scheduler.thread_breaker_scheduler_loop(state, interval_seconds=0)
                        probes.assert_called_once()  # A failed census cannot count as a quiet tick.

                starts = []
                def provider(**kwargs: Any) -> Any:
                    kwargs["on_started"](123)
                    sid = kwargs["session_id"]
                    starts.append(sid)
                    db.mark_invocation_declined(tokens[sid], decline_reason="synthetic decline")
                    return ExecutorResult(session_id=sid, success=True, duration_seconds=0.0)

                executor = SimpleNamespace(build_launch_spec=lambda **kw: LaunchSpec(("synthetic-provider",)),
                    run=provider)
                async def drain() -> list[str]:
                    refused = []
                    while queue.size:
                        job = await queue.get()
                        try:
                            with patch.object(thread_runner, "_build_executor_for_provider", return_value=executor):
                                await thread_runner.run_invocation(org_state=org, invocation_token=job.invocation_token,
                                    settings=state.settings, host_supervisor=state.host_supervisor)
                        except DeferredTeamMove as exc:
                            queue.release_once(job)
                            self.assertEqual(exc.code, "team_move_thread_identity_unavailable")
                            refused.append(db.get_pending_invocation(job.invocation_token).thread_id)
                        else:
                            queue.acknowledge_once(job)
                            done = db.get_invocation_any_status(job.invocation_token)
                            self.assertEqual(done.status, ThreadInvocationStatus.DECLINED, done.decline_reason)
                            with db._lock:
                                self.assertTrue(admission.store.read_uncommitted(done).attempts[-1].launched)
                    return refused

                archived, missing, race, live = map(deferred, ("THR-old", "THR-left", "THR-race", "THR-live"))
                tokens = {inv.session_id: inv.invocation_token for inv in (archived, missing, race, live)}
                archive(archived)
                self.assertTrue(db.remove_thread_participant(missing.thread_id, "worker"))
                with db._lock:
                    snapshots = [admission.store.read_uncommitted(inv) for inv in (archived, missing, race)]
                await tick()
                archive(race)  # The job selected just before archive must still fail reserve.
                refusals = [await drain()]
                for _ in range(2):
                    await tick()
                    refusals.append(await drain())
                self.assertEqual(starts, [live.session_id])
                for inv, snapshot in zip((archived, missing, race), snapshots):
                    self.assertEqual(db.get_pending_invocation(inv.invocation_token), inv)
                    with db._lock:
                        self.assertEqual(admission.store.read_uncommitted(inv), snapshot)
                await resume_thread_endpoint(org.slug, archived.thread_id, org)
                await tick()
                refusals.append(await drain())
                self.assertEqual(starts, [live.session_id, archived.session_id])
                await tick()
                refusals.append(await drain())
                self.assertEqual(starts, [live.session_id, archived.session_id])
                self.assertEqual(refusals, [[race.thread_id], [], [], [], []])

    async def test_probe_and_supersession_replay_require_open_participant(self) -> None:
        from datetime import datetime, timedelta, timezone
        from runtime.models import ThreadStatus

        with tempfile.TemporaryDirectory() as scratch:
            async with fixture(Path(scratch)/"org") as (org, _):
                db = org.db
                thread = "THR-probe"
                db.insert_thread(ThreadRecord(id=thread, subject="Independent replays"))
                db.add_thread_participant(thread, "worker", added_by="founder")
                db.record_conversational_arrival(thread_id=thread, speaker="founder",
                    kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic reply", recipients=["worker"])
                token = db.get_reply_delivery_state(thread, "worker").queued_invocation_token
                pair = dict(thread_id=thread, agent_name="worker", executor_key="synthetic")
                db.record_thread_reply_breaker_failure(**pair, invocation_token="prior",
                    failure_category="synthetic", threshold=1, cooldown_seconds=1)
                lease = db.acquire_thread_reply_breaker_probe(**pair, lease_id="lease",
                    now=datetime.now(timezone.utc)+timedelta(seconds=5))
                self.assertIsNotNone(lease)
                event = dict(thread_id=thread, dispatcher="worker", original_id="TASK-1", source_task_id="TASK-1",
                    system_payload=dict(kind_tag="task_completed", task_id="TASK-1", status="superseded"))
                followup, created = db.supersession_followup_once(**event)
                self.assertTrue(created)

                def replay(case: str, eligible: bool) -> None:
                    probes = db.mint_due_thread_reply_breaker_probes()
                    with self.subTest(case=case, producer="probe"):
                        self.assertEqual([p.invocation_token for p in probes], [token] if eligible else [])
                    with self.subTest(case=case, producer="supersession"):
                        self.assertEqual(db.supersession_followup_once(**event), (followup if eligible else None, False))
                    self.assertEqual(db.get_thread_reply_breaker(**pair), lease)
                    self.assertEqual(db.get_pending_invocation(followup.invocation_token), followup)

                replay("open", True)
                # Preserve a synthetic historical lease instead of discarding R on normal archive.
                db.set_thread_status(thread, status=ThreadStatus.ARCHIVED)
                replay("archived", False)
                db.resume_thread_with_audit(thread)
                replay("resumed", True)
                self.assertTrue(db.remove_thread_participant(thread, "worker"))
                replay("removed", False)
                db.add_thread_participant(thread, "worker", added_by="founder")
                replay("restored", True)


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




class TaskCleanupRecoveryTests(unittest.TestCase):
    """#1993: real spool, DB failure recovery and daemon-wide admission boundary."""

    @asynccontextmanager
    async def scenario(self, root: Path, *, proof: Any = LockProof(True,False,"earlier_lock_holders_gone",None), boundary: bool = True,
                       changed_session: bool = False, complete: bool = True, journal: bool = False) -> Any:
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupRecord
        from runtime.models import BlockKind, JobRecord, JobStatus, TaskRecord, TaskStatus
        from runtime.org_secrets.keyring import OSKeyring
        observations = HostCleanupObservationTests()
        with observations.native() as native, patch(
            "runtime.platform.backend_factory.select_session_backend", return_value=native.backend
        ), patch.object(OSKeyring, "read", return_value=b"x"*32):
            async with fixture(root/"org") as (org, client):
                state = client._transport.app.state.daemon
                db, supervisor = org.db, state.host_supervisor
                db.insert_task(TaskRecord(id="TASK-parent", assigned_agent="manager", team="retiring",
                    brief="Synthetic parked parent", status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED))
                db.insert_task(TaskRecord(id="TASK-stranded", assigned_agent="worker", team="retiring",
                    task_type="subtask", parent_task_id="TASK-parent", brief="Synthetic stranded child",
                    status=TaskStatus.IN_PROGRESS, current_session_id="synthetic-session",
                    orchestration_step_count=3, revision_count=1))
                db.insert_job(JobRecord(id="JOB-retained", task_id="TASK-stranded", agent_name="worker",
                    title="Synthetic retained job", rationale="Independent jobs custody", script_text="true",
                    interpreter="bash", status=JobStatus.RUNNING, created_at="2026-01-01T00:00:00Z"))
                if journal:
                    from runtime.infrastructure.audit_logger import AuditLogger
                    from runtime.orchestrator.task_pause import TaskInvocation, release_live, restore_pause_preparations
                    db.update_task("TASK-stranded",status=TaskStatus.PENDING,current_session_id=None,
                        orchestration_step_count=2)
                    invocation = TaskInvocation(org.orchestrator,db.get_task("TASK-stranded"),"worker",
                        "synthetic-session",identity="c"*32,refusal_attempt_id="d"*32)
                    invocation.prepare()
                    self.assertTrue(invocation.commit())
                    AuditLogger(db).log_session_start("TASK-stranded","worker",str(org.root/"workspaces/worker"),
                        session_id="synthetic-session",invocation_purpose="worker_execution")
                    invocation.started(123)
                    release_live(invocation)
                    restore_pause_preparations(org.orchestrator)
                if boundary and not journal:
                    db.insert_audit_log("TASK-stranded", "worker", "task_native_launch_boundary",
                        {"kind":"started", "logical_owner":"e"*64, "attempt_id":"d"*32,
                         "invocation_id":"c"*32, "session_id":"synthetic-session", "count":0})
                if changed_session:
                    db.update_task("TASK-stranded", current_session_id="different-live-session")
                target = observations.target(native).model_copy(update={"prelaunch_absent":True})
                native.error = "absent"
                # Positive absence of the exact synthetic path, with genuine
                # production backend observation; only native I/O is injected.
                for child in native.cg.iterdir():
                    child.unlink()
                native.cg.rmdir()
                template = HostCleanupRecord.parse((Path(__file__).parent/"fixtures/task-host-cleanup.json").read_bytes())
                record = template.model_copy(update={"owner":CleanupOwner(runtime=state.host_cleanup_recovery.store.runtime,
                    org=org.slug, database=str(Path(db.db_path).resolve()), agent_id="worker",
                    session_id="synthetic-session", preparation_id="c"*32, attempt_id="d"*32),
                    "target":target, "reserved_unit":target.unit, "latest_observation":None,
                    "remembered_processes":target.original_processes, "remembered_complete":complete})
                store = state.host_cleanup_recovery.store
                store.home.chmod(0o700)
                directory = store.home/"host-cleanup"
                directory.mkdir(exist_ok=True, mode=0o700)
                path = directory/(record.record_id+".json")
                path.write_bytes(record.to_bytes())
                path.chmod(0o600)
                self.assertEqual(store.read(record.record_id),record)
                recovery = HostCleanupRecovery(store, supervisor, monotonic=lambda:native.clock[0])
                state.host_cleanup_recovery = recovery
                recovery.bind_orgs(state, proof)
                yield SimpleNamespace(org=org, db=db, state=state, native=native,
                    supervisor=supervisor, recovery=recovery, record=record, path=path)

    def drive(self, c: Any) -> None:
        for _ in range(8):
            c.native.clock[0] += 61
            c.recovery.turn()

    def facts(self, c: Any) -> list[Any]:
        return c.db.execute("SELECT payload FROM audit_log WHERE action='task_original_producer_closed'").fetchall()

    @asynccontextmanager
    async def host_scenario(self, root: Path, *, consumed_retry: bool = False) -> Any:
        """Shipping host initialization/commit/arm/bind; only native I/O is fake."""
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.models import TaskStatus
        from runtime.orchestrator.host_supervisor import AdmissionRequest
        from runtime.orchestrator.task_pause import TaskInvocation, release_live, restore_pause_preparations
        from runtime.platform.enforcement_policy import enforcement_policy_for
        from runtime.platform.process_census import ProcessObservation
        from runtime.platform.session_backend import LaunchSpec, PendingHandle

        class HardStop(BaseException):
            pass

        async with self.scenario(root) as c:
            # Discard only this fixture's placeholder before the actual launch.
            c.path.unlink()
            c.recovery.turn()
            self.assertTrue(c.supervisor._residue.evaluate().admit)
            c.db.update_task("TASK-stranded", status=TaskStatus.PENDING,
                current_session_id=None, orchestration_step_count=2)
            c.db.execute("DELETE FROM audit_log WHERE action='task_native_launch_boundary'")
            c.db._conn.commit()
            spec = LaunchSpec(("synthetic-provider",))
            invocation = TaskInvocation(c.org.orchestrator, c.db.get_task("TASK-stranded"), "worker",
                "synthetic-session", metadata={"trigger":"job_terminal", "triggering_job_id":"JOB-retained"},
                final_prompt=lambda: spec)
            invocation.prepare()
            AuditLogger(c.db).log_session_start("TASK-stranded", "worker", str(c.org.root/"workspaces/worker"),
                session_id=invocation.session_id, invocation_purpose="worker_execution")
            pending = PendingHandle(c.native.backend.name, c.native.running.token, "synthetic", invocation_kind="task")
            request = AdmissionRequest(org=c.org.slug, agent_id="worker", invocation_kind="task",
                logical_id="TASK-stranded", executor_profile="synthetic", on_started=invocation.started)
            command = subprocess.run
            bodies = []

            def native_command(argv: list[str], **kwargs: Any) -> Any:
                if argv[-1] != c.native.backend._slice_name:
                    return command(argv, **kwargs)
                return SimpleNamespace(returncode=0, stdout="LoadState=loaded\nActiveState=active\n"
                    "SubState=active\nInvocationID="+"b"*32+"\nControlGroup=/slice\n", stderr="")

            def launch(*args: Any, **kwargs: Any) -> Any:
                c.native.cg.mkdir(exist_ok=True)
                (c.native.cg/"cgroup.procs").write_text("123\n")
                (c.native.cg/"cgroup.events").write_text("populated 1\n")
                policy = enforcement_policy_for("task")
                for name, value in (("memory.high",policy.memory_high_bytes),
                        ("memory.max",policy.memory_max_bytes),("pids.max",policy.tasks_max)):
                    (c.native.cg/name).write_text(str(value))
                c.native.error, c.native.terminal_at = "", 10000.0
                c.native.processes[123] = ProcessObservation(123,1,123,"1",state="S")
                return SimpleNamespace(pid=123, poll=lambda: None, kill=lambda: None)

            def body(running: Any) -> Any:
                bodies.append(running)
                raise HardStop()

            c.supervisor._max_retry_attempts, c.supervisor._backoff_seconds = 3, (5,15,45)
            if consumed_retry:
                # Initialize through the real host, interrupt native preparation,
                # then spend a retry through its production journal writer.
                # The next run must inherit this budget, never initialize it anew.
                with patch.object(c.native.backend,"prepare",side_effect=HardStop):
                    with self.assertRaises(HardStop):
                        c.supervisor.run(request,launch_spec=spec,launch_body=body,final_prelaunch_validator=invocation)
                invocation.retry_attempt(boundary="host",ordinal=1,budget=3,schedule=(5,15,45))

            with patch.object(c.native.backend,"prepare",return_value=pending), patch(
                "runtime.platform.linux_systemd.subprocess.run",side_effect=native_command
            ), patch.object(c.native.backend,"_systemd_run_scope",side_effect=launch), patch.object(
                c.native.backend,"_proc_cgroup",return_value=c.native.group
            ), patch.object(c.native.backend._census,"start_identity",return_value="1"), patch.object(
                c.native.backend,"_start_exit_capture"
            ):
                with self.assertRaises(HardStop):
                    c.supervisor.run(request,launch_spec=spec,launch_body=body,final_prelaunch_validator=invocation)
            self.assertEqual(len(bodies),1)
            release_live(invocation)
            restore_pause_preparations(c.org.orchestrator)
            await c.recovery.close()
            records = [r for page in c.recovery.store.discover() for r in page.records]
            # Select the exact current attempt after reconstruction, never a
            # task ID inferred from the native unit's spelling.
            record = next(r for r in records if r.owner.attempt_id == invocation.refusal_attempt_id)
            c.record, c.path = record, c.recovery.store.home/"host-cleanup"/(record.record_id+".json")
            c.recovery = HostCleanupRecovery(c.recovery.store,c.supervisor,monotonic=lambda:c.native.clock[0])
            c.state.host_cleanup_recovery = c.recovery
            c.recovery.bind_orgs(c.state,LockProof(True,False,"earlier_lock_holders_gone",None))
            yield c

    def test_host_first_launch_crash_retires_with_preserved_retry_and_parent_wake(self) -> None:
        import asyncio
        from copy import deepcopy
        from runtime.orchestrator.task_pause import ordinary_unknown_owner

        async def run(root: Path) -> None:
            async with self.host_scenario(root) as c:
                pause = c.db._task_pause_store
                before = deepcopy(pause.row_uncommitted("TASK-parent")["journal"]["entries"])
                entry_before = before[0]
                self.assertEqual(entry_before["retry"]["ordinal"],0)
                self.assertEqual(entry_before["retry"]["schedule"],[5,15,45])
                self.assertIsNone(ordinary_unknown_owner(c.db,c.db.get_task("TASK-stranded")),
                    "ordinary Pause recovery must continue rejecting initialized retry metadata")
                history = [tuple(r) for r in c.db.execute("SELECT * FROM audit_log")]
                jobs = [tuple(r) for r in c.db.execute("SELECT * FROM jobs")]
                self.drive(c)
                self.assertTrue(c.path.exists(),"live native owner must retain its obligation")
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),0)
                c.native.processes.clear()
                c.native.error = "absent"
                c.native.terminal_at = 0.0
                shutil.rmtree(c.native.cg)
                self.drive(c)
                self.assertFalse(c.path.exists(),"normal host ordinal-0 initialization must not strand recovery")
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),1)
                task = c.db.get_task("TASK-stranded")
                self.assertEqual((task.status.value,task.current_session_id,task.orchestration_step_count,task.revision_count),
                    ("failed","synthetic-session",3,1))
                self.assertEqual(c.db.execute("SELECT count(*) FROM audit_log WHERE action='daemon_restart_failure'").fetchone()[0],1)
                self.assertGreater(c.state.queue._pending_counts[(c.org.slug,"TASK-parent")],0)
                self.assertEqual([tuple(r) for r in c.db.execute("SELECT * FROM audit_log WHERE id<=?",(history[-1][0],))],history)
                self.assertEqual([tuple(r) for r in c.db.execute("SELECT * FROM jobs")],jobs)
                after = deepcopy(pause.row_uncommitted("TASK-parent")["journal"]["entries"])
                self.assertTrue(after[0]["context"].pop("producer_settled"))
                after[0]["context"].pop("execution_unknown",None)
                expected = deepcopy(before)
                expected[0]["context"].pop("execution_unknown",None)
                self.assertEqual(after,expected,"only producer settlement flags may change")
                self.drive(c)
                self.assertEqual(len(self.facts(c)),1)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_host_consumed_retry_crash_keeps_global_block_and_budget(self) -> None:
        import asyncio
        from copy import deepcopy

        async def run(root: Path) -> None:
            async with self.host_scenario(root,consumed_retry=True) as c:
                pause = c.db._task_pause_store
                before = deepcopy(pause.row_uncommitted("TASK-parent")["journal"])
                self.assertEqual(before["entries"][0]["retry"]["ordinal"],1)
                self.assertEqual(before["entries"][0]["retry"]["budget"],3)
                c.native.processes.clear()
                c.native.error = "absent"
                c.native.terminal_at = 0.0
                shutil.rmtree(c.native.cg)
                self.drive(c)
                self.assertTrue(c.path.exists(),"a genuine consumed retry must fail closed")
                retained = c.recovery.store.read(c.record.record_id)
                self.assertEqual(retained.phase,"publish_pending")
                self.assertTrue(retained.remembered_complete)
                self.assertTrue(retained.latest_observation.quiescent,
                    "native proof must be complete so the retry guard owns this refusal")
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),0)
                self.assertEqual(c.db.get_task("TASK-stranded").status.value,"in_progress")
                self.assertEqual(pause.row_uncommitted("TASK-parent")["journal"],before)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_host_initialized_retry_preserves_exact_journal_guards(self) -> None:
        import asyncio
        from copy import deepcopy
        from datetime import datetime, timedelta

        async def run(root: Path, changed: str) -> None:
            async with self.host_scenario(root) as c:
                pause = c.db._task_pause_store
                with pause.writer("TASK-stranded") as (_, row):
                    entry = row["journal"]["entries"][0]
                    if changed == "preparation":
                        entry["id"] = "f"*32
                    elif changed == "scheduled":
                        entry["retry"]["not_before"] = (datetime.now().astimezone()+timedelta(days=1)).isoformat()
                    elif changed == "provider":
                        entry["retry"]["boundary"] = "provider"
                    elif changed == "fingerprint":
                        entry["fingerprint"]["count"] -= 1
                    elif changed == "provenance":
                        entry["owner_identity"]["triggering_job_id"] = None
                    elif changed == "phase":
                        entry["phase"] = "retry_deferred"
                    pause.save_journal_uncommitted(row)
                before = deepcopy(pause.row_uncommitted("TASK-parent")["journal"])
                c.native.processes.clear()
                c.native.error, c.native.terminal_at = "absent", 0.0
                shutil.rmtree(c.native.cg)
                self.drive(c)
                self.assertTrue(c.path.exists(),"changed journal owner must retain its exact obligation")
                retained = c.recovery.store.read(c.record.record_id)
                self.assertEqual(retained.phase,"publish_pending")
                self.assertTrue(retained.latest_observation.quiescent)
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),0)
                self.assertEqual(c.db.get_task("TASK-stranded").status.value,"in_progress")
                self.assertEqual(pause.row_uncommitted("TASK-parent")["journal"],before)
        for changed in ("preparation","scheduled","provider","fingerprint","provenance","phase"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch),changed))

    def test_discovery_suffix(self) -> None:
        """One checked task cannot stand in for the unread or unproved sibling."""
        import asyncio
        import os

        async def run(root, arrival):
            async with self.scenario(root) as c:
                recovery = c.recovery
                key, other = c.record.record_id, "e"*32
                sibling = c.record.model_copy(update={"record_id": other,
                    "owner": c.record.owner.model_copy(update={"attempt_id": "f"*32})})
                path = c.path.with_name(other+".json")
                def arrive():
                    path.write_bytes(sibling.to_bytes())
                    path.chmod(0o600)
                recovery._due[other] = 1000
                scan = os.scandir

                @contextmanager
                def first_task(directory):
                    with scan(directory) as entries:
                        yield iter(sorted(entries, key=lambda e: e.name))

                def held():
                    self.assertTrue(path.exists())
                    self.assertTrue(c.path.exists(), "original retired before sibling proof")
                    self.assertEqual(self.facts(c), [])
                    self.assertFalse(recovery.accountant.evaluate().admit)
                    self.assertEqual(c.db.get_task("TASK-stranded").status.value, "in_progress")

                if arrival == "suffix":
                    arrive()
                    # A time-limited first page. The visible task is due and its
                    # new observation itself invalidates this directory traversal.
                    with patch("os.scandir", first_task), patch(
                        "runtime.infrastructure.host_cleanup_store.time"
                    ) as clock:
                        clock.monotonic.side_effect = (0, .1)
                        recovery.turn()
                    held()
                    self.assertTrue(recovery.store.read(key).latest_observation.quiescent)
                    self.assertIsNone(recovery.accountant.cause_snapshot(other))
                    recovery.turn()
                    held()
                    self.assertIsNotNone(recovery.accountant.cause_snapshot(other))
                    self.assertIsNotNone(recovery.accountant.cause_snapshot("cleanup_discovery"))
                    # Finish the unstable traversal and start a fresh one. Even
                    # verified coverage of both names cannot replace native proof.
                    recovery.turn()
                else:
                    # Inject after the apparent clean page. The final home
                    # stat precedes both spool samples, the named stat only one.
                    discover, stat = recovery.store.discover, os.stat

                    def late_stat(name, *args, **kwargs):
                        if name == (recovery.store.home if arrival == "home" else "host-cleanup"):
                            arrive()
                        return stat(name, *args, **kwargs)

                    def late_sibling(**kwargs):
                        cursor = discover(**kwargs)
                        page = next(cursor)
                        self.assertTrue(page.complete)
                        yield page
                        with patch("os.stat", late_stat):
                            return (yield from cursor)

                    gate = recovery.accountant
                    with patch.object(recovery.store, "discover", late_sibling), patch.object(
                        gate, "handle_successful_reprobe", wraps=gate.handle_successful_reprobe
                    ) as compare:
                        recovery.turn()
                    held()
                    self.assertFalse(any(call.kwargs.get("cause_id") == "cleanup_discovery"
                                         for call in compare.call_args_list))
                    self.assertFalse(recovery._inventory_complete)
                    self.assertIsNone(recovery.accountant.cause_snapshot(other))
                    self.assertIsNotNone(recovery.accountant.cause_snapshot("cleanup_discovery"))
                c.native.clock[0] += 61
                recovery.turn()
                held()
                self.assertTrue(recovery._inventory_complete)
                self.assertIsNone(recovery.accountant.cause_snapshot("cleanup_discovery"))
                self.assertIsNone(recovery.store.read(other).latest_observation)
                recovery._due[other] = 0
                recovery.turn()
                self.assertTrue(recovery.store.read(other).latest_observation.quiescent)
                c.native.clock[0] += 61
                recovery.turn()
                self.assertFalse(c.path.exists())
                self.assertEqual(len(self.facts(c)), 1)
                self.assertEqual(c.db.get_task("TASK-stranded").status.value, "failed")
                # No launch boundary in this DB justifies retiring the sibling.
                self.assertTrue(path.exists())
                self.assertIsNotNone(recovery.accountant.cause_snapshot(other))

        for arrival in ("suffix", "home", "host-cleanup"):
            with self.subTest(arrival=arrival), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), arrival))

    def test_discovery_compare_and_retire(self) -> None:
        import asyncio
        import os
        from runtime.orchestrator.host_supervisor import AdmissionRequest, AdmissionScope

        async def run(root, defer):
            async with self.scenario(root) as c:
                recovery, gate = c.recovery, c.recovery.accountant
                key = c.record.record_id
                token = gate.note_measurement_failure("task_cleanup_capture_pending",
                    cause_id="other-capture", scope=AdmissionScope("org", "other"),
                    revision=("other", str(c.db.db_path)))
                compare, publish = gate.handle_successful_reprobe, recovery.publish_evidence
                events = []
                sync = os.fsync
                spool = c.path.parent.stat()

                def durable(fd):
                    sync(fd)
                    if os.path.samestat(os.fstat(fd), spool) and not c.path.exists():
                        events.append(("unlink synced", gate.cause_snapshot(key) is not None))

                def observed(**kwargs):
                    before = gate.cause_snapshot(key)
                    result = compare(**kwargs)
                    if kwargs["cause_id"] == "cleanup_discovery":
                        events.append(("compare", before is not None, result.accepted, result.blocked))
                    return result

                def publication(record, observation):
                    disk = recovery.store.read(key)
                    result = publish(record, observation)
                    events.append((disk.phase, disk == record, result))
                    return result

                with patch("os.fsync", durable), patch.object(gate, "handle_successful_reprobe", observed), patch.object(
                    recovery, "publish_evidence", publication
                ):
                    if defer:
                        recovery._due[key] = 10
                    recovery.turn()
                    self.assertIsNone(gate.cause_snapshot("cleanup_discovery"))
                    if defer:
                        self.assertEqual(events, [("compare", True, True, True)])
                        self.assertEqual(self.facts(c), [])
                        c.native.clock[0] += 61
                        recovery.turn()
                    self.assertEqual(events, [("compare", True, True, True),
                        ("publish_pending", True, True), ("retiring", True, True), ("unlink synced", True)])
                self.assertFalse(c.path.exists())
                self.assertIsNone(gate.cause_snapshot(key))
                recovery.turn()
                self.assertEqual(len(self.facts(c)), 1)
                self.assertEqual(gate.cause_snapshot("other-capture").generation, token)
                peer = AdmissionRequest(c.org.slug, "task", "peer", "synthetic", agent_id="worker")
                affected = dataclasses.replace(peer, org="other")
                self.assertFalse(gate.evaluate(affected).admit)
                c.supervisor._admission.acquire(peer, timeout=.5).release()
                self.assertTrue(gate.handle_successful_reprobe(cause_id="other-capture", generation=token).accepted)
                c.supervisor._admission.acquire(affected, timeout=.5).release()
                self.assertTrue(gate.evaluate().admit)

        for defer in (False, True):
            with self.subTest(defer=defer), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), defer))

    def test_discovery_race(self) -> None:
        import asyncio
        async def run(root, tokenless):
            async with self.scenario(root) as c:
                recovery, accountant = c.recovery, c.recovery.accountant
                if tokenless:
                    recovery._due[c.record.record_id] = 10
                    recovery.turn()
                    self.assertIsNone(accountant.cause_snapshot("cleanup_discovery"))
                    c.native.clock[0] += 61
                original = recovery.store.discover

                def race(**kwargs):
                    stable = yield from original(**kwargs)
                    newer = accountant.note_measurement_failure("cleanup_discovery", cause_id="cleanup_discovery")
                    if tokenless == "raised_then_cleared":
                        self.assertTrue(accountant.handle_successful_reprobe(
                            cause_id="cleanup_discovery", generation=newer).accepted)
                    return stable

                with patch.object(recovery.store, "discover", race):
                    recovery.turn()
                self.assertEqual(accountant.cause_snapshot("cleanup_discovery") is None,
                                 tokenless == "raised_then_cleared")
                self.assertFalse(recovery._inventory_complete)
                self.assertTrue(c.path.exists())
                self.assertEqual(self.facts(c), [])
                self.assertEqual(c.db.get_task("TASK-stranded").status.value, "in_progress")
                recovery.turn()
                self.assertIsNone(accountant.cause_snapshot("cleanup_discovery"))
                self.assertFalse(accountant.evaluate().admit)
                self.drive(c)
                self.assertFalse(c.path.exists())
                self.assertEqual(c.db.get_task("TASK-stranded").status.value, "failed")
                self.assertEqual(len(self.facts(c)), 1)
                self.assertTrue(accountant.evaluate().admit)
        for tokenless in (False, True, "raised_then_cleared"):
            with self.subTest(tokenless=tokenless), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch), tokenless))

    def test_task_record_retires_and_hands_failure_to_parent_without_settling_jobs(self) -> None:
        import asyncio
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                before_job = [tuple(r) for r in c.db.execute("SELECT * FROM jobs")]
                original_boundary = [tuple(r) for r in c.db.execute("SELECT * FROM audit_log WHERE action='task_native_launch_boundary'")]
                self.drive(c)
                self.assertFalse(c.path.exists(), "full prior-boot/task/native proof must retire the stranded record")
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                task = c.db.get_task("TASK-stranded")
                self.assertEqual(task.status.value,"failed")
                self.assertEqual((task.current_session_id,task.orchestration_step_count,task.revision_count),
                    ("synthetic-session",3,1))
                self.assertEqual([tuple(r) for r in c.db.execute("SELECT * FROM jobs")],before_job)
                self.assertEqual([tuple(r) for r in c.db.execute("SELECT * FROM audit_log WHERE action='task_native_launch_boundary'")],original_boundary)
                self.assertEqual(len(self.facts(c)),1)
                self.assertEqual(len(c.db.execute("SELECT id FROM audit_log WHERE action='daemon_restart_failure'").fetchall()),1)
                self.assertTrue(c.state.queue._pending_counts[(c.org.slug,"TASK-parent")] > 0)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_ordinary_unknown_journal_handoff_preserves_uncertainty(self) -> None:
        import asyncio
        from copy import deepcopy
        from runtime.orchestrator.task_pause import ordinary_unknown_owner
        async def run(root: Path) -> None:
            async with self.scenario(root,journal=True) as c:
                task = c.db.get_task("TASK-stranded")
                self.assertIsNone(task.executor_pid,"the native proof must handle missing PID")
                self.assertIsNotNone(ordinary_unknown_owner(c.db,task))
                pause = c.db._task_pause_store
                before = deepcopy(pause.row_uncommitted("TASK-parent")["journal"]["entries"])
                self.drive(c)
                self.assertFalse(c.path.exists())
                self.assertEqual(c.db.get_task(task.id).status.value,"failed")
                after = pause.row_uncommitted("TASK-parent")["journal"]["entries"]
                self.assertEqual(len(after),len(before))
                self.assertTrue(after[0]["context"]["producer_settled"])
                self.assertTrue(after[0]["context"]["execution_unknown"])
                self.assertEqual(after[0]["phase"],"unknown")
                self.assertEqual(after[0]["fingerprint"],before[0]["fingerprint"])
                self.assertEqual(after[0]["retry"],before[0]["retry"])
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_large_launch_history_retires_exact_owner_after_bounded_turns(self) -> None:
        import asyncio
        # The normal-tree keeper now owns the single-turn history contract.
        from tests.daemon.test_task_cleanup_recovery import test_large_history_clears_in_one_turn
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(test_large_history_clears_in_one_turn(Path(scratch)))

    def test_launch_lookup_failure_retries_without_rebinding_orgs(self) -> None:
        import asyncio
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                connection, failed = c.db._conn, []
                class UnavailableOnce:
                    def __getattr__(self, name: str) -> Any:
                        return getattr(connection,name)
                    def execute(self, sql: str, parameters: Any = ()) -> Any:
                        if "INDEXED BY idx_audit_log_task_id" in sql and parameters[0] == "task_native_launch_boundary" and not failed:
                            failed.append(True)
                            raise OSError("synthetic launch lookup unavailable")
                        return connection.execute(sql,parameters)
                with patch.object(c.db,"_conn",UnavailableOnce()):
                    c.recovery.bind_orgs(c.state,LockProof(True,False,"earlier_lock_holders_gone",None))
                    c.native.clock[0] += 61
                    c.recovery.turn()
                    self.assertTrue(c.path.exists())
                    self.assertFalse(c.supervisor._residue.evaluate().admit)
                    self.assertEqual(len(self.facts(c)),0)
                    self.drive(c)
                self.assertTrue(failed,"the production launch-history query must encounter the failure")
                self.assertFalse(c.path.exists(),"a later turn must retry the unavailable lookup")
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),1)
                self.assertEqual(c.db.get_task("TASK-stranded").status.value,"failed")
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_unavailable_launch_watermark_keeps_global_fence_until_retry(self) -> None:
        import asyncio
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                connection, failures = c.db._conn, []
                class UnavailableWatermark:
                    def __getattr__(self, name: str) -> Any:
                        return getattr(connection,name)
                    def execute(self, sql: str, parameters: Any = ()) -> Any:
                        if sql == "SELECT MAX(id) FROM audit_log" and len(failures) < 3:
                            failures.append(True)
                            raise OSError("synthetic watermark unavailable")
                        return connection.execute(sql,parameters)
                # No spool cause can hide a lost pre-admission capture fence.
                c.path.unlink()
                with patch.object(c.db,"_conn",UnavailableWatermark()):
                    c.recovery.bind_orgs(c.state,LockProof(True,False,"earlier_lock_holders_gone",None))
                    for _ in range(2):
                        c.native.clock[0] += 61
                        c.recovery.turn()
                        self.assertFalse(c.supervisor._residue.evaluate().admit,
                            "watermark retry must retain the daemon-wide block even with an empty spool")
                    self.drive(c)
                self.assertEqual(len(failures),3)
                self.assertTrue(c.supervisor._residue.evaluate().admit)
                self.assertEqual(len(self.facts(c)),0)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))

    def test_frozen_history_rejects_late_start_and_duplicate_exact_owner(self) -> None:
        import asyncio
        async def run(root: Path, case: str) -> None:
            async with self.scenario(root,boundary=case != "current_boot") as c:
                for ordinal in range(1024):
                    c.db.insert_audit_log_uncommitted(task_id="TASK-historical",agent="worker",
                        action="task_native_launch_boundary",payload={"kind":"started","logical_owner":"e"*64,
                            "attempt_id":f"{ordinal:032x}","invocation_id":f"{ordinal:032x}",
                            "session_id":f"historical-session-{ordinal}","count":0})
                c.db.insert_audit_log("TASK-stranded","worker","task_native_launch_boundary",
                    {"kind":"started","logical_owner":"e"*64,"attempt_id":"d"*32,
                     "invocation_id":"c"*32,"session_id":"synthetic-session","count":0})
                if case == "duplicate":
                    # A second exact owner beyond the first scan page must
                    # refuse, even though it is the task's latest boundary.
                    c.recovery.bind_orgs(c.state,LockProof(True,False,"earlier_lock_holders_gone",None))
                self.drive(c)
                self.assertTrue(c.path.exists(),case)
                self.assertFalse(c.supervisor._residue.evaluate().admit,case)
                self.assertEqual(len(self.facts(c)),0,case)
                self.assertEqual(c.db.get_task("TASK-stranded").status.value,"in_progress",case)
        for case in ("current_boot","duplicate"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch),case))

    def test_missing_proofs_and_later_live_attempt_keep_global_admission_blocked(self) -> None:
        import asyncio
        async def run(root: Path, case: str) -> None:
            options = {"proof":LockProof(False,False,"unproven",None)} if case == "lock" else (
                {"boundary":False} if case == "boundary" else {"changed_session":True} if case == "later_session"
                else {"complete":False} if case == "remembered" else {})
            async with self.scenario(root, **options) as c:
                if case == "active":
                    c.native.error=""
                    c.native.terminal_at=float("inf")
                if case == "process_checks":
                    inspect_cleanup = c.native.backend.inspect_cleanup
                    def incomplete(*args: Any, **kwargs: Any) -> Any:
                        return inspect_cleanup(*args,**kwargs).model_copy(update={"process_checks_complete":False})
                    context = patch.object(c.native.backend,"inspect_cleanup",side_effect=incomplete)
                else:
                    context = nullcontext()
                if case == "later_attempt":
                    c.db.insert_audit_log("TASK-stranded","worker","task_native_launch_boundary",
                        {"kind":"started","logical_owner":"e"*64,"attempt_id":"f"*32,
                         "invocation_id":"c"*32,"session_id":"synthetic-session","count":0})
                if case == "dynamic_attachment":
                    original = c.org
                    c.state.orgs[original.slug] = SimpleNamespace(slug=original.slug,db=original.db,
                        orchestrator=original.orchestrator)
                try:
                    with context:
                        self.drive(c)
                    self.assertTrue(c.path.exists(),case)
                    self.assertFalse(c.supervisor._residue.evaluate().admit,case)
                    self.assertEqual(len(self.facts(c)),0,case)
                    self.assertEqual(c.db.get_task("TASK-stranded").status.value,"in_progress",case)
                finally:
                    if case == "dynamic_attachment":
                        c.state.orgs[c.org.slug] = c.org
        for case in ("lock","boundary","later_session","later_attempt","remembered","active","process_checks","dynamic_attachment"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as scratch:
                asyncio.run(run(Path(scratch),case))

    def test_uncertain_commit_and_unlink_reuse_same_key_after_reconstruction(self) -> None:
        import asyncio
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        async def run(root: Path) -> None:
            async with self.scenario(root) as c:
                original = c.db.insert_audit_log_uncommitted
                once = [False]
                def uncertain(*args: Any, **kwargs: Any) -> Any:
                    result = original(*args,**kwargs)
                    if kwargs.get("action") == "task_original_producer_closed" and not once[0]:
                        once[0]=True
                        c.db._conn.commit()
                        raise OSError("synthetic lost COMMIT acknowledgement")
                    return result
                with patch.object(c.db,"insert_audit_log_uncommitted",side_effect=uncertain), patch.object(
                        c.recovery.store,"retire",side_effect=OSError("synthetic unlink failure")):
                    self.drive(c)
                self.assertEqual(len(self.facts(c)),1)
                first = self.facts(c)[0][0]
                self.assertTrue(c.path.exists())
                self.assertFalse(c.supervisor._residue.evaluate().admit)
                c.recovery = HostCleanupRecovery(c.recovery.store,c.supervisor,monotonic=lambda:c.native.clock[0])
                c.state.host_cleanup_recovery=c.recovery
                c.recovery.bind_orgs(c.state,LockProof(True,False,"earlier_lock_holders_gone",None))
                self.drive(c)
                self.assertFalse(c.path.exists(),"reconstruction must reuse the committed closure")
                self.assertEqual([r[0] for r in self.facts(c)],[first])
                self.assertTrue(c.supervisor._residue.evaluate().admit)
        with tempfile.TemporaryDirectory() as scratch:
            asyncio.run(run(Path(scratch)))


class NativeTerminalSettlementTests(unittest.IsolatedAsyncioTestCase):
    """Real Linux finish -> host hook -> native close and @2 source release."""

    def start_source(self, org: Any, invocation: Any, *, batches: int = 1, visit_limit: int = 1,
                     document_history: bool = False) -> Any:
        """Use real @2 admission with the existing isolated org/authority fixture."""
        from runtime.infrastructure.db.tasks import RetryClaim
        from runtime.workflows.sequential_assignments import assignment_bytes, assignment_digest
        from runtime.workflows.sequential_definition import compile_generic_definition
        from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
        definition = dict(format='workflow-sequential-definition@2', identity='release/synthetic/terminal', version=1,
            description='Native terminal regression', required_inputs=[dict(name='request', contract='bounded-text@1', required=True)],
            roles=dict(author=dict(kind='agent', executable=True, eligibility='worker', independent_of=[])),
            entry_node='author', nodes=[dict(id='author', role='author', responsibilities=['Return evidence'],
                inputs=[dict(name='request', source='run.request', required=True)],
                output_contract=dict(slot='output', type='canonical-json-object@1'),
                limits=dict(revisions=0, attempts=visit_limit, recoveries=visit_limit - 1),
                outcomes=dict(done=dict(action='terminal', condition='done')))],
            limits=dict(max_visits=visit_limit, max_events=4096 if visit_limit > 1 else 8, max_recoveries=visit_limit - 1),
            terminal_conditions=dict(done=dict(output='output')))
        if document_history:
            # Genuine accepted outputs make a single shared journal acquisition
            # exceed the product meter; no budget or exhaustion is substituted.
            for index in reversed(range(2)):
                definition['nodes'].insert(0, dict(id='history' + str(index), role='author',
                    responsibilities=['Return a document'], inputs=[dict(name='request', source='run.request', required=True)],
                    output_contract=dict(slot='document' + str(index), type='immutable-document@1'),
                    limits=dict(revisions=0, attempts=1, recoveries=0),
                    outcomes=dict(done=dict(action='next', node='history1' if index == 0 else 'author'))))
            definition['entry_node'] = 'history0'
            definition['limits']['max_visits'] += 2
        raw = assignment_bytes(definition)
        compiled = compile_generic_definition(raw, source_digest=assignment_digest(raw))
        pin = compiled.pin
        saved = assignment_bytes(dict(format='workflow-sequential-settings-storage@2',
            definition=pin.model_dump(mode='json'), bindings=[], admission='Allowed',
            limits=compiled.definition.limits.model_dump(mode='json', exclude_unset=True)))
        operation = assignment_bytes(dict(format='workflow-sequential-settings-operation-storage@1',
            operation_key='terminal-save', principal='founder', settings_id='terminal-settings',
            expected_generation=0, snapshot_digest=assignment_digest(saved)))
        receipt = assignment_bytes(dict(format='workflow-sequential-settings-receipt-storage@1',
            operation_id='terminal-operation', settings_id='terminal-settings', generation=1,
            snapshot_digest=assignment_digest(saved)))
        conn = org.db._conn
        conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
            ('terminal-definition', pin.identity, pin.version, raw, pin.definition_digest, pin.source_digest,
             pin.compiler, pin.validator, pin.interpreter, pin.capabilities))
        conn.execute('INSERT INTO workflow_seq_settings VALUES (?,?,?,?,?,?,?)',
            ('terminal-settings', org.slug, 'terminal-definition', pin.identity, 1, saved, assignment_digest(saved)))
        conn.execute('INSERT INTO workflow_seq_settings_operations VALUES (?,?,?,?,?,?,?,?,?)',
            ('terminal-operation', org.slug, 'founder', 'terminal-save', operation, assignment_digest(operation),
             'terminal-settings', receipt, assignment_digest(receipt)))
        command = dict(format='workflow-sequential-start@2', operation_key='terminal-start',
            definition=pin.model_dump(mode='json'), settings=dict(generation=1, snapshot_digest=assignment_digest(saved)),
            request='Native terminal proof', inputs=[], role_overrides=[dict(role='author', principal='worker')],
            step_overrides=[], lower_limits=compiled.definition.limits.model_dump(mode='json', exclude_unset=True))
        commands = [dict(command, operation_key=command['operation_key'] if index == 0 else
            command['operation_key'] + str(index)) for index in range(batches)]
        decision = assignment_bytes(dict(action='workflow_start', workflows=commands))
        task = org.db.get_task(invocation.task.id)
        result = conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
            'VALUES(?,?,?,?,?,?)', (task.id, invocation.agent, invocation.session_id, 'completed',
                decision.decode(), task.created_at.isoformat())).lastrowid
        conn.commit()
        claim = RetryClaim.from_task(task, result_row_id=result)
        captures = prepare_generic_batch(org, decision=decision, source=claim)
        with org.workflow_authority.admission_writer(captures[0].authority) as writer:
            return admit_batch_uncommitted(writer, org.db, org_slug=org.slug, source=claim,
                decision=decision, captures=captures, authority=org.workflow_authority,
                remaining=compiled.definition.limits if batches == 1 else
                    tuple(compiled.definition.limits for _ in commands))

    async def failure_history(self, org: Any, ids: Any, visits: int, supervisor: Any, spec: Any,
                              first_task_id: str | None = None) -> str:
        """Original no-launch closes, retried by genuine later source callbacks."""
        import asyncio
        from runtime.orchestrator.host_supervisor import AdmissionRequest, LaunchResult
        from runtime.orchestrator.task_pause import TaskInvocation, settle_live, release_live
        from runtime.orchestrator.team_move import _task_tail
        from runtime.workflows.sequential_launch_failures import observe_failure
        dispatcher = org.workflow_sequential_dispatch
        target = first_task_id or ids.visit_task_id
        for ordinal in range(1, visits):
            task = org.db.get_task(target)
            original = TaskInvocation(org.orchestrator, task, task.assigned_agent, 'failure-' + str(ordinal),
                owner='sequential', workflow_dispatcher=dispatcher)
            await asyncio.to_thread(original.prepare)
            observe_failure(original)
            await asyncio.to_thread(settle_live, original, cleanup=SimpleNamespace(kind='safe', processes=[]))
            self.assertTrue(original.sequential_failure_closed)
            run = dict(org.db.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (ids.run_id,)).fetchone())
            self.assertEqual(run['state'], 'held')
            command = dict(format='workflow-sequential-control@2', run_id=ids.run_id,
                operation_key='history-retry-' + str(ordinal), expected_cas=run['cas'],
                expected_held_event_id=run['held_event_id'], action='retry', reason='Synthetic original close retry')
            decision = dict(action='workflow_control', workflow=command)
            source = org.db.get_task('TASK-terminal')
            owner = TaskInvocation(org.orchestrator, source, source.assigned_agent, 'history-source-' + str(ordinal),
                final_prompt=lambda: spec)
            await asyncio.to_thread(owner.prepare)
            request = AdmissionRequest(org=org.slug, agent_id=owner.agent, invocation_kind='task',
                logical_id=source.id, executor_profile='synthetic', on_started=owner.started)
            def body(_: Any) -> Any:
                self.assertTrue(org.db.admit_task_completion_callback(task_id=source.id, agent=owner.agent,
                    session_id=owner.session_id, output_summary='Synthetic retry after original closed launch failure',
                    confidence_score=85, decision_json=json.dumps(decision, sort_keys=True, separators=(',', ':'))))
                return LaunchResult(success=True, duration_seconds=0)
            continuation = org.orchestrator._workflow_continuation
            # Identity allocation is synthetic; native/result/control writers stay real.
            # Match short counter IDs too, so history changes no identity width.
            replacement_id = ('h-' + str(ordinal)).ljust(len(ids.visit_task_id), 'x')
            async with continuation.callback_admission(source.id, decision):
                with patch.object(org.db, 'next_task_id', return_value=replacement_id):
                    await asyncio.to_thread(supervisor.run, request, launch_spec=spec, launch_body=body,
                        final_prelaunch_validator=owner, on_terminal=owner.host_terminal)
            def close_source() -> None:
                pending: list = []
                token = _task_tail.set(pending)
                try:
                    release_live(owner)
                finally:
                    _task_tail.reset(token)
                settle_live(owner, cleanup=SimpleNamespace(kind='safe', processes=[]))
            await asyncio.to_thread(close_source)
            target = org.db.execute('SELECT task_id FROM workflow_seq_visits WHERE run_id=? AND selected=1',
                (ids.run_id,)).fetchone()[0]
            self.assertEqual(target, replacement_id)
        return target

    async def sibling_history(self, org: Any, first: Any, total: int, supervisor: Any,
                              spec: Any, settle: Any) -> None:
        """Use original native source sessions and the existing direct batch writer."""
        import asyncio
        from runtime.orchestrator.host_supervisor import AdmissionRequest, LaunchResult
        from runtime.orchestrator.task_pause import TaskInvocation
        template = json.loads(org.db.execute('SELECT start_bytes FROM workflow_seq_runs WHERE id=?',
            (first.run_id,)).fetchone()[0])
        admitted = org.db.execute('SELECT count(*) FROM workflow_seq_runs WHERE source_task_id=?',
            ('TASK-terminal',)).fetchone()[0]
        while admitted < total:
            width = min(8, total - admitted)
            commands = [dict(template, operation_key='terminal-sibling-%03d' % index)
                for index in range(admitted, admitted + width)]
            decision = dict(action='workflow_start', workflows=commands)
            source = org.db.get_task('TASK-terminal')
            owner = TaskInvocation(org.orchestrator, source, source.assigned_agent,
                'sibling-source-%03d' % admitted, final_prompt=lambda: spec)
            await asyncio.to_thread(owner.prepare)
            request = AdmissionRequest(org=org.slug, agent_id=owner.agent, invocation_kind='task',
                logical_id=source.id, executor_profile='synthetic', on_started=owner.started)
            def body(_: Any) -> Any:
                from runtime.infrastructure.db.tasks import RetryClaim
                from runtime.workflows.sequential_assignments import assignment_bytes
                from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
                from runtime.workflows.sequential_contracts import GenericLimits
                # Match start_source's synthetic result payload and real batch
                # writer. The custom definition is not a public release catalog.
                task = org.db.get_task(source.id)
                raw = assignment_bytes(decision)
                result = org.db._conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                    'VALUES(?,?,?,?,?,?)', (task.id, owner.agent, owner.session_id, 'completed', raw.decode(),
                        task.created_at.isoformat())).lastrowid
                org.db._conn.commit()
                claim = RetryClaim.from_task(task, result_row_id=result)
                captures = prepare_generic_batch(org, decision=raw, source=claim)
                limits = GenericLimits.model_validate(template['lower_limits'])
                with org.workflow_authority.admission_writer(captures[0].authority) as writer:
                    ids = admit_batch_uncommitted(writer, org.db, org_slug=org.slug, source=claim,
                        decision=raw, captures=captures, authority=org.workflow_authority,
                        remaining=tuple(limits for _ in commands))
                self.assertEqual(len(ids), width)
                return LaunchResult(success=True, duration_seconds=0)
            outcome = await asyncio.to_thread(supervisor.run, request, launch_spec=spec, launch_body=body,
                final_prelaunch_validator=owner, on_terminal=owner.host_terminal)
            self.assertEqual(outcome.terminal_reason, 'success', outcome)
            await asyncio.to_thread(settle, owner)
            admitted += width
            self.assertEqual(org.db.execute('SELECT count(*) FROM workflow_seq_runs WHERE source_task_id=?',
                (source.id,)).fetchone()[0], admitted)
        self.assertEqual(admitted, total)

    async def scenario(self, *, workflow: bool = False, fault: bool = False,
                       retry: bool = False, unsafe: str = '', visit_fault: bool | None = None,
                       visit_unsafe: str = '', diagnostic_payload: bool = False,
                       visit_diagnostic_payload: bool = False, visit_inspect: Any = None,
                       visit_callback: str | None = None, source_inspect: Any = None,
                       batches: int = 1, source_settled_inspect: Any = None, visit_producer: bool = False, visit_outcome: str = '',
                       visit_sweep: bool = False, visit_failure: str = '', history_visits: int = 1,
                       document_history: bool = False) -> Any:
        import asyncio
        from runtime.platform.linux_systemd import _LaunchState
        from runtime.models import TaskRecord
        from runtime.orchestrator.host_supervisor import AdmissionRequest, HostSessionSupervisor, LaunchResult, canary_policy
        from runtime.orchestrator.task_pause import TaskInvocation, release_live, settle_live
        from runtime.platform.session_backend import CapabilityReport, LaunchSpec, PendingHandle
        observations = HostCleanupObservationTests()
        with observations.native() as native, tempfile.TemporaryDirectory() as scratch, ExitStack() as layout:
            if document_history:
                # The real new-layout allowance bounds a shared journal read.
                # Retained classic orgs still need the original refusal keeper.
                from scripts.workflow_pending_layout_cases import _classic_fixture
                layout.enter_context(patch('scripts.test_agent_retirement.initialize_fresh_org_database',
                    _classic_fixture))
            async with fixture(Path(scratch)/'org') as (org, _):
                org.orchestrator._main_loop = asyncio.get_running_loop()
                org.db.insert_task(TaskRecord(id='TASK-terminal', assigned_agent='manager', team='retiring',
                    brief='Synthetic native terminal source'))
                spec = LaunchSpec(('synthetic-never-executed',))
                invocation = TaskInvocation(org.orchestrator, org.db.get_task('TASK-terminal'), 'manager',
                    'terminal-session', final_prompt=lambda: spec)
                invocation.prepare()
                published, hooks, bodies, ids = [], [], [], []
                source_before, source_errors, visit_before, visit_errors, callbacks = [], [], [], [], []
                producer_errors, hook_errors = [], []

                def snapshot() -> dict:
                    tables = ('workflow_seq_evidence', 'workflow_seq_runs', 'workflow_seq_visits',
                        'tasks', 'task_results', 'workflow_seq_events', 'workflow_seq_inbox',
                        'workflow_seq_controls', 'workflow_seq_consumption_receipts',
                        'workflow_seq_inbox_deliveries', 'workflow_seq_consumed_notifications')
                    rows: dict = {'columns': {}}
                    for table in tables:
                        cursor = org.db.execute('SELECT * FROM ' + table + ' ORDER BY 1')
                        rows['columns'][table] = [column[0] for column in cursor.description]
                        rows[table] = [tuple(row) for row in cursor]
                    rows['journal'] = invocation.store.row_uncommitted(invocation.task.id)['journal']
                    return rows

                def launch(*args: Any) -> Any:
                    native.backend._launched[native.running.token] = _LaunchState(
                        native.running.token, native.group, 123, 0.0)
                    native.backend._launched[native.running.token].invocation_id = native.generation
                    return native.running

                def body(running: Any) -> Any:
                    bodies.append(running)
                    if workflow:
                        ids.extend(self.start_source(org, invocation, batches=min(batches, 8), visit_limit=history_visits,
                            document_history=document_history))
                    if unsafe == 'active':
                        native.terminal_at = 10000.0
                    elif unsafe == 'unreadable':
                        (native.cg/'cgroup.procs').write_text('unreadable-pid\n')
                    elif unsafe == 'survivor':
                        from runtime.platform.process_census import ProcessObservation
                        native.processes[456] = ProcessObservation(456, 1, 456, '22', state='S')
                        (native.cg/'cgroup.procs').write_text('456\n')
                        (native.cg/'cgroup.events').write_text('populated 1\n')
                    return LaunchResult(success=not retry or len(bodies) > 1, duration_seconds=0,
                        rate_limited=retry and len(bodies) == 1)

                def terminal(outcome: Any) -> None:
                    source_before.append(snapshot())
                    hooks.append(outcome)
                    if unsafe == 'missing':
                        outcome = dataclasses.replace(outcome, receipt=None)
                    elif diagnostic_payload:
                        outcome = dataclasses.replace(outcome,
                            receipt=dataclasses.replace(outcome.receipt, sample_gaps=(object(),)))
                    invocation.host_terminal(outcome)

                def settle(owner: Any) -> None:
                    # Match the native producer's release-before-outer-cleanup
                    # composition without running worktree cleanup in this fixture.
                    from runtime.orchestrator.team_move import _task_tail
                    pending = []
                    token = _task_tail.set(pending)
                    try:
                        release_live(owner)
                    finally:
                        _task_tail.reset(token)
                    self.assertEqual(pending, [(owner, False)])
                    settle_live(owner, cleanup=SimpleNamespace(kind='safe', processes=[]))

                with ExitStack() as stack:
                    stack.enter_context(patch.object(native.backend, 'probe', return_value=CapabilityReport(native.backend.name, '0.1')))
                    stack.enter_context(patch.object(native.backend, 'prepare', return_value=PendingHandle(
                        native.backend.name, native.running.token, 'synthetic')))
                    stack.enter_context(patch.object(native.backend, 'launch', side_effect=launch))
                    supervisor = HostSessionSupervisor(backend=native.backend, policy=canary_policy(),
                        publisher=published.append, max_retry_attempts=int(retry), backoff_seconds=(0,))
                    if fault:
                        invocation.native_terminal_observation = dict(stale_positive=True)
                        invocation.native_terminal_capture = dict(stale_positive=True)
                        stack.enter_context(patch('runtime.workflows.coding_dispatch.terminal_observation',
                            side_effect=ValueError('synthetic encoding failure')))
                    outcome = await asyncio.to_thread(supervisor.run,
                        AdmissionRequest(org=org.slug, agent_id='manager', invocation_kind='task',
                            logical_id=invocation.task.id, executor_profile='synthetic', on_started=invocation.started),
                        launch_spec=spec, launch_body=body, final_prelaunch_validator=invocation, on_terminal=terminal)
                    self.assertIsNotNone(outcome.receipt.cleanup_observation, 'must use real Linux finish receipt')
                    self.assertIs(outcome.receipt, published[-1], 'the full published receipt must remain unchanged')
                    if source_inspect is not None:
                        source_inspect(org, invocation, snapshot, stack)
                    try:
                        await asyncio.to_thread(settle, invocation)
                    except Exception as exc:
                        if source_inspect is None:
                            raise
                        source_errors.append(exc)
                    if batches > 8:
                        await self.sibling_history(org, ids[0], batches, supervisor, spec, settle)
                    if source_settled_inspect is not None:
                        source_settled_inspect(org, invocation, snapshot, stack)
                    source_after = snapshot()
                    visit_evidence = []
                    visit_after = None
                    if visit_fault is not None:
                        dispatcher = org.workflow_sequential_dispatch
                        target = ids[0].visit_task_id
                        if document_history:
                            import base64
                            from runtime.orchestrator.task_pause import _invocation
                            for size in (1048576, 800000):
                                prior_owner = await asyncio.to_thread(dispatcher.queue_started, target)
                                prior = prior_owner['invocation']
                                prior.final_prompt = lambda: spec
                                prior_request = AdmissionRequest(org=org.slug, agent_id=prior.agent, invocation_kind='task',
                                    logical_id=prior.draft_request_key, executor_profile='synthetic', on_started=prior.started)
                                prior.coding_request = prior_request
                                native.running = dataclasses.replace(native.running, request_id=prior_request.logical_id)
                                summary = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
                                    content_base64=base64.b64encode(b'x' * size).decode(), findings=[]),
                                    sort_keys=True, separators=(',', ':'))
                                def prior_body(_: Any) -> Any:
                                    self.assertTrue(org.db.admit_task_completion_callback(task_id=prior.task.id,
                                        agent=prior.agent, session_id=prior.session_id, output_summary=summary,
                                        confidence_score=85, coding_admission=org.workflow_authority.capture_admission()))
                                    return LaunchResult(success=True, duration_seconds=0)
                                def prior_terminal(outcome: Any) -> None:
                                    self.assertTrue(dispatcher.terminal_proof_first(prior, outcome, expected_request=prior_request))
                                    prior.host_terminal(outcome)
                                binding = _invocation.set(prior)
                                try:
                                    await asyncio.to_thread(supervisor.run, prior_request, launch_spec=spec,
                                        launch_body=prior_body, final_prelaunch_validator=prior, on_terminal=prior_terminal)
                                    await asyncio.to_thread(settle, prior)
                                finally:
                                    _invocation.reset(binding)
                                await asyncio.to_thread(dispatcher.queue_finished, target, prior_owner)
                                self.assertEqual(org.db.execute('SELECT length(content_bytes) FROM workflow_seq_outputs '
                                    'WHERE task_id=?', (target,)).fetchone()[0], size)
                                target = org.db.execute('SELECT task_id FROM workflow_seq_visits WHERE run_id=? AND selected=1',
                                    (ids[0].run_id,)).fetchone()[0]
                        if history_visits > 1:
                            target = await self.failure_history(org, ids[0], history_visits, supervisor, spec, target)
                        owner = await asyncio.to_thread(dispatcher.queue_started, target)
                        visit = owner['invocation']
                        visit.final_prompt = lambda: spec
                        request = AdmissionRequest(org=org.slug, agent_id=visit.agent, invocation_kind='task',
                            logical_id=visit.draft_request_key, executor_profile='synthetic', on_started=visit.started)
                        visit.coding_request = request
                        if visit_fault:
                            visit.native_terminal_capture = dict(stale_positive=True)
                        native.running = dataclasses.replace(native.running, request_id=request.logical_id)

                        def visit_terminal(outcome: Any) -> None:
                            visit_before.append(snapshot())
                            if visit_inspect is not None:
                                visit_inspect('before', org, visit, outcome, snapshot, stack)
                            if visit_unsafe == 'missing':
                                outcome = dataclasses.replace(outcome, receipt=None)
                            elif visit_diagnostic_payload:
                                outcome = dataclasses.replace(outcome,
                                    receipt=dataclasses.replace(outcome.receipt, sample_gaps=(object(),)))
                            # Mirror the final orchestrator hook. The fallback
                            # permits this fixture to expose the missing row on
                            # unchanged base production, before this port exists.
                            proof_first = False
                            if hasattr(dispatcher, 'terminal_proof_first'):
                                proof_first = dispatcher.terminal_proof_first(visit, outcome, expected_request=request)
                            visit.host_terminal(outcome)
                            if not proof_first:
                                dispatcher.terminal(visit.task.id, visit.agent, visit.session_id,
                                    outcome, expected_request=request)
                            if visit_inspect is not None:
                                visit_inspect('after', org, visit, outcome, snapshot, stack)

                        def visit_body(_: Any) -> Any:
                            if visit_callback is not None:
                                callbacks.append(org.db.admit_task_completion_callback(task_id=visit.task.id,
                                    agent=visit.agent, session_id=visit.session_id, output_summary=visit_callback,
                                    confidence_score=85, coding_admission=org.workflow_authority.capture_admission()))
                            if visit_unsafe == 'active':
                                native.terminal_at = native.clock[0] + 10000.0
                            elif visit_unsafe == 'unreadable':
                                (native.cg/'cgroup.procs').write_text('unreadable-pid\n')
                            elif visit_unsafe == 'survivor':
                                from runtime.platform.process_census import ProcessObservation
                                native.processes[456] = ProcessObservation(456, 1, 456, '22', state='S')
                                (native.cg/'cgroup.procs').write_text('456\n')
                                (native.cg/'cgroup.events').write_text('populated 1\n')
                            return LaunchResult(success=True, duration_seconds=0)

                        from runtime.orchestrator.task_pause import _invocation
                        binding = _invocation.set(visit)
                        try:
                            with (patch('runtime.workflows.coding_dispatch.terminal_observation',
                                    side_effect=ValueError('synthetic visit encoding failure')) if visit_fault else nullcontext()):
                                if visit_producer:
                                    from runtime.orchestrator.executors import ExecutorResult
                                    # Fix enqueue metadata width without replacing the original request.
                                    stack.enter_context(patch('runtime.orchestrator.orchestrator.time',
                                        SimpleNamespace(monotonic=lambda: 0.0)))
                                    original_run = supervisor.run
                                    def producer_run(request: Any, **kwargs: Any) -> Any:
                                        native.running = dataclasses.replace(native.running, request_id=request.logical_id)
                                        hook = kwargs.pop('on_terminal')
                                        def observed_hook(outcome: Any) -> None:
                                            visit_before.append(snapshot())
                                            if visit_outcome == 'none':
                                                outcome = None
                                            elif visit_outcome == 'cleanup_error':
                                                outcome = dataclasses.replace(outcome, cleanup_error='synthetic cleanup')
                                            if visit_inspect is not None:
                                                replacement = visit_inspect('before', org, visit, outcome, snapshot, stack)
                                                if replacement is not None:
                                                    outcome = replacement
                                            try:
                                                hook(outcome)
                                            except BaseException as exc:
                                                hook_errors.append(exc)
                                                raise
                                            finally:
                                                if visit_inspect is not None:
                                                    visit_inspect('after', org, visit, outcome, snapshot, stack)
                                        return original_run(request, on_terminal=observed_hook, **kwargs)
                                    def execute(**kwargs: Any) -> Any:
                                        visit_body(kwargs['running'])
                                        return ExecutorResult(success=not visit_failure, duration_seconds=0,
                                            session_id=visit.session_id, returncode=-9 if visit_failure == 'killed' else
                                                1 if visit_failure == 'failed' else None,
                                            error='timed out' if visit_failure == 'timeout' else None)
                                    visit.prompt_reader = lambda: 'Synthetic proof regression'
                                    org.orchestrator._host_supervisor = supervisor
                                    org.sessions.set_active(visit.task.id, visit.agent, visit.session_id)
                                    with patch.object(supervisor, 'run', side_effect=producer_run):
                                        def build_spec(**kwargs: Any) -> Any:
                                            if visit_failure == 'prelaunch':
                                                raise RuntimeError('synthetic prelaunch failure')
                                            return spec
                                        if visit_failure == 'prelaunch':
                                            visit.unsettled = True  # Original uncertainty, no native launch.
                                        def produce(*args: Any, **kwargs: Any) -> Any:
                                            result = org.orchestrator._run_agent_launch_contained(
                                                task_id=visit.task.id, agent_name=visit.agent, workspace=Path(scratch),
                                                provider='synthetic', model_name=None, reasoning_effort=None,
                                                executor=SimpleNamespace(build_launch_spec=build_spec, run=execute),
                                                session_id=visit.session_id, full_prompt='Synthetic proof regression',
                                                timeout_seconds=30, on_started=visit.started, on_throttle_event=None,
                                                pre_launch_integrity_validator=lambda: None,
                                                recovery_launch_validator=lambda: None)
                                            return result, None
                                        try:
                                            if visit_failure:
                                                with patch.object(org.orchestrator, '_run_agent_impl', side_effect=produce):
                                                    await asyncio.to_thread(org.orchestrator._run_agent, visit.task.id,
                                                        visit.agent, 'Synthetic failed session', runtime_session_id=visit.session_id)
                                            else:
                                                await asyncio.to_thread(produce)
                                        except BaseException as exc:
                                            producer_errors.append(exc)
                                else:
                                    await asyncio.to_thread(supervisor.run, request, launch_spec=spec,
                                        launch_body=visit_body,
                                        final_prelaunch_validator=visit, on_terminal=visit_terminal)
                                try:
                                    await asyncio.to_thread(settle, visit)
                                except Exception as exc:
                                    if visit_inspect is None:
                                        raise
                                    visit_errors.append(exc)
                                if visit_sweep:
                                    from runtime.workflows.sequential_settlement import settle_closed_visits
                                    await settle_closed_visits(org, org.orchestrator._queue)
                                if visit_producer and visit_inspect is not None:
                                    followup = visit_inspect('settled', org, visit, None, snapshot, stack)
                                    if asyncio.iscoroutine(followup):
                                        await followup
                                visit_after = snapshot()
                        finally:
                            _invocation.reset(binding)
                        await asyncio.to_thread(dispatcher.queue_finished, visit.task.id, owner)
                        visit_evidence = [(r[0], json.loads(r[1])) for r in org.db.execute(
                            "SELECT kind,evidence_bytes FROM workflow_seq_evidence WHERE visit_id=?", (org.db.execute('SELECT id FROM workflow_seq_visits WHERE task_id=?', (visit.task.id,)).fetchone()[0],))]
                row = invocation.store.row_uncommitted(invocation.task.id)
                entries = row['journal']['entries']
                evidence = [json.loads(r[0]) for r in org.db.execute(
                    "SELECT evidence_bytes FROM workflow_seq_evidence WHERE kind='outer' AND visit_id IS NULL")]
                queued = list(org.orchestrator._queue._queue._queue)
                return SimpleNamespace(entries=entries, evidence=evidence, queued=queued, ids=ids,
                    outcome=outcome, hooks=hooks, bodies=bodies, visit_evidence=visit_evidence,
                    source_before=source_before[-1], source_after=source_after, source_errors=source_errors,
                    visit_errors=visit_errors, callbacks=callbacks, producer_errors=producer_errors, hook_errors=hook_errors,
                    visit_before=None if not visit_before else visit_before[-1], visit_after=visit_after,
                    observation=getattr(invocation, 'native_terminal_observation', None),
                    quiescent=invocation.move_reservation.quiescent,
                    cleanup_failed=invocation.move_reservation.cleanup_failed)

    async def test_proof_error_keeps_native_terminal_tail_and_original_error(self) -> None:
        import sqlite3
        from runtime.workflows.sequential_engine import SequentialRefusal
        cases = (('conflict', SequentialRefusal('synthetic identity conflict'), '', ''),
            ('database', sqlite3.OperationalError('synthetic busy database'), '', ''),
            ('base', BaseException('synthetic original base error'), '', ''),
            ('none', ValueError('synthetic unobserved proof error'), 'none', ''),
            ('cleanup', ValueError('synthetic proof error'), 'cleanup_error', ''),
            ('phase', ValueError('synthetic proof error'), '', 'phase'),
            ('root', ValueError('synthetic proof error'), '', 'root'))
        for name, original, outcome_kind, later in cases:
            with self.subTest(case=name):
                observed, counts = {}, {}
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        visit.native_terminal_capture = dict(stale_positive=True)
                        visit.native_terminal_observation = dict(stale_positive=True)
                        counts['proof'] = stack.enter_context(patch.object(org.workflow_sequential_dispatch,
                            'terminal_proof_first', side_effect=original))
                        counts['host'] = stack.enter_context(patch.object(visit, 'host_terminal', wraps=visit.host_terminal))
                        counts['terminal'] = stack.enter_context(patch.object(visit.move_reservation,
                            'terminal', wraps=visit.move_reservation.terminal))
                        counts['failed'] = stack.enter_context(patch.object(visit, 'failed_cleanup', wraps=visit.failed_cleanup))
                        counts['clear'] = stack.enter_context(patch.object(org.sessions,
                            'clear_if_active_session', wraps=org.sessions.clear_if_active_session))
                        from runtime.orchestrator.run_step import _root_worktree_batch
                        counts['root'] = stack.enter_context(patch('runtime.orchestrator.run_step._root_worktree_batch',
                            side_effect=RuntimeError('synthetic later root') if later == 'root' else _root_worktree_batch))
                        if later == 'phase':
                            stack.enter_context(patch.object(visit, 'phase', side_effect=RuntimeError('synthetic later phase')))
                    elif phase == 'after':
                        observed.update(capture=visit.native_terminal_capture, diagnostic=visit.native_terminal_observation,
                            tracker=org.sessions.get_active(visit.task.id, visit.agent),
                            entry=next(e for e in snapshot()['journal']['entries'] if e['id'] == visit.identity),
                            counts={key: value.call_count for key, value in counts.items()},
                            root_incomplete=counts['root'].call_args.kwargs['teardown_incomplete'])
                    else:
                        observed['failed_cleanup'] = visit.move_reservation.cleanup_failed
                result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
                    visit_outcome=outcome_kind, visit_inspect=inspect)
                self.assertEqual(observed['counts']['host'], 1, 'proof error must still take a fresh native observation')
                for key in ('proof', 'terminal', 'clear', 'root'):
                    self.assertEqual(observed['counts'][key], 1, key)
                self.assertIsNone(observed['tracker'])
                self.assertTrue(observed['root_incomplete'])
                for table in ('workflow_seq_evidence', 'workflow_seq_runs', 'workflow_seq_visits',
                        'task_results', 'workflow_seq_events', 'workflow_seq_inbox'):
                    self.assertEqual(result.visit_before[table], result.visit_after[table], table)
                self.assertEqual(observed['counts']['failed'], int(outcome_kind == 'cleanup_error'))
                if outcome_kind == 'none':
                    self.assertIsNone(observed['capture'])
                    self.assertIsNone(observed['diagnostic'])
                else:
                    self.assertEqual(observed['capture']['attempt'], 0)
                    self.assertNotIn('stale_positive', observed['diagnostic'])
                if later != 'phase':
                    self.assertEqual(observed['entry']['phase'], 'unknown' if outcome_kind else 'result_processing')
                self.assertEqual(len(result.hook_errors), 1)
                self.assertIs(result.hook_errors[0], original, 'later failures must not replace original proof error')
                self.assertEqual(result.producer_errors, [] if isinstance(original, Exception) else [original])
                self.assertTrue(observed['failed_cleanup'], 'the original proof failure remains a host cleanup failure')
                self.assertEqual(result.visit_evidence, [], 'failed terminal proof must never permit a positive outer proof')

    async def test_real_proof_conflict_keeps_first_row_and_blocks_outer(self) -> None:
        from runtime.platform.session_backend import TerminalReason
        from runtime.workflows.sequential_engine import SequentialRefusal
        observed = {}
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> Any:
            if phase == 'before':
                org.workflow_sequential_dispatch.terminal_proof_first(visit, outcome, expected_request=outcome.request)
                observed['first'] = snapshot()['workflow_seq_evidence']
                # A different repeat at the genuine hook must refuse and keep
                # the row written by the original invocation's actual receipt.
                return dataclasses.replace(outcome, terminal_reason=TerminalReason.FAILURE,
                    receipt=dataclasses.replace(outcome.receipt, terminal_reason=TerminalReason.FAILURE.value))
            if phase == 'after':
                observed['after'] = snapshot()['workflow_seq_evidence']
                observed['capture'] = visit.native_terminal_capture
                observed['tracker'] = org.sessions.get_active(visit.task.id, visit.agent)
            else:
                observed['failed'] = visit.move_reservation.cleanup_failed
        result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True, visit_inspect=inspect)
        self.assertEqual(len(result.hook_errors), 1)
        self.assertIsInstance(result.hook_errors[0], SequentialRefusal)
        self.assertEqual(result.hook_errors[0].code, 'sequential_carrier_identity_conflict')
        self.assertEqual(observed['first'], observed['after'])
        self.assertIsNotNone(observed['capture'], 'proof conflict must still refresh the receipt capture')
        self.assertEqual(observed['capture']['terminal_reason'], 'failure')
        self.assertIsNone(observed['tracker'])
        self.assertTrue(observed['failed'])
        self.assertEqual([kind for kind, _ in result.visit_evidence], ['terminal'])
        self.assertEqual(result.producer_errors, [])

    async def test_outer_repeat_after_business_terminal_is_quiet(self) -> None:
        for callback in (None, json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
                content_base64='eyJ4IjoxfQ==', findings=[]), sort_keys=True, separators=(',', ':'))):
            with self.subTest(state='held' if callback is None else 'finished'):
                observed, original_call = {}, []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        original = org.workflow_sequential_dispatch.outer_settled
                        def outer(owner: Any, **kwargs: Any) -> None:
                            original_call.append(kwargs)
                            original(owner, **kwargs)
                        stack.enter_context(patch.object(org.workflow_sequential_dispatch, 'outer_settled', side_effect=outer))
                    elif phase == 'settled':
                        before = snapshot()
                        # Repeat the exact original close/release evidence after
                        # the business transition; never synthesize a proof.
                        try:
                            org.workflow_sequential_dispatch.outer_settled(visit, **original_call[-1])
                        except Exception as exc:
                            observed['error'] = exc
                        observed.update(before=before, after=snapshot())
                result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
                    visit_inspect=inspect, visit_callback=callback)
                self.assertEqual(result.hook_errors, [])
                self.assertEqual(result.visit_errors, [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                run_columns = result.visit_after['columns']['workflow_seq_runs']
                self.assertEqual({dict(zip(run_columns, row, strict=True))['state']
                    for row in result.visit_after['workflow_seq_runs']}, {'held' if callback is None else 'finished'})
                self.assertIsNone(observed.get('error'), 'settlement repeat after Held/Finished owes no new proof')
                self.assertEqual(observed['before'], observed['after'])

    async def test_rolled_back_business_refusal_is_named_and_keeps_original_proofs(self) -> None:
        import logging
        from runtime.workflows.sequential_history import _ReadBudget, _require
        from runtime.workflows.authority import WorkflowAuthorityError
        for kind, cause in (('history', 'history_invalid'), ('budget', 'call_budget_exhausted'),
                ('deadline', 'call_deadline_exceeded'), ('authority', 'authority_unavailable'),
                ('journal', 'root_journal_exhausted'), ('native', 'native_obligation_unsettled'),
                ('capacity', 'history_allowance_exhausted')):
            with self.subTest(cause=cause):
                logs = []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase != 'before':
                        return
                    def refuse(conn: Any, **kwargs: Any) -> None:
                        # Real business writer must undo its DML before the
                        # typed cause can be contained at original settlement.
                        conn.execute('UPDATE workflow_seq_runs SET event_count=event_count+1 WHERE id='
                            '(SELECT run_id FROM workflow_seq_visits WHERE task_id=?)', (visit.task.id,))
                        if kind == 'history':
                            _require(False, 'digest_invalid')
                        elif kind == 'budget':
                            _ReadBudget().reserve(64 * 1048576 + 1)
                        elif kind == 'deadline':
                            _ReadBudget(deadline=0).check()
                        elif kind == 'journal':
                            from runtime.workflows import _read_exhaustion
                            budget = _ReadBudget()
                            with (getattr(_read_exhaustion, 'journal_charge', lambda _: nullcontext()))(budget):
                                budget.reserve(64 * 1048576 + 1)
                        elif kind == 'native':
                            _require(False, 'hold_unsettled')
                        elif kind == 'capacity':
                            from runtime.workflows.sequential_reducer import GenericStorageCapacityError
                            raise GenericStorageCapacityError(4095, 4094, 1)
                        else:
                            raise WorkflowAuthorityError('authority_pointer_not_ready')
                    stack.enter_context(patch.object(org.workflow_sequential_dispatch,
                        '_accept_generic_uncommitted', side_effect=refuse))
                    stack.enter_context(patch.object(logging.getLogger('happyranch.workflows.sequential_settlement'),
                        'warning', side_effect=lambda message, *args: logs.append(message % args)))
                result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True, visit_inspect=inspect, visit_sweep=True)
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'}, 'business refusal keeps both original proofs')
                self.assertEqual(result.visit_errors, [], 'rolled-back typed business refusal must not escape the original tail')
                self.assertEqual(result.hook_errors, [])
                self.assertTrue(any('proof_seam_refused' in line and 'cause=' + cause in line for line in logs), logs)
                self.assertTrue(any('sweep_failed' in line and 'cause=' + cause in line for line in logs), logs)
                self.assertTrue(all(line.endswith('journal_bytes=' + str(64 * 1048576 + 1 if kind == 'journal' else 0))
                    for line in logs), logs)
                for table in ('workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_inbox', 'task_results'):
                    self.assertEqual(result.visit_before[table], result.visit_after[table], table)
                columns = result.visit_after['columns']['workflow_seq_runs']
                for before, after in zip(result.visit_before['workflow_seq_runs'], result.visit_after['workflow_seq_runs'], strict=True):
                    before, after = dict(zip(columns, before, strict=True)), dict(zip(columns, after, strict=True))
                    self.assertEqual(before.pop('progress'), 'executing')
                    self.assertEqual(after.pop('progress'), 'result_pending_settlement')
                    self.assertEqual(before, after, 'business DML must have rolled back')
                self.assertEqual(result.visit_after['journal']['entries'], [])

    async def test_unclassified_and_postcommit_errors_still_escape(self) -> None:
        import sqlite3
        from runtime.workflows.sequential_engine import SequentialRefusal
        for original, postcommit in ((RuntimeError('secret-like-synthetic'), False),
                (ValueError('workflow_seq_digest_invalid'), False),
                (sqlite3.OperationalError('secret-like-synthetic'), False),
                (SequentialRefusal('synthetic delivery failure'), True)):
            with self.subTest(error=type(original).__name__, postcommit=postcommit):
                reports = []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase != 'before':
                        return
                    import logging
                    stack.enter_context(patch.object(logging.getLogger('happyranch.workflows.sequential_settlement'),
                        'warning', side_effect=lambda message, *args: reports.append(message % args)))
                    dispatcher = org.workflow_sequential_dispatch
                    if postcommit:
                        advance = dispatcher._advance_generic
                        def delivered(*args: Any, **kwargs: Any) -> Any:
                            advance(*args, **kwargs)
                            raise original
                        stack.enter_context(patch.object(dispatcher, '_advance_generic', side_effect=delivered))
                    else:
                        stack.enter_context(patch.object(dispatcher, '_accept_generic_uncommitted', side_effect=original))
                result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True, visit_inspect=inspect, visit_sweep=True)
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertEqual(result.visit_errors, [original], 'unexpected and post-commit failures must retain handling')
                if not postcommit:
                    self.assertTrue(any('cause=unclassified journal_bytes=0' in line for line in reports), reports)
                    self.assertTrue(all('secret-like' not in line and 'workflow_seq_digest_invalid' not in line for line in reports))
                count = result.visit_after['columns']['workflow_seq_runs'].index('event_count')
                self.assertEqual(result.visit_after['workflow_seq_runs'][0][count], 2 if postcommit else 1)

    async def test_refused_source_fence_rolls_back_without_publishing_controls(self) -> None:
        from runtime.workflows.sequential_history import _require
        observed, stops, siblings = {}, [], []
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                dispatcher = org.workflow_sequential_dispatch
                sibling = org.db.execute('SELECT task_id FROM workflow_seq_visits WHERE task_id!=?', (visit.task.id,)).fetchone()[0]
                owner = dispatcher.queue_started(sibling)
                self.assertIsNotNone(owner['invocation'])
                owner['invocation'].cancel_control = lambda: stops.append(sibling)
                siblings.append((sibling, owner))
                observed['control'] = owner['invocation'].cancel_control
                from runtime.workflows.sequential_mixed_cancel import _controls
                observed['controls'] = []
                def controls(*args: Any, **kwargs: Any) -> Any:
                    value = _controls(*args, **kwargs)
                    observed['controls'].extend(value[0])
                    return value
                stack.enter_context(patch('runtime.workflows.sequential_mixed_cancel._controls', side_effect=controls))
                org.db.execute("UPDATE tasks SET status='failed' WHERE id='TASK-terminal'")
                org.db._conn.commit()
                observed['before'] = snapshot()
                from runtime.workflows.sequential_control import validate_control_write
                def refuse(*args: Any, **kwargs: Any) -> None:
                    validate_control_write(*args, **kwargs)
                    # The pure @2 path validates each fence instead of taking
                    # the replaced whole-family target certificate. Refuse at
                    # the same post-DML boundary, never at its initial read.
                    fenced = org.db.execute("SELECT 1 FROM workflow_seq_runs WHERE progress='cancelling' "
                        "OR terminal_outcome='cancelled' LIMIT 1").fetchone()
                    if fenced is not None:
                        observed['inside'] = snapshot()
                        _require(False, 'digest_invalid')
                stack.enter_context(patch('runtime.workflows.sequential_control.validate_control_write',
                    side_effect=refuse))
            elif phase == 'settled':
                observed['after'] = snapshot()
                observed['cleanup_failed'] = visit.move_reservation.cleanup_failed
                observed['sibling_errors'] = []
                for sibling, owner in siblings:
                    try:
                        org.workflow_sequential_dispatch.queue_finished(sibling, owner)
                    except Exception as exc:
                        observed['sibling_errors'].append(exc)
        result = await self.scenario(workflow=True, batches=2, visit_fault=False, visit_producer=True, visit_inspect=inspect)
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'}, 'refused fence must retain both proofs')
        self.assertEqual(result.visit_errors, [])
        self.assertFalse(observed['cleanup_failed'])
        self.assertEqual(observed['sibling_errors'], [])
        self.assertEqual(stops, [], 'rollback must precede containment and no Stop may be published')
        self.assertTrue(any(item[2] is observed['control'] for item in observed['controls']),
            'the original prepared sibling control must actually reach fence discovery')
        for table in ('workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_inbox', 'task_results'):
            self.assertEqual(observed['before'][table], observed['after'][table], table)
        self.assertIn('inside', observed, 'the real fence must reach its post-DML validation')
        columns = observed['after']['columns']['workflow_seq_runs']
        self.assertEqual({dict(zip(columns, row, strict=True))['progress'] for row in observed['after']['workflow_seq_runs']},
            {'queued', 'result_pending_settlement'})
        self.assertEqual(len(observed['after']['workflow_seq_events']), 2, 'neither cancellation fence may commit')

    async def test_sweep_waits_for_source_fence_and_drains_already_fenced_run(self) -> None:
        import logging
        import time
        from runtime.workflows.sequential_history import _require
        for fenced in (False, True):
            with self.subTest(already_fenced=fenced):
                observed, messages = {}, []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        if fenced:
                            from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
                            capture = org.workflow_authority.capture_admission()
                            with org.workflow_authority.admission_writer(capture) as conn:
                                run, _, compiled = org.workflow_sequential_dispatch._entry(conn, visit.task.id)
                                native_cancel_fence_uncommitted(conn, org.db, org_slug=org.slug, run_id=run['id'],
                                    compiled=compiled, authority=org.workflow_authority, capture=capture,
                                    origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=True)
                        org.db.execute("UPDATE tasks SET status='failed' WHERE id='TASK-terminal'")
                        org.db._conn.commit()
                        observed['accept'] = stack.enter_context(patch.object(org.workflow_sequential_dispatch,
                            '_accept_generic_uncommitted', wraps=org.workflow_sequential_dispatch._accept_generic_uncommitted))
                        def refuse(*args: Any, **kwargs: Any) -> None:
                            _require(False, 'digest_invalid')
                        stack.enter_context(patch('runtime.workflows.sequential_control.native_cancel_fence_uncommitted',
                            side_effect=refuse))
                        logger = logging.getLogger('happyranch.workflows.sequential_settlement')
                        stack.enter_context(patch.object(logger, 'info', side_effect=lambda message, *args: messages.append(message % args)))
                        stack.enter_context(patch.object(logger, 'warning', side_effect=lambda message, *args: messages.append(message % args)))
                result = await self.scenario(workflow=True, batches=2, visit_fault=False, visit_producer=True,
                    visit_inspect=inspect, visit_sweep=not fenced)
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertEqual(result.visit_errors, [])
                self.assertEqual(observed['accept'].call_count, 0, 'a terminal source cannot enter acceptance')
                columns = result.visit_after['columns']['workflow_seq_runs']
                runs = [dict(zip(columns, row, strict=True)) for row in result.visit_after['workflow_seq_runs']]
                own = next(row for row in runs if row['id'] == result.ids[0].run_id)
                other = next(row for row in runs if row['id'] != own['id'])
                self.assertEqual((other['state'], other['progress']), ('running', 'queued'))
                if fenced:
                    self.assertEqual((own['state'], own['terminal_outcome']), ('finished', 'cancelled'),
                        'the same wake must drain the already-fenced run despite the source fence refusal')
                else:
                    self.assertEqual((own['state'], own['progress']), ('running', 'result_pending_settlement'))
                    self.assertTrue(any('waiting for source fence' in line for line in messages), messages)
                    self.assertFalse(any('sweep_failed' in line for line in messages), messages)

    async def source_failure_case(self, gap: str) -> None:
        callback = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64='eyJ4IjoxfQ==', findings=[]), sort_keys=True, separators=(',', ':'))
        observed = {}
        def fail_source(org: Any) -> None:
            org.db.update_task('TASK-terminal', status='failed')
        def fail_before_next_writer(org: Any, stack: Any) -> None:
            writer = org.workflow_sequential_dispatch._writer
            @contextmanager
            def guarded() -> Any:
                if not observed.get('failed'):
                    fail_source(org)
                    observed['failed'] = True
                with writer() as conn:
                    yield conn
            stack.enter_context(patch.object(org.workflow_sequential_dispatch, '_writer', side_effect=guarded))
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                observed['accept'] = stack.enter_context(patch.object(org.workflow_sequential_dispatch,
                    '_accept_generic_uncommitted', wraps=org.workflow_sequential_dispatch._accept_generic_uncommitted))
                if gap == 'before_terminal':
                    fail_before_next_writer(org, stack)
                elif gap == 'after_outer':
                    from runtime.workflows.sequential_proof import outer_proof
                    def fail_after_outer(*args: Any, **kwargs: Any) -> Any:
                        selected = outer_proof(*args, **kwargs)
                        observed['committed'] = snapshot()['workflow_seq_evidence']
                        fail_source(org)
                        return selected
                    stack.enter_context(patch('runtime.workflows.sequential_proof.outer_proof', side_effect=fail_after_outer))
            elif phase == 'after':
                observed['terminal'] = snapshot()['workflow_seq_evidence']
                if gap == 'between_proofs':
                    fail_before_next_writer(org, stack)
            elif phase == 'settled':
                observed['cleanup_failed'] = visit.move_reservation.cleanup_failed
        result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
            visit_callback=callback, visit_inspect=inspect)
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'}, gap + ' lost an original proof')
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(result.hook_errors, [])
        self.assertFalse(observed['cleanup_failed'])
        self.assertEqual(observed['accept'].call_count, 0, 'source loss must precede any acceptance')
        self.assertEqual(result.visit_before['task_results'], result.visit_after['task_results'])
        for table in ('workflow_seq_controls', 'workflow_seq_consumption_receipts',
                'workflow_seq_inbox_deliveries', 'workflow_seq_consumed_notifications'):
            self.assertEqual(result.visit_before[table], result.visit_after[table], table)
        columns = result.visit_after['columns']['workflow_seq_runs']
        run = dict(zip(columns, result.visit_after['workflow_seq_runs'][0], strict=True))
        self.assertEqual((run['state'], run['terminal_outcome']), ('finished', 'cancelled'))
        self.assertEqual(result.visit_after['journal']['entries'], [])
        self.assertTrue(set(observed['terminal']) <= set(result.visit_after['workflow_seq_evidence']))
        if gap == 'after_outer':
            self.assertEqual(observed['committed'], result.visit_after['workflow_seq_evidence'])

    async def test_source_failure_before_terminal_proof(self) -> None:
        await self.source_failure_case('before_terminal')

    async def test_source_failure_between_original_proofs(self) -> None:
        await self.source_failure_case('between_proofs')

    async def test_source_failure_after_outer_before_acceptance(self) -> None:
        await self.source_failure_case('after_outer')

    async def test_source_publication_retry_uses_kept_batch_once(self) -> None:
        from runtime.workflows.sequential_history import _require
        for batches in (1, 3):
            with self.subTest(batches=batches):
                observed = {}
                def before(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
                    def refuse(*args: Any, **kwargs: Any) -> None:
                        _require(False, 'digest_invalid')
                    observed['patch'] = patch('runtime.workflows.sequential_initiator._validate_write', side_effect=refuse)
                    stack.enter_context(observed['patch'])
                def after(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
                    # End only the temporary publication fault, keeping the
                    # original source invocation and all committed proof bytes.
                    observed['patch'].stop()
                    observed['kept'] = snapshot()
                    observed['queue_before'] = list(org.orchestrator._queue._queue._queue)
                    continuation = org.orchestrator._workflow_continuation
                    continuation.rediscover(queue=org.orchestrator._queue)
                    observed['once'] = snapshot()
                    observed['queue_once'] = list(org.orchestrator._queue._queue._queue)
                    continuation.rediscover(queue=org.orchestrator._queue)
                    observed['twice'] = snapshot()
                    observed['queue_twice'] = list(org.orchestrator._queue._queue._queue)
                result = await self.scenario(workflow=True, batches=batches, source_inspect=before, source_settled_inspect=after)
                self.assertEqual(result.source_errors, [])
                self.assertEqual(len(result.evidence), batches)
                self.assertTrue(all(row['positive'] for row in result.evidence))
                self.assertEqual(observed['queue_before'], [])
                self.assertEqual({row[1] for row in observed['queue_once']}, {item.visit_task_id for item in result.ids})
                self.assertEqual(len(observed['queue_once']), batches)
                self.assertEqual(observed['queue_once'], observed['queue_twice'])
                self.assertEqual(observed['kept'], observed['once'])
                self.assertEqual(observed['once'], observed['twice'])

    async def test_foreign_or_replaced_original_cannot_fill_proof_gap(self) -> None:
        from runtime.orchestrator.task_pause import _invocation, restore_pause_preparations
        for fault in ('replaced_session', 'foreign_invocation', 'restart_before_write'):
            with self.subTest(fault=fault):
                observed = {}
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        if fault == 'replaced_session':
                            org.db.update_task(visit.task.id, current_session_id='replacement-session')
                        elif fault == 'foreign_invocation':
                            task_id = org.db.execute('SELECT task_id FROM workflow_seq_visits WHERE task_id!=?', (visit.task.id,)).fetchone()[0]
                            owner = org.workflow_sequential_dispatch.queue_started(task_id)
                            observed.update(owner=owner, sibling=task_id, token=_invocation.set(owner['invocation']))
                        else:
                            # Reconstruct the native store's cold-boot state
                            # after losing the original in-memory owner. No
                            # live daemon, process or systemd restart occurs.
                            visit.store._live.pop(visit.identity)
                            restore_pause_preparations(org.orchestrator)
                    elif phase == 'after' and fault == 'foreign_invocation':
                        _invocation.reset(observed['token'])
                    elif phase == 'settled':
                        observed['before_retry'] = snapshot()['workflow_seq_evidence']
                        org.orchestrator._workflow_continuation.rediscover(queue=org.orchestrator._queue)
                        observed['after_retry'] = snapshot()['workflow_seq_evidence']
                        if fault == 'foreign_invocation':
                            org.workflow_sequential_dispatch.queue_finished(observed['sibling'], observed['owner'])
                result = await self.scenario(workflow=True, batches=2, visit_fault=False,
                    visit_producer=True, visit_inspect=inspect, visit_sweep=True)
                self.assertEqual(result.visit_evidence, [], 'only the live original may fill its proof gap')
                self.assertEqual(len(result.hook_errors), 0 if fault == 'replaced_session' else 1,
                    'a replaced session is a quiet refusal; a foreign live owner is an identity error')
                self.assertEqual(observed['before_retry'], observed['after_retry'])
                for table in ('task_results', 'workflow_seq_events', 'workflow_seq_inbox',
                        'workflow_seq_controls', 'workflow_seq_consumption_receipts'):
                    self.assertEqual(result.visit_before[table], result.visit_after[table], table)

    async def test_visit_outer_repeat_and_conflict_keep_first_bytes(self) -> None:
        from runtime.workflows.sequential_proof import outer_proof
        from runtime.workflows.sequential_engine import SequentialRefusal
        observed = {}
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase != 'before':
                return
            def repeat(dispatcher: Any, invocation: Any, native_entry: dict, tracker_clear: bool) -> Any:
                selected = outer_proof(dispatcher, invocation, native_entry, tracker_clear)
                observed['first'] = snapshot()
                self.assertEqual(outer_proof(dispatcher, invocation, native_entry, tracker_clear), selected)
                observed['repeat'] = snapshot()
                identity = invocation.identity
                try:
                    invocation.identity = 'another-original-identity'
                    with self.assertRaises(SequentialRefusal):
                        outer_proof(dispatcher, invocation, native_entry, tracker_clear)
                finally:
                    invocation.identity = identity
                observed['conflict'] = snapshot()
                return selected
            stack.enter_context(patch('runtime.workflows.sequential_proof.outer_proof', side_effect=repeat))
        result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True, visit_inspect=inspect)
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
        self.assertEqual(observed['first'], observed['repeat'])
        self.assertEqual(observed['first'], observed['conflict'])

    async def test_unencodable_field_with_actual_unsafe_receipt_has_no_proof(self) -> None:
        for unsafe in ('active', 'survivor', 'unreadable'):
            with self.subTest(unsafe=unsafe):
                with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
                    result = await self.scenario(workflow=True, unsafe=unsafe, diagnostic_payload=True)
                self.assertEqual([row['positive'] for row in result.evidence], [False])
                self.assertEqual(result.queued, [])
                with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
                    result = await self.scenario(workflow=True, visit_fault=False,
                        visit_unsafe=unsafe, visit_diagnostic_payload=True)
                self.assertEqual(result.visit_evidence, [])
                self.assertEqual(result.visit_before['workflow_seq_evidence'], result.visit_after['workflow_seq_evidence'])
                self.assertEqual(result.visit_after['journal']['entries'][0]['phase'], 'unknown')

    async def test_exhausted_shared_journal_keeps_proofs_then_retries(self) -> None:
        import asyncio
        from runtime.models import TaskRecord
        from runtime.infrastructure.task_pause_controls import PauseControlError
        from runtime.orchestrator.task_pause import TaskInvocation, release_live
        from runtime.workflows.sequential_history import _ReadBudget
        from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
        from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
        from runtime.workflows.sequential_settlement import settle_closed_visits
        try:
            from runtime.workflows.sequential_refusals import diagnostic
        except ModuleNotFoundError:
            diagnostic = None  # Unchanged-main proof comparison predates named causes.
        callback = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64='eyJ4IjoxfQ==', findings=[]), sort_keys=True, separators=(',', ':'))
        for route in ('replay', 'fence'):
            with self.subTest(route=route):
                observed: dict = dict(route=route)
                originals: list = []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> Any:
                    if phase == 'before':
                        run_id = org.db.execute('SELECT run_id FROM workflow_seq_visits WHERE task_id=?', (visit.task.id,)).fetchone()[0]
                        observed['visits'] = org.db.execute('SELECT visit_count FROM workflow_seq_runs WHERE id=?', (run_id,)).fetchone()[0]
                        observed['closed_failures'] = org.db.execute("SELECT count(*) FROM audit_log WHERE action='workflow_seq_native_launch_failure' AND json_extract(payload,'$.stage')='closed'").fetchone()[0]
                        for index in range(255):
                            task_id = ('TASK-journal-' + str(index)).ljust(256, '🌱')
                            org.db.insert_task(TaskRecord(id=task_id, assigned_agent='worker', team='retiring',
                                parent_task_id='TASK-terminal', brief='Synthetic shared original preparation'))
                            original = TaskInvocation(org.orchestrator, org.db.get_task(task_id), 'worker',
                                str(index).ljust(256, '🌱'))
                            try:
                                original.prepare()
                            except PauseControlError as exc:
                                self.assertEqual(exc.detail['code'], 'pause_control_unavailable')
                                org.orchestrator._team_moves.release_task(original)
                                observed['native_admission_limit'] = exc.detail['code']
                                break
                            originals.append(original)
                        journal = visit.store.row_uncommitted('TASK-terminal')
                        observed['journal_bytes'] = len(journal['admission_journal_json'].encode())
                        observed['entries'] = len(journal['journal']['entries'])
                        if route == 'fence':
                            org.db.update_task('TASK-terminal', status='failed')
                        observed['before'] = snapshot()
                        budgets: list = []
                        from runtime.infrastructure import task_pause_journal
                        read_journal = task_pause_journal.read_journal
                        acquisitions: dict = {}
                        charged_acquisitions: dict = {}
                        from runtime.workflows import _read_exhaustion
                        journal_charge = _read_exhaustion.journal_charge
                        reserve = _ReadBudget.reserve
                        charging: dict = {}
                        refusing: set = set()
                        @contextmanager
                        def observed_charge(budget: Any) -> Any:
                            key = id(budget)
                            before = charged_acquisitions.get(key, 0)
                            charging[key] = charging.get(key, 0) + 1
                            try:
                                with journal_charge(budget) as result:
                                    yield result
                            finally:
                                charging[key] -= 1
                                if not charging[key] and charged_acquisitions.get(key, 0) > before:
                                    acquisitions[key] = acquisitions.get(key, 0) + 1
                        def observed_reserve(budget: Any, size: int) -> Any:
                            key = id(budget)
                            try:
                                result = reserve(budget, size)
                            except Exception as exc:
                                cause = exc.__cause__
                                if not isinstance(cause, _read_exhaustion.ReadExhaustion) or cause.dimension != 'bytes':
                                    raise
                                refusing.add(key)
                                if charging.get(key):
                                    charged_acquisitions[key] = charged_acquisitions.get(key, 0) + size
                                raise
                            else:
                                if charging.get(key):
                                    charged_acquisitions[key] = charged_acquisitions.get(key, 0) + size
                                return result
                        stack.enter_context(patch.object(_read_exhaustion, 'journal_charge', side_effect=observed_charge))
                        stack.enter_context(patch.object(_ReadBudget, 'reserve', observed_reserve))
                        def observed_journal(conn: Any, root_id: str, budget: Any = None) -> Any:
                            scope = task_pause_journal._scope(conn, budget)
                            self.assertIsNotNone(scope)
                            meter = scope.meter
                            if meter not in budgets:
                                budgets.append(meter)
                            return read_journal(conn, root_id, budget)
                        def meter(*args: Any, **kwargs: Any) -> Any:
                            result = _ReadBudget(*args, **kwargs)
                            budgets.append(result)
                            return result
                        try:
                            with patch.object(task_pause_journal, 'read_journal', side_effect=observed_journal):
                                if route == 'fence':
                                    with patch('runtime.workflows.sequential_mixed_cancel._ReadBudget', side_effect=meter):
                                        fence_terminal_source(org, 'TASK-terminal')
                                else:
                                    with org.db.coherent_read_view() as conn:
                                        with patch('runtime.workflows.sequential_run_validation._ReadBudget', side_effect=meter):
                                            validate_selected_run_uncommitted(conn, org_slug=org.slug, run_id=run_id, scope='evidence')
                        except Exception as exc:
                            cause = diagnostic(exc) if diagnostic is not None else None
                            if diagnostic is not None:
                                self.assertIsNotNone(cause)
                            observed['cause'] = cause.cause.value if cause is not None else 'baseline_unlabelled'
                            observed['journal_charge'] = cause.journal_bytes if cause is not None else 0
                            if getattr(exc.__cause__, 'allowance', None) is not None and exc.__cause__.allowance not in budgets:
                                budgets.append(exc.__cause__.allowance)
                        else:
                            self.fail(route + ' must genuinely exhaust the unchanged meter')
                        observed['meters'] = [dict(bytes=b.consumed, rows=b.accepted_rows, work=b.traversed,
                            sql_steps=b.sql_steps, journal_bytes=getattr(b, '_journal_bytes', 0),
                            native_absence_journal_reads=acquisitions.get(id(b), 0),
                            native_absence_journal_charge=charged_acquisitions.get(id(b), 0)) for b in budgets if id(b) in refusing]
                        self.assertEqual(snapshot(), observed['before'], route + ' independent refusal must roll back everything')
                    elif phase == 'settled':
                        settled = snapshot()
                        self.assertEqual({row[0] for row in org.db.execute('SELECT kind FROM workflow_seq_evidence WHERE visit_id=(SELECT id FROM workflow_seq_visits WHERE task_id=?)', (visit.task.id,))}, {'terminal', 'outer'})
                        for table in ('workflow_seq_visits', 'task_results', 'workflow_seq_events', 'workflow_seq_inbox', 'workflow_seq_controls'):
                            self.assertEqual(settled[table], observed['before'][table], table)
                        columns = settled['columns']['workflow_seq_runs']
                        expected_runs = [dict(zip(columns, row)) for row in observed['before']['workflow_seq_runs']]
                        for row in expected_runs:
                            row['progress'] = 'result_pending_settlement'
                        self.assertEqual([dict(zip(columns, row)) for row in settled['workflow_seq_runs']], expected_runs)
                        self.assertEqual(settled['journal']['entries'], [entry for entry in observed['before']['journal']['entries'] if entry['id'] != visit.identity])
                        proof_rows = [tuple(row) for row in org.db.execute('SELECT * FROM workflow_seq_evidence WHERE visit_id=(SELECT id FROM workflow_seq_visits WHERE task_id=?) ORDER BY kind', (visit.task.id,))]
                        self.assertEqual(settled['workflow_seq_evidence'], sorted(
                            observed['before']['workflow_seq_evidence'] + proof_rows, key=lambda row: row[0]))
                        columns = settled['columns']['tasks']
                        expected_tasks = [dict(zip(columns, row)) for row in observed['before']['tasks']]
                        actual_tasks = [dict(zip(columns, row)) for row in settled['tasks']]
                        actual = next(row for row in actual_tasks if row['id'] == visit.task.id)
                        self.assertIsNotNone(actual['completed_at'])
                        self.assertEqual(actual['completed_at'], actual['updated_at'])
                        for row in expected_tasks:
                            if row['id'] == visit.task.id:
                                row.update(status='completed', block_kind=None, completed_at=actual['completed_at'],
                                    updated_at=actual['updated_at'])
                        self.assertEqual(actual_tasks, expected_tasks)
                        self.assertFalse(visit.move_reservation.cleanup_failed)
                        async def retry() -> None:
                            for original in originals:
                                await asyncio.to_thread(release_live, original)
                            observed['after_original_closes_bytes'] = len(visit.store.row_uncommitted('TASK-terminal')['admission_journal_json'].encode())
                            await asyncio.to_thread(org.orchestrator._workflow_continuation.rediscover, queue=org.orchestrator._queue)
                            await settle_closed_visits(org, org.orchestrator._queue)
                            first = snapshot()
                            await settle_closed_visits(org, org.orchestrator._queue)
                            self.assertEqual(snapshot(), first, 'retry must settle exactly once')
                            self.assertEqual([tuple(row) for row in org.db.execute('SELECT * FROM workflow_seq_evidence WHERE visit_id=(SELECT id FROM workflow_seq_visits WHERE task_id=?) ORDER BY kind', (visit.task.id,))], proof_rows)
                            run = org.db.execute('SELECT state,terminal_outcome FROM workflow_seq_runs').fetchone()
                            if run[0] != 'finished':
                                print('retry_unfinished ' + json.dumps(dict(observed={k:v for k,v in observed.items() if k != 'before'}, logs=logs.output), sort_keys=True), flush=True)
                            self.assertEqual(tuple(run), ('finished', 'cancelled' if route == 'fence' else 'completed'))
                            observed['retry'] = list(run)
                            del observed['before']
                            print('shared_history_exhaustion ' + json.dumps(observed, sort_keys=True), flush=True)
                        return retry()
                with self.assertLogs('happyranch.workflows.sequential_settlement', level='WARNING') as logs:
                    result = await self.scenario(workflow=True, history_visits=4, document_history=True, visit_fault=False,
                        visit_producer=True, visit_callback=callback, visit_inspect=inspect)
                self.assertEqual(result.visit_errors, [])
                self.assertEqual(result.producer_errors, [])
                self.assertTrue(any('cause=' + observed['cause'] in line for line in logs.output), logs.output)
                self.assertEqual(observed['cause'], 'root_journal_exhausted')
                self.assertGreater(observed['journal_charge'], 0)
                self.assertEqual(observed['journal_charge'], sum(m['native_absence_journal_charge'] for m in observed['meters']))

    async def test_proof_cost_ignores_admitted_siblings_and_native_journal(self) -> None:
        from runtime.models import TaskRecord
        from runtime.orchestrator.task_pause import TaskInvocation, release_live
        from runtime.workflows.sequential_proof import terminal_proof, outer_proof
        callback = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64='eyJ4IjoxfQ==', findings=[]), sort_keys=True, separators=(',', ':'))
        measured_groups = []
        for padding, cases in ((0, ((1, 0, 1), (3, 255, 1), (1, 0, 8), (3, 0, 1), (1, 255, 1))),
                               (100, ((1, 0, 1), (200, 0, 1), (1, 255, 1), (1, 0, 22)))):
            measured = []
            for batches, count, visits in cases:
                observed, obligations = dict(visits=visits, batches=batches, result_padding=padding), []
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        result_id = org.db.execute('SELECT id FROM task_results WHERE task_id=?',
                            (visit.task.id,)).fetchone()[0]
                        observed['result_id_digits'] = len(str(result_id))
                        observed['admitted_siblings'] = org.db.execute("SELECT count(*) FROM workflow_seq_runs "
                            "WHERE source_task_id='TASK-terminal' AND state IN ('running','held')").fetchone()[0]
                        self.assertEqual(observed['admitted_siblings'], batches)
                        for index in range(count):
                            task_id = ('TASK-obligation-' + str(index) + '-').ljust(256, 'x')
                            org.db.insert_task(TaskRecord(id=task_id, assigned_agent='worker', team='retiring',
                                parent_task_id='TASK-terminal', brief='Synthetic original preparation'))
                            original = TaskInvocation(org.orchestrator, org.db.get_task(task_id), 'worker', str(index).ljust(256, 's'))
                            original.prepare()
                            obligations.append(original)
                        observed['journal_bytes'] = len(visit.store.row_uncommitted('TASK-terminal')['admission_journal_json'].encode())
                        observed['journal_entries'] = len(visit.store.row_uncommitted('TASK-terminal')['journal']['entries'])
                        def observe(name: str, writer: Any, *args: Any, **kwargs: Any) -> Any:
                            counts = [0, 0]
                            def trace(sql: str) -> None:
                                counts[0] += 1
                                counts[1] += len(sql.encode('utf8'))
                            with org.db.observe_trace(trace):
                                result = writer(*args, **kwargs)
                            observed[name] = counts
                            return result
                        stack.enter_context(patch('runtime.workflows.sequential_proof.terminal_proof',
                            side_effect=lambda *a, **kw: observe('terminal', terminal_proof, *a, **kw)))
                        stack.enter_context(patch('runtime.workflows.sequential_proof.outer_proof',
                            side_effect=lambda *a, **kw: observe('outer', outer_proof, *a, **kw)))
                    elif phase == 'settled':
                        observed['evidence_bytes'] = org.db.execute('SELECT SUM(length(CAST(evidence_bytes AS BLOB))) '
                            'FROM workflow_seq_evidence WHERE visit_id=(SELECT id FROM workflow_seq_visits WHERE task_id=?)',
                            (visit.task.id,)).fetchone()[0]
                        for original in obligations:
                            release_live(original)
                def fixed_result_width(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
                    if not padding:
                        return
                    # Allocate unrelated ordinary results through their real writer.
                    # Hold callback INTEGER width fixed (102 vs125), independently
                    # of genuine workflow retry history. No workflow history,
                    # proof, allocator or admission gate is substituted.
                    task_id = 'TASK-result-width'
                    org.db.insert_task(TaskRecord(id=task_id, assigned_agent='worker', team='retiring',
                        status='completed', brief='Synthetic unrelated result width'))
                    for index in range(padding):
                        org.db.insert_task_result(task_id=task_id, agent='worker',
                            session_id='result-width-' + str(index), output_summary='Synthetic ordinary result',
                            confidence_score=85)
                result = await self.scenario(workflow=True, batches=batches, visit_fault=False,
                    visit_producer=True, visit_callback=callback, visit_inspect=inspect, history_visits=visits,
                    source_settled_inspect=fixed_result_width)
                self.assertEqual(result.visit_errors, [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                measured.append(observed)
                # Check each sample immediately so a real cost regression is
                # attributed before constructing the next independent dimension.
                for key in ('terminal', 'outer', 'evidence_bytes'):
                    self.assertEqual(measured[0][key], observed[key],
                        key + ' must not grow with prior visits/history/journal')
            print('proof_cost_admitted ' + json.dumps(measured, sort_keys=True), flush=True)
            measured_groups.append((padding, measured))
        for padding, measured in measured_groups:
            self.assertEqual(measured[0]['journal_entries'], 1)
            self.assertEqual(measured[1]['journal_entries'], 1 if padding else 256)
            if padding:
                self.assertEqual([sample['result_id_digits'] for sample in measured], [3] * len(measured))
            for key in ('terminal', 'outer', 'evidence_bytes'):
                for sample in measured[1:]:
                    self.assertEqual(measured[0][key], sample[key], key + ' must not grow with prior visits/history/journal')

    async def test_history_allowance_cannot_gate_original_proofs(self) -> None:
        from scripts.workflow_history_allowance_cases import _meter
        from runtime.workflows.sequential_proof import terminal_proof, outer_proof
        callback = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64='eyJ4IjoxfQ==', findings=[]), sort_keys=True, separators=(',', ':'))
        calls = []
        def proof(name: str, writer: Any, *args: Any, **kwargs: Any) -> Any:
            with _meter(1), patch('runtime.workflows.sequential_history_allowance.require_room',
                    side_effect=AssertionError('original proof consulted history allowance')):
                result = writer(*args, **kwargs)
            calls.append(name)
            return result
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                stack.enter_context(patch('runtime.workflows.sequential_proof.terminal_proof',
                    side_effect=lambda *a, **kw: proof('terminal', terminal_proof, *a, **kw)))
                stack.enter_context(patch('runtime.workflows.sequential_proof.outer_proof',
                    side_effect=lambda *a, **kw: proof('outer', outer_proof, *a, **kw)))
        result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
            visit_callback=callback, visit_inspect=inspect)
        self.assertEqual(calls, ['terminal', 'outer'])
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
        self.assertEqual(result.hook_errors, [])
        self.assertEqual(result.producer_errors, [])
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(result.callbacks, [True])
        columns = result.visit_after['columns']['workflow_seq_runs']
        run = dict(zip(columns, result.visit_after['workflow_seq_runs'][0], strict=True))
        self.assertEqual((run['state'], run['terminal_outcome']), ('finished', 'completed'))

    async def test_refusal_diagnostics_preserve_handling_and_detail(self) -> None:
        """Actual original tail + sweep + ASGI detail, with safe temporary diagnostics."""
        import asyncio
        import logging
        import os
        from contextlib import asynccontextmanager
        from runtime.workflows.sequential_refusals import HistoryRefusal
        original_fixture = fixture
        clients = {}

        @asynccontextmanager
        async def observed_fixture(*args: Any, **kwargs: Any) -> Any:
            async with original_fixture(*args, **kwargs) as (org, client):
                clients[id(org)] = client
                yield org, client

        for kind, expected in (('history', 'history_invalid'), ('work_meter', 'call_budget_exhausted'),
                               ('unlisted', 'unclassified')):
            with self.subTest(kind=kind):
                private = 'synthetic-private-proof-seam-token'
                error = (HistoryRefusal('digest_invalid') if kind == 'history' else
                    HistoryRefusal('read_work_exhausted') if kind == 'work_meter' else ValueError(private))
                error.__cause__ = RuntimeError(private)
                observed, logs = {}, []

                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> Any:
                    if phase == 'before':
                        observed['before'] = snapshot()
                        observed['fault'] = patch.object(org.workflow_sequential_dispatch,
                            '_accept_generic_uncommitted', side_effect=error)
                        observed['fault'].start()
                        stack.callback(observed['fault'].stop)
                        stack.enter_context(patch.object(logging.getLogger('happyranch.workflows.sequential_settlement'),
                            'warning', side_effect=lambda message, *args: logs.append(message % args)))
                    elif phase == 'settled':
                        async def detail() -> None:
                            client = clients[id(org)]
                            run_id = org.db.execute('SELECT run_id FROM workflow_seq_visits WHERE task_id=?',
                                (visit.task.id,)).fetchone()[0]
                            response = await client.get('/api/v1/orgs/alpha' + '/workflows/sequential/views/v2/runs/' + run_id)
                            self.assertEqual(response.status_code, 200, response.text)
                            body = response.json()
                            self.assertEqual(body['latest_refusal'], {'cause': expected, 'journal_bytes': 0})
                            self.assertNotIn(private, response.text)
                            observed['refused'] = snapshot()
                            if kind == 'history' and os.environ.get('WORKFLOW_REFUSAL_BROWSER_FIXTURE'):
                                task = await client.get('/api/v1/orgs/alpha' + '/tasks/TASK-terminal')
                                Path(os.environ['WORKFLOW_REFUSAL_BROWSER_FIXTURE']).write_text(json.dumps(
                                    dict(refusal_run=body, refusal_task=task.json(), agents=[],
                                        saved=dict(original=dict(generation=1, snapshot={}))), sort_keys=True))
                            observed['fault'].stop()
                            import time
                            from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
                            from runtime.workflows.sequential_definition import compile_generic_definition
                            run = org.db.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (run_id,)).fetchone()
                            pin = org.db.execute('SELECT definition_bytes,source_digest FROM workflow_seq_definitions '
                                'WHERE id=?', (run['definition_id'],)).fetchone()
                            compiled = compile_generic_definition(pin[0], source_digest=pin[1])
                            capture = org.workflow_authority.capture_admission()
                            with org.workflow_authority.admission_writer(capture) as writer:
                                native_cancel_fence_uncommitted(writer, org.db, org_slug=org.slug, run_id=run_id,
                                    compiled=compiled, authority=org.workflow_authority, capture=capture,
                                    origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=False)
                            response = await client.get('/api/v1/orgs/alpha' + '/workflows/sequential/views/v2/runs/' + run_id)
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertIsNone(response.json()['latest_refusal'], 'a real cancellation supersedes the old refusal')
                        return detail()
                with patch('scripts.test_thread_startup_release.fixture', observed_fixture):
                    result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
                        visit_inspect=inspect, visit_sweep=True)
                self.assertEqual(result.visit_errors, [error] if kind == 'unlisted' else [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertTrue(any('proof_seam_refused cause=' + expected in line for line in logs), logs)
                self.assertTrue(any('sweep_failed' in line and 'cause=' + expected in line for line in logs), logs)
                self.assertNotIn(private, '\\n'.join(logs))
                self.assertNotIn(type(error).__name__, '\\n'.join(logs))
                # Proof-first projections are allowed; the refused business step changes nothing else.
                for table in ('workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_inbox', 'task_results'):
                    self.assertEqual(observed['before'][table], observed['refused'][table], table)

    async def test_state_change_refusals_are_not_damaged_history(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        from runtime.workflows.sequential_refusals import diagnostic, rollback_refusals
        cases = ('sequential_repository_observation_changed', 'sequential_repository_selection_changed',
            'sequential_repository_hold_conflict', 'sequential_queue_unavailable',
            'sequential_result_conflict', 'sequential_operation_conflict',
            'sequential_carrier_storage_unavailable', 'future_unknown_refusal')
        with tempfile.TemporaryDirectory() as scratch:
            async with fixture(Path(scratch)/'org') as (org, _):
                for code in cases:
                    with self.subTest(code=code):
                        error = SequentialRefusal(code)
                        self.assertIsNone(diagnostic(error), 'state movement is not evidence of damaged history')
                        with self.assertRaises(SequentialRefusal) as caught:
                            with rollback_refusals(org.db, org.db.coherent_read_view()):
                                raise error
                        self.assertIs(caught.exception, error, 'unclassified codes must escape, without containment')
                        self.assertFalse(org.db._conn.in_transaction)

    async def test_finished_cancel_contains_other_fenced_run_drain_refusal(self) -> None:
        import time
        from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
        from runtime.workflows.sequential_engine import _engine_rows
        from runtime.workflows.sequential_history import _require
        observed, siblings, stops = {}, [], []
        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                dispatcher = org.workflow_sequential_dispatch
                observed['queued'] = list(org.orchestrator._queue._queue._queue)
                sibling = org.db.execute('SELECT task_id FROM workflow_seq_visits WHERE task_id!=?', (visit.task.id,)).fetchone()[0]
                owner = dispatcher.queue_started(sibling)
                owner['invocation'].cancel_control = lambda: stops.append(sibling)
                siblings.append((sibling, owner))
                capture = org.workflow_authority.capture_admission()
                with org.workflow_authority.admission_writer(capture) as conn:
                    for task_id in (visit.task.id, sibling):
                        run, _, compiled = dispatcher._entry(conn, task_id)
                        native_cancel_fence_uncommitted(conn, org.db, org_slug=org.slug, run_id=run['id'],
                            compiled=compiled, authority=org.workflow_authority, capture=capture,
                            origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=True)
                def refuse_other(*args: Any, **kwargs: Any) -> Any:
                    rows = _engine_rows(*args, **kwargs)
                    if args[1] == 'workflow_seq_runs' and rows:
                        observed['inside'] = snapshot()
                        observed['other_ids'] = [row['id'] for row in rows]
                        _require(False, 'digest_invalid')
                    return rows
                stack.enter_context(patch('runtime.workflows.sequential_cancellation_tail._engine_rows', side_effect=refuse_other))
            elif phase == 'settled':
                observed['cleanup_failed'] = visit.move_reservation.cleanup_failed
                for task_id, owner in siblings:
                    org.workflow_sequential_dispatch.queue_finished(task_id, owner)
        result = await self.scenario(workflow=True, batches=2, visit_fault=False, visit_producer=True, visit_inspect=inspect)
        self.assertEqual(result.visit_errors, [], 'another fenced run must not fail this original cleanup after finish committed')
        self.assertFalse(observed['cleanup_failed'])
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
        columns = result.visit_after['columns']['workflow_seq_runs']
        runs = {row[columns.index('id')]: dict(zip(columns, row, strict=True)) for row in result.visit_after['workflow_seq_runs']}
        self.assertEqual((runs[result.ids[0].run_id]['state'], runs[result.ids[0].run_id]['terminal_outcome']), ('finished', 'cancelled'))
        self.assertEqual((runs[result.ids[1].run_id]['state'], runs[result.ids[1].run_id]['progress']), ('running', 'cancelling'))
        self.assertEqual(observed['other_ids'], [result.ids[1].run_id])
        self.assertEqual(observed['inside']['workflow_seq_evidence'], result.visit_after['workflow_seq_evidence'])
        self.assertEqual(stops, [])
        self.assertEqual(result.queued, observed['queued'], 'refused drain must publish no new queue item')

    async def test_cancellation_tail_commits_each_run_before_later_refusal(self) -> None:
        import time
        from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
        from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
        from runtime.workflows.sequential_engine import _engine_rows
        from runtime.workflows.sequential_history import _ReadBudget, _sql_budgets
        from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
        from runtime.workflows.sequential_refusals import HistoryRefusal
        observed: dict = {'draining': False, 'meters': []}

        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                capture = org.workflow_authority.capture_admission()
                with org.workflow_authority.admission_writer(capture) as conn:
                    for (task_id,) in conn.execute('SELECT task_id FROM workflow_seq_visits').fetchall():
                        run, _, compiled = org.workflow_sequential_dispatch._entry(conn, task_id)
                        native_cancel_fence_uncommitted(conn, org.db, org_slug=org.slug, run_id=run['id'],
                            compiled=compiled, authority=org.workflow_authority, capture=capture,
                            origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=True)
                        if task_id == visit.task.id:
                            observed['ready'] = run['id']
                def defer_finish(*args: Any, **kwargs: Any) -> Any:
                    if not observed['draining']:
                        raise HistoryRefusal('digest_invalid')
                    return finish_cancel_and_wake_uncommitted(*args, **kwargs)
                stack.enter_context(patch('runtime.workflows.sequential_initiator.finish_cancel_and_wake_uncommitted',
                                         side_effect=defer_finish))
            elif phase == 'settled':
                observed['draining'] = True
                observed['before'] = snapshot()
                observed['queue'] = list(org.orchestrator._queue._queue._queue)
                self.assertEqual({row['kind'] for row in _engine_rows(org.db._conn, 'workflow_seq_evidence',
                    _ReadBudget(),
                    'run_id=? AND visit_id IS NOT NULL', (observed['ready'],))}, {'terminal', 'outer'})
                def later_refusal(conn: Any, table: str, budget: Any, where: str, args: tuple, **kwargs: Any) -> Any:
                    rows = _engine_rows(conn, table, budget, where, args, **kwargs)
                    if table == 'workflow_seq_runs' and where == 'id=?':
                        self.assertTrue(org.db._lock._is_owned() and conn.in_transaction)
                        self.assertEqual([meter for connection, meter in _sql_budgets.get() if connection is conn], [budget])
                        observed['meters'].append(budget)
                        if args != (observed['ready'],):
                            observed['later'] = args[0]
                            raise HistoryRefusal('digest_invalid')
                    if table == 'workflow_seq_runs' and 'source_task_id=' in where:
                        # Deterministic refusal order; all rows still come from the real indexed query.
                        rows.sort(key=lambda row: (row['id'] != observed['ready'], row['id']))
                    return rows
                with patch('runtime.workflows.sequential_cancellation_tail._engine_rows', side_effect=later_refusal):
                    with self.assertRaisesRegex(HistoryRefusal, '^workflow_seq_digest_invalid$'):
                        drain_source_cancellations(org, 'TASK-terminal')
                observed['after'] = snapshot()
                self.assertEqual(list(org.orchestrator._queue._queue._queue), observed['queue'])

        result = await self.scenario(workflow=True, batches=2, visit_fault=False,
                                     visit_producer=True, visit_inspect=inspect)
        self.assertEqual(result.visit_errors, [])
        before, after = observed['before'], observed['after']
        columns = after['columns']['workflow_seq_runs']
        runs = {row[columns.index('id')]: dict(zip(columns, row, strict=True)) for row in after['workflow_seq_runs']}
        self.assertEqual((runs[observed['ready']]['state'], runs[observed['ready']]['terminal_outcome']), ('finished', 'cancelled'))
        self.assertEqual((runs[observed['later']]['state'], runs[observed['later']]['progress']), ('running', 'cancelling'))
        self.assertEqual([row for row in before['workflow_seq_runs'] if row[columns.index('id')] == observed['later']],
                         [row for row in after['workflow_seq_runs'] if row[columns.index('id')] == observed['later']])
        for table in ('workflow_seq_evidence', 'task_results', 'workflow_seq_controls',
                      'workflow_seq_consumption_receipts', 'workflow_seq_inbox_deliveries', 'workflow_seq_consumed_notifications'):
            self.assertEqual(before[table], after[table], table)
        for table in ('workflow_seq_events', 'workflow_seq_inbox'):
            self.assertEqual(len(after[table]), len(before[table]) + 1, table)
            self.assertTrue(set(before[table]) <= set(after[table]), table)
            row = next(row for row in after[table] if row not in before[table])
            self.assertEqual(row[after['columns'][table].index('run_id')], observed['ready'], table)
        self.assertEqual(len(observed['meters']), 2)
        self.assertIsNot(observed['meters'][0], observed['meters'][1])
        self.assertLess(observed['meters'][0].deadline, observed['meters'][1].deadline)

    async def test_pause_release_keeps_refused_source_fence_pending(self) -> None:
        import asyncio
        import time
        from runtime.orchestrator.task_pause import _discover_root_pause_work, eligible
        from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
        from runtime.workflows.sequential_refusals import HistoryRefusal, RolledBackRefusal, rollback_refusals
        observed = {}
        def before(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
            dispatcher = org.workflow_sequential_dispatch
            capture = org.workflow_authority.capture_admission()
            with org.workflow_authority.admission_writer(capture) as conn:
                for (task_id,) in conn.execute('SELECT task_id FROM workflow_seq_visits').fetchall():
                    run, _, compiled = dispatcher._entry(conn, task_id)
                    native_cancel_fence_uncommitted(conn, org.db, org_slug=org.slug, run_id=run['id'],
                        compiled=compiled, authority=org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=False)
        def after(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
            store = invocation.store
            source = org.db.get_task(invocation.task.id)
            self.assertTrue(eligible(org.orchestrator, source), 'the finished run must leave actual source publication work')
            self.assertTrue(store.control(source.id, held=True, expected_generation=0, actor='founder', sessions=org.sessions))
            self.assertTrue(store.control(source.id, held=False, expected_generation=1, actor='founder', sessions=org.sessions))
            def certified(*args: Any, **kwargs: Any) -> None:
                with rollback_refusals(org.db, org.db.coherent_read_view()):
                    raise HistoryRefusal('digest_invalid')
            with patch('runtime.workflows.sequential_mixed_cancel.fence_terminal_source', side_effect=certified):
                try:
                    _discover_root_pause_work(org, org.orchestrator._queue, source.id, 2, asyncio.get_running_loop())
                except Exception as exc:
                    observed['error'] = exc
            observed['pending'] = org.db.execute('SELECT release_pending_generation FROM task_pause_controls WHERE root_task_id=?',
                (source.id,)).fetchone()[0]
        result = await self.scenario(workflow=True, source_inspect=before, source_settled_inspect=after)
        self.assertEqual(result.source_errors, [])
        self.assertEqual(observed['pending'], 2, 'a refused fence is unfinished release work')
        self.assertIsInstance(observed['error'], RolledBackRefusal)
        self.assertEqual(observed['error'].diagnostic.cause.value, 'history_invalid')

    async def test_failed_timeout_and_killed_results_keep_proofs_before_definition_read(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        for failure in ('failed', 'timeout', 'killed'):
            with self.subTest(result=failure):
                reads, observed = [], {}
                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'after':
                        observed['reason'] = outcome.terminal_reason.value
                        def unavailable(*args: Any, **kwargs: Any) -> None:
                            reads.append({row[0] for row in org.db.execute(
                                'SELECT kind FROM workflow_seq_evidence WHERE visit_id=?', (result_visit[0],))})
                            raise SequentialRefusal('sequential_carrier_identity_conflict')
                        result_visit = [org.db.execute('SELECT id FROM workflow_seq_visits WHERE task_id=?',
                            (visit.task.id,)).fetchone()[0]]
                        stack.enter_context(patch.object(org.workflow_sequential_dispatch, '_entry', side_effect=unavailable))
                    elif phase == 'settled':
                        observed['latched'] = getattr(visit, 'sequential_failure', False)
                        observed['cleanup_failed'] = visit.move_reservation.cleanup_failed
                result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True,
                    visit_failure=failure, visit_inspect=inspect)
                self.assertEqual(result.producer_errors, [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'},
                    'a non-success original session must keep terminal and outer proof despite unavailable definition')
                self.assertEqual(observed['reason'], 'timeout' if failure == 'timeout' else 'failure')
                self.assertTrue(observed['latched'], 'exercise the actual _run_agent failure wrapper')
                self.assertFalse(observed['cleanup_failed'])
                self.assertEqual(result.visit_errors, [])
                self.assertTrue(reads)
                self.assertTrue(all(kinds == {'terminal', 'outer'} for kinds in reads), reads)
                self.assertEqual(result.visit_after['journal']['entries'], [])

    async def test_prelaunch_unknown_keeps_unknown_without_session_proof(self) -> None:
        result = await self.scenario(workflow=True, visit_fault=False, visit_producer=True, visit_failure='prelaunch')
        self.assertEqual(result.producer_errors, [])
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(result.visit_evidence, [])
        entries = [entry for entry in result.visit_after['journal']['entries'] if entry['task_id'] == result.ids[0].visit_task_id]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['phase'], 'unknown')
        self.assertTrue(entries[0]['context']['execution_unknown'])
        columns = result.visit_after['columns']['workflow_seq_visits']
        visit = dict(zip(columns, result.visit_after['workflow_seq_visits'][0], strict=True))
        self.assertIsNone(visit['session_id'])
        self.assertIsNone(visit['result_id'])
        columns = result.visit_after['columns']['tasks']
        native = next(dict(zip(columns, row, strict=True)) for row in result.visit_after['tasks']
            if row[0] == result.ids[0].visit_task_id)
        self.assertEqual(native['status'], 'pending')
        self.assertIsNone(native['current_session_id'])

    async def stopped_original(self, *, siblings: int, callback_first: bool = True,
                               mode: str = 'member', damage: str = '') -> tuple[Any, dict]:
        """Existing native fixture through request, original close and owner drain."""
        import asyncio
        import base64
        from runtime.daemon.routes.tasks import cancel_task, CancelBody
        summary = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64=base64.b64encode(b'{"report":"original"}').decode('ascii'), findings=[]),
            sort_keys=True, separators=(',', ':'))
        observed = {}
        def source_inspect(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
            from runtime.orchestrator.host_supervisor import AdmissionRequest
            from runtime.models import TaskRecord
            from runtime.workflows import sequential_cancellation_tail as tail
            from runtime.orchestrator import run_step
            def fixed_width_request(**kwargs: Any) -> Any:
                # Hold owned metadata width constant while sibling history grows.
                # Round before construction so every original identity check
                # still compares the same genuine request and receipt.
                if kwargs.get('enqueued_at') is not None:
                    kwargs['enqueued_at'] = float(int(kwargs['enqueued_at']))
                return AdmissionRequest(**kwargs)
            stack.enter_context(patch('runtime.orchestrator.host_supervisor.AdmissionRequest',
                side_effect=fixed_width_request))
            for index in range(siblings):
                org.db.insert_task(TaskRecord(id=f'TASK-finished-{index}', parent_task_id='TASK-terminal',
                    status='completed', completed_at='2026-12-03T00:00:00+00:00', brief='Unrelated finished sibling'))
            if damage == 'planning_write':
                import sqlite3
                from runtime.workflows import sequential_cancel_selection as selection
                read_original = selection.select_original
                def writing(conn: Any, **kwargs: Any) -> Any:
                    before = conn.total_changes
                    self.assertEqual(conn.execute('PRAGMA query_only').fetchone()[0], 1)
                    with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
                        conn.execute("UPDATE tasks SET note='forbidden planning write' WHERE id='TASK-terminal'")
                    self.assertEqual(conn.total_changes, before)
                    return read_original(conn, **kwargs)
                stack.enter_context(patch.object(selection, 'select_original', side_effect=writing))
            selected = tail._selected
            def measured(conn: Any, org: Any, original: Any, budget: Any, *args: Any, **kwargs: Any) -> Any:
                if damage in ('wrong_session', 'ancestry', 'unrelated'):
                    if damage == 'wrong_session':
                        conn.execute('UPDATE tasks SET current_session_id=? WHERE id=?', ('foreign-session', original.task.id))
                    else:
                        key = 'TASK-finished-0' if damage == 'unrelated' else original.task.parent_task_id
                        conn.execute('UPDATE workflow_task_ownership SET org_slug=? WHERE task_id=?', ('foreign-org', key))
                if damage == 'missing_receipt':
                    original.native_terminal_observation['receipt'] = None
                if damage == 'unsafe_receipt':
                    original.native_terminal_observation['receipt']['quiescent'] = False
                if damage in ('cycle', 'missing_parent', 'cross_root'):
                    if damage == 'missing_parent':
                        conn.execute('PRAGMA defer_foreign_keys=ON')
                    key = original.task.id if damage == 'cross_root' else 'TASK-terminal'
                    parent = {'cycle': 'TASK-terminal', 'missing_parent': 'missing-parent',
                        'cross_root': 'TASK-finished-0'}[damage]
                    conn.execute('UPDATE tasks SET parent_task_id=? WHERE id=?', (parent, key))
                value = selected(conn, org, original, budget, *args, **kwargs)
                observed['counters'] = (budget.consumed, budget.accepted_rows,
                    budget.traversed, budget.sql_steps)
                return value
            stack.enter_context(patch.object(tail, '_selected', side_effect=measured))
            qualify = tail.cancelled_owner_disposition_uncommitted
            def qualified(*args: Any, **kwargs: Any) -> Any:
                value = qualify(*args, **kwargs)
                budget = kwargs['budget']
                observed['tail_counters'] = (budget.consumed, budget.accepted_rows,
                    budget.traversed, budget.sql_steps)
                return value
            stack.enter_context(patch.object(tail, 'cancelled_owner_disposition_uncommitted', side_effect=qualified))
            batch = run_step._root_worktree_batch
            def finished(*args: Any, **kwargs: Any) -> Any:
                value = batch(*args, **kwargs)
                observed.setdefault('batches', []).append(value)
                return value
            stack.enter_context(patch.object(run_step, '_root_worktree_batch', side_effect=finished))
            original = org.db.admit_task_completion_callback
            def callback(**kwargs: Any) -> Any:
                if kwargs['task_id'] == 'TASK-terminal':
                    return original(**kwargs)
                observed['before'] = snapshot()
                value = original(**kwargs) if callback_first else None
                # The existing synthetic provider is still inside its
                # body: the original terminal/outer hooks have not run.
                if mode == 'source_fence':
                    from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
                    org.db.update_task('TASK-terminal', status='failed', block_kind=None)
                    observed['cancel'] = fence_terminal_source(org, 'TASK-terminal')
                else:
                    key = kwargs['task_id']
                    if mode == 'cascade':
                        key = org.db.get_task(key).parent_task_id
                    future = asyncio.run_coroutine_threadsafe(cancel_task(key,
                        CancelBody(cascade=mode != 'point'), org), org.orchestrator._main_loop)
                    observed['cancel'] = future.result(timeout=20)
                if not callback_first:
                    value = original(**kwargs)
                observed['cancelled'] = snapshot()
                return value
            stack.enter_context(patch.object(org.db, 'admit_task_completion_callback', side_effect=callback))
        def visit_inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase == 'before':
                observed['before_proof'] = snapshot()
                observed['owners'] = visit._sequential_cancel_owners
                if damage == 'replaced_original':
                    from copy import copy
                    for owner in observed['owners']:
                        kind, original = owner.originals[visit.identity]
                        owner.originals[visit.identity] = (kind, copy(original))
        result = await self.scenario(workflow=True, batches=2, visit_fault=False, visit_producer=True,
            visit_callback=summary, source_inspect=source_inspect, visit_inspect=visit_inspect, visit_sweep=True)
        return result, observed

    async def test_finished_notification_reaches_three_original_source_sessions(self) -> None:
        import asyncio
        import base64
        from runtime.orchestrator.host_supervisor import AdmissionRequest, LaunchResult
        from runtime.orchestrator.task_pause import TaskInvocation, release_live, settle_live
        from runtime.orchestrator.team_move import _task_tail
        from runtime.platform.session_backend import LaunchSpec
        from runtime.workflows.sequential_initiator import delivered_page
        summary = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64=base64.b64encode(b'{"report":"original"}').decode('ascii'), findings=[]),
            sort_keys=True, separators=(',', ':'))
        observed = []

        async def later_sessions(org: Any) -> None:
            supervisor = org.orchestrator._host_supervisor
            runs = [tuple(row) for row in org.db.execute('SELECT * FROM workflow_seq_runs ORDER BY id')]
            self.assertEqual(org.db.execute("SELECT count(*) FROM workflow_seq_runs WHERE state='finished' "
                "AND terminal_outcome='completed'").fetchone()[0], 1)
            # start_source uses the real batch writer directly; supply the
            # ordinary delegated state its native Start decision would set.
            org.db.update_task('TASK-terminal', block_kind='delegated')
            for ordinal in range(3):
                source = org.db.get_task('TASK-terminal')
                owner = TaskInvocation(org.orchestrator, source, source.assigned_agent,
                    'notification-original-source-' + str(ordinal))
                spec = LaunchSpec(('synthetic-never-executed',))
                owner.final_prompt = lambda: spec
                await asyncio.to_thread(owner.prepare)
                request = AdmissionRequest(org=org.slug, agent_id=owner.agent, invocation_kind='task',
                    logical_id=source.id, executor_profile='synthetic', on_started=owner.started)
                decision = dict(action='workflow_wait', run_ids=[],
                    **({'consume_notifications': []} if ordinal < 2 else {}))

                def body(_: Any) -> Any:
                    with org.db.coherent_read_view() as conn:
                        page = delivered_page(conn, source.id, owner.agent, owner.session_id)
                    self.assertEqual(len(page['notifications']), 1, 'genuine admission must snapshot the pending notification')
                    observed.append((owner.session_id, page))
                    self.assertTrue(org.db.admit_task_completion_callback(task_id=source.id, agent=owner.agent,
                        session_id=owner.session_id, output_summary='Original source notification decision',
                        confidence_score=85, decision_json=json.dumps(decision, sort_keys=True, separators=(',', ':'))))
                    return LaunchResult(success=True, duration_seconds=0)

                async with org.orchestrator._workflow_continuation.callback_admission(source.id, decision):
                    await asyncio.to_thread(supervisor.run, request, launch_spec=spec, launch_body=body,
                        final_prelaunch_validator=owner, on_terminal=owner.host_terminal)
                self.assertEqual(len(observed), ordinal + 1,
                    'genuine admission must snapshot the pending notification')

                def close() -> None:
                    pending: list = []
                    token = _task_tail.set(pending)
                    try:
                        release_live(owner)
                    finally:
                        _task_tail.reset(token)
                    settle_live(owner, cleanup=SimpleNamespace(kind='safe', processes=[]))
                await asyncio.to_thread(close)
                key = observed[-1][1]['notifications'][0]['notification_id']
                self.assertEqual([tuple(row) for row in org.db.execute(
                    'SELECT notification_id FROM workflow_seq_pending')], [] if ordinal == 2 else [(key,)])
                self.assertEqual(org.db.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0],
                    int(ordinal == 2))
                self.assertEqual(owner.store.row_uncommitted(source.id)['journal']['entries'], [])
                self.assertEqual([tuple(row) for row in org.db.execute('SELECT * FROM workflow_seq_runs ORDER BY id')], runs)

        def inspect(phase: str, org: Any, *args: Any) -> Any:
            if phase == 'settled':
                return later_sessions(org)
            return None

        result = await self.scenario(workflow=True, batches=2, visit_fault=False, visit_producer=True,
            visit_callback=summary, visit_sweep=True, visit_inspect=inspect)
        self.assertEqual(result.visit_errors + result.producer_errors + result.hook_errors + result.source_errors, [])
        self.assertEqual(len({sid for sid, _ in observed}), 3)
        self.assertEqual(observed[0][1], observed[1][1])
        self.assertEqual(observed[1][1], observed[2][1])
        columns = result.visit_after['columns']['workflow_seq_consumption_receipts']
        receipts = [dict(zip(columns, row, strict=True)) for row in result.visit_after['workflow_seq_consumption_receipts']]
        receipt = json.loads(next(row['receipt_bytes'] for row in receipts if row['session_id'] == observed[-1][0]))
        self.assertEqual(receipt['consume_notifications'],
            [observed[0][1]['notifications'][0]['notification_id']])

    async def test_member_stop_keeps_original_proofs_and_other_members(self) -> None:
        counters = {}
        for siblings, callback_first in ((0, False), (0, True), (600, False), (600, True)):
            with self.subTest(siblings=siblings, callback_first=callback_first):
                result, observed = await self.stopped_original(siblings=siblings, callback_first=callback_first)
                self.assertEqual(result.visit_errors, [])
                counters[siblings, callback_first] = observed['tail_counters']
                self.assertEqual(result.producer_errors, [])
                self.assertEqual(result.hook_errors, [])
                self.assertEqual(len(observed['owners']), 1)
                owner = observed['owners'][0]
                self.assertEqual(list(owner.observations.values()), [True])
                self.assertFalse(owner.incomplete)
                self.assertTrue(owner.consumed)
                self.assertTrue(observed['batches'])
                self.assertTrue(all(batch.kind == 'safe' for batch in observed['batches']))
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertTrue(dict(result.visit_evidence)['outer']['positive'])
                if callback_first:
                    self.assertEqual(result.callbacks, [True])
                self.assertEqual(set(observed['cancel']['cancelled']),
                    {result.ids[0].carrier_task_id, result.ids[0].visit_task_id})
                columns = result.visit_after['columns']
                def indexed(snapshot: Any, table: str) -> dict:
                    return {row[0]: dict(zip(columns[table], row, strict=True)) for row in snapshot[table]}
                prior = indexed(observed['before'], 'workflow_seq_runs')
                cancelled = indexed(observed['before_proof'], 'workflow_seq_runs')
                final = indexed(result.visit_after, 'workflow_seq_runs')
                self.assertEqual(cancelled[result.ids[0].run_id]['progress'], 'cancelling')
                self.assertEqual((final[result.ids[0].run_id]['state'], final[result.ids[0].run_id]['terminal_outcome']),
                    ('finished', 'cancelled'))
                self.assertEqual(final[result.ids[1].run_id], prior[result.ids[1].run_id])
                self.assertEqual(indexed(result.visit_after, 'tasks')['TASK-terminal'],
                    indexed(observed['before'], 'tasks')['TASK-terminal'])
                self.assertEqual(result.visit_after['task_results'], observed['cancelled']['task_results'],
                    'proof, finish and duplicate sweep must preserve the callback bytes')
                self.assertEqual(result.visit_after['workflow_seq_controls'], observed['cancelled']['workflow_seq_controls'])
                self.assertEqual(sum(row[columns['workflow_seq_events'].index('kind')] == 'cancellation_finished'
                    for row in result.visit_after['workflow_seq_events']), 1)
        self.assertEqual(set(counters), {(0, False), (0, True), (600, False), (600, True)})
        for callback_first in (False, True):
            self.assertEqual(counters[600, callback_first], counters[0, callback_first],
                'unrelated finished siblings must not spend the original tail allowance')
        print('ORIGINAL_TAIL_COUNTERS', counters, flush=True)

    async def test_targeted_stops_settle_large_original(self) -> None:
        for mode in ('point', 'cascade', 'source_fence'):
            with self.subTest(mode=mode):
                result, observed = await self.stopped_original(siblings=600, mode=mode)
                self.assertEqual(result.visit_errors, [])
                self.assertEqual(result.producer_errors, [])
                self.assertEqual(result.hook_errors, [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertTrue(dict(result.visit_evidence)['outer']['positive'])
                self.assertEqual(len(observed['owners']), 1)
                owner = observed['owners'][0]
                self.assertEqual(list(owner.observations.values()), [True])
                self.assertFalse(owner.incomplete)
                self.assertTrue(owner.consumed)
                self.assertTrue(observed['batches'])
                self.assertTrue(all(batch.kind == 'safe' for batch in observed['batches']))
                columns = result.visit_after['columns']
                runs = [dict(zip(columns['workflow_seq_runs'], row, strict=True))
                    for row in result.visit_after['workflow_seq_runs']]
                target = next(run for run in runs if run['id'] == result.ids[0].run_id)
                self.assertEqual((target['state'], target['terminal_outcome']), ('finished', 'cancelled'))
                events = [dict(zip(columns['workflow_seq_events'], row, strict=True))
                    for row in result.visit_after['workflow_seq_events']]
                self.assertEqual(sum(event['run_id'] == target['id'] and event['kind'] == 'cancellation_finished'
                    for event in events), 1)

    async def test_targeted_original_keeps_unknown_and_ancestry_checks(self) -> None:
        for damage in ('wrong_session', 'replaced_original', 'missing_receipt', 'unsafe_receipt', 'ancestry',
                       'cycle', 'missing_parent', 'cross_root', 'unrelated', 'planning_write'):
            with self.subTest(damage=damage):
                result, observed = await self.stopped_original(siblings=600, damage=damage)
                self.assertEqual(result.producer_errors, [])
                self.assertEqual(result.hook_errors, [])
                self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})
                self.assertTrue(dict(result.visit_evidence)['outer']['positive'])
                owner = observed['owners'][0]
                positive = damage in ('unrelated', 'planning_write')
                self.assertEqual(list(owner.observations.values()), [positive])
                self.assertEqual(owner.incomplete, not positive)
                self.assertTrue(owner.consumed)
                self.assertTrue(observed['batches'])
                self.assertEqual([batch.kind for batch in observed['batches']], ['safe', 'safe' if positive else 'unknown'])
                if damage not in ('missing_receipt', 'unsafe_receipt', 'unrelated', 'planning_write'):
                    self.assertEqual(len(result.visit_errors), 1)
                else:
                    self.assertEqual(result.visit_errors, [])
                print('ORIGINAL_TAIL_CASE', damage, owner.observations, owner.incomplete, flush=True)

    async def test_source_proofs_precede_refused_publication(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        for batches in (1, 3):
            for seam in ('fence', 'validation'):
                with self.subTest(batches=batches, seam=seam):
                    observed, reports = [], []

                    def inspect(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
                        def refuse(*args: Any, **kwargs: Any) -> None:
                            observed.append(snapshot())
                            raise SequentialRefusal('synthetic_source_fence_refusal' if seam == 'fence' else 'sequential_carrier_identity_conflict')
                        target = ('runtime.workflows.sequential_mixed_cancel.fence_terminal_source' if seam == 'fence'
                            else 'runtime.workflows.sequential_initiator._validate_write')
                        stack.enter_context(patch(target, side_effect=refuse))
                        import logging
                        stack.enter_context(patch.object(logging.getLogger('happyranch.workflows.sequential_settlement'),
                            'warning', side_effect=lambda message, *args: reports.append(message % args)))

                    result = await self.scenario(workflow=True, batches=batches, source_inspect=inspect)
                    self.assertEqual(len(result.ids), batches, 'the genuine source batch must be admitted')
                    self.assertEqual(len(result.evidence), batches,
                        'publication refusal must not lose any original source-outer proof')
                    self.assertTrue(all(proof['positive'] for proof in result.evidence))
                    self.assertEqual(result.queued, [], 'a refused publication emits no queue item')
                    self.assertEqual([str(exc) for exc in result.source_errors],
                        ['synthetic_source_fence_refusal'] if seam == 'fence' else [])
                    self.assertEqual(reports, ['proof_seam_refused cause=unclassified journal_bytes=0'] if seam == 'fence' else
                        ['proof_seam_refused cause=history_invalid journal_bytes=0'])
                    self.assertEqual(result.entries, [])
                    self.assertEqual(observed[0]['workflow_seq_evidence'], result.source_after['workflow_seq_evidence'],
                        'proofs commit before entering the refusable step')
                    for table in ('workflow_seq_runs', 'workflow_seq_visits', 'tasks', 'task_results',
                                  'workflow_seq_events', 'workflow_seq_inbox'):
                        self.assertEqual(result.source_before[table], result.source_after[table], table)

    async def test_source_proof_repeat_and_conflict_keep_first_bytes(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        from runtime.workflows.sequential_proof import source_outer_proofs
        observed = []

        def inspect(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
            def record(dispatcher: Any, owner: Any, **kwargs: Any) -> Any:
                selected = source_outer_proofs(dispatcher, owner, **kwargs)
                first = snapshot()
                repeated = source_outer_proofs(dispatcher, owner, **kwargs)
                after_repeat = snapshot()
                refused = False
                try:
                    source_outer_proofs(dispatcher, owner, **dict(kwargs, failed=True))
                except SequentialRefusal:
                    refused = True
                observed.append((selected, repeated, first, after_repeat, snapshot(), refused))
                return selected
            stack.enter_context(patch('runtime.workflows.sequential_proof.source_outer_proofs', side_effect=record))

        result = await self.scenario(workflow=True, batches=3, source_inspect=inspect)
        self.assertEqual(len(result.ids), 3, 'the genuine source batch must be admitted')
        self.assertEqual(result.source_errors, [])
        selected, repeated, first, after_repeat, after_conflict, refused = observed[0]
        self.assertEqual(set(selected), {item.run_id for item in result.ids})
        self.assertEqual(repeated, selected)
        self.assertEqual(first, after_repeat, 'same source proof bytes must be a no-op')
        self.assertTrue(refused, 'a negative repeat must refuse instead of replacing the first positive')
        self.assertEqual(first, after_conflict, 'conflict rollback must keep every original proof and projection')
        self.assertEqual(len(result.queued), 3)

    async def test_terminal_source_writes_no_source_proof(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        observed = []

        def inspect(org: Any, invocation: Any, snapshot: Any, stack: Any) -> None:
            org.db.update_task(invocation.task.id, status='failed')
            observed.append(snapshot())
            stack.enter_context(patch('runtime.workflows.sequential_mixed_cancel.fence_terminal_source',
                side_effect=SequentialRefusal('synthetic_terminal_source_fence_refusal')))

        result = await self.scenario(workflow=True, batches=3, source_inspect=inspect)
        self.assertEqual(len(result.ids), 3, 'the genuine source batch must be admitted')
        self.assertEqual(result.evidence, [])
        self.assertEqual(result.queued, [])
        self.assertEqual([str(exc) for exc in result.source_errors], ['synthetic_terminal_source_fence_refusal'])
        for table in ('workflow_seq_evidence', 'workflow_seq_runs', 'workflow_seq_visits', 'tasks',
                      'task_results', 'workflow_seq_events', 'workflow_seq_inbox'):
            self.assertEqual(observed[0][table], result.source_after[table], table)
        self.assertEqual(result.entries, [])

    async def test_ordinary_linux_session_closes_journal(self) -> None:
        result = await self.scenario()
        self.assertEqual(result.entries, [], 'actual clean Linux finish must remove the journal owner')
        self.assertTrue(result.quiescent)
        self.assertFalse(result.cleanup_failed)
        self.assertTrue(result.observation['receipt']['cleanup_observation']['summarized'])

    async def test_generic_source_releases_first_visit(self) -> None:
        result = await self.scenario(workflow=True)
        self.assertEqual([e['positive'] for e in result.evidence], [True])
        self.assertEqual(result.entries, [])
        self.assertEqual(result.queued, [(result.outcome.request.org, result.ids[0].visit_task_id, None)])

    async def test_unsafe_linux_cleanup_stays_unknown(self) -> None:
        for unsafe in ('active', 'survivor', 'unreadable'):
            with self.subTest(unsafe=unsafe):
                result = await self.scenario(workflow=True, unsafe=unsafe)
                self.assertEqual(len(result.entries), 1)
                self.assertEqual(result.entries[0]['phase'], 'unknown')
                self.assertFalse(result.outcome.receipt.quiescent)
                if unsafe == 'survivor':
                    self.assertTrue(result.outcome.receipt.survivors)
                    self.assertNotEqual(result.observation['receipt']['survivors'], [])
                if unsafe == 'unreadable':
                    self.assertEqual(result.outcome.receipt.cleanup_observation.membership, 'unreadable')
                self.assertEqual([e['positive'] for e in result.evidence], [False])
                self.assertEqual(result.queued, [])

    async def test_encoding_failure_clears_proof_but_settles_real_receipt(self) -> None:
        with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
            result = await self.scenario(workflow=True, fault=True)
        self.assertIsNone(result.observation)
        self.assertEqual(result.entries, [])
        self.assertTrue(result.quiescent)
        self.assertFalse(result.cleanup_failed)
        self.assertEqual([e['positive'] for e in result.evidence], [True])
        self.assertEqual(result.queued, [(result.outcome.request.org, result.ids[0].visit_task_id, None)])

    async def test_retry_worthy_linux_outcome_retries(self) -> None:
        result = await self.scenario(retry=True)
        self.assertEqual(len(result.bodies), 2)
        self.assertEqual(len(result.hooks), 1)
        self.assertEqual(result.outcome.attempt, 1)
        self.assertEqual(result.entries, [])

    async def test_visit_uses_bounded_observation_and_refuses_encoding_failure(self) -> None:
        for fault in (False, True):
            with self.subTest(encoding_failure=fault):
                with (self.assertLogs('runtime.orchestrator.task_pause', level='ERROR') if fault else nullcontext()):
                    result = await self.scenario(workflow=True, visit_fault=fault)
                self.assertEqual(result.entries, [])
                evidence = dict(result.visit_evidence)
                self.assertIn('terminal', evidence, 'a clean actual receipt retains its terminal proof despite diagnostic failure')
                self.assertEqual(evidence['terminal']['receipt']['survivors'], [])
                self.assertTrue(evidence['outer']['positive'])

    async def test_visit_proofs_precede_refused_business_reads(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        for seam in ('fence', 'definition'):
            with self.subTest(seam=seam):
                terminal_rows, reports = [], []

                def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
                    if phase == 'before':
                        import logging
                        stack.enter_context(patch.object(logging.getLogger('happyranch.workflows.sequential_settlement'),
                            'warning', side_effect=lambda message, *args: reports.append(message % args)))
                        if seam == 'fence':
                            stack.enter_context(patch('runtime.workflows.sequential_mixed_cancel.fence_terminal_source',
                                side_effect=SequentialRefusal('synthetic_fence_refusal')))
                        else:
                            stack.enter_context(patch.object(org.workflow_sequential_dispatch, '_entry',
                                side_effect=SequentialRefusal('sequential_carrier_identity_conflict')))
                        # Observe the real terminal hook before even its full
                        # diagnostic encoder runs. The assertion is made below,
                        # outside the host's intentional hook-error containment.
                        from runtime.workflows.coding_dispatch import terminal_observation
                        def observe(value: Any) -> Any:
                            terminal_rows.append(snapshot()['workflow_seq_evidence'])
                            return terminal_observation(value)
                        stack.enter_context(patch('runtime.workflows.coding_dispatch.terminal_observation', side_effect=observe))

                result = await self.scenario(workflow=True, visit_fault=False, visit_inspect=inspect)
                evidence = dict(result.visit_evidence)
                self.assertIn('terminal', evidence, 'business refusal must not lose the original terminal row')
                self.assertIn('outer', evidence, 'business refusal must not lose the original outer row')
                self.assertTrue(evidence['outer']['positive'])
                self.assertEqual(len(terminal_rows[0]), len(result.visit_before['workflow_seq_evidence']) + 1,
                    'terminal evidence commits before diagnostic encoding')
                self.assertEqual([str(exc) for exc in result.visit_errors], ['synthetic_fence_refusal'] if seam == 'fence' else [])
                self.assertEqual(reports, ['proof_seam_refused cause=unclassified journal_bytes=0'] if seam == 'fence' else
                    ['proof_seam_refused cause=history_invalid journal_bytes=0'])
                self.assertEqual(result.entries, [])
                for table in ('workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_inbox'):
                    self.assertEqual(result.visit_before[table], result.visit_after[table], table)
                self.assertEqual(len(result.visit_after['workflow_seq_evidence']),
                    len(result.visit_before['workflow_seq_evidence']) + 2)
                before, after = result.visit_before['workflow_seq_runs'], result.visit_after['workflow_seq_runs']
                # Only the documented terminal projection changes the run.
                self.assertEqual(len(before), len(after))
                for prior, current in zip(before, after, strict=True):
                    prior = dict(zip(result.visit_before['columns']['workflow_seq_runs'], prior, strict=True))
                    current = dict(zip(result.visit_after['columns']['workflow_seq_runs'], current, strict=True))
                    self.assertEqual(current.pop('progress'), 'result_pending_settlement')
                    self.assertEqual(prior.pop('progress'), 'executing')
                    self.assertEqual(prior, current)
                for prior, current in zip(result.visit_before['tasks'], result.visit_after['tasks'], strict=True):
                    prior = dict(zip(result.visit_before['columns']['tasks'], prior, strict=True))
                    current = dict(zip(result.visit_after['columns']['tasks'], current, strict=True))
                    if prior['id'] == result.ids[0].visit_task_id:
                        self.assertEqual(current['status'], 'failed')  # No native callback was produced.
                        for column in ('status', 'completed_at', 'updated_at', 'block_kind'):
                            prior.pop(column)
                            current.pop(column)
                    self.assertEqual(prior, current)
                self.assertEqual(result.visit_after['journal']['entries'], [])

    async def test_visit_terminal_repeat_and_conflict_keep_first_bytes(self) -> None:
        from runtime.platform.session_backend import TerminalReason
        from runtime.workflows.sequential_engine import SequentialRefusal
        checks = []

        def inspect(phase: str, org: Any, visit: Any, outcome: Any, snapshot: Any, stack: Any) -> None:
            if phase != 'after':
                return
            dispatcher = org.workflow_sequential_dispatch
            before = snapshot()
            dispatcher.terminal(visit.task.id, visit.agent, visit.session_id, outcome, expected_request=outcome.request)
            repeated = snapshot()
            conflict = dataclasses.replace(outcome, terminal_reason=TerminalReason.FAILURE,
                receipt=dataclasses.replace(outcome.receipt, terminal_reason=TerminalReason.FAILURE.value))
            refused = False
            try:
                dispatcher.terminal(visit.task.id, visit.agent, visit.session_id, conflict, expected_request=outcome.request)
            except SequentialRefusal:
                refused = True
            checks.append((before, repeated, snapshot(), refused))

        result = await self.scenario(workflow=True, visit_fault=False, visit_inspect=inspect)
        self.assertEqual(len(checks), 1)
        before, repeated, conflicting, refused = checks[0]
        self.assertEqual(repeated, before, 'same bytes must not rewrite projections or evidence')
        self.assertTrue(refused, 'different proof bytes must be refused')
        self.assertEqual(conflicting, before, 'a conflict must roll back and keep the first proof')
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(set(dict(result.visit_evidence)), {'terminal', 'outer'})

    async def test_visit_callback_identity_matches_original_bytes(self) -> None:
        import base64
        import hashlib
        content = json.dumps(dict(x='a' * 49144), sort_keys=True, separators=(',', ':')).encode('utf8')
        self.assertEqual(len(content), 49152)
        summary = json.dumps(dict(format='workflow-sequential-callback@2', outcome='done',
            content_base64=base64.b64encode(content).decode('ascii'), findings=[]),
            sort_keys=True, separators=(',', ':'))
        self.assertGreater(len(summary.encode('utf8')), 65536, 'exercise the streamed callback boundary')
        result = await self.scenario(workflow=True, visit_fault=False, visit_callback=summary)
        self.assertEqual(result.callbacks, [True], 'the native completion admission must accept the real carrier')
        evidence = dict(result.visit_evidence)
        self.assertEqual(evidence['terminal']['classification'], 'success')
        callback = evidence['terminal']['callback']
        self.assertEqual(callback['carrier_digest'], hashlib.sha256(summary.encode('utf8')).hexdigest())
        self.assertEqual(result.visit_errors, [])
        self.assertEqual(callback['task_id'], result.ids[0].visit_task_id)
        self.assertEqual(evidence['outer']['callback'], callback)
        self.assertEqual(result.visit_before['task_results'], result.visit_after['task_results'],
            'proof and acceptance cannot rewrite the original callback')

    async def test_encoding_failure_with_unsafe_or_missing_receipt_has_no_positive_proof(self) -> None:
        for unsafe in ('active', 'survivor', 'unreadable', 'missing'):
            with self.subTest(source=unsafe):
                with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
                    result = await self.scenario(workflow=True, fault=True, unsafe=unsafe)
                self.assertIsNone(result.observation)
                self.assertEqual([e['positive'] for e in result.evidence], [False])
                self.assertEqual(result.queued, [])
                self.assertEqual(len(result.entries), 1)
                self.assertEqual(result.entries[0]['phase'], 'unknown')
                for table in ('workflow_seq_runs', 'workflow_seq_visits', 'tasks', 'workflow_seq_events', 'workflow_seq_inbox'):
                    self.assertEqual(result.source_before[table], result.source_after[table], table)
                self.assertEqual(len(result.source_after['workflow_seq_evidence']),
                    len(result.source_before['workflow_seq_evidence']) + 1, 'only the permanent negative source row is added')
                self.assertEqual(len(result.source_after['journal']['entries']), 1)
            with self.subTest(visit=unsafe):
                with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
                    result = await self.scenario(workflow=True, visit_fault=True, visit_unsafe=unsafe)
                self.assertEqual(result.visit_evidence, [])
                for table in ('workflow_seq_evidence', 'workflow_seq_runs', 'workflow_seq_visits',
                        'tasks', 'workflow_seq_events', 'workflow_seq_inbox'):
                    self.assertEqual(result.visit_before[table], result.visit_after[table], table)
                self.assertEqual(len(result.visit_after['journal']['entries']), 1)
                self.assertEqual(result.visit_after['journal']['entries'][0]['phase'], 'unknown')

    async def test_unencodable_nonproof_receipt_field_preserves_proofs(self) -> None:
        with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
            source = await self.scenario(workflow=True, diagnostic_payload=True)
        self.assertIsNone(source.observation)
        self.assertEqual(source.entries, [])
        self.assertEqual([e['positive'] for e in source.evidence], [True])
        self.assertEqual(source.queued, [(source.outcome.request.org, source.ids[0].visit_task_id, None)])
        for table in ('workflow_seq_runs', 'workflow_seq_visits', 'tasks', 'workflow_seq_events', 'workflow_seq_inbox'):
            self.assertEqual(source.source_before[table], source.source_after[table], table)
        self.assertEqual(len(source.source_after['workflow_seq_evidence']),
            len(source.source_before['workflow_seq_evidence']) + 1)
        self.assertEqual(source.source_after['journal']['entries'], [])
        with self.assertLogs('runtime.orchestrator.task_pause', level='ERROR'):
            visit = await self.scenario(workflow=True, visit_fault=False, visit_diagnostic_payload=True)
        self.assertEqual(visit.entries, [])
        evidence = dict(visit.visit_evidence)
        self.assertIn('terminal', evidence)
        self.assertEqual(set(evidence['terminal']['receipt']),
            {'backend', 'terminal_reason', 'cleanup_status', 'quiescent', 'survivors'})
        self.assertTrue(evidence['outer']['positive'])
        self.assertEqual(len(visit.visit_after['workflow_seq_evidence']),
            len(visit.visit_before['workflow_seq_evidence']) + 2)
        self.assertEqual(visit.visit_after['journal']['entries'], [])

    def test_maximum_observation_fits_native_metadata(self) -> None:
        from runtime.orchestrator.host_supervisor import AdmissionRequest, SessionOutcome
        from runtime.platform.session_backend import CleanupObservation, CleanupIdentity, CleanupProcessCheck, SurvivorRecord, TerminalReason
        from runtime.workflows.coding_dispatch import terminal_observation
        from runtime.workflows.sequential_dispatch import _native_metadata, CARRIER_METADATA_LIMIT
        from dataclasses import replace
        import hashlib
        with HostCleanupObservationTests().native() as native:
            receipt = HostCleanupObservationTests().finish(native)
        identities = tuple(CleanupIdentity(pid=pid+1, start_identity='x'*128) for pid in range(4096))
        checks = tuple(CleanupProcessCheck(original=identity, result='unreadable') for identity in identities[:1024])
        values = receipt.cleanup_observation.model_dump(mode='python')
        values.update(membership='present', members=identities,
            original_checks=checks, survivor_checks=checks, control_group='/'+'路'*4095,
            unit='u'*255, boot_id='b'*64, invocation_id='i'*128,
            process_checks_complete=False)
        observation = CleanupObservation(**values)
        receipt = replace(receipt, cleanup_observation=observation, quiescent=False,
            sample_gaps=(1.0,)*20000, enforcement_events=('路'*4096,)*100,
            survivors=tuple(SurvivorRecord(pid+1, 'x'*128, native.backend.name, 0.0, 0.0) for pid in range(4096)))
        request = AdmissionRequest(org='synthetic', invocation_kind='task', logical_id='TASK-max',
            executor_profile='synthetic', agent_id='worker')
        result = terminal_observation(SessionOutcome(request, TerminalReason.CANCELLED, 0, receipt=receipt))
        self.assertLess(_native_metadata('TASK-max', 'worker', 'session', result), CARRIER_METADATA_LIMIT)
        summary = result['receipt']['cleanup_observation']
        self.assertTrue(summary['summarized'])
        self.assertEqual(summary['members_count'], 4096)
        self.assertEqual(summary['original_checks']['unreadable'], 1024)
        self.assertEqual(summary['survivor_checks']['unreadable'], 1024)
        self.assertFalse(summary['quiescent'])
        self.assertNotEqual(result['receipt']['survivors'], [])
        self.assertEqual(result['receipt']['survivors'][0]['count'], 4096)
        raw = json.dumps(observation.model_dump(mode='json'), sort_keys=True,
            separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')
        self.assertEqual(summary['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result['receipt']['sample_gaps'][0]['count'], 20000)
        self.assertEqual(result['receipt']['enforcement_events'][0]['count'], 100)
        self.assertEqual(terminal_observation(SessionOutcome(request, TerminalReason.CANCELLED, 0, receipt=receipt)), result)


if __name__ == "__main__":
    unittest.main()
