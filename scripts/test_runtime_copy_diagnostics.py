"""Sanitized harness observations; no daemon, providers or live runtime."""
from __future__ import annotations

import importlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from typing import Iterator
from unittest.mock import Mock

import pytest


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SimpleNamespace]:
    """Real capture/teardown of synthetic files; native launch alone is isolated."""
    module = importlib.import_module("scripts.qa.runtime_copy")
    user_home = tmp_path / "user"
    live = user_home / ".happyranch"
    runtime = live / "runtime"
    agents = runtime / "orgs/family/org/agents"
    agents.mkdir(parents=True)
    live.chmod(0o700)
    (agents / "qa.md").write_text("---\nexecutor: codex\nrepos: []\n---\n")
    (live / "runtimes.yaml").write_text(f"active: {runtime}\nregistered: [{runtime}]\n")
    (live / "adapters.yaml").write_text("{}\n")
    (live / "executors.json").write_text("{}\n")
    target = user_home / ".happyranch-qa/TASK-12345"
    evidence = tmp_path / "evidence.json"
    monkeypatch.setattr(Path, "home", lambda: user_home)
    monkeypatch.setattr(module, "OWNED_SIGNALS", [])
    monkeypatch.setattr(module, "live_snapshot", lambda path: {"admission": False, "pid": 123})
    monkeypatch.setattr(module, "compare_live", lambda before, after: {
        "daemon_identity_unchanged": True, "all_differences_attributed": True,
        "admission_observed": True, "admission_before": False, "admission_after": False})

    def launch(argv: list[str], path: Path, timeout: float, manifest_path: Path) -> subprocess.CompletedProcess:
        launched_root = manifest_path.parent.parent
        manifest = json.loads(manifest_path.read_text())
        manifest["cgroup"] = str(tmp_path / "absent-cgroup")
        module.write_json(manifest_path, manifest)
        boot = {"orgs_loaded": 1, "orgs_loaded_after_validation": 1, "orgs_held": 0,
                "orgs_held_after_validation": 0, "admission_open_seconds": 0.1}
        module.write_json(launched_root / "results/observations.json", {
            **boot, "thread_reply": "PASS", "task_launch": "PASS", "smoke_org_nonheld": True,
            "max_loop_gap_seconds": 0.1, "unfinished_session_setup": boot,
            "unfinished_session_recovery": {"outcome": "PASS"},
            "preflight": {"delegated_cgroup_verified": True},
            "daemon_reaped": True, "private_manager_reaped": True, "private_bus_reaped": True})
        module.write_json(launched_root / "results/bwrap-launch.private.json", {
            "bwrap_exit_code": 0, "bwrap_reaped": True})
        module.write_json(launched_root / "results/launch.private.json", {"scope_child_reaped": True})
        (launched_root / 'results/private.log').write_text(
            'private_integrity_org_load_complete pending=1\n'
            'workflow_logical_audit_attached org=family\n' * 2
            + 'workflow_integrity_monitor_closed cleared=True\nApplication shutdown complete.\n')
        return subprocess.CompletedProcess(argv, 0)

    def query(argv: list[str], timeout: float = 15) -> subprocess.CompletedProcess:
        if argv[0] == "du":
            return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        assert argv[:2] == ["systemctl", "--user"]
        return subprocess.CompletedProcess(argv, 0, "ActiveState=inactive\n" if argv[2] == "show" else "", "")

    monkeypatch.setattr(module, "private_command", launch)
    monkeypatch.setattr(module, "command", query)
    measured_sizes = []
    delete_tree = getattr(module, "delete_runtime_tree", None)
    if delete_tree is not None:
        def measured_delete(target: Path, identity: tuple[int, int], result: dict) -> None:
            measured_sizes.append(int(subprocess.check_output(
                ["du", "-sb", "--one-file-system", str(target)], text=True).split()[0]))
            delete_tree(target, identity, result)

        monkeypatch.setattr(module, "delete_runtime_tree", measured_delete)

    def run(*flags: str) -> int:
        monkeypatch.setattr(sys, "argv", ["runtime_copy.py", "TASK-12345", "--live-home", str(live),
            "--org", "family", "--agent", "qa", "--evidence", str(evidence), *flags])
        return module.main()

    yield SimpleNamespace(module=module, run=run, target=target, evidence=evidence,
                          user_home=user_home, launch=launch, tmp_path=tmp_path, measured_sizes=measured_sizes)
    # Restore only synthetic test directories for pytest's own scratch cleanup.
    for parent, dirs, _ in os.walk(user_home, followlinks=False):
        for directory in [Path(parent), *(Path(parent) / name for name in dirs)]:
            if not directory.is_symlink():
                directory.chmod(stat.S_IMODE(directory.stat().st_mode) | 0o700)


@pytest.mark.parametrize('regression', ['none', 'missing_attach', 'attach_before_load',
    'missing_close', 'uncleared', 'close_after_shutdown', 'duplicate_attach'])
def test_integrity_lifecycle_requires_observed_order(tmp_path: Path, regression: str) -> None:
    module = importlib.import_module('scripts.qa.runtime_copy')
    load = 'private_integrity_org_load_complete pending=1'
    attach = 'workflow_logical_audit_attached org=family'
    close = 'workflow_integrity_monitor_closed cleared=True'
    shutdown = 'Application shutdown complete.'
    lines = [load, attach, load, attach, close, shutdown]
    if regression == 'missing_attach':
        lines.pop(3)
    elif regression == 'attach_before_load':
        lines[0], lines[1] = lines[1], lines[0]
    elif regression == 'missing_close':
        lines.remove(close)
    elif regression == 'uncleared':
        lines[4] = close.replace('True', 'False')
    elif regression == 'close_after_shutdown':
        lines[4], lines[5] = lines[5], lines[4]
    elif regression == 'duplicate_attach':
        lines.insert(4, attach)
    path = tmp_path / 'private.log'
    path.write_text('\n'.join(lines) + '\n')
    observed = module.observe_integrity_lifecycle(path)
    assert observed['status'] == ('PASS' if regression == 'none' else 'FAIL'), observed
    assert observed['raw_log_exported'] is False


@pytest.mark.parametrize("flags", [(), ("--delete",)])
def test_failed_capture_deletes_owned_root_and_records_space(harness: SimpleNamespace, flags: tuple[str, ...]) -> None:
    def failed_copy(source: Path, target: Path) -> int:
        target.mkdir()
        (target / "partial").write_bytes(b"synthetic partial capture")
        raise harness.module.QaRefusal("synthetic_copy_failed")

    harness.module.copy_tree, original = failed_copy, harness.module.copy_tree
    try:
        assert harness.run(*flags) == 1
    finally:
        harness.module.copy_tree = original
    receipt = json.loads(harness.evidence.read_text())
    assert not harness.target.exists(), "failed runs must remove their owned runtime tree"
    assert receipt["runtime_tree_deleted"] is True
    assert receipt["end_to_end"] == "FAIL" and receipt["failure"] == "synthetic_copy_failed"
    expected_size, = harness.measured_sizes
    assert receipt["bytes_freed"] == receipt["runtime_tree_bytes_before_delete"] == expected_size > 0
    assert isinstance(receipt["target_free_bytes_before"], int)
    assert isinstance(receipt["target_free_bytes_after"], int)
    assert receipt["retained_path"] is None and receipt["retained_reason"] is None


def test_readonly_copy_deletion_never_follows_symlinks(harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    outside = harness.tmp_path / "outside"
    outside.mkdir(mode=0o500)
    sentinel = outside / "sentinel"
    outside.chmod(0o700)
    sentinel.write_bytes(b"keep outside bytes")
    outside.chmod(0o500)
    original_mode = outside.stat().st_mode

    def launch(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        result = harness.launch(*args, **kwargs)
        cache = harness.target / "home/gomod/pkg"
        cache.mkdir(parents=True)
        (cache / "module").write_bytes(b"synthetic go module")
        (cache / "outside-link").symlink_to(outside, target_is_directory=True)
        cache.chmod(0o555)
        cache.parent.chmod(0o555)
        return result

    monkeypatch.setattr(harness.module, "private_command", launch)
    try:
        assert harness.run("--delete") == 0, "read-only copied directories must not defeat teardown"
        receipt = json.loads(harness.evidence.read_text())
        assert receipt["runtime_tree_deleted"] is True and not harness.target.exists()
        expected_size, = harness.measured_sizes
        assert receipt["bytes_freed"] == receipt["runtime_tree_bytes_before_delete"] == expected_size > 0
        assert outside.stat().st_mode == original_mode
        assert sentinel.read_bytes() == b"keep outside bytes"
    finally:
        outside.chmod(0o700)


def test_tmp_target_is_refused_before_capture(harness: SimpleNamespace) -> None:
    with TemporaryDirectory(prefix="hr-target-refusal-", dir="/tmp") as parent:
        target = Path(parent) / "new-qa-root"
        with pytest.raises(harness.module.QaRefusal, match="^target_outside_qa_root$"):
            harness.run("--target", str(target), "--delete")
        assert not target.exists()


def test_diagnosis_retention_is_explicit_and_never_passes(harness: SimpleNamespace) -> None:
    exit_code = None
    try:
        exit_code = harness.run("--retain-for-diagnosis")
    except SystemExit as error:
        exit_code = error.code
    assert exit_code == 1, "the diagnosis flag must be accepted and report incomplete QA"
    receipt = json.loads(harness.evidence.read_text())
    assert harness.target.is_dir()
    assert receipt["runtime_tree_deleted"] is False and receipt["retain_for_diagnosis"] is True
    assert receipt["retained_path"] == str(harness.target)
    assert receipt["retained_reason"] == "retained_for_diagnosis"
    assert receipt["end_to_end"] == "FAIL" and receipt["bytes_freed"] == 0


@pytest.mark.parametrize("field", ["daemon_reaped", "private_manager_reaped", "private_bus_reaped"])
def test_unreaped_private_process_retains_with_exact_reason(
    harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, field: str,
) -> None:
    def launch(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        result = harness.launch(*args, **kwargs)
        path = harness.target / "results/observations.json"
        observations = json.loads(path.read_text())
        observations[field] = False
        harness.module.write_json(path, observations)
        return result

    monkeypatch.setattr(harness.module, "private_command", launch)
    assert harness.run("--delete") == 1
    receipt = json.loads(harness.evidence.read_text())
    assert harness.target.is_dir() and receipt["runtime_tree_deleted"] is False
    assert receipt.get("retained_reason") == "unsafe_teardown:" + field
    assert receipt["retained_path"] == str(harness.target)


def test_malformed_private_receipt_still_reports_retained_root(
    harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def launch(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        result = harness.launch(*args, **kwargs)
        (harness.target / "results/bwrap-launch.private.json").write_text("invalid json")
        return result

    monkeypatch.setattr(harness.module, "private_command", launch)
    error_name = None
    try:
        exit_code = harness.run("--delete")
    except Exception as error:
        error_name = type(error).__name__
    assert error_name is None, "teardown evidence failures must still publish a retention receipt"
    assert exit_code == 1
    receipt = json.loads(harness.evidence.read_text())
    assert receipt["retained_path"] == str(harness.target)
    assert receipt["retained_reason"].startswith("unsafe_teardown:")
    assert receipt["teardown_observation_failure"] == "JSONDecodeError"


def test_nested_mount_refuses_deletion_without_touching_files(
    harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_read = Path.read_text

    def read(path: Path, *args: object, **kwargs: object) -> str:
        value = original_read(path, *args, **kwargs)
        if path == Path("/proc/self/mountinfo"):
            value = value.rstrip() + f"\n999 1 0:1 / {harness.target}/home rw - tmpfs tmpfs rw\n"
        return value

    monkeypatch.setattr(Path, "read_text", read)
    assert harness.run("--delete") == 1, "a nested mount must retain the root"
    receipt = json.loads(harness.evidence.read_text())
    assert (harness.target / "home/executors.json").is_file()
    assert receipt["retained_reason"] == "runtime_tree_contains_mount"
    assert receipt["bytes_freed"] == 0


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    source = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(source / "scripts/qa"))
    module = importlib.import_module("runtime_copy_daemon")
    monkeypatch.setattr(module, "ORG_STARTUP_DIAGNOSTICS", [])
    monkeypatch.setattr(module, "OBSERVATIONS", {"boot_seconds": 0.1})
    monkeypatch.setattr(module, "RUN", tmp_path)
    return module


@pytest.mark.parametrize("slug", ["happyranch", "invalid/private-value"])
@pytest.mark.parametrize("stale_seconds", [1.25, 3.0])
def test_startup_error_evidence_names_original_site_without_values(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, slug: str, stale_seconds: float,
) -> None:
    from runtime.daemon import __main__ as daemon, state
    from runtime.daemon.runtime_health import RuntimeHealthMonitor

    source = Path(__file__).resolve().parents[1]
    namespace = {"sqlite3": sqlite3}
    exec(compile(
        "def startup_query():\n"
        "    conn = sqlite3.connect(':memory:')\n"
        "    conn.set_progress_handler(lambda: 1, 1)\n"
        "    try:\n"
        "        conn.execute('SELECT ?', ('private-sql-value',))\n"
        "    finally:\n"
        "        conn.close()\n",
        str(source / "runtime/infrastructure/database.py"), "exec"), namespace)
    exec(compile(
        "def from_runtime(slug):\n"
        "    private = 'private-frame-value'\n"
        "    observe_freeze()\n"
        "    startup_query()\n",
        str(source / "runtime/daemon/state.py"), "exec"), namespace)

    def classify(*args: object) -> int:
        monitor = RuntimeHealthMonitor()
        monitor._loop_thread = probe.threading.get_ident()
        monitor._heartbeat_at = probe.time.monotonic() - stale_seconds
        namespace['observe_freeze'] = monitor.sample
        try:
            namespace["from_runtime"](slug)
        except sqlite3.OperationalError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT
            assert daemon._startup_failure_reason(error) == "org_database_interrupted"
        return 0

    monkeypatch.setattr(probe, "qualified", lambda: {"daemon_start_monotonic": probe.time.monotonic()})
    monkeypatch.setattr(probe, "install_gates", lambda manifest: None)
    monkeypatch.setattr(probe, "install_cgroup_diagnostics", lambda records: None)
    monkeypatch.setattr(probe.threading, "Thread", Mock())
    # Register restoration of every global that the existing launcher wraps.
    monkeypatch.setattr(state, "_startup_failure_reason", state._startup_failure_reason)
    monkeypatch.setattr(daemon, "_startup_failure_reason", daemon._startup_failure_reason)
    monkeypatch.setattr(daemon, "_build_state", daemon._build_state)
    monkeypatch.setattr(RuntimeHealthMonitor, "watch_loop", RuntimeHealthMonitor.watch_loop)
    monkeypatch.setattr(RuntimeHealthMonitor, "serving", RuntimeHealthMonitor.serving)
    monkeypatch.setattr(RuntimeHealthMonitor, "sample", RuntimeHealthMonitor.sample)
    monkeypatch.setattr(daemon, "main", classify)
    assert probe.main() == 0
    record, = probe.ORG_STARTUP_DIAGNOSTICS
    assert record.get("org") == (slug if slug == "happyranch" else None)
    assert record.get("startup_step") == "startup_query"
    assert record.get("startup_site") == "runtime/infrastructure/database.py:5"
    encoded = json.dumps(record)
    assert "private-sql-value" not in encoded
    assert "private-frame-value" not in encoded
    assert "invalid/private-value" not in encoded
    assert str(source) not in encoded
    assert probe.OBSERVATIONS.get('loop_freeze_diagnostics'), 'stale heartbeat diagnostic missing'
    freeze, = probe.OBSERVATIONS['loop_freeze_diagnostics']
    assert freeze['stale_seconds'] >= stale_seconds
    loop_stack, = [stack for stack in freeze['stacks'] if stack['event_loop']]
    assert {'file': 'runtime/daemon/state.py', 'function': 'from_runtime', 'line': 3} in loop_stack['stack']
    encoded_freeze = json.dumps(freeze)
    assert 'private-frame-value' not in encoded_freeze
    assert 'private-sql-value' not in encoded_freeze
    assert str(source) not in encoded_freeze
    assert all(set(stack) == {'event_loop', 'stack'} for stack in freeze['stacks'])
    # Earlier warnings must not consume the bounded evidence slots before a
    # longer block occurs; retain the worst observations without copied data.
    monitor = RuntimeHealthMonitor()
    monitor._loop_thread = probe.threading.get_ident()
    for age in range(2, 12):
        monitor._heartbeat_at = probe.time.monotonic() - age
        monitor.sample()
    records = probe.OBSERVATIONS['loop_freeze_diagnostics']
    assert len(records) == 8
    assert records[0]['stale_seconds'] >= 11
    assert records[-1]['stale_seconds'] >= 4


def test_held_org_evidence_keeps_each_identity_and_its_own_failure(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch,
) -> None:
    diagnostic = {"org": "happyranch", "category": "org_database_interrupted",
                  "startup_step": "startup_query", "startup_site": "runtime/infrastructure/database.py:5"}
    probe.ORG_STARTUP_DIAGNOSTICS.append(diagnostic)
    facts = {"host_blocked": False, "blocks": {
        "org_admission:happyranch": {"cause": "org_database_interrupted"},
        "org_admission:danze": {"cause": "private-unclassified-value"},
        "host_admission:host": {"cause": "private-host-value"},
    }}
    monkeypatch.setattr(probe, "STATE", SimpleNamespace(
        orgs_snapshot=lambda: {}, admission_health_snapshot=lambda: facts))
    captured = []
    monkeypatch.setattr(probe, "write_json", lambda path, value: captured.append(dict(value)))
    probe.observe({"org": "family"})
    record, = captured
    assert record.get("held_orgs") == [
        {"org": "danze", "reason": "unclassified_inherited_hold", "startup_diagnostics": []},
        {"org": "happyranch", "reason": "org_database_interrupted", "startup_diagnostics": [diagnostic]},
    ]
    assert "private-unclassified-value" not in json.dumps(record)
    assert "private-host-value" not in json.dumps(record)


def test_unfinished_task_omits_attributes_and_records_degraded_validation(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from runtime.daemon.coding_startup_validation import EXHAUSTED
    owner = SimpleNamespace(reason=EXHAUSTED, seconds=.37, task=SimpleNamespace(done=lambda: True))
    task = SimpleNamespace(current_session_id='synthetic-session', status=SimpleNamespace(value='in_progress'))
    db = SimpleNamespace(_coding_startup_validation=owner, get_task=lambda task_id: task)
    facts = {"host_blocked": False, "blocks": {}}
    monkeypatch.setattr(probe, 'STATE', SimpleNamespace(
        orgs_snapshot=lambda: {'family': SimpleNamespace(db=db)}, admission_health_snapshot=lambda: facts))
    monkeypatch.setattr(probe, 'CGROUP_DIAGNOSTICS', [{'phase': 'native_probe_before_smoke', 'levels': []}])
    marker = {'native_scope': 'synthetic-scope', 'stub_pid': 123,
              'session_sha256': hashlib.sha256(task.current_session_id.encode()).hexdigest()}
    (probe.RUN / 'TASK-synthetic.json').write_text(json.dumps(marker))
    monkeypatch.setattr(probe.os, 'kill', lambda pid, signal: None)
    calls = []

    def http(manifest: dict, path: str, body: dict) -> tuple[int, dict]:
        calls.append((path, body))
        # This smoke org has no attribute definitions: unknown keys refuse.
        return (422, {}) if body.get('attributes') else (200, {'task_id': 'TASK-synthetic'})

    monkeypatch.setattr(probe, 'http', http)
    captured = []
    monkeypatch.setattr(probe, 'write_json', lambda path, value: captured.append(dict(value)))
    probe.observe({'org': 'family', 'agent': 'wellness', 'nonce': 'synthetic', 'scenario_phase': 'unfinished'})
    record, = captured
    assert calls == [('orgs/family/tasks', {'owner': 'wellness', 'brief': 'synthetic'})]
    assert record['unfinished_session']['started_in_copy'] is True
    assert record['coding_startup_validation'] == [{'org': 'family', 'started_degraded': True,
        'reason': EXHAUSTED, 'validation_seconds': .37, 'background_finished': True}]
    assert record['orgs_loaded_after_validation'] == 1
    assert record['orgs_held_after_validation'] == 0
