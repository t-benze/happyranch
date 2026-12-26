"""Standalone Linux task handoff checks with a disposable cgroup tree and no provider."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

import pytest

from runtime.orchestrator._codex_attempt import ScopeAttempt
from runtime.platform.linux_systemd import LinuxSystemdBackend, _LaunchState, _UnitState
from runtime.platform.session_backend import RunningHandle

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux containment only")


@pytest.mark.parametrize("change", (
    "unchanged", "helper", "early_helper", "root_reused", "root_gone", "root_zombie",
    "root_moved", "unit_replaced", "group_replaced", "boot_changed", "expired", "exited",
    "late_replacement", "multiple_originals", "unauthorized",
))
def test_handoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    unit = "happyranch-session-fixture.scope"
    group = "/test.slice/" + unit
    directory = tmp_path / group.lstrip("/")
    directory.mkdir(parents=True)
    (directory / "cgroup.procs").write_text("101\n102\n" if change == "multiple_originals" else "101\n")
    (directory / "cgroup.events").write_text("populated 1\n")
    processes = {pid: SimpleNamespace(pid=pid, start_identity=str(pid), state="S") for pid in (101, 102)}
    backend = LinuxSystemdBackend(cgroup_root=tmp_path)
    invocation = "a" * 32
    gate = SimpleNamespace(deadline=time.monotonic() + 5, sent=False)
    monkeypatch.setattr(backend._reader, "read_process", processes.get)
    monkeypatch.setattr(backend, "_boot_id", lambda: "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12)
    monkeypatch.setattr(backend, "_proc_cgroup", lambda pid: group)
    monkeypatch.setattr(backend, "_cleanup_unit", lambda name, deadline:
                        _UnitState("active", "running", "ok", invocation, group))
    proc = SimpleNamespace(pid=101, poll=lambda: None)
    running = RunningHandle(backend.name, unit, "task", 101, "101", proc)
    state = _LaunchState(unit, group, 101, time.monotonic(), invocation)
    dispatch = SimpleNamespace(refusal=None)

    def check_scope(attempt: ScopeAttempt, bound: bool, final: bool) -> None:
        assert bound and not gate.sent
        if final:
            dispatch.submitted = True

    dispatch.check_scope = check_scope
    token = SimpleNamespace(dispatch=dispatch, cancelled=False)
    attempt = ScopeAttempt(backend, SimpleNamespace(cancellation=token), SimpleNamespace(token=unit))
    attempt.process, attempt.gate = proc, gate
    attempt.capture(running, state)
    original = attempt.target

    def stage(revalidate: Callable[[], None]) -> None:
        if change == "early_helper":
            (directory / "cgroup.procs").write_text("101\n102\n")
        revalidate()

    def transfer(authorize: Callable[[], None]) -> None:
        nonlocal invocation
        if change != "unauthorized":
            authorize()
            assert dispatch.submitted
        gate.sent = True
        if change == "multiple_originals":
            (directory / "cgroup.procs").write_text("101\n")
        elif change != "unchanged":
            (directory / "cgroup.procs").write_text("101\n102\n")
        if change == "root_reused":
            processes[101].start_identity = "replacement"
        elif change == "root_gone":
            del processes[101]
        elif change == "root_zombie":
            processes[101].state = "Z"
        elif change == "root_moved":
            monkeypatch.setattr(backend, "_proc_cgroup", lambda pid: "/elsewhere")
        elif change == "unit_replaced":
            invocation = "b" * 32
        elif change == "late_replacement":
            def move_during_probe(pid: int) -> str:
                nonlocal invocation
                invocation = "b" * 32
                return group

            monkeypatch.setattr(backend, "_proc_cgroup", move_during_probe)
        elif change == "group_replaced":
            directory.rename(directory.with_suffix(".old"))
            directory.mkdir()
        elif change == "boot_changed":
            monkeypatch.setattr(backend, "_boot_id", lambda: "other")
        elif change == "expired":
            gate.deadline = time.monotonic() - 1
        elif change == "exited":
            proc.poll = lambda: 1

    gate.stage, gate.transfer = stage, transfer
    assert attempt.handoff(running) is (change in {"unchanged", "helper"})
    assert gate.sent is (change != "early_helper")
    assert attempt.target is original and state.cleanup_processes == original.original_processes
    if change == "helper":
        observed = backend.inspect_cleanup(original)
        assert {member.pid for member in observed.members} == {101, 102}
        assert not observed.quiescent
