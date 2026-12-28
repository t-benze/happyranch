"""Sanitized harness observations; no daemon, providers or live runtime."""
from __future__ import annotations

import asyncio
import time
import threading
from contextlib import closing, contextmanager, ExitStack
import importlib
import hashlib
import json
import os
import re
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


@pytest.fixture(autouse=True)
def private_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tempfile
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    for key in list(os.environ):
        monkeypatch.delenv(key)
    for key in ('HOME', 'TMPDIR', 'XDG_CACHE_HOME', 'HAPPYRANCH_DAEMON_HOME'):
        directory = tmp_path / key
        directory.mkdir(mode=0o700)
        monkeypatch.setenv(key, str(directory))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')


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
    monkeypatch.setattr(module, "OWNED_CGROUP", None)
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
    'missing_close', 'uncleared', 'close_after_shutdown', 'duplicate_attach', 'zero', 'one_boot',
    'early_close', 'late_attach', 'duplicate_close', 'missing_shutdown', 'duplicate_shutdown'])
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
    elif regression == 'zero':
        lines = [load.replace('1', '0'), load.replace('1', '0'), close, shutdown]
    elif regression == 'one_boot':
        lines = lines[2:]
    elif regression == 'early_close':
        lines = [load, attach, close, load, attach, shutdown]
    elif regression == 'late_attach':
        lines = [load, attach, load, close, attach, shutdown]
    elif regression == 'duplicate_close':
        lines.insert(4, close)
    elif regression == 'missing_shutdown':
        lines.pop()
    elif regression == 'duplicate_shutdown':
        lines.append(shutdown)
    path = tmp_path / 'private.log'
    path.write_text('\n'.join(lines) + '\n')
    observed = module.observe_integrity_lifecycle(path)
    assert observed['status'] == ('PASS' if regression == 'none' else 'FAIL'), observed
    assert observed['raw_log_exported'] is False
    assert len(observed['boots']) == sum(line.startswith('private_integrity_org_load_complete') for line in lines)
    if regression in ('none', 'zero'):
        assert observed['monitor_clear_close_before_shutdown_complete'] is True


@pytest.mark.parametrize("flags", [(), ("--delete",)])
@pytest.mark.parametrize('failure', ['synthetic_copy_failed', 'sqlite_copy_failed'])
def test_failed_capture_deletes_owned_root_and_records_space(
    harness: SimpleNamespace, flags: tuple[str, ...], failure: str, capsys: pytest.CaptureFixture,
) -> None:
    alias = {'hidden-key': ['private-sql-value']}
    error = sqlite3.OperationalError('database is locked')
    error.sqlite_errorname = 'SQLITE_BUSY'
    relative = Path('capture/unique-destination.db')
    def failed_copy(source: Path, target: Path) -> int:
        target.mkdir()
        (target / "partial").write_bytes(b"synthetic partial capture")
        info = (harness.module.sqlite_failure(error, relative) if failure == 'sqlite_copy_failed'
                else {'qa_relative_path': 'private-relative-canary'})
        raise harness.module.QaRefusal(failure, {'sqlite_error': {**info, 'extra': alias}, 'alias': alias})

    harness.module.copy_tree, original = failed_copy, harness.module.copy_tree
    try:
        assert harness.run(*flags) == 1
    finally:
        harness.module.copy_tree = original
    receipt = json.loads(harness.evidence.read_text())
    assert not harness.target.exists(), "failed runs must remove their owned runtime tree"
    assert receipt["runtime_tree_deleted"] is True
    assert receipt["end_to_end"] == "FAIL" and receipt["failure"] == failure
    public = exports(harness, capsys)
    for result in (public, receipt):
        assert result['phase'] == 'capture' and 'venue_exit_code' not in result
        assert result['end_to_end'] == 'FAIL' and result['failure'] == failure
    assert receipt['runtime_tree_path'] == str(harness.target)
    if failure == 'sqlite_copy_failed':
        assert receipt['sqlite_error'] == {'qa_relative_path': str(relative), 'exception': 'OperationalError',
                                           'message': 'database is locked', 'errorname': 'SQLITE_BUSY'}
    else:
        assert 'sqlite_error' not in receipt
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
    monkeypatch.setattr(module, "STARTUP", module.Startup())
    monkeypatch.setattr(module, "START", module.START)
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
    calls = []
    with closing(load_org(skeleton(probe.RUN, slug='family'))) as org:
        monkeypatch.setattr(org.db, '_coding_startup_validation', owner, raising=False)
        record = asyncio.run(selected(probe, org, 'timely', monkeypatch, calls))
    assert calls == [('orgs/family/tasks', {'owner': 'worker', 'brief': 'private-nonce'})]
    assert record['unfinished_session']['started_in_copy'] is True
    assert record['coding_startup_validation'] == [{'org': 'family', 'started_degraded': True,
        'reason': EXHAUSTED, 'validation_seconds': .37, 'background_finished': True}]
    assert record['orgs_loaded_after_validation'] == 1
    assert record['orgs_held_after_validation'] == 0


def exports(harness: SimpleNamespace, capsys: pytest.CaptureFixture, *,
            private: dict | None = None, local_only: tuple[str, ...] = ()) -> dict:
    def unique(items: list) -> dict:
        assert len(dict(items)) == len(items)
        return dict(items)

    captured = capsys.readouterr()
    assert not captured.err
    assert stat.S_IMODE(harness.evidence.stat().st_mode) == 0o600
    for raw in (harness.evidence.read_text(), captured.out):
        parsed = json.loads(raw, object_pairs_hook=unique)
        if private:
            for value in private.values():
                # Match whole integer tokens, including quoted aliases. A PID
                # substring can occur in byte counts, hashes or temporary paths.
                if type(value) is int:
                    token = rf'''(?:^|[\s,:\[]|["']){value}(?=[\s,\]}}]|["']|$)'''
                    assert not re.search(token, raw) and not re.search(token, repr(parsed))
                else:
                    assert value not in raw and value not in repr(parsed)
        differences = parsed.get('live_comparison', {}).get('differences', [])
        hashes = [item['session_sha256'] for item in differences if 'session_sha256' in item]
        assert hashes in ([], ['d'*64])
        assert raw.count('"session_sha256"') == len(hashes) and repr(parsed).count("'session_sha256'") == len(hashes)
        for bad in ('private-relative-canary', 'hidden-key', 'private-sql-value', 'secret-canary',
                    'stub_pid', 'marker_extra', 'synthetic-session', 'private-nonce',
                    'private-agent-canary', 'private-org-canary', 'private-parameter-canary'):
            assert bad not in raw and bad not in repr(parsed)
    for restricted in (str(harness.target), 'unique-destination', 'startup_stack', 'row_sha256',
                       'session_sha256', 'retained_path', *local_only):
        assert restricted not in captured.out and restricted not in repr(parsed)
    return parsed


def retained(db: object) -> dict:
    tables = ('tasks', 'task_results', 'workflow_seq_events', 'workflow_seq_outputs', 'workflow_seq_runs')
    with db.coherent_read_view():
        return {table: [tuple(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY 1 LIMIT 512')]
                for table in tables} | {'receipts': [tuple(row) for row in db.execute(
                    "SELECT * FROM audit_log WHERE action != 'workflow_startup_validation' ORDER BY id LIMIT 5000")],
                    'fk': list(db.execute('PRAGMA foreign_key_check'))}


@pytest.mark.parametrize('case', ['progress', 'foreign', 'missing', 'invalid', 'duplicate'])
def test_wait_meter(probe: ModuleType, tmp_path: Path, case: str) -> None:
    from runtime.workflows import sequential_jobs as jobs
    from runtime.workflows.sequential_dispatch import _native_result
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    from scripts.workflow_pending_layout_cases import _classic_fixture

    with closing(_classic_fixture(tmp_path / 'meter.db', expected_org_slug='scratch')) as db:
        run = dict(id='synthetic', org_slug='scratch')
        visits = []
        with db._lock:
            for n in range(128):
                visit = dict(id=f'v{n}', task_id=f't{n}', principal='worker', assignment_id='a',
                             assignment_generation=1, input_selection_digest='1'*64, session_id=f's{n}')
                visits.append(visit)
                rid = db.execute("INSERT INTO task_results(task_id,agent,session_id,status,output_summary,"
                    "confidence_score,waiting_on_job_ids,created_at) VALUES(?,?,?,'blocked','synthetic',90,?,?)",
                    (visit['task_id'], 'worker', visit['session_id'], '["JOB-1"]', '2026-12-01T00:00:00+00:00')).lastrowid
                with db.coherent_read_view() as c:
                    digest = jobs._digest(_native_result(c, rid))
                wait = dict(format='workflow-sequential-job-wait@1', **jobs._pins(run, visit, visit['session_id']),
                            wait_result_id=rid, result_digest=digest, origin_count=1)
                if not (case == 'missing' and n == 0):
                    for _ in range(2 if n == 33 and case in ('missing', 'invalid', 'duplicate') else 1):
                        db.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?)",
                            (visit['task_id'], 'worker', jobs.WAIT, jobs._bytes(wait).decode(), '2026-12-01'))
                if case == 'invalid' and n == 0:
                    db.execute('UPDATE task_results SET confidence_score=NULL WHERE id=?', (rid,))
            with closing(db._conn.executemany(
                    "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?)",
                    ((f'x{k}', 'worker', jobs.WAIT if case == 'foreign' else 'progress',
                      jobs._bytes(dict(task_id=f'x{k}', principal='worker', wait_result_id=k+1000)).decode(),
                      '2026-12-01') for k in range(4000)))):
                db._conn.commit()
        before = retained(db)
        budget = _ReadBudget()
        completed = 0
        error = None
        counts = []
        from runtime_copy_recorder import Locator, reader_error, watching
        observed = {}
        locator = Locator(observed)
        functions = {jobs._receipt: 'receipt', jobs.discover_result: 'discover'}
        with db.observe_trace(lambda _: counts.append(1)) as outer, watching(locator, functions):
            try:
                with db.coherent_read_view() as conn, budget.startup_accounting(True), _sql_budget(conn, budget):
                    with db.observe_trace(lambda _: None) as inner, _sql_budget(conn, _ReadBudget()):
                        db.execute('SELECT 1')
                    assert not inner.failed
                    for visit in visits:
                        prior = budget.sql_steps
                        with budget.record():
                            assert jobs.discover_result(conn, run, visit, budget, wait_only=True) is None
                        assert budget.sql_steps >= prior
                        completed += 1
            except sqlite3.OperationalError as exc:
                assert case == 'foreign' and exc.sqlite_errorcode == 9
                assert time.monotonic() < budget.deadline and exc.__cause__.allowance is budget
                assert budget.sql_steps > budget.sql_limit == 2_000_000
                error = reader_error(exc)
            except ValueError as exc:
                error = getattr(exc, 'code', str(exc))
        assert counts and not outer.failed and not db.in_transaction and not locator.incomplete
        assert observed['discoveries'] == completed + int(case != 'progress')
        assert observed['locators'] == 3 * completed + int(case not in ('invalid', 'progress'))
        if case != 'invalid':
            assert 0 <= observed['first_wait_steps'] <= observed['locator_steps'] <= budget.sql_steps
        done = len(counts)
        assert before == retained(db) and len(counts) == done
        if case == 'foreign':
            assert 0 < completed < 128 and error['stage'] == 'wait'
            assert error['steps'] == budget.sql_steps and error['limit'] == 2_000_000
            assert error['dimension'] == 'sql' and error['deadline_reached'] is None
        elif case == 'progress':
            assert completed == 128 and error is None
        else:
            assert completed == (33 if case == 'duplicate' else 0)
            assert error == dict(missing='job_wait_acceptance_missing', invalid='sequential_carrier_identity_conflict',
                                 duplicate='job_wait_receipt_conflict')[case]


def skeleton(path: Path, *, light: bool = False, slug: str = 'scratch') -> Path:
    from runtime.runtime import RuntimeDir
    from runtime.daemon.routes.orgs import _seed_skeleton
    from runtime.orchestrator.agent_def import AgentDef, render_agent_text
    from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
    from runtime.orchestrator._paths import OrgPaths
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from scripts.workflow_pending_layout_cases import _classic_fixture

    root = RuntimeDir.init(path / 'runtime').orgs_dir / slug
    _seed_skeleton(root, from_example=None)
    (root / 'org/config.yaml').write_text('reviewer_agents: []\n')
    (root / 'org/teams.yaml').write_text('teams:\n  engineering:\n    manager: chief\n    workers: [worker]\n')
    for name in ('chief', 'worker'):
        agent = AgentDef(name=name, team='engineering', role='manager' if name == 'chief' else 'worker',
            executor='codex', model='gpt-5-target', reasoning_effort='high', allow_rules=(), repos={},
            enrolled_by=None, enrolled_at_task=None, enrolled_at=None, system_prompt='Synthetic no launch')
        (root / f'org/agents/{name}.md').write_text(render_agent_text(agent))
    create = initialize_fresh_org_database if light else _classic_fixture
    with closing(create(OrgPaths(root).db_path, expected_org_slug=slug)) as db:
        initialize_fresh_reviewer_agents(OrgPaths(root), db)
    return root


def load_org(root: Path, owner: dict | None = None) -> object:
    from runtime.config import Settings
    from runtime.daemon.org_state import OrgState
    return OrgState.load(slug=root.name, root=root, settings=Settings(),
                         attachment_owner={'startup_acquisition': True} if owner is None else owner)


@contextmanager
def deadline_input(enabled: bool) -> Iterator[list]:
    from runtime.infrastructure import workflow_schema_load as load
    from runtime.workflows.sequential_history import _ReadBudget
    delayed = []
    def pause(frame: object, event: str, result: object) -> None:
        if event == 'call' and frame.f_code is _ReadBudget.progress.__code__ and not delayed:
            parent = frame.f_back
            while parent is not None:
                if parent.f_code is load._complete_sequential.__code__:
                    delayed.append(True)
                    time.sleep(5.06)
                    return
                parent = parent.f_back

    previous = sys.getprofile()
    try:
        if enabled:
            sys.setprofile(pause)
        yield delayed
    finally:
        sys.setprofile(previous)


@pytest.mark.parametrize('case', ['light', 'classic', 'engine1', 'normal', 'deadline', 'invalid', 'nonstartup'])
def test_startup_reader(probe: ModuleType, tmp_path: Path, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.daemon.coding_startup_validation import PENDING, reason
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    from runtime.infrastructure import workflow_schema_load as load
    from scripts.workflow_storage_fixture import populate_sequential

    root = skeleton(tmp_path, light=case in ('light', 'engine1'))
    with closing(load_org(root)) as org:
        if case not in ('classic', 'light'):
            with org.db._lock:
                populate_sequential(org.db, settled=True)
                if case == 'invalid':
                    org.db.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                                   "VALUES('','daemon','coding_unrecognized','{}','2026-12-01')")
                    org.db._conn.commit()
        before = retained(org.db)

    observed = probe.Startup()
    owner = {'startup_acquisition': case != 'nonstartup'}
    with observed.watch():
        assert load._default_policy()
        try:
            with deadline_input(case in ('deadline', 'invalid', 'nonstartup')) as delayed:
                org = load_org(root, owner)
        except sqlite3.OperationalError as error:
            assert case == 'nonstartup' and error.sqlite_errorcode == 9
            record = observed.records['scratch']
            assert record['schema_only'] is True
            assert delayed and record['error']['dimension'] == 'deadline'
            assert not record['acquisition'] and record['deadline_predicate'] is None
            assert not record['eligible'] and not record['defer_attempted'] and owner['load_db_closed']
            return
        with closing(org):
            record = observed.records['scratch']
            assert record['schema_only'] is True
            assert not observed.incomplete and load._default_policy()
            assert record['selection'] == ('light' if case == 'light' else 'full'), record
            assert record['pending'] is (case in ('light', 'engine1'))
            if case in ('light', 'engine1'):
                assert record['operational'] is (case == 'light')
            assert record['light_pending'] is org._workflow_light_audit_pending is (case == 'light')
            assert bool(record['light_reads']) == (case == 'light')
            holds = []
            state = SimpleNamespace(runtime=SimpleNamespace(root=tmp_path), queue=TaskQueue(),
                orgs_snapshot=lambda: {'scratch': org}, _hold_startup_orgs=holds.append)
            if case in ('deadline', 'invalid'):
                assert delayed and reason(org.db) == PENDING
                assert record['defer_attempted'] and record['installed'] and record['eligible']
                assert record['deadline_predicate'] is True and record['transaction'] is False
                info = record['error']
                assert info['dimension'] == 'deadline' and info['sqlite_code'] == 9 and info['deadline_reached']
                assert info['original_meter'] and info['steps'] <= info['limit'] == 2_000_000
                validation = org.db._coding_startup_validation
                asyncio.run(asyncio.wait_for(validation.run(state, org), 8))
                expected = 'unavailable' if case == 'invalid' else 'validated'
                assert record['degraded_audit'] == 'degraded' and record['final_audit'] == expected
                rows = org.db.execute("SELECT agent,payload FROM audit_log WHERE action="
                                      "'workflow_startup_validation' ORDER BY id LIMIT 3").fetchall()
                first, last = [json.loads(r[1]) for r in rows]
                assert all(r[0] == 'daemon' for r in rows) and first['org_slug'] == last['org_slug'] == 'scratch'
                assert first['reason'] == PENDING and first['outcome'] == 'degraded'
                assert last['outcome'] == expected and last['validation_seconds'] >= 0
                assert last['reason'] == reason(org.db) == ('coding_startup_validation_invalid' if case == 'invalid' else None)
                assert bool(holds) == org._startup_publication_held == (case == 'invalid')
            else:
                assert not record['installed'] and not record['defer_attempted'] and reason(org.db) is None
                calls = []
                async def invoke(*args: object) -> dict:
                    calls.append(args[0])
                    return {'outcome': 'incomplete'}
                async def attach() -> None:
                    consumers(probe, {}, monkeypatch)
                    monitor = OrgIntegrityMonitor(state)
                    monitor.launch(None)
                    assert not monitor.tasks and OrgIntegrityMonitor.run_pass is probe.parked
                    monkeypatch.setattr(monitor, 'invoke', invoke)
                    try:
                        monitor.launch_light_attach(org)
                        monitor.launch_light_attach(org)
                        assert len(monitor.tasks) == int(case == 'light')
                        await asyncio.gather(*monitor.tasks)
                        assert not org._workflow_light_audit_pending and not monitor.attempted
                    finally:
                        await monitor.close()
                asyncio.run(asyncio.wait_for(attach(), 3))
                assert calls == (['logical'] if case == 'light' else [])
            after = retained(org.db)
            assert after['receipts'][:len(before['receipts'])] == before['receipts']
            added = [row[3] for row in after['receipts'][len(before['receipts']):]]
            assert added == (['team_move_native_writer'] * 2 if delayed else [])
            after['receipts'] = after['receipts'][:len(before['receipts'])]
            assert not org.db.in_transaction and before == after


@contextmanager
def interrupted_load(probe: ModuleType, root: Path, case: str, monkeypatch: pytest.MonkeyPatch,
                     *, smoke: str | None = None) -> Iterator:
    from runtime.config import Settings
    from runtime.runtime import RuntimeDir
    from runtime.daemon import state
    from runtime.infrastructure.workflow_schema_load import _LoadValidation, _current
    from runtime.platform import backend_factory
    from runtime.platform.linux_systemd import LinuxSystemdBackend
    from runtime.workflows import sequential_history as history
    from runtime.workflows._read_exhaustion import ReadExhaustion

    faults = {root.name: case}
    loaded = set()
    if smoke:
        faults['without-cause'] = 'absent'
        skeleton(probe.RUN, slug='without-cause')
        if smoke != root.name:
            skeleton(probe.RUN, light=True, slug=smoke)
            loaded.add(smoke)
    failed = {}
    direct = {}
    def fault(conn: object, table: str, metadata: tuple, budget: object) -> None:
        slug = _current.get().org_slug
        assert conn.in_transaction and slug not in failed
        error = sqlite3.OperationalError('secret-canary')
        error.sqlite_errorcode = 9
        failed[slug] = error
        kind = faults[slug]
        if kind == 'absent':
            raise error
        if kind == 'other':
            try:
                raise ReadExhaustion('interrupted', budget, 'deadline', 0, 0)
            except ReadExhaustion:
                raise error from LookupError('secret-canary')
        if kind == 'sql':
            budget.sql_steps = 2_001_000
        raise error from ReadExhaustion('interrupted', budget, 'sql' if kind == 'sql' else 'deadline', 0, 0)

    real = _LoadValidation.read_layout
    def borrow(self: object, conn: object, **kwargs: object) -> object:
        try:
            return real(self, conn, **kwargs)
        except sqlite3.OperationalError:
            assert not conn.in_transaction
            with closing(conn.execute('BEGIN')):
                raise

    original = state._startup_failure_reason
    def reason(exc: Exception) -> str:
        site = probe.startup_failure_site(exc)
        slug = site['org']
        assert slug not in direct
        direct[slug] = exc is failed[slug]
        probe.ORG_STARTUP_DIAGNOSTICS.append(dict(category=original(exc), **site))
        return original(exc)

    observed = probe.Startup()
    with monkeypatch.context() as local:
        local.setattr(backend_factory, 'select_session_backend', LinuxSystemdBackend)
        local.setattr(state, '_startup_failure_reason', reason)
        local.setattr(history, '_rows', fault)
        if case == 'transaction':
            local.setattr(_LoadValidation, 'read_layout', borrow)
        if case == 'structure':
            local.setattr(history, 'read_sequential_layout', Mock(side_effect=ValueError('synthetic')))
        with observed.watch():
            daemon = state.DaemonState.from_runtime(RuntimeDir(root.parent.parent), Settings())
    try:
        record = observed.records['scratch']
        assert record['schema_only'] is True
        assert not observed.incomplete and failed.keys() == faults.keys()
        assert direct == {slug: kind != 'structure' for slug, kind in faults.items()}
        assert daemon.broken_orgs == {slug: 'org_load_refused' if kind == 'structure'
                                     else 'org_database_interrupted' for slug, kind in faults.items()}
        assert set(daemon.orgs_snapshot()) == loaded and not daemon._attachment_owners
        assert record['selection'] == 'full' and record['acquisition'] and not record['installed']
        assert record['eligible'] == record['defer_attempted'] == (case == 'structure')
        assert record['transaction'] is (case == 'transaction')
        assert record['deadline_predicate'] is (case in ('transaction', 'structure'))
        info = record['error']
        assert info['sqlite_code'] == 9 and info['cause'] == (case if case in ('absent','other') else 'exhaustion')
        assert info['original_meter'] is (case not in ('absent','other'))
        if case == 'sql':
            assert info['steps'] == 2_001_000 and info['limit'] == 2_000_000
            assert info['dimension'] == 'sql' and info['deadline_reached'] is None
        with closing(sqlite3.connect((root / 'happyranch.db').as_uri()+'?mode=ro', uri=True)) as conn:
            with closing(conn.execute("SELECT count(*) FROM audit_log WHERE action='workflow_startup_validation'")) as rows:
                assert rows.fetchone()[0] == 0
        yield daemon, observed
    finally:
        asyncio.run(asyncio.wait_for(daemon.close_all(), 5))


@pytest.mark.parametrize('case', ['sql', 'absent', 'other', 'transaction', 'structure'])
def test_startup_hold(probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    with interrupted_load(probe, skeleton(tmp_path), case, monkeypatch) as (daemon, observed):
        assert observed.records['scratch']['degraded_audit'] is None


def consumers(probe: ModuleType, manifest: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    from runtime.orchestrator.orchestrator import Orchestrator
    for cls, name in [(Dispatcher, 'task_admission_allowed'), (Orchestrator, 'run_step'),
                      (OrgIntegrityMonitor, 'launch'), (OrgIntegrityMonitor, 'run_pass')]:
        monkeypatch.setattr(cls, name, getattr(cls, name))
    probe.install_consumers(manifest)


# The real stub consumes stdin and queries the committed synthetic DB. The
# child sees only fixture namespace files and an inert daemon-liveness sink.
STUB = """
import os, runpy, sys, time
from pathlib import Path
from unittest.mock import patch
base = Path.cwd()
stub = sys.argv[1]
sys.argv = [stub]
module = runpy.run_path(stub)
read = Path.read_text
def private(p, *args, **kw):
    if str(p) == '/proc/1/comm': return 'bwrap'
    if str(p) == '/proc/self/cgroup': return '0::/happyranch-session-synthetic.scope'
    if str(p).startswith('/run/hr-qa/'): return read(base / p.name)
    return read(p, *args, **kw)
def local(path):
    return base if path == '/run/hr-qa' else Path(path)
def gone(pid, sig):
    assert (pid,sig) == (123,0)
    if (base / 'release').exists() or time.monotonic() > deadline:
        raise ProcessLookupError
deadline = time.monotonic()+10
module['main'].__globals__['Path'] = local
with patch.object(Path,'read_text',private), patch.object(os,'kill',gone):
    raise SystemExit(module['main']())
"""


# Keep the real stub behind a distinct launcher. The launcher owns the wait,
# and the test reaps the launcher after the usual bounded EOF exchange.
LAUNCHER = """
import subprocess, sys
from pathlib import Path
child = subprocess.Popen(sys.argv[1:])
Path('child').write_text(str(child.pid))
code = child.wait(timeout=12)
Path('reaped').write_text(str(child.pid))
raise SystemExit(code)
"""
DESCENDANTS = ('descendant', 'omitted', 'mismatch')
CLOSING = ('closing-high', 'closing-max', 'closing-pids', 'closing-error', 'opening-only')
MARKERS = (*DESCENDANTS, *CLOSING, 'no-start', 'timely', 'stale', 'flag', 'reused', 'gone',
           'unknown', 'sibling', 'generation_changed', 'memory.high', 'memory.max', 'pids.max',
           'unreadable', 'late')


def synthetic_host(tmp: Path, org: object, manifest: dict, case: str, monkeypatch: pytest.MonkeyPatch,
                   reached: threading.Event, release: threading.Event, children: list, witness: list) -> object:
    from runtime.orchestrator import host_supervisor as host, executors
    from runtime.platform.linux_systemd import LinuxSystemdBackend, _UnitState
    from runtime.platform.enforcement_policy import TASK_ENFORCEMENT_POLICY as policy
    from runtime.platform.session_backend import Receipt, CleanupStatus, LaunchSpec
    from runtime.daemon import sessions

    backend = LinuxSystemdBackend(cgroup_root=tmp)
    supervisor = host.build_default_host_supervisor(backend=backend)
    monkeypatch.setattr(sessions, 'OrgFenceGuardian', Mock())
    if case in ('no-start', 'markerless-no-start'):
        monkeypatch.setattr(backend._census, 'start_identity', lambda _: None)
    monkeypatch.setattr(backend, '_start_exit_capture', Mock())
    monkeypatch.setattr(backend, '_safe_stop', Mock())
    monkeypatch.setattr(backend, 'abandon', Mock())
    monkeypatch.setattr(backend, 'finish', Mock(return_value=Receipt(backend.name, 'success',
                                                                    CleanupStatus.CLEAN, 0, True, .1)))
    monkeypatch.setattr(backend, '_wait_for_cgroup', lambda *_: None if case == 'exit' else '/scope')
    monkeypatch.setattr(backend, '_control_group_of', lambda *_: '/scope')
    unit = _UnitState('active', 'running', 'ok', 'a'*32, '/scope')
    monkeypatch.setattr(backend, '_cleanup_unit', lambda *_: unit)
    leaf = tmp / 'scope'
    leaf.mkdir()
    for name, value in [('memory.high', policy.memory_high_bytes), ('memory.max', policy.memory_max_bytes),
                        ('pids.max', policy.tasks_max)]:
        (leaf / name).write_text(str(value)+'\n')
    if case == 'reject':
        (leaf / 'memory.high').write_text('0')
    stub = Path(__file__).resolve().parent / 'qa/runtime_copy_stub.py'
    def spawn(*args: object, **kwargs: object) -> object:
        witness.append('spawn')
        if case in ('exit', 'reject'):
            return Mock(poll=lambda: 0)
        command = [sys.executable, '-I', '-c', STUB, str(stub)]
        if case in DESCENDANTS:
            command = [sys.executable, '-I', '-c', LAUNCHER, *command]
        child = subprocess.Popen(command, text=True, cwd=tmp, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        children.append(child)
        (leaf / 'cgroup.procs').write_text(str(child.pid)+'\n')
        if case == 'early':
            marker.write_text(json.dumps(dict(stub_pid=child.pid, native_scope=True,
                session_sha256=hashlib.sha256(inv.session_id.encode()).hexdigest())))
            reached.set()
            assert release.wait(8)
            marker.unlink()
        return child

    monkeypatch.setattr(backend, '_systemd_run_scope', spawn)
    original = host.AdmissionLease.release
    def released(lease: object) -> None:
        original(lease)
        witness.append('released')
    monkeypatch.setattr(host.AdmissionLease, 'release', released)
    read = backend._read_file
    def limits(cg: str, name: str) -> str | None:
        if name == 'memory.high':
            witness.append('check')
        return read(cg, name)
    monkeypatch.setattr(backend, '_read_file', limits)

    def run(invocation: object) -> None:
        nonlocal marker, inv
        inv = invocation
        marker = tmp / (inv.task.id + '.json')
        spec = inv.last_spec = LaunchSpec(('synthetic',))
        request = host.AdmissionRequest(org.slug, 'task', inv.task.id, 'codex', agent_id=inv.agent,
                                        move_reservation=inv.move_reservation)
        if case == 'cancel':
            request.cancellation.cancel()

        def body(running: object) -> object:
            witness.append('body')
            assert running.process is children[0] and not marker.exists()
            if case in ('absent', 'changed', 'markerless-no-start'):
                if case == 'changed':
                    (leaf / 'memory.high').write_text('0')
                reached.set()
                assert release.wait(8)
            result = executors._run_command(['synthetic'], tmp, inv.session_id, 12,
                input_text=manifest['nonce'], running=running, provider='codex')
            assert result.success, result.error
            witness.append('eof')
            return host.LaunchResult(True, .1, 0)

        outcome = supervisor.run(request, launch_spec=spec, launch_body=body,
                                 final_prelaunch_validator=inv, timeout=3)
        if case == 'cancel':
            assert outcome.cancelled_while_queued
    marker = inv = None
    return run, backend


async def selected(probe: ModuleType, org: object, case: str, monkeypatch: pytest.MonkeyPatch,
                   calls: list | None = None, companion: object = None, health: object = None,
                   private: dict | None = None) -> dict:
    from runtime.daemon.routes.tasks import submit_task, SubmitTask
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.orchestrator import run_step, task_pause
    from runtime.org_secrets.names import SecretError

    tmp = probe.RUN
    orch = org.orchestrator
    queue = TaskQueue()
    loop = asyncio.get_running_loop()
    queue.bind_loop(loop)
    orch.attach_queue(queue)
    state = SimpleNamespace(queue=queue, is_idle=False, get_org=lambda _: org, orgs_snapshot=lambda: {org.slug: org},
                            admission_health_snapshot=lambda: dict(host_blocked=False, blocks={}))
    if companion:
        state.orgs_snapshot = lambda: {org.slug: org, companion.slug: companion}
    if health:
        state.admission_health_snapshot = health
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(daemon=state)), headers={})
    monkeypatch.setattr(probe, 'STATE', state)
    monkeypatch.setattr(probe, 'CGROUP_DIAGNOSTICS', [dict(phase='native_probe_before_smoke', levels=[])])
    manifest = dict(org=org.slug, agent='worker', nonce='private-nonce', scenario_phase='unfinished',
                    namespaces={'pid':'synthetic'}, active_runtime=str(org.root.parent.parent),
                    producer_daemon_pid=123, cgroup_identity=[tmp.stat().st_dev, tmp.stat().st_ino])
    (tmp / 'qualified.json').write_text(json.dumps(manifest))
    consumers(probe, manifest, monkeypatch)
    if case == 'generation':
        monkeypatch.setattr(org.db, 'classify_authority_policy_v2_root_dispatch_for_enqueue',
                            lambda *_: SimpleNamespace(kind='unreadable'))
    if case == 'closed':
        queue.close_admission()
    ready = []
    original = orch._org_secrets._values
    def values(*args: object, **kwargs: object) -> object:
        if sys._getframe(2).f_code.co_name == 'ready':
            ready.append(True)
            if (case, len(ready)) in [('dispatch', 1), ('run', 2)]:
                raise SecretError('key_locked', 423)
        return original(*args, **kwargs)
    monkeypatch.setattr(orch._org_secrets, '_values', values)
    reached, release, response = threading.Event(), threading.Event(), threading.Event()
    children, witness, submissions, inserts, removals, workers = [], [], [], [], [], []
    probes = []
    def signal_zero(pid: int, sig: int) -> None:
        assert len(children) == 1 and sig == 0
        assert pid == (int((tmp / 'child').read_text()) if case in DESCENDANTS else children[0].pid)
        probes.append(True)
    monkeypatch.setattr(probe, 'os', SimpleNamespace(kill=signal_zero))
    launch, backend = synthetic_host(tmp, org, manifest, case, monkeypatch, reached, release, children, witness)
    if case == 'before':
        def stop_at_eligibility(self: object) -> None:
            reached.set()
            assert release.wait(8)
            raise task_pause.DeferredRootPause()
        # Hold the actual prepare call open, outside the writer.
        monkeypatch.setattr(task_pause.TaskInvocation, '_prepare', stop_at_eligibility)

    def body(owned: object, tid: str, metadata: dict) -> None:
        assert case != 'deferred'
        inv = task_pause.current_invocation()
        assert inv.prepare_complete and inv.task.id == tid
        if case in ('prepared', 'committed'):
            if case == 'committed':
                assert inv.commit()
            reached.set()
            assert release.wait(8)
        else:
            launch(inv)
    monkeypatch.setattr(run_step, '_run_step_body', body)
    dispatcher = Dispatcher(state)
    for instance, method, events in [(queue._queue, '_put', inserts), (queue._queue, '_get', removals),
                                      (dispatcher, 'worker_started', workers)]:
        original_call = getattr(instance, method)
        def counted(*args: object, fn: object = original_call, log: list = events, **kwargs: object) -> object:
            value = fn(*args, **kwargs)
            log.append(args[0] if args else value)
            return value
        monkeypatch.setattr(instance, method, counted)
    submitted = asyncio.Event()
    def http(m: dict, route: str, payload: dict) -> tuple:
        if calls is not None:
            calls.append((route, payload))
        assert payload == {'owner': 'worker', 'brief': manifest['nonce']}
        if case in ('timely','before'):
            from runtime.daemon.routes.tasks import persist_root_task
            other = persist_root_task(org, SubmitTask(owner='worker', brief='wrong-nonce'), admit_attributes=True)
            assert not probe.task_allowed(org.slug, other.id, manifest)
        reply = asyncio.run_coroutine_threadsafe(submit_task(SubmitTask(**payload), org, request), loop).result(5)
        submissions.append(reply['task_id'])
        loop.call_soon_threadsafe(submitted.set)
        if case == 'before':
            assert reached.wait(6)
        return 200, reply

    class Clock:
        now = 0.
        def monotonic(self) -> float:
            return self.now

        def sleep(self, seconds: float) -> None:
            response.set()
            assert reached.wait(8)
            self.now = 1. if case in MARKERS and not self.now else 40.
    monkeypatch.setattr(probe, 'http', http)
    monkeypatch.setattr(probe, 'time', Clock())
    monkeypatch.setattr(probe, 'START', 0.)
    observer = asyncio.create_task(asyncio.to_thread(probe.observe, manifest))
    work = None
    try:
        await asyncio.wait_for(submitted.wait(), 6)
        tid, = submissions
        if case != 'before':
            assert await asyncio.to_thread(response.wait, 2)
        if case in ('generation', 'closed', 'withheld'):
            reached.set()
        else:
            item = queue._queue.get_nowait()
            assert item is inserts[0] is removals[0] and item[:2] == (org.slug, tid)
            if case in ('timely', 'before'):
                queue.enqueue('foreign', tid)
                assert queue._queue.get_nowait()[:2] == ('foreign', tid)
                queue._queue.task_done()
            if case == 'deferred':
                monkeypatch.setattr(orch._team_moves, '_teams_reader', lambda: None)
            work = queue._submit(dispatcher, item)
            assert work.attachment is org
            if case == 'deferred':
                await asyncio.wait_for(asyncio.shield(work.task), 7)
                await asyncio.wait_for(queue._queue.join(), 2)
                assert work.run.done() and not work.failures and not org._native_task_users
                assert tid in orch._team_moves._deferred and not witness
                reached.set()
            elif case in ('dispatch', 'run', 'cancel', 'reject', 'exit'):
                await asyncio.wait_for(asyncio.shield(work.task), 5)
                reached.set()
            elif case in MARKERS:
                marker = tmp / (tid + '.json')
                async with asyncio.timeout(6):
                    while not marker.exists() and not work.task.done():
                        await asyncio.sleep(.01)
                assert marker.exists(), (witness, work.failures)
                actual = json.loads(marker.read_text())
                assert actual['task_id'] == tid
                if case in DESCENDANTS:
                    parent = backend._reader.read_process(children[0].pid)
                    pid = int((tmp / 'child').read_text())
                    child = backend._reader.read_process(pid)
                    assert child.ppid == parent.pid and pid == actual['stub_pid']
                    assert child.start_identity == actual['stub_start']
                    (tmp / 'scope/cgroup.procs').write_text(f'{parent.pid}\n{pid}\n')
                    monkeypatch.setattr(backend._reader, 'read_all',
                                        lambda: [parent] if case == 'omitted' else [parent, child])
                    if case == 'mismatch':
                        actual['stub_start'] = str(int(child.start_identity) + 1)
                else:
                    assert actual['stub_pid'] == children[0].pid
                if case in CLOSING:
                    # Start after launch and enforcement. Repeat the same fault
                    # on both the timely attempt and the diagnostic cutoff.
                    name = {'closing-max': 'memory.max', 'closing-pids': 'pids.max',
                            'closing-error': 'pids.max'}.get(case, 'memory.high')
                    path = tmp / 'scope' / name
                    original_limit = path.read_text()
                    read_unit = backend._cleanup_unit
                    passes = []

                    def change_leaf(*args: object) -> object:
                        assert children[0].poll() is None and witness.count('check') == 1
                        closing_pass = len(passes) % 2 == 1
                        passes.append(probe.time.now)
                        if closing_pass and case == 'closing-error':
                            path.unlink()
                        elif closing_pass == (case != 'opening-only'):
                            path.write_text('0\n')
                        else:
                            path.write_text(original_limit)
                        return read_unit(*args)
                    monkeypatch.setattr(backend, '_cleanup_unit', change_leaf)
                assert actual['session_sha256'] == hashlib.sha256(org.db.get_task(tid).current_session_id.encode()).hexdigest()
                actual['marker_extra'] = {'hidden-key': ['secret-canary']}
                if case == 'stale':
                    actual['session_sha256'] = 'b'*64
                if case == 'flag':
                    actual['native_scope'] = False
                if case == 'reused':
                    actual['stub_start'] = '0'
                if case == 'unknown':
                    monkeypatch.setattr(backend._reader, 'read_process', lambda pid: None)
                if case == 'gone':
                    (tmp / 'release').touch()
                    await asyncio.wait_for(asyncio.shield(work.task), 5)
                if case == 'sibling':
                    (tmp / 'scope/cgroup.procs').write_text('')
                if case == 'generation_changed':
                    from runtime.platform.linux_systemd import _UnitState
                    monkeypatch.setattr(backend, '_cleanup_unit', lambda *_:
                                        _UnitState('active', 'running', 'ok', 'b'*32, '/scope'))
                if case == 'late':
                    read_unit = backend._cleanup_unit
                    def after_deadline(*args: object) -> object:
                        probe.time.now = 40.01
                        return read_unit(*args)
                    monkeypatch.setattr(backend, '_cleanup_unit', after_deadline)
                if case in ('memory.high', 'memory.max', 'pids.max'):
                    (tmp / 'scope' / case).write_text('0')
                if case == 'unreadable':
                    (tmp / 'scope/pids.max').unlink()
                marker.write_text(json.dumps(actual))
                reached.set()
        await asyncio.wait_for(asyncio.shield(observer), 9)
        output = json.loads((tmp / 'observations.json').read_text())
        assert sum(i[:2] == (org.slug, tid) for i in inserts) == int(case not in ('generation', 'closed'))
        assert sum(i[:2] == (org.slug, tid) for i in removals) == int(case not in ('generation', 'closed', 'withheld'))
        assert len(workers) == int(case not in ('generation', 'closed', 'withheld', 'dispatch'))
        assert (tid in orch._team_moves._deferred) == (case in ('dispatch', 'run', 'deferred'))
        task = org.db.get_task(tid)
        assert not org.db.in_transaction
        if case in ('before', 'deferred'):
            assert not org.db.execute('SELECT 1 FROM task_pause_controls WHERE root_task_id=?', (tid,)).fetchone()
        if case in ('prepared', 'committed', 'timely', 'changed', 'absent', 'early'):
            with org.db.coherent_read_view():
                row = org.db._task_pause_store.row_uncommitted(tid)
                entry, = row['journal']['entries']
            committed = case not in ('before', 'prepared')
            assert entry['phase'] == ('possible_launch' if committed else 'prepared')
            assert task.current_session_id == (entry['session_id'] if committed else None)
        if private is not None:
            private['task'] = tid
            if children:
                sid = task.current_session_id
                private.update(pid=children[0].pid, session=sid, digest=hashlib.sha256(sid.encode()).hexdigest())
        info = output['unfinished_observation']
        trace = info['trace']
        success = case in ('timely', 'descendant')
        assert probes == ([True] if success else [])
        assert trace['joined'] and info['status'] == task.status.value, trace
        if case in ('generation', 'closed', 'withheld', 'dispatch', 'run', 'before', 'deferred', 'prepared'):
            assert info['status'] == 'pending' and info['session_present'] is False
        if case in ('committed', 'early', 'absent', 'changed', 'markerless-no-start', *MARKERS):
            assert info['status'] == 'in_progress' and info['claim_match'] is True
        if case in ('committed', 'absent', 'changed', 'markerless-no-start'):
            assert info['marker_present'] is False and info['digest_match'] is None
        if case == 'prepared':
            assert trace['missing'] == 'commit' and info['live'] is None
        if case == 'committed':
            assert trace['missing'] == 'launch' and info['live'] is info['membership'] is None
        if case == 'early':
            assert info['marker_present'] and 'binding' not in trace['steps']
        assert info['session_present'] == bool(task.current_session_id)
        steps = trace['steps']
        assert steps['persist'] and steps['pause'] and steps['ownership'] and steps['publisher']
        if case in ('generation', 'closed', 'withheld'):
            assert trace['missing'] == {'generation':'classification', 'closed':'put', 'withheld':'dequeue'}[case]
            assert trace['refusal'] == {'generation':'classification', 'closed':'put', 'withheld':None}[case]
            if case != 'generation':
                assert steps['classification'] and steps['receipt'] and steps['enqueue']
            if case == 'withheld':
                assert trace['last'] == 'put'
        else:
            assert steps['put'] and steps['dequeue'] and steps['attachment'] and steps['filter']
            if case in ('dispatch', 'run'):
                assert trace['refusal'] == ('dispatcher_ready' if case == 'dispatch' else 'run_ready')
                assert 'prepare' not in steps
            else:
                assert steps['worker'] and steps['run_filter'] and steps['run_ready'] and steps['eligible']
                if case in ('before', 'deferred'):
                    assert trace['last'] == 'eligible' and trace['missing'] == 'prepare'
                    assert trace['in_flight'] is (case == 'before')
                    assert steps['prepare'] is None and trace['refusal'] is None
                    assert work.task.done() is (case == 'deferred')
                else:
                    assert steps['prepare'] is True
                if case in ('prepared', 'before', 'deferred', 'committed'):
                    assert 'grant' not in steps and steps.get('commit', False) == (case == 'committed')
                elif case == 'cancel':
                    assert trace['refusal'] == 'grant' and 'backend_prepare' not in steps
                else:
                    assert steps['grant'] and steps['backend_prepare'] and steps['commit'] and steps['launch']
                    if case != 'early':
                        assert witness.count('check') == 1
                        assert steps['enforcement'] == (case != 'reject')
                        assert (steps['binding'] if 'binding' in steps else False) == (case not in ('exit', 'reject'))
        if success:
            assert output['unfinished_session']['started_in_copy'] and info['timely'] and info['marker_valid']
            assert info['digest_match'] and info['scope_flag'] and trace['missing'] is None
        else:
            assert 'unfinished_session' not in output and not info['timely']
            assert output['failure'] == ('ProcessLookupError' if case == 'gone' else 'unfinished_session_not_observed')
        if case in MARKERS:
            assert info['marker_present'] and info['marker_valid'] and info['task_match']
            assert info['scope_flag'] is (case != 'flag') and info['digest_match'] is (case != 'stale')
            unknown = case in ('gone', 'unknown', 'no-start', 'omitted')
            assert info['identity'] is (None if unknown else case not in ('reused', 'mismatch'))
            assert info['live'] is (None if case in ('unknown', 'omitted') else case != 'gone')
            assert info['generation'] is (case != 'generation_changed')
            assert info['membership'] is (case not in ('sibling','generation_changed'))
            for key in ('memory.high','memory.max','pids.max'):
                if case in CLOSING:
                    affected = {'closing-high': 'memory.high', 'closing-max': 'memory.max',
                                'closing-pids': 'pids.max', 'closing-error': 'pids.max',
                                'opening-only': 'memory.high'}
                    comparison = None if case == 'closing-error' else False
                    assert info[key] is (comparison if key == affected[case] else True)
                else:
                    assert info[key] is (None if case == 'unreadable' and key == 'pids.max' else key != case)
        if case in CLOSING:
            assert passes == [1., 1., 40., 40.]
        if case == 'markerless-no-start':
            assert info['generation'] and info['live'] and info['membership']
            assert info['identity'] is None and info['memory.high'] and info['memory.max'] and info['pids.max']
        if case in ('absent', 'changed', 'timely'):
            assert info['live'] and info['identity'] and info['membership'] and info['generation']
            assert info['memory.high'] is (case != 'changed') and info['memory.max'] and info['pids.max']
            assert info['marker_present'] is (case == 'timely')
        return output
    finally:
        release.set()
        (tmp / 'release').touch()
        try:
            if work is not None:
                await asyncio.wait_for(asyncio.shield(work.task), 14)
                assert not work.failures, work.failures
            while not queue._queue.empty():
                queue._queue.get_nowait()
                queue._queue.task_done()
            await asyncio.wait_for(queue._queue.join(), 2)
            assert not org._native_task_users
            if case == 'cancel':
                assert not witness
            if 'spawn' in witness:
                assert witness.count('released') == 1
            if children:
                assert witness == ['spawn', 'check', 'body', 'eof', 'released']
        finally:
            await asyncio.wait_for(asyncio.shield(observer), 10)
            for child in children:
                if child.poll() is None:
                    child.communicate('', timeout=12)
                assert child.wait(2) == 0
                if case in DESCENDANTS:
                    assert (tmp / 'reaped').read_text() == (tmp / 'child').read_text()


@pytest.mark.parametrize('case', ['generation', 'closed', 'withheld', 'dispatch', 'run', 'before', 'deferred', 'prepared',
                                  'committed', 'cancel', 'exit', 'reject', 'early', 'absent', 'changed', 'markerless-no-start', *MARKERS])
def test_selected_publication(probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                              case: str, harness: SimpleNamespace, capsys: pytest.CaptureFixture) -> None:
    with closing(load_org(skeleton(tmp_path))) as org:
        setup = asyncio.run(selected(probe, org, case, monkeypatch))
    if case not in ('timely', 'descendant'):
        intents = []
        no_recovery = Mock(side_effect=AssertionError('unexpected recovery'))
        monkeypatch.setattr(harness.module, 'private_command',
                            inner_command(harness, setup, no_recovery, intents, case, monkeypatch))
        capsys.readouterr()
        assert harness.run() == 1
        diagnostic = intents.pop()
        assert not intents and not no_recovery.called and 'unfinished_session_setup_failed' in diagnostic
        result = exports(harness, capsys)
        assert result['failure'] == 'unfinished_session_setup_failed'
        assert result['unfinished_session_setup']['failure'] == setup['failure']
        assert result['runtime_tree_deleted'] and not harness.target.exists()


def inner_command(harness: SimpleNamespace, setup: dict, recovery: object, intents: list,
                  case: str, monkeypatch: pytest.MonkeyPatch) -> object:
    """Supply only namespace, manager and process effects to the actual phase owner."""
    import struct
    module = harness.module
    tmp = harness.tmp_path / 'private'
    tmp.mkdir()
    results = harness.target / 'results'
    group = tmp / 'sys/fs/cgroup'
    group.mkdir(parents=True)
    for name, value in [('cgroup.controllers','cpu memory pids'),('cgroup.procs','')]:
        (group / name).write_text(value)
    (tmp / 'proc/self').mkdir(parents=True)
    (tmp / 'proc/self/cgroup').write_text('0::/')
    (tmp / 'proc/71').mkdir()
    (tmp / 'proc/71/cgroup').write_text('0::/owned')
    (tmp / 'run').mkdir()
    (tmp / 'run/user').mkdir()
    def private_path(value: str) -> Path:
        if str(value) == '/tmp/qa-results':
            return results
        if str(value).startswith('/tmp/qa-results/'):
            return results / Path(value).name
        if str(value).startswith('/tmp/qa-control/'):
            return harness.target / 'control' / Path(value).name
        if str(value).startswith(('/proc','/sys','/run')):
            return tmp / str(value)[1:]
        return Path(value)

    def launch(argv: list, path: Path, timeout: float, manifest_path: Path) -> object:
        manifest = json.loads(manifest_path.read_text())
        manifest.update(live=str(harness.target / 'home'), cgroup=str(tmp / 'absent'),
                        cgroup_identity=[group.stat().st_dev, group.stat().st_ino])
        module.write_json(manifest_path, manifest)
        module.write_json(results / 'cgroup-root-evacuated.json', {'root_empty': True, 'members_moved': 1})
        sink = []
        def popen(command: list, **kwargs: object) -> object:
            process = Mock(pid=71, returncode=None)
            process.poll.side_effect = lambda: process.returncode
            def stop(operation: str) -> None:
                if operation == 'kill':
                    intents.append(('kill', command[-1]))
                process.returncode = -9 if operation == 'kill' else 0
            process.kill.side_effect = lambda: stop('kill')
            process.terminate.side_effect = lambda: stop('terminate')
            sink.append(process)
            if command[0] == 'dbus-daemon':
                (tmp / f'run/user/{os.getuid()}/bus').touch()
            elif command[-1].endswith('runtime_copy_daemon.py'):
                qualified = json.loads((tmp / 'run/hr-qa/qualified.json').read_text())
                obs = setup if qualified['scenario_phase'] == 'unfinished' else recovery(qualified)
                obs['alias'] = {'hidden-key': ['secret-canary']}
                scope = obs['scope_blocks']
                phase = 'after_smoke' if case == 'smoke_org_held_or_unloaded' else 'admission_wait'
                scope[phase]['hidden-key'] = 'private-sql-value'
                if 'unfinished_observation' in obs:
                    obs['unfinished_observation']['trace']['steps']['hidden-key'] = True
                module.write_json(tmp / 'run/hr-qa/observations.json', obs)
                with (results / 'private.log').open('a') as log:
                    print('private_integrity_org_load_complete pending=1', file=log)
                    print('workflow_logical_audit_attached org=light', file=log)
                    if qualified['scenario_phase'] == 'recovery':
                        print('workflow_integrity_monitor_closed cleared=True', file=log)
                        print('Application shutdown complete.', file=log)
            return process

        with monkeypatch.context() as local:
            local.setattr(module, 'Path', private_path)
            local.setattr(module, 'OWNED_SIGNALS', [])
            local.setattr(module, 'OWNED_CGROUP', None)
            local.setattr(module, 'os', SimpleNamespace(**{**vars(os), 'environ': {}}))
            local.setattr(module, 'inner_preflight', lambda m: {'host_pid_invisible': True})
            local.setattr(module, 'check_paths', Mock())
            local.setattr(module, 'socket_identity', lambda p: [1,2])
            local.setattr(module, 'system_manager_endpoints_hidden', lambda: {'system_bus_socket':'absent'})
            local.setattr(module, 'qualification_query', lambda *a, **kw: SimpleNamespace(returncode=0, stdout='offline'))
            local.setattr(module, 'subprocess', SimpleNamespace(Popen=popen, TimeoutExpired=subprocess.TimeoutExpired))
            local.setattr(module, 'command', lambda *_: SimpleNamespace(stdout=''))
            local.setattr(module, 'install_cgroup_diagnostics', Mock())
            local.setattr(module, 'select_backend_diagnostic', lambda _: type('LinuxSystemdBackend', (),
                {'probe': lambda self: SimpleNamespace(healthy=True, capabilities=[])})())
            import socket
            fake = Mock()
            fake.getsockopt.return_value = struct.pack('3i',71,1,1)
            from contextlib import nullcontext
            local.setattr(module, 'socket', SimpleNamespace(AF_UNIX=socket.AF_UNIX, AF_INET=socket.AF_INET,
                SOCK_STREAM=socket.SOCK_STREAM, SOL_SOCKET=socket.SOL_SOCKET, SO_PEERCRED=socket.SO_PEERCRED,
                socket=lambda *a: nullcontext(fake), create_connection=lambda *a, **kw: nullcontext(fake)))
            read = Path.read_text
            def read_text(p: Path, *args: object, **kwargs: object) -> str:
                if p == tmp / 'proc/self/cgroup' and (results / 'cgroup-namespace-ready.json').exists():
                    return '0::/init.scope'
                if p == group / 'cgroup.subtree_control':
                    return 'cpu memory pids'
                return read(p, *args, **kwargs)
            local.setattr(Path, 'read_text', read_text)
            from contextlib import redirect_stdout, redirect_stderr
            import io
            private = io.StringIO()
            with redirect_stdout(private), redirect_stderr(private):
                code = module.inside()
            intents.append(private.getvalue())
            assert all(p.poll() is not None for p in sink)
            inner = json.loads((results / 'observations.json').read_text())
            assert 'unfinished_session_setup' in inner, private.getvalue()
            assert inner['daemon_reaped'] and inner['private_manager_reaped'] and inner['private_bus_reaped']
            assert 'secret-canary' not in repr(inner) and 'stub_pid' not in repr(inner)
        module.write_json(results / 'launch.private.json', {'scope_child_reaped': True})
        receipt = results / 'bwrap-launch.private.json'
        module.write_json(receipt, dict(bwrap_reaped=True, bwrap_exit_code=code))
        if case == 'teardown':
            (results / 'launch.private.json').write_text('malformed secret-canary')
        return subprocess.CompletedProcess(argv, code)
    return launch


@pytest.mark.parametrize(('smoke', 'refusal'), [
    ('scratch', 'smoke_org_held_or_unloaded'),
    ('candidate-light', 'org_admission_observation_unavailable'),
])
def test_early_hold_writers(smoke: str, refusal: str, harness: SimpleNamespace, probe: ModuleType,
                            monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    held = ('scratch', 'without-cause')
    unavailable = smoke not in held
    http, signal, recovery = Mock(), Mock(), Mock()
    with interrupted_load(probe, skeleton(probe.RUN), 'sql', monkeypatch, smoke=smoke) as (daemon, startup):
        assert set(startup.records) == {*held, smoke}
        if unavailable:
            assert startup.records[smoke]['selection'] == 'light'
        for slug in held:
            reader = startup.records[slug]
            sql = slug == 'scratch'
            assert reader['selection'] == 'full' and reader['acquisition'] is True
            assert reader['transaction'] is reader['deadline_predicate'] is reader['eligible'] is False
            assert reader['defer_attempted'] is reader['installed'] is False
            assert reader['degraded_audit'] is reader['final_audit'] is None
            assert reader['error'] == dict(stage='reader', sqlite_code=9, interrupted=sql,
                cause='exhaustion' if sql else 'absent', original_meter=sql, dimension='sql' if sql else None,
                steps=2_001_000 if sql else None, limit=2_000_000 if sql else None, deadline_reached=None)

        snapshot = daemon.admission_health_snapshot
        first_readers = []
        calls = 0

        def health() -> dict | None:
            nonlocal calls
            calls += 1
            if calls == 2:
                # The first inventory must already be complete before any later snapshot.
                first_readers.extend(hold.get('reader') for hold in probe.OBSERVATIONS['held_orgs'])
            if unavailable and calls == 3:
                return None
            return dict(snapshot(), host_blocked=False)

        monkeypatch.setattr(daemon, 'admission_health_snapshot', health)
        monkeypatch.setattr(probe, 'STATE', daemon)
        monkeypatch.setattr(probe, 'STARTUP', startup)
        monkeypatch.setattr(probe, 'START', time.monotonic())
        monkeypatch.setattr(probe, 'CGROUP_DIAGNOSTICS', [dict(phase='native_probe_before_smoke', levels=[])])
        monkeypatch.setattr(probe, 'http', http)
        monkeypatch.setattr(probe, 'os', SimpleNamespace(kill=signal))
        probe.observe(dict(org=smoke, agent='worker', nonce='private-nonce', scenario_phase='unfinished'))
        setup = json.loads((probe.RUN / 'observations.json').read_text())
        assert calls == (4 if unavailable else 2) and not http.called and not signal.called
        assert setup['failure'] == refusal
    assert not daemon._attachment_owners

    # Only the restricted evidence may retain the hold identities and code sites.
    private = dict(task='private-task-canary', session='synthetic-session', agent='private-agent-canary',
                   digest=hashlib.sha256(b'synthetic-session').hexdigest(), sql='SELECT private_parameter',
                   log='private-log-canary', brief='private-nonce', value='private-parameter-canary')
    for item in setup['held_orgs'] + setup['startup_reads']:
        item['hidden-key'] = private
    intents = []
    monkeypatch.setattr(harness.module, 'private_command',
                        inner_command(harness, setup, recovery, intents, refusal, monkeypatch))
    capsys.readouterr()
    assert harness.run() == 1
    assert 'unfinished_session_setup_failed' in intents.pop()
    assert not intents and not recovery.called and not harness.target.exists()
    public = exports(harness, capsys, private=private,
                     local_only=(*held, 'candidate-light', 'startup_site', 'startup_diagnostics', 'runtime/'))
    local = json.loads(harness.evidence.read_text())
    assert local['runtime_tree_deleted'] and local['bytes_freed'] > 0
    samples = [setup]
    for result in (local, public):
        assert result['failure'] == 'unfinished_session_setup_failed' and result['end_to_end'] == 'FAIL'
        assert 'copy_crash_exit_code' not in result and 'unfinished_session_recovery' not in result
        boot = result['unfinished_session_setup']
        assert boot['startup_reads'] == list(startup.records.values())
        samples.append(boot)
    for boot in samples:
        assert boot['failure'] == refusal and boot['smoke_org_nonheld'] is unavailable
        assert boot['orgs_held'] == len(boot['held_orgs']) == 2 and boot['orgs_loaded'] == int(unavailable)
        assert not any(key.endswith('_after_validation') for key in boot)
        assert 'unfinished_session' not in boot and 'unfinished_observation' not in boot
        assert all(hold['reason'] == 'org_database_interrupted' for hold in boot['held_orgs'])
    expected = [startup.records[slug] for slug in held]
    readers = [[hold.get('reader') for hold in boot['held_orgs']] for boot in samples]
    assert [first_readers, *readers] == [expected] * 4
    assert all(sample is not original for sample, original in zip(first_readers, expected, strict=True))
    for boot in samples[:2]:
        assert boot['held_org_startup_diagnostics'] == probe.ORG_STARTUP_DIAGNOSTICS
        for slug, hold in zip(held, boot['held_orgs'], strict=True):
            site, = hold['startup_diagnostics']
            if boot is not setup:
                assert set(hold) == {'org', 'reason', 'startup_diagnostics', 'reader'}
            assert hold['org'] == site['org'] == slug and site['category'] == 'org_database_interrupted'
            assert site['startup_site'] and site['startup_stack'] and site in probe.ORG_STARTUP_DIAGNOSTICS
    assert all(set(hold) == {'reason', 'reader'} for hold in samples[2]['held_orgs'])


def recovered(probe: ModuleType, org: object, setup: dict, manifest: dict, case: str,
              monkeypatch: pytest.MonkeyPatch) -> dict:
    assert manifest['unfinished_session'] == setup['unfinished_session']
    tid = manifest['unfinished_session']['task_id']
    db = org.db
    session = db.get_task(tid).current_session_id
    assert hashlib.sha256(session.encode()).hexdigest() == setup['unfinished_session']['session_sha256']
    with db._lock:
        db.execute("UPDATE tasks SET status='failed',current_session_id=? WHERE id=?",
                   ('synthetic-session' if case == 'sid' else session, tid))
        for _ in range({'zero':0,'two':2}.get(case, 1)):
            db.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                       "VALUES(?,'daemon','daemon_restart_failure','{}','2026-12-01')", (tid,))
        db._conn.commit()

    class Clock:
        now = .1
        def monotonic(self) -> float:
            return self.now
        def sleep(self, amount: float) -> None:
            self.now += amount

    def smoke(m: dict, path: str, payload: dict | None = None) -> tuple:
        if path.endswith('threads'):
            return 200, {'thread_id':'synthetic-thread'}
        if path.endswith('tasks'):
            return 200, {'task_id':tid}
        return 200, {'messages':[dict(body_markdown='Private synthetic QA reply.', speaker=m['agent'])]}

    output = dict(boot_seconds=.1, max_loop_gap_seconds=.25)
    monkeypatch.setattr(probe, 'OBSERVATIONS', output)
    monkeypatch.setattr(probe, 'time', Clock())
    monkeypatch.setattr(probe, 'http', smoke)
    monkeypatch.setattr(probe, 'STARTUP', probe.Startup())
    probe.observe({**manifest, 'org':org.slug, 'agent':'worker'})
    if case in ('sid','zero','two'):
        assert output['failure'] == 'unfinished_session_recovery_unobserved'
        assert 'unfinished_session_recovery' not in output
    else:
        assert output['unfinished_session_recovery']['same_session']
        assert output['unfinished_session_recovery']['restart_failure_audits'] == 1
    return output


@pytest.mark.parametrize('case', ['success','unattributed','teardown','sql','sid','zero','two'])
def test_phase_writers(case: str, harness: SimpleNamespace, probe: ModuleType,
                       monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    from scripts.workflow_storage_fixture import populate_sequential

    with ExitStack() as stack:
        tmp = probe.RUN
        root = skeleton(tmp / 'primary', slug='family')
        health = None
        light = None
        if case == 'sql':
            daemon, startup = stack.enter_context(interrupted_load(probe, skeleton(tmp / 'held'), 'sql', monkeypatch))
            # Supply isolated host availability independently of the real held-org inventory.
            def health() -> dict:
                return dict(host_blocked=False, blocks={'org_admission:'+slug: {'cause': cause}
                            for slug, cause in daemon.broken_orgs.items()})
            org = stack.enter_context(closing(load_org(root)))
        else:
            startup = probe.Startup()
            with closing(load_org(root)) as initial, initial.db._lock:
                populate_sequential(initial.db, settled=True, org_slug='family')
            validated = case in ('success','unattributed','teardown')
            with startup.watch(), deadline_input(validated):
                org = stack.enter_context(closing(load_org(root)))
                state = SimpleNamespace(queue=TaskQueue(), orgs_snapshot=lambda: {org.slug:org},
                                        runtime=SimpleNamespace(root=tmp))
                if validated:
                    owner = org.db._coding_startup_validation
                    async def validate() -> None:
                        owner.start(state, org)
                        await asyncio.wait_for(owner.task, 6)
                    asyncio.run(validate())
                    assert owner.reason is None and startup.records['family']['final_audit'] == 'validated'
            light_root = skeleton(tmp / 'other', light=True, slug='light')
            (harness.user_home / '.happyranch/runtime/orgs/light/org').mkdir(parents=True)

            light_stack = stack.enter_context(ExitStack())
            def attach_light() -> object:
                attached = light_stack.enter_context(closing(load_org(light_root)))
                async def attach() -> None:
                    monitor = OrgIntegrityMonitor(state)
                    async def helper(*args: object) -> dict:
                        return {'outcome':'incomplete'}
                    monitor.invoke = helper
                    try:
                        monitor.launch_light_attach(attached)
                        assert len(monitor.tasks) == 1 and not attached._workflow_light_audit_pending
                        await asyncio.gather(*monitor.tasks)
                    finally:
                        await monitor.close()
                asyncio.run(asyncio.wait_for(attach(), 3))
                return attached
            light = attach_light()
        monkeypatch.setattr(probe, 'STARTUP', startup)
        probe.OBSERVATIONS['max_loop_gap_seconds'] = .75
        private = {}
        setup = asyncio.run(selected(probe, org, 'dispatch' if health else 'timely', monkeypatch,
                                     companion=light, health=health, private=private))
        assert set(private) == ({'task'} if health else {'task', 'pid', 'session', 'digest'})
        # Feed the real generated values back through unexpected aliases too.
        setup['unfinished_observation']['marker_extra'] = dict(private, agent='private-agent-canary')
        setup['unfinished_observation']['trace']['caller'] = {'org': 'private-org-canary'}
        setup['startup_reads'][0]['values'] = ['private-parameter-canary', private]
        def recovery(manifest: dict) -> dict:
            assert light is not None
            light_stack.close()
            fresh = attach_light()
            probe.STATE.orgs_snapshot = lambda: {org.slug:org, fresh.slug:fresh}
            return recovered(probe, org, setup, manifest, case, monkeypatch)
        intents = []
        monkeypatch.setattr(harness.module, 'private_command',
                            inner_command(harness, setup, recovery, intents, case, monkeypatch))
        diff = dict(row_sha256='c'*64, session_sha256='d'*64, audit_id=42, start_audit_id=39,
                    kind='unit', direction='removed', attributed=case != 'unattributed', action='session_end')
        monkeypatch.setattr(harness.module, 'compare_live', lambda *_: dict(daemon_identity_unchanged=True,
            all_differences_attributed=case != 'unattributed', differences=[dict(diff, alias='secret-canary')],
            admission_observed=True, admission_before=False, admission_after=False))
        capsys.readouterr()
        code = harness.run()
        diagnostic = intents.pop()
        assert (case == 'sql' or 'Traceback' not in diagnostic), diagnostic
        public = exports(harness, capsys, private=private)
        local = json.loads(harness.evidence.read_text())
        assert code == (0 if case == 'success' else 1), (local.get('failure'), local.get('teardown_observation_failure'))
        assert local['live_comparison']['differences'] == [diff]
        assert local['runtime_tree_path'] == str(harness.target)
        assert local['runtime_tree_deleted'] is (case != 'teardown')
        assert not harness.target.exists() if case != 'teardown' else harness.target.exists()
        assert len(intents) == int(case != 'sql')
        if intents:
            assert intents == [('kill', '/tmp/hr-source/scripts/qa/runtime_copy_daemon.py')]
            assert local['owned_signal_audit'][0] == dict(operation='kill', direct_popen_child=True, within_owned_cgroup=True)
        if case == 'teardown':
            assert local['retained_reason'].startswith('unsafe_teardown:')
            assert local['retained_path'] == str(harness.target)
        else:
            assert local['bytes_freed'] == local['runtime_tree_bytes_before_delete'] > 0
        for result in (local, public):
            assert result['end_to_end'] == ('PASS' if case == 'success' else 'FAIL')
            assert result['live_comparison']['all_differences_attributed'] is (case != 'unattributed')
            boot = result['unfinished_session_setup']
            observation = boot['unfinished_observation']
            assert set(observation) == {
                'trace', 'status', 'session_present', 'marker_present', 'marker_valid', 'task_match',
                'digest_match', 'scope_flag', 'claim_match', 'timely', 'identity', 'live', 'generation',
                'membership', 'memory.high', 'memory.max', 'pids.max',
            }
            trace = observation['trace']
            assert set(trace) == {'joined', 'steps', 'refusal', 'missing', 'last', 'in_flight'}
            assert trace['joined'] is True and trace['in_flight'] is False
            steps = {'persist', 'pause', 'ownership', 'publisher', 'classification', 'receipt', 'enqueue',
                     'put', 'dequeue', 'attachment', 'filter', 'dispatcher_ready', 'admission'}
            if case != 'sql':
                steps.update(('dispatcher_ownership', 'worker', 'run_filter', 'run_ready', 'eligible',
                              'prepare', 'grant', 'backend_prepare', 'commit', 'launch', 'enforcement',
                              'running', 'binding'))
                assert set(boot['unfinished_session']) == {'native_scope', 'status_before_crash', 'started_in_copy'}
            else:
                assert 'unfinished_session' not in boot
            assert set(trace['steps']) == steps
            reader_keys = {'schema_only', 'pending', 'operational', 'acquisition', 'transaction',
                           'deadline_predicate', 'eligible', 'defer_attempted', 'installed', 'light_pending',
                           'first_wait_steps', 'locator_steps', 'light_reads', 'discoveries', 'locators',
                           'selection', 'degraded_audit', 'final_audit'}
            reader, = boot['startup_reads']
            error_keys = {'sqlite_code', 'steps', 'limit', 'deadline_reached', 'interrupted',
                          'original_meter', 'stage', 'dimension', 'cause'}
            if case in ('sql', 'success', 'unattributed', 'teardown'):
                reader_keys.add('error')
                assert set(reader['error']) == error_keys
                assert reader['error']['dimension'] == ('sql' if case == 'sql' else 'deadline')
            assert set(reader) == reader_keys
            assert 'unfinished_observation' not in result and 'unfinished_session' not in result
            assert 'unfinished_session_recovery' not in boot
            if case == 'sql':
                assert boot['failure'] == 'unfinished_session_not_observed'
                assert result['failure'] == 'unfinished_session_setup_failed'
                assert not observation['session_present'] and observation['status'] == 'pending'
                assert observation['trace']['refusal'] == 'dispatcher_ready'
                assert observation['trace']['steps']['dequeue'] and 'worker' not in observation['trace']['steps']
                assert boot['orgs_held'] == boot['orgs_held_after_validation'] == 1
                for name in ('held_orgs','held_orgs_after_validation'):
                    hold, = boot[name]
                    assert hold['reason'] == 'org_database_interrupted'
                    reader = hold['reader']
                    assert set(reader) == reader_keys
                    assert set(reader['error']) == error_keys
                    assert reader['transaction'] is reader['deadline_predicate'] is reader['installed'] is False
                    assert reader['defer_attempted'] is reader['eligible'] is False
                    assert reader['error']['dimension'] == 'sql' and reader['error']['sqlite_code'] == 9
                    assert reader['error']['steps'] == 2_001_000 and reader['error']['limit'] == 2_000_000
                    if result is local:
                        assert set(hold) == {'reason', 'reader', 'org', 'startup_diagnostics'}
                        diagnostic, = hold['startup_diagnostics']
                        assert set(diagnostic) == {'category', 'org', 'startup_step', 'startup_site', 'startup_stack'}
                        assert hold['org'] == diagnostic['org'] == 'scratch' and diagnostic['startup_stack']
                        assert all(set(site) == {'file', 'function', 'line'} for site in diagnostic['startup_stack'])
                    else:
                        assert set(hold) == {'reason','reader'}
            else:
                assert result['max_loop_gap_seconds'] == .75
                assert result['integrity_lifecycle']['status'] == 'PASS'
                assert observation['timely']
                if validated:
                    assert boot['startup_reads'][0]['final_audit'] == 'validated'
                assert result['copy_crash_exit_code'] == -9
                if case in ('sid','zero','two'):
                    assert result['failure'] == 'unfinished_session_recovery_unobserved'
                    assert 'unfinished_session_recovery' not in result
                else:
                    assert set(result['unfinished_session_recovery']) == {
                        'outcome', 'same_session', 'status_after_restart', 'restart_failure_audits', 'seconds'}
                    assert result['unfinished_session_recovery']['same_session']
                    assert result['unfinished_session_recovery']['restart_failure_audits'] == 1
        assert public['unfinished_session_setup']['unfinished_observation'] == local['unfinished_session_setup']['unfinished_observation']
