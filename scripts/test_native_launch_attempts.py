"""Native launch audit contracts in the supported standalone pytest venue."""
from __future__ import annotations

import ast
import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.daemon.launch_attempts import read_launch_attempts
from runtime.infrastructure import launch_attempt_audit as audit
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.database import Database
from runtime.orchestrator.host_supervisor import AdmissionRequest, LaunchResult, build_default_host_supervisor
from runtime.platform.passthrough_backend import PassthroughBackend
from runtime.platform.session_backend import BackendPrepareError, BackendLaunchError, LaunchSpec, TerminalReason


def eventually(predicate) -> None:
    deadline = time.monotonic() + 2
    while not predicate():
        assert time.monotonic() < deadline, 'bounded audit observation did not arrive'
        time.sleep(.005)


@pytest.fixture
def db(tmp_path, monkeypatch):
    # Isolate the unrelated org-lifetime guardian; this suite observes the real
    # supervisor/backend/executor/audit path, never a live org or OS fence.
    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: None))
    value = Database(tmp_path / 'happyranch.db')
    yield value
    eventually(lambda: not audit.WRITER._pending)
    value.close()


def request(db, kind='task', *, sink=None, logical='TASK-SYNTHETIC'):
    scope = logical if kind == 'task' else f'{kind}:{logical}'
    return AdmissionRequest(org='synthetic', invocation_kind=kind, logical_id=logical,
                            executor_profile='synthetic', agent_id='worker',
                            launch_audit_sink=sink or AuditLogger(db).native_launch_sink(scope, 'sess-synthetic'))


class Backend(PassthroughBackend):
    def __init__(self, case='started'):
        super().__init__()
        self.case = case
        self.calls = []

    def prepare(self, req, policy):
        self.calls.append('prepare')
        if self.case == 'prepare_failure':
            raise BackendPrepareError('synthetic prepare error')
        if self.case == 'unexpected':
            raise RuntimeError('synthetic unexpected exception')
        if self.case == 'cancelled':
            req.cancellation.cancel()
        return super().prepare(req, policy)

    def launch(self, pending, spec):
        self.calls.append('launch')
        if self.case == 'spawn_failure':
            raise BackendLaunchError('synthetic spawn error')
        # Synthetic backend reports a positive PID without creating a process;
        # its actual finish implementation never signals or owns that PID.
        return replace(super().launch(pending, spec), root_pid=424242)

    def abandon(self, pending):
        self.calls.append('abandon')
        return super().abandon(pending)

    def finish(self, running, terminal_reason, grace_seconds, samples=None, sample_prefix_gap=0.0):
        self.calls.append('finish')
        return super().finish(running, terminal_reason, grace_seconds, samples, sample_prefix_gap)


def run(req, backend, **kwargs):
    supervisor = build_default_host_supervisor(backend=backend, publisher=lambda _: backend.calls.append('publish'))
    return supervisor.run(req, launch_spec=LaunchSpec(argv=('/synthetic-never-executed',)),
                          launch_body=lambda _: LaunchResult(success=True, duration_seconds=0), **kwargs)


def rows(db):
    return [dict(r, payload=json.loads(r['payload'])) for r in db._conn.execute(
        "SELECT * FROM audit_log WHERE action LIKE 'native_launch_attempt_%' ORDER BY id")]


@pytest.mark.parametrize('kind', ['task', 'thread', 'dream', 'wake', 'schedule'])
@pytest.mark.parametrize('case', ['started', 'prepare_failure', 'spawn_failure'])
def test_five_launch_kinds_persist_correlated_phases(db, kind, case):
    backend = Backend(case)
    outcome = run(request(db, kind), backend)
    eventually(lambda: len(rows(db)) == 2)
    evidence = rows(db)
    final = 'started' if case == 'started' else 'failed_before_start'
    assert [r['action'] for r in evidence] == [audit.PREFIX + 'eligible', audit.PREFIX + final]
    assert len({r['payload']['attempt_id'] for r in evidence}) == 1
    assert all(r['task_id'] == ('TASK-SYNTHETIC' if kind == 'task' else kind + ':TASK-SYNTHETIC')
               and r['payload']['session_id'] == 'sess-synthetic'
               and r['payload']['invocation_kind'] == kind and r['payload']['retry_ordinal'] == 0
               for r in evidence)
    if case == 'started':
        assert 'terminal_reason' not in evidence[-1]['payload']
        assert outcome.terminal_reason is TerminalReason.SUCCESS
        assert backend.calls == ['prepare', 'launch', 'finish', 'publish']
    else:
        assert evidence[-1]['payload']['terminal_reason'] == case == outcome.terminal_reason.value
        assert backend.calls == (['prepare'] if case == 'prepare_failure' else ['prepare', 'launch', 'abandon'])


@pytest.mark.parametrize('kind', ['repository_preparation', 'job'])
def test_excluded_launch_kinds_have_no_attempt_rows(db, kind):
    assert run(request(db, kind), Backend()).terminal_reason is TerminalReason.SUCCESS
    eventually(lambda: not audit.WRITER._pending)
    assert rows(db) == []


@pytest.mark.parametrize('case', ['cancelled', 'final_refusal', 'shutdown', 'unexpected'])
def test_pre_pid_terminal_and_escaping_exception(db, case):
    backend = Backend(case)
    kwargs = {}
    if case == 'final_refusal':
        def refuse():
            raise ValueError('synthetic final refusal')
        kwargs['final_prelaunch_validator'] = refuse
    if case == 'shutdown':
        supervisor = build_default_host_supervisor(backend=backend)
        original = backend.prepare
        def prepare(req, policy):
            pending = original(req, policy)
            supervisor.shutdown()
            return pending
        backend.prepare = prepare
        call = lambda: supervisor.run(request(db), launch_spec=LaunchSpec(argv=('synthetic',)),
                                      launch_body=lambda _: LaunchResult(success=True, duration_seconds=0))
    else:
        call = lambda: run(request(db), backend, **kwargs)
    if case == 'unexpected':
        with pytest.raises(RuntimeError, match='synthetic unexpected'):
            call()
        eventually(lambda: len(rows(db)) == 1)
        assert read_launch_attempts(db.db_path, 'synthetic')['unresolved']['items'][0]['started_at'] is None
    else:
        outcome = call()
        eventually(lambda: len(rows(db)) == 2)
        assert rows(db)[-1]['payload']['terminal_reason'] == outcome.terminal_reason.value
        assert 'launch' not in backend.calls
        assert backend.calls == ['prepare', 'abandon']


def test_retry_ordinal_preserves_sink_and_mints_new_attempt(db):
    backend = Backend()
    supervisor = build_default_host_supervisor(backend=backend, max_retry_attempts=1, backoff_seconds=(0,))
    calls = []
    def body(_):
        calls.append(True)
        return LaunchResult(success=len(calls) > 1, duration_seconds=0, rate_limited=len(calls) == 1)
    outcome = supervisor.run(request(db), launch_spec=LaunchSpec(argv=('synthetic',)), launch_body=body)
    eventually(lambda: len(rows(db)) == 4)
    evidence = rows(db)
    assert len({r['payload']['attempt_id'] for r in evidence}) == 2
    assert [r['payload']['retry_ordinal'] for r in evidence] == [0, 0, 1, 1]
    assert outcome.terminal_reason is TerminalReason.SUCCESS


@pytest.mark.parametrize('case', ['raises', 'blocks', 'db_locked', 'thread_start'])
def test_sink_failure_never_changes_launch_or_cleanup(db, monkeypatch, case):
    entered, release = threading.Event(), threading.Event()
    if case == 'thread_start':
        with monkeypatch.context() as context:
            def unavailable(_):
                raise RuntimeError('synthetic thread admission failure')
            context.setattr(threading.Thread, 'start', unavailable)
            writer = audit.BoundedAuditWriter()
    else:
        writer = audit.BoundedAuditWriter()
    monkeypatch.setattr(audit, 'WRITER', writer)
    sink = AuditLogger(db).native_launch_sink('TASK-SYNTHETIC', 'sess-synthetic')
    def failed_sink(action, payload):
        entered.set()
        if case == 'raises':
            raise RuntimeError('synthetic sink failure')
        if case == 'blocks':
            release.wait(2)
        sink(action, payload)
    if case == 'db_locked':
        db._conn.execute('BEGIN IMMEDIATE')
    try:
        start = time.monotonic()
        backend = Backend()
        outcome = run(request(db, sink=failed_sink), backend)
        assert time.monotonic() - start < .3, 'launch waited for audit sink'
        assert outcome.terminal_reason is TerminalReason.SUCCESS
        assert backend.calls == ['prepare', 'launch', 'finish', 'publish']
        if case != 'thread_start':
            assert entered.wait(.5)
        eventually(lambda: writer.not_measured >= 2)
        assert read_launch_attempts(db.db_path, 'synthetic')['not_measured'] == writer.not_measured
    finally:
        release.set()
        if case == 'db_locked':
            db._conn.rollback()
        eventually(lambda: not writer._pending)


def test_reader_unresolved_failures_pagination_and_existing_evidence(db):
    sink = AuditLogger(db).native_launch_sink('TASK-SYNTHETIC', 'sess-synthetic')
    for i in range(53):
        payload = dict(attempt_id=f'{i:032x}', invocation_kind='task', logical_id='TASK-SYNTHETIC',
                       agent='worker', session_id='sess-synthetic', retry_ordinal=0,
                       observed_at='2026-01-01T00:00:00+00:00')
        sink(audit.PREFIX + 'eligible', payload)
        if i == 1:
            sink(audit.PREFIX + 'failed_before_start', dict(payload, terminal_reason='prepare_failure'))
        elif i >= 2:
            sink(audit.PREFIX + 'started', payload)
    # A genuine existing failed result with matching task, agent and session.
    db._conn.execute("INSERT INTO task_results(task_id,agent,session_id,status,created_at) VALUES(?,?,?,?,?)",
                     ('TASK-SYNTHETIC', 'worker', 'sess-synthetic', 'failed', '2026-01-02T00:00:00+00:00'))
    db._conn.commit()
    result = read_launch_attempts(db.db_path, 'synthetic')
    assert result['source_available'] is True
    assert len(result['recent_attempts']['items']) == 50
    assert result['recent_attempts']['more_results_available'] is True
    assert result['unresolved']['more_results_available'] is True
    assert result['post_start_failure_evidence']['more_results_available'] is True
    assert len(result['failed_before_start']['items']) == 1
    assert all(i['state'] == 'unresolved' for i in result['unresolved']['items'])
    assert all(i['evidence']['correlation'] == 'session' and i['state'] == 'unresolved'
               for i in result['post_start_failure_evidence']['items'])
    cursors = {view: result[view]['next_before_id'] for view in result
               if isinstance(result[view], dict) and result[view].get('next_before_id') is not None}
    second = read_launch_attempts(db.db_path, 'synthetic', cutoff_id=result['cutoff_id'], cursors=cursors)
    assert len(second['recent_attempts']['items']) == 3
    assert len(second['unresolved']['items']) == 2
    assert len(second['post_start_failure_evidence']['items']) == 1
    assert second['recent_attempts']['more_results_available'] is False
    assert not ({r['attempt_id'] for r in result['recent_attempts']['items']}
                & {r['attempt_id'] for r in second['recent_attempts']['items']})
    assert all('/tasks/TASK-SYNTHETIC' == i['links']['task'].removeprefix('/orgs/synthetic')
               for i in second['recent_attempts']['items'])
    assert result['counter_scope'] == 'process_lifetime'
    assert 'total' not in json.dumps(result)


def test_reader_does_not_join_other_session_and_reports_unavailable(db):
    sink = AuditLogger(db).native_launch_sink('TASK-SYNTHETIC', 'sess-synthetic')
    payload = dict(attempt_id='f' * 32, invocation_kind='task', logical_id='TASK-SYNTHETIC',
                   agent='worker', session_id='sess-synthetic', retry_ordinal=0,
                   observed_at='2026-01-01T00:00:00+00:00')
    sink(audit.PREFIX + 'started', payload)  # missing first write stays visible
    db._conn.execute("INSERT INTO task_results(task_id,agent,session_id,status,created_at) VALUES(?,?,?,?,?)",
                     ('TASK-SYNTHETIC', 'worker', 'sess-other', 'failed', '2026-01-02T00:00:00+00:00'))
    db._conn.commit()
    result = read_launch_attempts(db.db_path, 'synthetic')
    assert len(result['unresolved']['items']) == 1
    assert result['post_start_failure_evidence']['items'] == []
    result = read_launch_attempts(db.db_path.parent / 'missing.db', 'synthetic')
    assert result['source_available'] is False
    assert result['unresolved']['more_results_available'] is None


def test_producer_audit_scope_bindings_and_existing_links():
    # Audit scope payload shape is an independently consumed contract. This
    # complements (does not claim to execute) producer business logic.
    root = Path(__file__).resolve().parents[1]
    expected = [('orchestrator/orchestrator.py', None),
                ('daemon/thread_runner.py', 'thread:'),
                ('daemon/dream_runner.py', 'dream:'),
                ('daemon/wake_runner.py', 'wake:'),
                ('daemon/schedule_runner.py', 'schedule:')]
    for filename, scope in expected:
        tree = ast.parse((root / 'runtime' / filename).read_text())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == 'AdmissionRequest']
        assert len(calls) == 1
        binding = next(k.value for k in calls[0].keywords if k.arg == 'launch_audit_sink')
        assert len(binding.args) == 2
        if scope is None:
            assert isinstance(binding.args[0], ast.Name), 'task uses its original identity, no scope prefix'
        else:
            assert isinstance(binding.args[0], ast.JoinedStr)
            assert binding.args[0].values[0].value == scope
        assert isinstance(binding.args[1], ast.Name)
    from runtime.daemon.launch_attempts import investigation_links
    links = investigation_links('synthetic', 'thread:THR-SYNTHETIC',
                                {'invocation_kind': 'thread', 'logical_id': 'THR-SYNTHETIC'})
    assert links['thread'] == '/orgs/synthetic/threads/THR-SYNTHETIC'
    assert 'task_id=thread%3ATHR-SYNTHETIC' in links['audit']
    routes = (root / 'web/src/routes.tsx').read_text()
    assert all(f'path="{path}"' in routes for path in ['threads/:thread_id', 'tasks/:task_id', 'audit'])


@pytest.mark.parametrize('case', ['arming', 'binding'])
def test_cleanup_failure_stage_uses_observed_positive_pid(db, case):
    class CleanupBackend(Backend):
        @property
        def name(self):
            return 'linux-systemd-cgroup-v2'
    backend = CleanupBackend()
    def arm(*args, **kwargs):
        if case == 'arming':
            raise RuntimeError('synthetic cleanup arming failure')
        return SimpleNamespace(record_id='synthetic-cleanup')
    def bind(*args, **kwargs):
        raise RuntimeError('synthetic cleanup bind failure')
    supervisor = build_default_host_supervisor(backend=backend)
    supervisor._cleanup_recovery = SimpleNamespace(arm=arm, bind=bind,
        finished=lambda *a, **kw: None, returned=lambda *a, **kw: None)
    outcome = supervisor.run(request(db), launch_spec=LaunchSpec(argv=('synthetic',)),
                            launch_body=lambda _: pytest.fail('body must not run'))
    eventually(lambda: len(rows(db)) == 2)
    assert outcome.terminal_reason is TerminalReason.SPAWN_FAILURE
    assert rows(db)[-1]['action'] == audit.PREFIX + ('failed_before_start' if case == 'arming' else 'started')
    if case == 'arming':
        assert backend.calls == ['prepare', 'abandon']
    else:
        assert backend.calls == ['prepare', 'launch', 'finish']


@pytest.mark.parametrize('executor_kind', ['generic', 'custom'])
def test_passthrough_executor_real_pid_is_audited(db, tmp_path, monkeypatch, executor_kind):
    import hashlib
    import os
    from runtime.orchestrator import executors
    from runtime.orchestrator.throttle import ProviderThrottle
    monkeypatch.setattr('runtime.orchestrator.throttle.get_throttle',
                        lambda: ProviderThrottle(ceiling_default=1, backoff_seconds=()))
    # Only synthetic child environment, with actual executable validation and
    # Popen/communicate/result parsing retained. No live CLI or credentials.
    monkeypatch.setattr(executors, '_callee_env', lambda **kw: {'PATH': os.defpath})
    monkeypatch.setattr('runtime.org_secrets.session.admit_session_values', lambda *a, **kw: {})
    monkeypatch.setattr(executors, '_session_preamble', lambda *a, **kw: '')
    child = tmp_path / 'synthetic-adapter'
    child.write_text(f'#!{sys.executable}\nimport json,sys\n'
        'value=json.load(sys.stdin)\n'
        'print(json.dumps(dict(success=True,duration_seconds=0,returncode=0,stdout_tail="",stderr_tail="",'
        'session_id=value["invocation"]["invocation_id"],'
        'adapter_metadata=dict(adapter="synthetic",adapter_version="1",contract_version=1))))\n')
    child.chmod(0o700)
    adapter = executors.CustomAdapterExecutor(profile_name='synthetic', adapter_entry_id='synthetic',
        adapter_executable=str(child), adapter_hash=hashlib.sha256(child.read_bytes()).hexdigest(),
        adapter_version='1', adapter_contract_version=1, provider='synthetic',
        invocation_context={'agent': 'worker', 'org': 'synthetic', 'invocation_kind': 'task'})
    observed = []
    def body(_):
        if executor_kind == 'generic':
            result = executors._run_command([sys.executable, '-c', 'print("synthetic")'], tmp_path,
                'sess-synthetic', 5, provider='synthetic', on_started=observed.append)
        else:
            result = adapter.run(tmp_path, 'synthetic', 'sess-synthetic', 5, on_started=observed.append)
        assert result.success, result.error
        return LaunchResult(success=result.success, duration_seconds=0)
    supervisor = build_default_host_supervisor(backend=PassthroughBackend())
    outcome = supervisor.run(request(db), launch_spec=LaunchSpec(argv=('synthetic',)), launch_body=body)
    assert outcome.terminal_reason is TerminalReason.SUCCESS, outcome.error
    eventually(lambda: len(rows(db)) == 2)
    assert len(observed) == 1 and observed[0] > 0
    assert [r['action'] for r in rows(db)] == [audit.PREFIX + 'eligible', audit.PREFIX + 'started']


def test_bounded_writer_drops_without_waiting_or_unbounded_growth(db, monkeypatch):
    writer = audit.BoundedAuditWriter()
    monkeypatch.setattr(audit, 'WRITER', writer)
    entered, release = threading.Event(), threading.Event()
    def sink(*args):
        entered.set()
        release.wait(2)
    try:
        writer.submit(sink, audit.PREFIX + 'eligible', {})
        assert entered.wait(.5)
        start = time.monotonic()
        for _ in range(audit.MAX_PENDING + 4):
            writer.submit(sink, audit.PREFIX + 'eligible', {})
        assert time.monotonic() - start < .1
        assert len(writer._pending) == audit.MAX_PENDING
        assert writer.not_measured >= 5
    finally:
        release.set()
        eventually(lambda: not writer._pending)
