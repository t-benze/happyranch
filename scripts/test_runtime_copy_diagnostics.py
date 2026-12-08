"""Sanitized harness observations; no daemon, providers or live runtime."""
from __future__ import annotations

import importlib
import hashlib
import json
from pathlib import Path
import sqlite3
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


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
