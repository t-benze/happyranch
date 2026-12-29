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
    from runtime.org_secrets.keyring import OSKeyring
    monkeypatch.setattr(OSKeyring, 'read', lambda self: None)
    monkeypatch.setattr(OSKeyring, 'create', Mock(side_effect=AssertionError('unexpected key creation')))


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SimpleNamespace]:
    """Real capture/teardown of synthetic files; native launch alone is isolated."""
    module = importlib.import_module("scripts.qa.runtime_copy")
    user_home = tmp_path / "user"
    live = user_home / ".happyranch"
    runtime = live / "runtime"
    agents = runtime / "orgs/family/org/agents"
    skeleton(live, slug='family')
    assert agents.is_dir()
    live.chmod(0o700)
    assert (agents / "worker.md").is_file()
    (live / "runtimes.yaml").write_text(f"active: {runtime}\nregistered: [{runtime}]\n")
    (live / "adapters.yaml").write_text("{}\n")
    (live / "executors.json").write_text("{}\n")
    target = user_home / ".happyranch-qa/TASK-12345"
    evidence = tmp_path / "evidence.json"
    monkeypatch.setattr(Path, "home", lambda: user_home)
    monkeypatch.setattr(module, "OWNED_SIGNALS", [])
    monkeypatch.setattr(module, "OWNED_CGROUP", None)
    monkeypatch.setattr(module, "socket_identity", lambda _: [5, 6])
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
            "--org", "family", "--agent", "worker", "--evidence", str(evidence), *flags])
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


def test_readonly_copy_deletion_never_follows_symlinks(harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
                                                       probe, capsys) -> None:
    outside = harness.tmp_path / "outside"
    outside.mkdir(mode=0o500)
    sentinel = outside / "sentinel"
    outside.chmod(0o700)
    sentinel.write_bytes(b"keep outside bytes")
    outside.chmod(0o500)
    original_mode = outside.stat().st_mode

    def launch(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        result = harness.phases(*args, **kwargs)
        cache = harness.target / "home/gomod/pkg"
        cache.mkdir(parents=True)
        (cache / "module").write_bytes(b"synthetic go module")
        (cache / "outside-link").symlink_to(outside, target_is_directory=True)
        cache.chmod(0o555)
        cache.parent.chmod(0o555)
        return result

    harness.wrap_launch = launch
    try:
        phase_writers('full', harness, probe, monkeypatch, capsys)
        receipt = json.loads(harness.evidence.read_text())
        assert receipt["runtime_tree_deleted"] is True and not harness.target.exists()
        expected_size, = harness.measured_sizes
        assert receipt["bytes_freed"] == receipt["runtime_tree_bytes_before_delete"] == expected_size > 0
        assert outside.stat().st_mode == original_mode
        assert sentinel.read_bytes() == b"keep outside bytes"
    finally:
        outside.chmod(0o700)


def test_tmp_target_is_refused_before_capture(harness: SimpleNamespace) -> None:
    # Exercise the literal /tmp refusal without allocating outside task scratch.
    with TemporaryDirectory(prefix="hr-target-refusal-") as parent:
        target = Path('/tmp') / Path(parent).name / "new-qa-root"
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
    writer = Mock(wraps=probe.write_json)
    monkeypatch.setattr(probe, "write_json", writer)
    probe.observe({"org": "family"})
    writer.assert_called_once()
    published = probe.RUN / "observations.json"
    assert not (probe.RUN / "observations.pending").exists()
    assert stat.S_IMODE(published.stat().st_mode) == 0o600
    record = json.loads(published.read_bytes())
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
    timing = case
    refusal = case.startswith('reason-')
    if refusal:
        case = 'run' if timing == 'reason-worker' else 'dispatch'
    rejected = timing in ('reason-refused','reason-unavailable')
    orch = org.orchestrator
    queue = TaskQueue()
    loop = asyncio.get_running_loop()
    queue.bind_loop(loop)
    orch.attach_queue(queue)
    state = SimpleNamespace(queue=queue, is_idle=False, get_org=lambda _: org, orgs_snapshot=lambda: {org.slug: org},
                            admission_health_snapshot=lambda: dict(host_blocked=False, blocks={}))
    if companion:
        others = companion if isinstance(companion, list) else [companion]
        state.orgs_snapshot = lambda: {obj.slug:obj for obj in [org,*others]}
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
        if sys._getframe(3 if refusal else 2).f_code.co_name == 'ready':
            ready.append(True)
            if not refusal and (case, len(ready)) in [('dispatch', 1), ('run', 2)]:
                raise SecretError('key_locked', 423)
        return original(*args, **kwargs)
    monkeypatch.setattr(orch._org_secrets, '_values', values)
    reached, release, response = threading.Event(), threading.Event(), threading.Event()
    history = []
    document = orch._org_secrets.directory / 'store.json'

    def lose_store():
        if document.exists():
            document.unlink()
        document.mkdir()

    if refusal:
        original_observe = probe.Publication.observe
        snapshot = probe.Publication.snapshot
        def observed(self, name, event, frame, result):
            if name == 'ready':
                if event == 'line' and type(sys.exception()) is SecretError:
                    history.append(('catch', probe.time.now))
                    if timing == 'reason-cross':
                        probe.time.now = 40.
                    if timing == 'reason-duplicate':
                        original_observe(self, name, event, frame, result)
                    if timing == 'reason-missing':
                        return
                if event == 'return':
                    history.append(('return', result, probe.time.now))
            if timing == 'reason-wrong' and name == 'ready' and event == 'enter':
                self.callers = (None,None)
            if timing == 'reason-item' and name == 'ready' and event == 'enter':
                self.work = SimpleNamespace(item=tuple(list(self.item)), attachment=self.org)
                assert self.work.item == self.item and self.work.item is not self.item
            original_observe(self, name, event, frame, result)

        def frozen(self, *args):
            history.append(('freeze', self.steps.copy(), probe.time.now))
            return snapshot(self, *args)
        monkeypatch.setattr(probe.Publication, 'observe', observed)
        monkeypatch.setattr(probe.Publication, 'snapshot', frozen)
        if timing == 'reason-error':
            def fail(*args):
                raise ValueError('secret-canary')
            monkeypatch.setattr(probe.Publication, 'caught_reason', fail, raising=False)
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
            if timing == 'reason-worker' and log is workers:
                lose_store()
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
        from runtime.daemon.content_boundary import _boundary
        async def submit(request):
            return await submit_task(SubmitTask(**payload), org, request)
        request.scope = {}
        request.close = lambda: asyncio.sleep(0)
        command = _boundary(submit) if refusal else submit
        reply = asyncio.run_coroutine_threadsafe(command(request), loop).result(5)
        if rejected:
            submissions.append((reply.status_code,json.loads(reply.body)['detail']['code']))
            loop.call_soon_threadsafe(submitted.set)
            return reply.status_code, {}
        submissions.append(reply['task_id'])
        loop.call_soon_threadsafe(submitted.set)
        if case == 'before' or timing == 'reason-first':
            assert reached.wait(6)
        return 200, reply

    class Clock:
        now = 0.
        def monotonic(self) -> float:
            if refusal:
                history.append(('clock', sys._getframe(1).f_code.co_name, self.now))
            return self.now

        def sleep(self, seconds: float) -> None:
            if refusal:
                if timing == 'reason-after':
                    self.now = 40.
                    response.set()
                    return
                if response.is_set() or timing == 'reason-first':
                    self.now = 40.
                    return
                self.now = {'reason-at': 40., 'reason-late': 40.01}.get(timing, 39.99)
            response.set()
            assert reached.wait(8)
            if not refusal or timing == 'reason-uncertain':
                self.now = 1. if case in MARKERS and not self.now else 40.
    monkeypatch.setattr(probe, 'http', http)
    monkeypatch.setattr(probe, 'time', Clock())
    monkeypatch.setattr(probe, 'START', 0.)
    observer = asyncio.create_task(asyncio.to_thread(probe.observe, manifest))
    work = None
    try:
        await asyncio.wait_for(submitted.wait(), 6)
        if rejected:
            await asyncio.wait_for(asyncio.shield(observer), 3)
            output = json.loads((tmp / 'observations.json').read_text())
            assert submissions == ([(503,'store_unavailable')] if timing == 'reason-unavailable'
                                    else [(409,'org_secret_content_refused')])
            assert not inserts and not removals and not ready and not workers and not probes
            assert not org.db.execute('SELECT 1 FROM tasks LIMIT 1').fetchone()
            assert output['failure'] == 'unfinished_task_create_failed' and 'unfinished_observation' not in output
            return output
        tid, = submissions
        if case != 'before' and timing != 'reason-first':
            assert await asyncio.to_thread(response.wait, 2)
        if timing == 'reason-after':
            await asyncio.wait_for(asyncio.shield(observer), 3)
        if refusal and timing not in ('reason-first', 'reason-key', 'reason-worker'):
            lose_store()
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
                if refusal:
                    await asyncio.wait_for(queue._queue.join(), 2)
                    assert not org._native_task_users and not work.failures
                    assert orch._team_moves._deferred == {tid: item[2]}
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
        if timing == 'reason-after':
            assert trace['missing'] == 'dequeue' and trace['refusal'] is trace['ready_reason'] is None
            assert 'dispatcher_ready' not in steps and not trace['in_flight']
            assert history[-1][0] == 'freeze' and history[-1][2] == 40.
        elif case in ('generation', 'closed', 'withheld'):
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
                if refusal:
                    step = trace['refusal']
                    freeze, = [e for e in history if e[0] == 'freeze']
                    assert freeze[1][step] is False and freeze[2] >= 40 and trace['missing'] == step
                    assert not trace['in_flight'] and not info['marker_present']
                    assert len(ready) == int(case == 'run') + int(timing in ('reason-key', 'reason-first'))
                    assert sum(e[0] == 'return' and not e[1] for e in history) == 1
                    expected = {'reason-key':'key_locked', 'reason-first':'key_locked',
                                'reason-worker':'store_unavailable', 'reason-stale':'store_unavailable',
                                'reason-foreign':'store_unavailable'}.get(timing)
                    assert 'ready_reason' in trace and trace['ready_reason'] == expected, history
                    end = next(i for i,e in enumerate(history) if e[0] == 'return' and not e[1])
                    ticks = [e for e in history[end+1:] if e[0] == 'clock' and e[2] < 40]
                    assert bool(ticks) == (timing not in ('reason-cross','reason-at','reason-late','reason-uncertain'))
                    assert history[end-1][0] == 'catch'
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


@pytest.mark.parametrize('timing', ['first','key','worker','stale','at','late','cross','uncertain',
                                    'missing','error','after','wrong','item','duplicate','foreign','refused','unavailable'])
def test_ready_reason(timing, harness, probe, tmp_path, monkeypatch, capsys):
    from scripts.test_org_secrets import MemoryKeyring, OSKeyring, OrgSecrets, operation
    ring = MemoryKeyring()
    monkeypatch.setattr(OSKeyring, 'read', lambda key: ring.read(key))
    monkeypatch.setattr(OSKeyring, 'create', lambda key: ring.create(key))
    root = skeleton(tmp_path, slug='family')
    if timing not in ('worker','foreign'):
        value = 'private-nonce' if timing == 'refused' else 'invented-long-value'
        writer = OrgSecrets(root)
        writer.mutate('create', 'PRIVATE_SAMPLE', value, operation())
        ring.locked = timing != 'refused'
        if timing == 'unavailable':
            (writer.directory / 'store.json').write_text('malformed')
    calls = []
    for method in ('current_values', 'content_snapshot', '_publish_output'):
        original = getattr(OrgSecrets, method)
        def counted(self, *args, fn=original, **kwargs):
            if self.root == root:
                calls.append(fn.__name__)
            return fn(self, *args, **kwargs)
        monkeypatch.setattr(OrgSecrets, method, counted)
    held = timing in ('stale','worker')
    with ExitStack() as stack:
        health = None
        if held:
            state, startup = stack.enter_context(interrupted_load(
                probe, skeleton(tmp_path / 'independent'), 'sql', monkeypatch))
            monkeypatch.setattr(probe, 'STARTUP', startup)
            def health():
                return dict(host_blocked=False, blocks={'org_admission:'+slug: {'cause': cause}
                            for slug, cause in state.broken_orgs.items()})
        stack.enter_context(probe.STARTUP.watch())
        org = stack.enter_context(closing(load_org(root)))
        if timing == 'foreign':
            ring.locked = True
            OrgSecrets(tmp_path / 'foreign')
        setup = asyncio.run(selected(probe, org, 'reason-'+timing, monkeypatch, health=health))
    rejected = timing in ('refused','unavailable')
    repeats = 0 if rejected else 2 if timing == 'worker' else 1
    assert calls == ['_publish_output','content_snapshot','_publish_output'] + [
        'current_values','_publish_output'] * repeats
    assert not probe.STARTUP.incomplete
    if not rejected:
        trace = json.loads(json.dumps(setup['unfinished_observation']['trace']))
        if timing in ('wrong','missing'):
            setup['unfinished_observation']['trace']['ready_reason'] = (
                'secret-canary' if timing == 'wrong' else {'hidden-key': 'secret-canary'})
    intents = []
    recovery = Mock(side_effect=AssertionError('unexpected recovery'))
    monkeypatch.setattr(harness.module, 'private_command',
                        inner_command(harness, setup, recovery, intents, timing, monkeypatch))
    capsys.readouterr()
    assert harness.run() == 1
    assert len(intents) == 1 and not recovery.called
    public = exports(harness, capsys)
    for result in (public, json.loads(harness.evidence.read_text())):
        assert result['end_to_end'] == 'FAIL' and result['failure'] == 'unfinished_session_setup_failed'
        boot = result['unfinished_session_setup']
        if rejected:
            assert boot['failure'] == 'unfinished_task_create_failed' and 'unfinished_observation' not in boot
        else:
            assert boot['failure'] == 'unfinished_session_not_observed'
            observation = boot['unfinished_observation']
            assert observation['trace'] == trace
            assert observation['status'] == 'pending' and not observation['session_present']
            assert not observation['timely'] and not observation['marker_present']
            assert all(observation[key] is None for key in ('marker_valid','task_match','digest_match',
                'claim_match','scope_flag','identity','live','generation','membership',*probe.LIMITS))
        if held:
            assert boot['orgs_held'] == boot['orgs_held_after_validation'] == 1
            for key in ('held_orgs','held_orgs_after_validation'):
                hold, = boot[key]
                assert hold['reason'] == 'org_database_interrupted'
                reader = hold['reader']
                assert reader['transaction'] is reader['deadline_predicate'] is reader['installed'] is False
                assert reader['defer_attempted'] is reader['eligible'] is False
                assert reader['error']['dimension'] == 'sql' and reader['error']['sqlite_code'] == 9
                assert reader['error']['steps'] == 2_001_000 and reader['error']['limit'] == 2_000_000
                if result is public:
                    assert set(hold) == {'reason','reader'}
                else:
                    assert hold['org'] == 'scratch' and hold['startup_diagnostics'][0]['org'] == 'scratch'
        assert result['runtime_tree_deleted'] and result['bytes_freed'] == harness.measured_sizes[0] > 0
        assert result['daemon_reaped'] and result['private_manager_reaped'] and result['private_bus_reaped']
        assert 'copy_crash_exit_code' not in result and 'unfinished_session_recovery' not in result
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
                if 'unfinished_session' in setup:
                    # Reopen the same invented runtime in fresh interpreters, using
                    # the parent's original log FD. Only the signal sink is inert.
                    directory = tmp / 'run/hr-qa'
                    qualified['active_runtime'] = str(harness.target / 'home/runtime')
                    module.write_json(directory / 'qualified.json', qualified)
                    pid, facts = run_component(case, directory, kwargs['stdout'])
                    process.pid = pid
                    (tmp / f'proc/{pid}').mkdir()
                    (tmp / f'proc/{pid}/cgroup').write_text('0::/owned')
                    obs['integrity_private'] = facts
                module.write_json(tmp / 'run/hr-qa/observations.json', obs)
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
        if case in ('missing-match','copy-child','copy-role','copy-commit','copy-bytes','copy-attempt'):
            path = results / 'integrity.private.json'
            proof = json.loads(path.read_text())
            facts = proof['phases'][1]['facts']
            binding = facts['identity']
            if case == 'missing-match':
                facts['rows']['light']['match'] = None
            elif case == 'copy-child':
                binding['pid'] += 1
            elif case == 'copy-role':
                binding['role'] = 'companion'
            elif case == 'copy-attempt':
                binding['challenge']['attempt'] = 'secret-canary'
            else:
                binding['challenge']['build']['commit' if case == 'copy-commit' else 'digest'] = '0'*40
            module.write_json(path, proof)
        if case in ('borrow-full','borrow-mixed'):
            inner['integrity_lifecycle'] = dict(status='PASS', copy=True, shutdown=True,
                companion=dict(status='PASS', pages=60, rows=2, build_match=True, outcome='incomplete', reaped=True))
            module.write_json(results / 'observations.json', inner)
        if case in MISSING_REAPS:
            assert code == 0
            filename, field = MISSING_REAPS[case]
            (results / filename).unlink()
            inner[field] = True
            module.write_json(results / 'observations.json', inner)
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
              monkeypatch: pytest.MonkeyPatch, recovery_gap: float | None) -> dict:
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

    output = dict(boot_seconds=.1, max_loop_gap_seconds=recovery_gap)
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


MISSING_REAPS = {
    'missing-scope-reap': ('launch.private.json', 'scope_child_reaped'),
    'missing-bwrap-reap': ('bwrap-launch.private.json', 'bwrap_reaped'),
}
# Setup sample, recovery sample, expected combined maximum.
GAP_CASES = {
    'missing-recovery-gap': (.75, None, None),
    'missing-setup-gap': (None, .25, None),
    'invalid-recovery-gap': (.75, False, None),
    'gap-limit': (0, 2, 2),
    'over-gap-limit': (2.000001, .25, 2.000001),
}
PASS_CASES = ('success','full','double','delay','idle-job','deadline-first','deadline-second',
              'full-mixed','mixed-full','swap','engine1')
DEFERRED_FAILURES = ('lost-commit','failed-finish','failed-tail','pending-tail')
FAIL_CASES = ('copy-child','copy-role','copy-commit','copy-bytes','copy-attempt',
              'missing-sample','lost-registration','lost-handler','hidden-registration','hidden-handler',
              'wrong-root','lost-binding','busy','late-job','borrow-full','borrow-mixed','omitted',
              'hidden','later','hidden-full','invalid-read','different-commit','missing-parent',
              'missing-match','missing-ack','missing-close','missing-completion',
              *DEFERRED_FAILURES)


@pytest.mark.parametrize('case', [*PASS_CASES, *FAIL_CASES, *MISSING_REAPS, *GAP_CASES,
                                  'unattributed', 'teardown', 'sql', 'sid', 'zero', 'two'])
def test_phase_writers(case: str, harness: SimpleNamespace, probe: ModuleType,
                       monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    phase_writers(case, harness, probe, monkeypatch, capsys)


def phase_writers(case, harness, probe, monkeypatch, capsys):
    from runtime.daemon.queue import TaskQueue
    from scripts.workflow_storage_fixture import populate_sequential

    passes = case in PASS_CASES or case == 'gap-limit'
    retain = case == 'teardown' or case in MISSING_REAPS
    lights = 0 if case in (*MISSING_REAPS, *GAP_CASES,
                           'missing-sample','full','idle-job','late-job','hidden-full','borrow-full','invalid-read',
                           'missing-close','missing-ack','missing-completion') else (
        2 if case in ('double','wrong-root','lost-binding','swap') else 1)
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
            live = harness.user_home / '.happyranch'
            light = []
            for slug in ('light','other')[:lights]:
                light_root = skeleton(live, light=True, slug=slug)
                attachment = stack.enter_context(closing(load_org(light_root)))
                if case == 'engine1':
                    with attachment.db._lock:
                        populate_sequential(attachment.db, settled=True, org_slug=slug)
                light.append(attachment)
            if case.startswith('deadline-') or case in DEFERRED_FAILURES:
                with closing(load_org(live / 'runtime/orgs/family')) as initial, initial.db._lock:
                    populate_sequential(initial.db, settled=True, org_slug='family')
        monkeypatch.setattr(probe, 'STARTUP', startup)
        setup_gap, recovery_gap, expected_gap = GAP_CASES.get(case, (.75, .25, .75))
        probe.OBSERVATIONS['max_loop_gap_seconds'] = setup_gap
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
            return recovered(probe, org, setup, manifest, case, monkeypatch, recovery_gap)
        intents = []
        harness.phases = inner_command(harness, setup, recovery, intents, case, monkeypatch)
        monkeypatch.setattr(harness.module, 'private_command', getattr(harness, 'wrap_launch', harness.phases))
        imported = []
        if case in ('borrow-full','borrow-mixed'):
            original_report = harness.module.report
            def observe_report(data, *, local):
                if local and 'integrity_lifecycle' in data and 'end_to_end' not in data:
                    imported.append(data['integrity_lifecycle']['companion']['status'])
                return original_report(data, local=local)
            monkeypatch.setattr(harness.module, 'report', observe_report)
        if case in ('missing-parent','borrow-full','borrow-mixed','different-commit'):
            companion = harness.module.companion
            grade = companion.grade_companion
            def lose(receipt, challenge):
                if harness.target.exists():
                    assert (harness.target / 'capture').is_dir()
                    if case == 'different-commit':
                        receipt[0]['identity']['challenge']['build']['commit'] = '0'*40
                    else:
                        receipt = None
                return grade(receipt, challenge)
            monkeypatch.setattr(companion, 'grade_companion', lose)
        diff = dict(row_sha256='c'*64, session_sha256='d'*64, audit_id=42, start_audit_id=39,
                    kind='unit', direction='removed', attributed=case != 'unattributed', action='session_end')
        monkeypatch.setattr(harness.module, 'compare_live', lambda *_: dict(daemon_identity_unchanged=True,
            all_differences_attributed=case != 'unattributed', differences=[dict(diff, alias='secret-canary')],
            admission_observed=True, admission_before=False, admission_after=False))
        capsys.readouterr()
        code = harness.run('--delete') if hasattr(harness, 'wrap_launch') else harness.run()
        if case in ('borrow-full','borrow-mixed'):
            assert imported == ['PASS']
        diagnostic = intents.pop()
        assert (case == 'sql' or 'Traceback' not in diagnostic), diagnostic
        public = exports(harness, capsys, private=private)
        local = json.loads(harness.evidence.read_text())
        if case in MISSING_REAPS:
            _, field = MISSING_REAPS[case]
            assert [r.get(field) is True for r in (local, public)] == [False, False]
            assert local['retained_reason'] == 'unsafe_teardown:' + field
            assert 'retained_reason' not in public and not harness.measured_sizes
        if case != 'sql':
            assert [r['max_loop_gap_seconds'] for r in (local, public)] == [expected_gap, expected_gap]
        assert code == (0 if passes else 1), (local.get('failure'), local.get('integrity_lifecycle'))
        assert local['live_comparison']['differences'] == [diff]
        assert local['runtime_tree_path'] == str(harness.target)
        assert local['runtime_tree_deleted'] is public['runtime_tree_deleted'] is (not retain)
        assert harness.target.is_dir() if retain else not harness.target.exists()
        assert len(intents) == int(case != 'sql')
        if intents:
            assert intents == [('kill', '/tmp/hr-source/scripts/qa/runtime_copy_daemon.py')]
            assert local['owned_signal_audit'][0] == dict(operation='kill', direct_popen_child=True, within_owned_cgroup=True)
        if retain:
            assert local['retained_reason'].startswith('unsafe_teardown:')
            assert local['retained_path'] == str(harness.target)
            assert local['bytes_freed'] == public['bytes_freed'] == 0
        else:
            assert local['bytes_freed'] == local['runtime_tree_bytes_before_delete'] == harness.measured_sizes[0] > 0
            assert local['retained_path'] is local['retained_reason'] is None
        for result in (local, public):
            assert result['end_to_end'] == ('PASS' if passes else 'FAIL')
            assert result['daemon_reaped'] and result['private_manager_reaped'] and result['private_bus_reaped']
            if not retain:
                assert result['scope_child_reaped'] is result['bwrap_reaped'] is True
                assert result['bytes_freed'] == harness.measured_sizes[0]
                assert all(type(result[k]) is int for k in ('target_free_bytes_before','target_free_bytes_after'))
            assert result['live_comparison']['all_differences_attributed'] is (case != 'unattributed')
            boot = result['unfinished_session_setup']
            observation = boot['unfinished_observation']
            assert set(observation) == {
                'trace', 'status', 'session_present', 'marker_present', 'marker_valid', 'task_match',
                'digest_match', 'scope_flag', 'claim_match', 'timely', 'identity', 'live', 'generation',
                'membership', 'memory.high', 'memory.max', 'pids.max',
            }
            trace = observation['trace']
            assert set(trace) == {'joined', 'steps', 'refusal', 'missing', 'last', 'in_flight', 'ready_reason'}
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
                assert observation['trace']['ready_reason'] is None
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
                assert boot['max_loop_gap_seconds'] == setup_gap
                if retain:
                    grade = result['integrity_lifecycle']
                    assert grade['status'] == 'FAIL' and not grade['copy_build_match']
                    assert grade['monitor_clear_close_before_shutdown_complete']
                    if case == 'teardown':
                        assert len(grade['boots']) == 2 and all(b['load_before_light_attach'] for b in grade['boots'])
                    else:
                        # Without both receipts the raw full-only logs cannot prove zero obligations.
                        other = 'bwrap_reaped' if case == 'missing-scope-reap' else 'scope_child_reaped'
                        assert result[other] is True
                        assert grade['copy'] is grade['shutdown'] is False
                        assert grade['boots'] == [dict(pending=0, attached=0, load_before_light_attach=False)] * 2
                    assert grade['companion']['status'] == 'PASS'
                else:
                    check_grade(result['integrity_lifecycle'], case, lights)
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


def component_child():
    """Disposable socket-free component. Never enter daemon.main or start a server."""
    import logging
    import uvicorn
    from uvicorn.lifespan.on import LifespanOn
    import runtime_copy_daemon as probe
    import runtime_copy_integrity as integrity
    from runtime_copy_companion import attest
    from runtime.config import Settings
    from runtime.daemon import __main__ as daemon, app, jobs_runner, thread_queue
    from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    from runtime.org_secrets import output
    from runtime.org_secrets.keyring import OSKeyring
    from runtime.org_secrets.names import SecretError
    from runtime.orchestrator.dashboard_projection import DashboardProjectionManager
    from runtime.platform import backend_factory
    from runtime.platform.linux_systemd import LinuxSystemdBackend
    from runtime.runtime import RuntimeDir

    def isolate(event, args):
        if event in ('socket.connect','socket.bind','subprocess.Popen','os.system','os.posix_spawn'):
            raise AssertionError(event)
        if event == 'os.kill' and args != (os.getpid(), 0):
            raise AssertionError(event)
    sys.addaudithook(isolate)
    case, directory = sys.argv[1], Path(sys.argv[2])
    probe.RUN = directory
    manifest = json.loads((directory / 'qualified.json').read_text())
    phase = manifest['scenario_phase']
    last = phase == 'recovery'
    manifest['binding'] = attest(manifest['challenge'], 'copy', phase)
    probe.qualified = lambda: manifest
    probe.threading = SimpleNamespace(Thread=Mock())
    probe.install_cgroup_diagnostics = Mock()
    daemon._ordinary_runtime = lambda: RuntimeDir(Path(manifest['active_runtime']))
    daemon._initialize_runnable_startup = Mock()
    backend_factory.select_session_backend = LinuxSystemdBackend
    HostCleanupRecovery.start = Mock()
    HostCleanupRecovery.bind_orgs = Mock()
    app.ensure_workers_started = Mock()
    thread_queue.thread_worker_loop = probe.parked
    DashboardProjectionManager.warm = probe.parked
    def read(key):
        if (case.startswith('hidden') or case == 'later') and key.account == family_account:
            raise SecretError('key_locked',423)
    family_account = OSKeyring(Path(manifest['active_runtime']) / 'orgs/family').account
    OSKeyring.read = read
    OSKeyring.create = Mock(side_effect=AssertionError('key creation'))
    release = asyncio.Event()
    cleaning = asyncio.Event()
    settled = asyncio.Event()
    async def helper(self, kind, request, deadline):
        assert kind == 'logical'
        if last and case in ('delay','busy'):
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await release.wait()
                settled.set()
        return {'outcome':'incomplete'}
    OrgIntegrityMonitor.invoke = helper
    if last and case == 'wrong-root':
        schedule = asyncio.create_task
        def redirected(coro, *args, **kwargs):
            if coro.cr_code is OrgIntegrityMonitor._light_attach.__code__:
                args_in = coro.cr_frame.f_locals
                if args_in['slug'] == 'other':
                    wrong = args_in['root'].parent / 'light'
                    monitor = args_in['self']
                    coro.close()
                    coro = monitor._light_attach('other', wrong)
            return schedule(coro, *args, **kwargs)
        asyncio.create_task = redirected
    if last and case in ('lost-registration','hidden-registration'):
        integrity.Boot.registration = lambda self, caller: self.handoff[1].org.slug
    if last and case == 'lost-binding':
        original_match = integrity.target_matches
        integrity.target_matches = lambda task,m,s,r,c: None if s == 'other' else original_match(task,m,s,r,c)
    if case in ('full-mixed','mixed-full','swap'):
        # Leave the same DB, fences and request in place. Decline only the
        # optional optimization on one load. The original complete fallback
        # must run and return its own inventory. engine1 below separately
        # exercises the real operational exclusion with default selection.
        from runtime.infrastructure.workflow_schema_load import _LoadValidation
        compatible = _LoadValidation.compatible_budget
        def fallback(self, budget):
            if case == 'swap':
                excluded = 'light' if last else 'other'
            else:
                excluded = 'light' if last == (case == 'mixed-full') else None
            return self.org_slug != excluded and compatible(self, budget)
        _LoadValidation.compatible_budget = fallback
    if last and case == 'lost-commit':
        validation = integrity.Boot.validation
        def lost_commit(self, name, returned, frame, value):
            if name == 'insert' and returned and (frame.f_locals['payload'] or {}).get('outcome') == 'validated':
                return
            validation(self,name,returned,frame,value)
        integrity.Boot.validation = lost_commit
    if last and case == 'failed-finish':
        from runtime.daemon.coding_startup_validation import CodingStartupValidation, EXHAUSTED
        from runtime.workflows import sequential_builtin
        inspect_definition = sequential_builtin.inspect_definition
        interrupted = []
        def timeout_in_finish(*args, **kwargs):
            if sys._getframe(2).f_code is CodingStartupValidation.finish.__code__:
                interrupted.append(sys._getframe(2).f_locals['self'])
                raise TimeoutError('synthetic finish timeout')
            return inspect_definition(*args, **kwargs)
        sequential_builtin.inspect_definition = timeout_in_finish
    if last and case in ('failed-tail','pending-tail'):
        from runtime.daemon.queue import _AttachmentNotificationQueue
        original_join = _AttachmentNotificationQueue.join_puts
        async def controlled_join(self):
            await original_join(self)
            if asyncio.current_task().get_name() == 'coding-startup:family':
                if case == 'failed-tail':
                    raise ValueError('synthetic notification failure')
                cleaning.set()
                await release.wait()
        _AttachmentNotificationQueue.join_puts = controlled_join
    if last and case == 'invalid-read':
        original_reader = integrity.Boot.reader
        def lost_read(self, name, event, frame, value):
            if name != 'full' or event != 'return':
                original_reader(self,name,event,frame,value)
        integrity.Boot.reader = lost_read
    if last and case in ('missing-ack','missing-close','missing-completion','lost-handler','hidden-handler'):
        original_event = integrity.Boot.observe
        def lose_event(self, name, event, frame, value):
            if case == 'missing-ack' and name == 'ack':
                return
            if name == 'emit' and event == 'return':
                msg = frame.f_locals['msg']
                if ((case == 'lost-handler' and 'workflow_logical_audit_attached' in msg)
                        or (case == 'hidden-handler' and msg == output._CLOSED and self.handoff)
                        or (case == 'missing-close' and 'monitor_closed' in msg)
                        or (case == 'missing-completion' and 'shutdown complete.' in msg)):
                    return
            original_event(self, name, event, frame, value)
        integrity.Boot.observe = lose_event

    async def exercise(state):
        if last and case == 'omitted':
            snapshot = state.orgs_snapshot
            def omit():
                values = snapshot()
                if sys._getframe(1).f_code is probe.STARTUP.boot.app_code and state._workflow_integrity_monitor:
                    values.pop('light',None)
                return values
            state.orgs_snapshot = omit
        server = LifespanOn(uvicorn.Config(app.create_app(state), lifespan='on', log_level='info'))
        await server.startup()
        assert not server.should_exit
        boot = probe.STARTUP.boot
        orgs = state.orgs_snapshot()
        assert not state.broken_orgs and sorted(orgs) == manifest['roster']
        if case == 'engine1':
            reader = probe.STARTUP.records['light']
            assert reader['pending'] and reader['operational'] is False and reader['selection'] == 'full'
        if case == 'swap':
            assert [s for s, o in orgs.items() if boot.members[s].pending] == ['other' if last else 'light']
        for index in range(2):
            held = [key for key in state.admission_health_snapshot()['blocks'] if key.startswith('org_admission:')]
            if not (last and index == 1 and case == 'missing-sample'):
                boot.sample(state.orgs_snapshot(), held)
            if index == 0:
                for org in orgs.values():
                    if owner := getattr(org.db, '_coding_startup_validation', None):
                        if case == 'failed-tail' and last:
                            with pytest.raises(ValueError, match='synthetic notification failure'):
                                await asyncio.wait_for(asyncio.shield(owner.task), 8)
                        elif case == 'pending-tail' and last:
                            await asyncio.wait_for(cleaning.wait(), 8)
                            assert not owner.task.done() and owner.reason is None
                        else:
                            await asyncio.wait_for(asyncio.shield(owner.task), 8)
                        rows = org.db.execute("SELECT payload FROM audit_log WHERE action="
                            "'workflow_startup_validation' ORDER BY id").fetchall()
                        degraded, final = [json.loads(row[0]) for row in rows][-2:]
                        assert degraded['org_slug'] == final['org_slug'] == org.slug
                        assert degraded['outcome'] == 'degraded'
                        if last and case == 'failed-finish':
                            assert len(interrupted) == 1 and interrupted[0] is owner
                            assert owner.task.done() and owner.task.exception() is None
                            assert final['outcome'] == 'unavailable' and final['reason'] == owner.reason == EXHAUSTED
                        else:
                            assert final['outcome'] == 'validated' and final['reason'] is None
        if last and case == 'pending-tail':
            owner = orgs['family'].db._coding_startup_validation
            assert not owner.task.done()
            release.set()
            await asyncio.wait_for(asyncio.shield(owner.task), 8)
            assert boot.members['family'].audit[-2:] == ['notifications','run']
        monitor = state._workflow_integrity_monitor
        assert not monitor.attempted
        if not last or case not in ('busy','delay'):
            await asyncio.gather(*monitor.tasks)
        if last and case == 'later':
            orgs['family'].orchestrator._org_secrets.content_snapshot()
        frozen = boot.freeze()
        probe.write_json(directory / 'boot.json', dict(identity=manifest['binding'], **frozen))
        if not last:
            # Simulate interruption of this process only. No graceful records or signals.
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
        async def finalizer():
            await release.wait()
            settled.set()
        pending = None
        if case in ('late-job','idle-job'):
            pending = asyncio.create_task(finalizer())
            jobs_runner._RUNNER_TASKS['invented'] = SimpleNamespace(task=pending)
            if case == 'idle-job':
                release.set()
                await pending
        registered = tuple(monitor.tasks)
        try:
            shutdown = asyncio.create_task(server.shutdown())
            if case in ('delay','busy'):
                await asyncio.wait_for(cleaning.wait(), 1)
                assert state._workflow_integrity_monitor is None and boot.stop == ['clear']
                assert not state._shutdown_complete and not server.shutdown_event.is_set()
                if case == 'delay':
                    release.set()
            await asyncio.wait_for(shutdown, 10)
            assert not server.should_exit and state._shutdown_complete and not state.orgs
            if case in ('busy','late-job'):
                assert not settled.is_set()
                assert not (pending or registered[0]).done()
            if case in ('idle-job','delay'):
                assert settled.is_set()
        finally:
            release.set()
            await asyncio.gather(*registered, *([pending] if pending else []), return_exceptions=True)
            jobs_runner._RUNNER_TASKS.clear()
            assert not monitor.tasks and not monitor.in_flight
        probe.write_json(directory / 'checks.json', dict(order=boot.stop, invalid=boot.invalid,
            incomplete=probe.STARTUP.incomplete, audits=[m.audit for m in boot.members.values()]))

    def main(argv):
        logging.basicConfig(level=logging.INFO)
        output.install_closed_secret_logging()
        defer = case == ('deadline-second' if last else 'deadline-first') or last and case in DEFERRED_FAILURES
        with deadline_input(defer):
            state = daemon._build_state(Settings())
        asyncio.run(asyncio.wait_for(exercise(state), 24))
        raise SystemExit(0)
    daemon.main = main
    probe.main()


def run_component(case, directory, log):
    source = Path(__file__).resolve().parents[1]
    env = {name: os.environ[name] for name in ('HOME','HAPPYRANCH_DAEMON_HOME','XDG_CACHE_HOME','TMPDIR','PATH')}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1',
               PYTHONPATH=f'{source}:{source}/scripts/qa', LC_ALL='C.UTF-8')
    with subprocess.Popen([sys.executable, '-B', '-c',
            'from scripts.test_runtime_copy_diagnostics import component_child; component_child()',
            case, str(directory)], cwd=directory, env=env, stdout=log, stderr=log) as child:
        try:
            status = child.wait(timeout=38)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        assert status == 0, status
        facts = json.loads((directory / 'boot.json').read_text())
        assert facts['identity']['pid'] == child.pid
        (directory / 'boot.json').unlink()
        return child.pid, facts


def check_grade(grade, case, lights):
    assert grade['status'] == ('FAIL' if case in FAIL_CASES else 'PASS'), grade
    assert grade['raw_log_exported'] is False
    if case.startswith('copy-'):
        assert not grade['copy'] and not grade['copy_build_match'] and not grade['shutdown']
        assert grade['companion'] == dict(status='PASS',build_match=True,reaped=True,
                                          pages=60, rows=2, outcome='incomplete')
        assert grade['monitor_clear_close_before_shutdown_complete']
        assert len(grade['boots']) == 2
        assert all(b['pending'] == b['attached'] == 1 and b['load_before_light_attach'] for b in grade['boots'])
        return
    assert grade['copy_build_match'] is True
    assert set(grade) == {'status','copy','shutdown','copy_build_match','tasks_idle','jobs_idle',
                          'helpers_idle','companion','boots','raw_log_exported',
                          'monitor_clear_close_before_shutdown_complete'}
    lost = case in ('missing-parent','borrow-full','borrow-mixed','different-commit')
    if lost:
        assert grade['companion'] == dict(status='FAIL',build_match=False,reaped=False,
                                           pages=None, rows=None, outcome=None)
        assert grade['copy']
    else:
        assert grade['companion'] == dict(status='PASS',build_match=True,reaped=True,
                                          pages=60, rows=2, outcome='incomplete')
    assert grade['monitor_clear_close_before_shutdown_complete'] is (not case.startswith('hidden'))
    if case in ('busy','late-job','missing-ack','missing-close','missing-completion'):
        assert grade['copy'] is True
    if case.startswith('hidden') or case in ('missing-sample','invalid-read',*DEFERRED_FAILURES,'wrong-root','lost-binding',
                'missing-match','lost-registration','lost-handler','omitted','later'):
        assert grade['copy'] is False
    assert grade['tasks_idle'] is (case != 'busy') and grade['helpers_idle'] is True
    assert grade['jobs_idle'] is (case != 'late-job')
    assert grade['shutdown'] is (not case.startswith('hidden') and case not in (
        'busy','late-job','missing-ack','missing-close','missing-completion'))
    assert len(grade['boots']) == 2
    for i, boot in enumerate(grade['boots']):
        assert set(boot) == {'pending','attached','configured','full','deferred','light','registered',
                             'matched','mismatched','suppressed','validation','zero_proved','load_before_light_attach'}
        pending = {'engine1':0, 'full-mixed':i, 'mixed-full':1-i, 'swap':1}.get(case, lights)
        omitted = case == 'omitted' and i
        hidden = case in ('hidden','later','hidden-registration','hidden-handler')
        assert boot['configured'] == lights + 1
        assert boot['light'] == boot['pending'] == pending
        unknown = case in ('lost-registration','hidden-registration') and i == 1
        assert boot['registered'] == (None if unknown else pending - int(omitted))
        assert boot['attached'] == (0 if hidden or omitted else pending)
        mismatch = i and case == 'wrong-root'
        assert boot['mismatched'] == int(mismatch)
        assert boot['matched'] == pending - int(omitted or mismatch or unknown or
                                                i and case in ('lost-binding','missing-match'))
        assert boot['deferred'] == int(case == ('deadline-second' if i else 'deadline-first')
                                       or i and case in DEFERRED_FAILURES)
        invalid = case in ('invalid-read',*DEFERRED_FAILURES) and i == 1
        assert boot['validation'] is (not invalid)
        assert boot['full'] == lights + 1 - pending - int(invalid)
        unproved = invalid or (case == 'missing-sample' and i == 1)
        assert boot['zero_proved'] is (not pending and not unproved)
        assert boot['load_before_light_attach'] is (not hidden and not omitted and (not unproved or pending > 0))
        if case in ('lost-handler','hidden-handler') and i:
            assert boot['suppressed'] is None
        else:
            assert boot['suppressed'] == (int(hidden) + int(i and case.startswith('hidden')))


def pending_logical(control: Path, fault: str) -> None:
    """Stand in for the failing companion, with a real separate-session helper blocked on input."""
    from runtime.daemon.org_integrity_monitor import helper_argv

    with (control / 'input').open('rb') as stream:
        helper = subprocess.Popen(helper_argv('logical'), stdin=stream, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, start_new_session=True)
    assert helper.poll() is None and os.getsid(helper.pid) == helper.pid
    (control / 'owned').write_text(str(helper.pid))
    if fault == 'outer-timeout':
        helper.wait(timeout=15)  # The real outer timeout must cut this short.
    elif fault == 'inner-wait':
        try:
            helper.wait(timeout=.02)
        except subprocess.TimeoutExpired:
            (control / 'wait-failed').touch()
            raise
    os._exit(17)


def observe_adoption(control: Path, fault: str) -> None:
    """Run the real private owner. Record kernel waits independently of its report."""
    import runpy

    waitpid = os.waitpid
    def observe(pid: int, flags: int) -> tuple[int, int]:
        result = waitpid(pid, flags)
        if pid == -1 and flags == os.WNOHANG:
            if result[0] == 0:
                (control / 'pending').touch()
                if fault == 'lost-wait':
                    raise OSError('secret-canary')
            else:
                (control / 'reap').write_text(str(result[0]))
        return result
    os.waitpid = observe
    subprocess.Popen = observe_launch(control, fault)
    runpy.run_module('scripts.qa.runtime_copy_companion', run_name='__main__')


def observe_launch(control: Path, fault: str) -> type:
    class Launch(subprocess.Popen):
        def __init__(self, argv: list, *args: object, **kwargs: object) -> None:
            self.worker = self.owner = False
            if isinstance(argv, list) and argv[1:4] == ['-B', '-m', 'scripts.qa.runtime_copy_companion']:
                self.owner = bool(argv[4:])
                self.worker = not self.owner
                entry = 'observe_adoption' if self.owner else 'pending_logical'
                bootstrap = (f'from scripts.test_runtime_copy_diagnostics import {entry}, Path\n'
                             f'{entry}(Path({str(control)!r}), {fault!r})')
                argv = [argv[0], '-B', '-c', bootstrap, *argv[4:]]
                (control / 'root').write_text(str(kwargs.get('cwd', Path.cwd())))
            super().__init__(argv, *args, **kwargs)

        def communicate(self, *args: object, **kwargs: object) -> tuple:
            if self.worker and fault == 'outer-timeout':
                until = time.monotonic() + 10
                while not (control / 'owned').exists() and time.monotonic() < until:
                    time.sleep(.01)
                assert (control / 'owned').exists()
                kwargs['timeout'] = .02
                try:
                    return super().communicate(*args, **kwargs)
                except subprocess.TimeoutExpired:
                    (control / 'timed-out').touch()
                    raise
            return super().communicate(*args, **kwargs)
    return Launch


@contextmanager
def outstanding_helper(control: Path, fault: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[list]:
    """Adopt any escape from the old implementation. Only reap the recorded fixture."""
    import ctypes
    import shutil
    libc = ctypes.CDLL(None)
    prior = ctypes.c_int()
    assert libc.prctl(37, ctypes.byref(prior), 0, 0, 0) == 0
    os.mkfifo(control / 'input', 0o600)
    gate = os.open(control / 'input', os.O_RDWR)
    observations = []
    remove = shutil.rmtree
    def disposal(path: Path, *args: object, **kwargs: object) -> None:
        if Path(path).name.startswith('qa-integrity-'):
            observations.append('reaped' if (control / 'reap').exists() else 'removed before reap')
        remove(path, *args, **kwargs)

    stop = threading.Event()
    def release() -> None:
        try:
            until = time.monotonic() + 20
            while not stop.wait(.005) and time.monotonic() < until:
                if (control / 'pending').exists() and fault != 'lost-wait':
                    assert Path((control / 'root').read_text()).is_dir()
                    observations.append('retained')
                    break
        finally:
            os.close(gate)

    monkeypatch.setattr(shutil, 'rmtree', disposal)
    monkeypatch.setattr(subprocess, 'Popen', observe_launch(control, fault))
    thread = threading.Thread(target=release)
    assert libc.prctl(36, 1, 0, 0, 0) == 0
    try:
        thread.start()
        yield observations
    finally:
        stop.set()
        thread.join(timeout=2)
        assert not thread.is_alive()
        try:
            if (control / 'owned').exists() and not (control / 'reap').exists():
                pid = int((control / 'owned').read_text())
                until = time.monotonic() + 8
                while os.waitpid(pid, os.WNOHANG)[0] == 0:
                    assert time.monotonic() < until
                    time.sleep(.01)
                root = Path((control / 'root').read_text())
                assert root.parent == control and root.name.startswith('qa-integrity-')
                if root.exists():
                    remove(root)
                assert not os.path.lexists(root)
        finally:
            assert libc.prctl(36, prior.value, 0, 0, 0) == 0


@pytest.mark.parametrize('fault', ['empty','wrong-attempt','role','phase','child','bytes','commit',
                                   'unsettled','zero-pages','zero-rows','malformed','already-attempted',
                                   'child-refusal','child-death','outer-timeout','inner-wait','lost-wait'])
def test_companion_preflight(harness, monkeypatch, capsys, fault):
    module = harness.module
    companion = module.companion
    original = companion.run_companion
    capture = Mock(side_effect=AssertionError('unexpected capture'))
    private = {}
    outstanding = fault in ('child-death','outer-timeout','inner-wait','lost-wait')
    def damaged(challenge):
        private.update(attempt=challenge['attempt'], digest=challenge['build']['digest'],
                       commit=challenge['build']['commit'])
        if outstanding:
            return original(challenge)
        if fault == 'child-refusal':
            return original(dict(challenge, build=dict(challenge['build'], commit='0'*40)))
        data, pid = original(challenge)
        binding = data['identity']
        if fault == 'empty':
            return None
        if fault == 'wrong-attempt':
            binding['challenge']['attempt'] = 'secret-canary'
        elif fault in ('role','phase'):
            binding[fault] = 'copy'
        elif fault == 'child':
            binding['pid'] += 1
        elif fault in ('bytes','commit'):
            binding['challenge']['build']['digest' if fault == 'bytes' else 'commit'] = '0'*40
        elif fault == 'unsettled':
            data['retired'] = False
        elif fault == 'malformed':
            data['rows'] = True
        elif fault == 'already-attempted':
            data['outcome'] = 'already_attempted'
        else:
            data[fault.removeprefix('zero-')] = 0
        return data, pid
    monkeypatch.setattr(companion, 'run_companion', damaged)
    monkeypatch.setattr(module, 'copy_tree', capture)
    scratch = Path(os.environ['TMPDIR']).parent
    assert not list(scratch.glob('qa-integrity-*'))
    with ExitStack() as stack:
        if outstanding:
            events = stack.enter_context(outstanding_helper(scratch, fault, monkeypatch))
        assert harness.run() == 1
        if outstanding:
            pid = int((scratch / 'owned').read_text())
            root = Path((scratch / 'root').read_text())
            private.update(path=str(root), name=root.name, pid=pid)
            assert (scratch / 'timed-out').exists() == (fault == 'outer-timeout')
            assert (scratch / 'wait-failed').exists() == (fault == 'inner-wait')
            if fault == 'lost-wait':
                assert events == []
                assert stat.S_IMODE(root.stat().st_mode) == 0o700
                assert (scratch / 'pending').exists() and os.waitpid(pid, os.WNOHANG) == (0, 0)
            else:
                assert events == ['retained', 'reaped']
                assert int((scratch / 'reap').read_text()) == pid
                assert not os.path.lexists(root)
    assert not list(scratch.glob('qa-integrity-*'))
    assert private and not capture.called and not harness.target.exists()
    public = exports(harness, capsys, private=private)
    for result in (public, json.loads(harness.evidence.read_text())):
        expected = 'integrity_companion_cleanup_unresolved' if fault == 'lost-wait' else 'integrity_companion_failed'
        assert result['failure'] == expected
        assert result['phase'] == 'companion' and result['end_to_end'] == 'FAIL'
        assert 'venue_exit_code' not in result and 'unfinished_session_setup' not in result
        grade = result['integrity_lifecycle']
        assert grade['status'] == grade['companion']['status'] == 'FAIL'
        assert 'boots' not in grade and not grade['copy']
        assert grade['companion']['reaped'] is False
        assert result['bytes_freed'] == 0
