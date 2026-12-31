"""Supervisor/executor preservation after withdrawing Health launch recording.

Supported standalone venue, disposable DBs and synthetic executable children.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from runtime.infrastructure.database import Database
from runtime.orchestrator.host_supervisor import (
    AdmissionController, AdmissionRequest, GateVerdict, HostSessionSupervisor,
    LaunchResult, build_default_host_supervisor, canary_policy,
)
from runtime.platform.passthrough_backend import PassthroughBackend
from runtime.platform.session_backend import BackendLaunchError, LaunchSpec, TerminalReason


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: None))
    value = Database(tmp_path / 'happyranch.db')
    yield value
    value.close()


def request(kind='task'):
    return AdmissionRequest(org='synthetic', invocation_kind=kind, logical_id='TASK-SYNTHETIC',
                            executor_profile='synthetic', agent_id='worker')


def rows(db):
    return [dict(row, payload=json.loads(row['payload'])) for row in db._conn.execute(
        "SELECT * FROM audit_log WHERE action LIKE 'native_launch_attempt_%' ORDER BY id")]


def test_capacity_reason_two_waiters_and_gate_replacement():
    """C1-C4: diagnostics observe real FIFO transitions, never drive admission."""
    class Gate:
        allowed = True
        calls = 0

        def evaluate(self):
            self.calls += 1
            return GateVerdict(self.allowed, None if self.allowed else 'synthetic_pressure')

    gate = Gate()
    admission = AdmissionController(cap=1, gates=(gate,))
    supervisor = HostSessionSupervisor(backend=PassthroughBackend(), policy=canary_policy(),
                                       publisher=lambda _: None, admission=admission)
    first = admission.acquire(replace(request(), logical_id='first'), timeout=3)
    releases = [threading.Event(), threading.Event()]
    granted = [threading.Event(), threading.Event()]
    order, failures, threads = [], [], []

    def wait_for(predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            time.sleep(.005)
        assert predicate(), 'bounded wait for real admission transition expired'

    def waiter(index):
        try:
            lease = admission.acquire(replace(request(), logical_id=f'waiter-{index}'), timeout=5)
            assert lease is not None
            order.append(index)
            granted[index].set()
            try:
                assert releases[index].wait(5)
            finally:
                lease.release()
        except BaseException as exc:
            failures.append(exc)

    def observed():
        return supervisor.health_snapshot()['admission']

    try:
        for index in range(2):
            thread = threading.Thread(target=waiter, args=(index,))
            threads.append(thread)
            thread.start()
            wait_for(lambda: admission.queue_depth() == index + 1)
        calls = gate.calls
        for _ in range(3):
            view = observed()
            assert (view['active'], view['cap'], view['queue_depth']) == (1, 1, 2)
            assert view['head_stall_reason'] == 'capacity_full', 'C1 full queue must report capacity_full'
            assert supervisor.admission_observation()['reason'] == 'capacity_full'
            assert supervisor.admission_observation()['record_id'] == 'waiter-0'
        assert gate.calls == calls and not order, 'diagnostic reads must not evaluate gates or grant'
        first.release()
        first = None
        assert granted[0].wait(3)
        assert observed()['head_stall_reason'] == 'capacity_full', 'C2 new head needs no extra wake'
        assert order == [0] and admission.queue_depth() == 1
        gate.allowed = False
        releases[0].set()
        wait_for(lambda: admission.head_stall_reason() == 'synthetic_pressure')
        assert observed()['active'] == 0
        assert observed()['head_stall_reason'] == 'synthetic_pressure', 'C3 free slot uses the current gate'
        assert supervisor.admission_observation()['reason'] == 'synthetic_pressure'
        calls = gate.calls
        observed()
        assert gate.calls == calls
        gate.allowed = True
        admission.wake()  # Real pressure-gate change, not a wake on head grant.
        assert granted[1].wait(3)
        assert observed()['active'] == 1 and observed()['queue_depth'] == 0
        assert observed()['head_stall_reason'] is None, 'C4 empty queue with active lease'
        assert supervisor.admission_observation()['reason'] is None
        releases[1].set()
        wait_for(lambda: admission.active_count() == 0)
        assert observed()['head_stall_reason'] is None
        assert order == [0, 1]
        assert admission.admitted_total() == admission.released_total() == 3
        assert admission.cancelled_queued_total() == 0 and admission.ownerships_snapshot() == ()
    finally:
        if first is not None:
            first.release()
        for event in releases:
            event.set()
        admission.shutdown()
        for thread in threads:
            thread.join(3)
            assert not thread.is_alive()
    assert not failures, failures


@pytest.mark.parametrize('kind', ['task', 'thread', 'dream', 'wake', 'schedule'])
@pytest.mark.parametrize('case', ['success', 'spawn_failure', 'retry', 'cancel_before', 'cancel_after'])
def test_supervisor_outcome_start_and_release_preserved(db, monkeypatch, kind, case):
    events = []
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: events.append('guardian_close')))
    req = request(kind)

    class Backend(PassthroughBackend):
        def prepare(self, request, policy):
            events.append('prepare')
            if case == 'cancel_before':
                request.cancellation.cancel()
            return super().prepare(request, policy)

        def launch(self, pending, spec):
            events.append('launch')
            if case == 'spawn_failure':
                raise BackendLaunchError('synthetic spawn failure')
            return replace(super().launch(pending, spec), root_pid=424242)

        def abandon(self, pending):
            events.append('abandon')
            return super().abandon(pending)

        def finish(self, *args, **kwargs):
            events.append('finish')
            return super().finish(*args, **kwargs)

    started = []
    req = replace(req, on_started=started.append)
    supervisor = build_default_host_supervisor(backend=Backend(),
        publisher=lambda _: events.append('publish'), max_retry_attempts=1, backoff_seconds=(0,))
    bodies = []
    def body(_):
        bodies.append(True)
        if case == 'cancel_after':
            req.cancellation.cancel()
        retry = case == 'retry' and len(bodies) == 1
        return LaunchResult(success=not retry, rate_limited=retry, duration_seconds=0)

    outcome = supervisor.run(req, launch_spec=LaunchSpec(argv=('synthetic-never-executed',)), launch_body=body)
    expected = {'success': TerminalReason.SUCCESS, 'spawn_failure': TerminalReason.SPAWN_FAILURE,
                'retry': TerminalReason.SUCCESS, 'cancel_before': TerminalReason.CANCELLED,
                'cancel_after': TerminalReason.CANCELLED}[case]
    assert outcome.terminal_reason is expected
    attempts = 2 if case == 'retry' else 1
    assert outcome.attempt == attempts - 1
    assert supervisor._admission.released_total() == attempts
    assert supervisor._admission.active_count() == 0
    assert started == ([424242] * attempts if case in ('success', 'retry', 'cancel_after') else [])
    assert len(bodies) == (attempts if started else 0)
    assert events == ({
        'success': ['prepare', 'launch', 'finish', 'publish', 'guardian_close'],
        'spawn_failure': ['prepare', 'launch', 'abandon'],
        'retry': ['prepare', 'launch', 'finish', 'publish', 'guardian_close'] * 2,
        'cancel_before': ['prepare', 'abandon', 'guardian_close'],
        'cancel_after': ['prepare', 'launch', 'finish', 'publish', 'guardian_close'],
    }[case])
    assert rows(db) == []


@pytest.mark.parametrize('provider', ['claude', 'Claude'])
def test_contained_task_admits_provider_before_each_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str,
) -> None:
    from contextlib import closing

    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from runtime.models import TaskRecord
    from runtime.orchestrator import executors
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.orchestrator import Orchestrator
    from runtime.orchestrator.throttle import ProviderThrottle
    from runtime.platform.session_backend import CapabilityReport, PendingHandle, Receipt, RunningHandle

    events = []
    # Seed the previous launch at the same instant. Two slots let an erroneous
    # nested admission surface as a second wait instead of hanging the test.
    throttle = ProviderThrottle(ceiling_default=2, spacing_seconds=1.5, backoff_seconds=(5,),
                                monotonic=lambda: 0.0, sleep=events.append)
    throttle.run('claude', lambda: None)
    slot = throttle._semaphore_for('claude')
    acquire = slot.acquire

    def observe_acquire(*args: Any, **kwargs: Any) -> bool:
        acquired = acquire(*args, **kwargs)
        if acquired:
            events.append('slot')
        return acquired

    monkeypatch.setattr(slot, 'acquire', observe_acquire)
    monkeypatch.setattr('runtime.orchestrator.throttle.get_throttle', lambda: throttle)
    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: None))
    monkeypatch.setattr(executors, '_resolve_binary', lambda _: 'synthetic')
    monkeypatch.setattr(executors, '_callee_env', lambda **kw: {})
    monkeypatch.setattr(executors, '_session_preamble', lambda *a, **kw: '')

    class Process:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self.returncode = 1 if pid == 101 else 0

        def communicate(self, *, input: str, timeout: float) -> tuple[str, str]:
            events.append(('stdin', self.pid, input))
            return ('', '429 rate limit') if self.returncode else ('{}', '')

    class Backend(PassthroughBackend):
        pids = iter((101, 102))

        def probe(self) -> CapabilityReport:
            return replace(super().probe(), backend='synthetic')

        def launch(self, pending: PendingHandle, spec: LaunchSpec) -> RunningHandle:
            events.append('launch')
            process = Process(next(self.pids))
            return replace(super().launch(pending, spec), root_pid=process.pid, process=process)

        def finish(self, *args: Any, **kwargs: Any) -> Receipt:
            events.append('finish')
            return super().finish(*args, **kwargs)

    with closing(initialize_fresh_org_database(tmp_path / 'happyranch.db', expected_org_slug='synthetic')) as db:
        db.insert_task(TaskRecord(id='TASK-001', assigned_agent='worker', brief='Synthetic task'))
        launcher = object.__new__(Orchestrator)
        launcher._db, launcher._slug, launcher._sessions = db, 'synthetic', None
        launcher._host_supervisor = build_default_host_supervisor(
            backend=Backend(), max_retry_attempts=1, backoff_seconds=(0,))
        result = launcher._run_agent_launch_contained(
            task_id='TASK-001', agent_name='worker', workspace=tmp_path / 'worker', provider=provider,
            model_name=None, reasoning_effort=None,
            executor=executors.ClaudeExecutor('synthetic', 'default', SimpleNamespace(), OrgPaths(tmp_path),
                                              profile_name=provider),
            session_id='sess-synthetic', full_prompt='synthetic prompt', timeout_seconds=5,
            on_started=lambda pid: events.append(('started', pid)), on_throttle_event=None,
            pre_launch_integrity_validator=lambda: None, recovery_launch_validator=lambda: None)

    assert result.success, result.error
    assert events == [
        'slot', 1.5, 'launch', ('started', 101), ('stdin', 101, 'synthetic prompt'), 'finish',
        'slot', 1.5, 'launch', ('started', 102), ('stdin', 102, 'synthetic prompt'), 'finish',
    ]


@pytest.mark.parametrize('with_invocation', [True, False], ids=['task', 'plain'])
@pytest.mark.parametrize('change_attempt', [1, 2], ids=['initial', 'after-429'])
def test_contained_task_refuses_adapter_changed_during_spacing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_invocation: bool, change_attempt: int,
) -> None:
    import hashlib
    from contextlib import closing

    from runtime.infrastructure.task_pause_controls import TaskPauseStore, install_pause_schema
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from runtime.models import TaskRecord
    from runtime.orchestrator import executors, task_pause
    from runtime.orchestrator.orchestrator import Orchestrator
    from runtime.orchestrator.throttle import ProviderThrottle

    child = tmp_path / 'adapter'
    child.write_bytes(b'approved')
    child.chmod(0o700)
    adapter = executors.CustomAdapterExecutor(profile_name='synthetic', adapter_entry_id='synthetic',
        adapter_executable=str(child), adapter_hash=hashlib.sha256(child.read_bytes()).hexdigest(),
        adapter_version='1', adapter_contract_version=1, provider='synthetic',
        invocation_context={'agent': 'worker', 'org': 'synthetic', 'invocation_kind': 'task'})
    events = []

    def early_check():
        assert adapter.verify_launch_ready() is None
        events.append('ready')

    def spacing(seconds):
        events.append('wait')
        if events.count('wait') == change_attempt:
            child.write_bytes(b'changed')

    throttle = ProviderThrottle(ceiling_default=1, spacing_seconds=1.5, monotonic=lambda: 0.0, sleep=spacing)
    throttle.run('synthetic', lambda: None)
    monkeypatch.setattr('runtime.orchestrator.throttle.get_throttle', lambda: throttle)
    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: None))
    monkeypatch.setattr(executors, '_callee_env', lambda **kw: {})
    monkeypatch.setattr(executors, '_session_preamble', lambda *a, **kw: '')

    class Process:
        pid, returncode = 101, 0

        def communicate(self, *, input, timeout):
            events.append('429')
            return json.dumps(dict(success=False, rate_limited=True, duration_seconds=0, returncode=1,
                session_id=json.loads(input)['invocation']['invocation_id'], stdout_tail='', stderr_tail='',
                adapter_metadata=dict(adapter='synthetic', adapter_version='1', contract_version=1))), ''

    class Backend(PassthroughBackend):
        def probe(self):
            return replace(super().probe(), backend='synthetic')

        def launch(self, pending, spec):
            events.append('launch')
            return replace(super().launch(pending, spec), root_pid=Process.pid, process=Process())

        def abandon(self, pending):
            events.append('abandon')
            return super().abandon(pending)

    with closing(initialize_fresh_org_database(tmp_path / 'happyranch.db', expected_org_slug='synthetic')) as db:
        task = TaskRecord(id='TASK-001', assigned_agent='worker', brief='Synthetic task')
        db.insert_task(task)
        launcher = object.__new__(Orchestrator)
        launcher._db, launcher._slug, launcher._sessions = db, 'synthetic', None
        launcher._host_supervisor = build_default_host_supervisor(
            backend=Backend(), max_retry_attempts=1, backoff_seconds=(0,))
        if with_invocation:
            install_pause_schema(db, org_slug='synthetic')
            db._task_pause_store = TaskPauseStore(db, 'synthetic')
            launcher._team_moves = SimpleNamespace(reserve_task_uncommitted=lambda _: None)
            owner = task_pause.TaskInvocation(launcher, task, 'worker', 'sess-synthetic')
            owner.prepare()
            owner.prompt_reader = lambda: 'synthetic prompt'
            owner.last_spec = LaunchSpec(argv=(str(child),))
            monkeypatch.setattr(owner, 'commit', lambda ctx: events.append('commit') or True)
            monkeypatch.setattr(task_pause, 'current_invocation', lambda: owner)
        result = launcher._run_agent_launch_contained(
            task_id=task.id, agent_name='worker', workspace=tmp_path, provider='synthetic',
            model_name=None, reasoning_effort=None, executor=adapter,
            session_id='sess-synthetic', full_prompt='synthetic prompt', timeout_seconds=5,
            on_started=lambda pid: events.append('started'), on_throttle_event=None,
            pre_launch_integrity_validator=early_check, recovery_launch_validator=lambda: None)

    committed = ['commit'] if with_invocation else []
    first = ['ready', 'wait', *committed, 'launch', 'started', '429'] if change_attempt == 2 else []
    assert events == [*first, 'ready', 'wait', 'abandon']
    assert not result.success and result.error == 'session failure before launch'
    assert launcher._host_supervisor.active_count() == 0
    slot = throttle._semaphore_for('synthetic')
    assert slot.acquire(blocking=False)
    slot.release()


@pytest.mark.parametrize('kind', ['wake', 'schedule', 'dream'])
@pytest.mark.parametrize('case', ['claude-retry', 'adapter-after-429', 'adapter-plain', 'cancel'])
def test_contained_producer_admission(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, case: str,
) -> None:
    import asyncio
    import hashlib
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock

    from runtime.daemon import dream_runner, schedule_runner, wake_runner
    from runtime.models import DreamRecord, ScheduleRecord, WorkHourRecord
    from runtime.orchestrator import executor_registry, executors
    from runtime.orchestrator.producer_move import ProducerMoveAdmission
    from runtime.orchestrator.throttle import ProviderThrottle
    from runtime.org_secrets import output
    from runtime.org_secrets.matching import Snapshot
    from runtime.platform.session_backend import CapabilityReport, PendingHandle, Receipt, RunningHandle

    now = datetime.now(timezone.utc)
    org = SimpleNamespace(root=tmp_path, slug='synthetic', db=db,
                          teams_lock=asyncio.Lock(), db_lock=asyncio.Lock())
    # Publish the disposable org's empty snapshot so its stored reasons are readable.
    monkeypatch.setitem(output._PUBLISHED, tmp_path.resolve(), Snapshot(0, 'available', ()))
    settings = SimpleNamespace(project_root=tmp_path, session_timeout_seconds=5,
                               claude_cli_path='synthetic', permission_mode='default')
    if kind == 'wake':
        module, runner = wake_runner, wake_runner._run_wake
        field, source, read = 'work_hour_id', 'WORKHOUR-001', db.work_hours.get
        db.work_hours.insert(WorkHourRecord(id=source, agent_name='worker', local_date='2026-12-15',
                                           slot='09:00', mode='windowed', scheduled_for=now))
    elif kind == 'schedule':
        module, runner = schedule_runner, schedule_runner._run_schedule
        field, source, read = 'schedule_id', 'SCH-001', db.schedules.get
        db.schedules.insert(ScheduleRecord(id=source, agent_name='worker', kind='one_shot', fire_at=now,
                                           normalized_brief='work', source_instruction='work', status='firing'))
    else:
        module, runner = dream_runner, dream_runner._run_dream
        field, source, read = 'dream_id', 'DREAM-001', db.get_dream
        db.insert_dream(DreamRecord(id=source, agent_name='worker', local_date='2026-12-15',
                                    scheduled_for=now, window_end=now))
    move = SimpleNamespace(store=SimpleNamespace(db=db, org_slug=org.slug), gate=threading.RLock(),
                           _teams_reader=lambda: SimpleNamespace(all_agents=lambda: {'worker'}))
    owner = None if case == 'adapter-plain' else ProducerMoveAdmission(move).reserve(kind, source)

    custom = case.startswith('adapter')
    provider = 'synthetic' if custom else 'claude'
    registry = executor_registry.ExecutorRegistry()
    monkeypatch.setattr(executor_registry, '_registry', registry)
    if custom:
        child = tmp_path / 'adapter'
        child.write_bytes(b'approved')
        child.chmod(0o700)
        registry.register_custom_profile(executor_registry.ExecutorProfile(
            name='Synthetic', kind='custom', command_adapter_id='custom-adapter:synthetic'))
        binding = dict(executable=str(child), hash=hashlib.sha256(child.read_bytes()).hexdigest(),
                       version='1', contract_version=1)
        monkeypatch.setattr(executor_registry.ExecutorRegistry, '_resolve_custom_adapter_eligibility', lambda _: binding)
    agent = SimpleNamespace(executor=provider.title(), model=None, reasoning_effort=None,
                            role='worker', team='engineering', system_prompt='')
    monkeypatch.setattr(module, 'load_agent', lambda *_: agent)
    monkeypatch.setattr(module, 'refresh_session_instructions', lambda *a, **kw: None)
    monkeypatch.setattr(module, 'materialize_workspace_skills', lambda *a, **kw: [])
    monkeypatch.setattr(module, 'refresh_workspace_repos_async', AsyncMock(return_value=[]))
    monkeypatch.setattr(module, f'build_{kind}_prompt', lambda **kw: 'synthetic prompt')
    monkeypatch.setattr(executors, '_resolve_binary', lambda _: 'synthetic')
    monkeypatch.setattr(executors, '_callee_env', lambda **kw: {})
    monkeypatch.setattr(executors, '_session_preamble', lambda *a, **kw: '')
    events = []
    monkeypatch.setattr(module, 'validate_workspace_skills_integrity', lambda *a, **kw: events.append('validate'))

    def spacing(seconds: float) -> None:
        events.append(seconds)
        if case == 'cancel':
            backend.request.cancellation.cancel()
        elif custom and (case == 'adapter-plain' or events.count(seconds) == 2):
            child.write_bytes(b'changed')

    # Seed spacing. A second slot makes a nested wait observable without hanging.
    throttle = ProviderThrottle(ceiling_default=2, spacing_seconds=1.5, monotonic=lambda: 0.0, sleep=spacing)
    throttle.run(provider, lambda: None)
    slot = throttle._semaphore_for(provider)
    acquire = slot.acquire

    def observe_acquire(*args: Any, **kwargs: Any) -> bool:
        acquired = acquire(*args, **kwargs)
        if acquired:
            events.append('slot')
        return acquired

    monkeypatch.setattr(slot, 'acquire', observe_acquire)
    monkeypatch.setattr('runtime.orchestrator.throttle.get_throttle', lambda: throttle)

    class Process:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self.returncode = 1 if pid == 101 and not custom else 0

        def communicate(self, *, input: str, timeout: float) -> tuple[str, str]:
            events.append(('stdin', self.pid, json.loads(input)['prompt'] if custom else input))
            if custom:
                return json.dumps(dict(success=False, rate_limited=True, duration_seconds=0, returncode=1,
                    session_id=json.loads(input)['invocation']['invocation_id'], stdout_tail='', stderr_tail='',
                    adapter_metadata=dict(adapter='synthetic', adapter_version='1', contract_version=1))), ''
            return ('', '429 rate limit') if self.returncode else ('{}', '')

    class Backend(PassthroughBackend):
        def probe(self) -> CapabilityReport:
            return replace(super().probe(), backend='synthetic')

        def prepare(self, request: AdmissionRequest, policy: Any) -> PendingHandle:
            self.request = request
            events.append('prepare')
            return super().prepare(request, policy)

        def launch(self, pending: PendingHandle, spec: LaunchSpec) -> RunningHandle:
            events.append('launch')
            process = Process(100 + events.count('launch'))
            return replace(super().launch(pending, spec), root_pid=process.pid, process=process)

        def finish(self, *args: Any, **kwargs: Any) -> Receipt:
            events.append('finish')
            return replace(super().finish(*args, **kwargs), backend='synthetic')

        def abandon(self, pending: PendingHandle) -> None:
            events.append('abandon')
            super().abandon(pending)

    backend = Backend()
    supervisor = build_default_host_supervisor(backend=backend, max_retry_attempts=1, backoff_seconds=(0,))
    asyncio.run(runner(org_state=org, settings=settings, host_supervisor=supervisor, _move_owner=owner,
                       **{field: source}))
    admission = ['validate', 'prepare', 'slot', 1.5]
    expected = ['validate']  # initial workspace materialization
    if case in ('claude-retry', 'adapter-after-429'):
        expected += [*admission, 'launch', ('stdin', 101, 'synthetic prompt'), 'finish']
    if case == 'claude-retry':
        expected += [*admission, 'launch', ('stdin', 102, 'synthetic prompt'), 'finish']
    else:
        expected += [*admission, 'abandon']
    assert events == expected
    assert supervisor.active_count() == 0
    assert acquire(blocking=False) and acquire(blocking=False)
    slot.release()
    slot.release()
    if owner is not None:
        assert owner.state.boundary == 'host'
        assert len(owner.state.attempts) == expected.count('launch')
        assert all(attempt.launched and attempt.settled for attempt in owner.state.attempts)
        owner.finish()
    record = read(source)
    if case == 'cancel':
        assert record.status == ('firing' if kind == 'schedule' else 'running')
    else:
        assert record.status == 'failed'
        if custom:
            assert 'hash mismatch' in record.error
        else:
            assert record.error == 'no_callback'


@pytest.mark.parametrize('executor_kind', ['generic', 'custom'])
def test_passthrough_executor_preserves_on_started(db, tmp_path, monkeypatch, executor_kind):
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
    outcome = supervisor.run(request(), launch_spec=LaunchSpec(argv=('synthetic',)), launch_body=body)
    assert outcome.terminal_reason is TerminalReason.SUCCESS, outcome.error
    assert len(observed) == 1 and observed[0] > 0
    assert rows(db) == []


@pytest.mark.parametrize('observed_session', ['sess-origin', 'sess-recovery'])
def test_human_failed_recovery_history_accepts_native_observations(tmp_path, monkeypatch, observed_session):
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from runtime.models import TaskRecord, TaskStatus
    from runtime.orchestrator.teams import TeamsRegistry

    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian',
                        lambda _: SimpleNamespace(close_confirmed=lambda: None))
    agents = tmp_path / 'org/agents'
    agents.mkdir(parents=True)
    for name in ('parent', 'worker'):
        (agents / f'{name}.md').write_text(
            f'---\nname: {name}\nrole: worker\nteam: human_team\nexecutor: claude\n---\nSynthetic agent.\n')
    (tmp_path / 'org/teams.yaml').write_text(
        'teams:\n  human_team:\n    manager: {kind: human, principal: founder}\n    workers: [parent, worker]\n')
    teams = TeamsRegistry.load(tmp_path)
    db = initialize_fresh_org_database(tmp_path / 'happyranch.db', expected_org_slug='synthetic')
    org = SimpleNamespace(root=tmp_path, slug='synthetic', teams=teams)
    org.orchestrator = SimpleNamespace(_db=db, teams=teams)
    org.orchestrator._workflow_sequential_dispatch = db._workflow_sequential_dispatch = SimpleNamespace(org=org)
    try:
        db.insert_task(TaskRecord(id='TASK-parent', assigned_agent='parent', team='human_team', brief='Synthetic parent'))
        db.insert_task(TaskRecord(id='TASK-child', assigned_agent='worker', team='human_team',
            brief='Synthetic child', task_type='subtask', parent_task_id='TASK-parent',
            status=TaskStatus.IN_PROGRESS, current_session_id='sess-recovery'))
        stamp = '2026-01-01T00:00:00+00:00'
        result_id = db._conn.execute(
            'INSERT INTO task_results(task_id,agent,session_id,status,output_summary,confidence_score,created_at) '
            'VALUES(?,?,?,?,?,?,?)',
            ('TASK-child', 'worker', 'sess-recovery', 'blocked', 'Synthetic blocked recovery', 90, stamp)).lastrowid
        db._conn.execute(
            'INSERT INTO task_completion_recoveries(task_id,agent,origin_session_id,recovery_session_id,'
            'provider_session_id,claimed_at,expires_at,state,accepted_result_id,accepted_result_session_id) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)',
            ('TASK-child', 'worker', 'sess-origin', 'sess-recovery', 'synthetic-provider', stamp,
             '2026-01-01T01:00:00+00:00', 'callback_accepted', result_id, 'sess-recovery'))
        db._conn.commit()
        for sid, purpose in [('sess-origin', 'worker_execution'), ('sess-recovery', 'unattributed')]:
            db.insert_audit_log('TASK-child', 'worker', 'session_start', dict(
                workspace=str(tmp_path), session_id=sid, invocation_purpose=purpose, executor='synthetic', model=None))
        params = dict(task_id='TASK-child', agent='worker', session_id='sess-recovery',
                      result_row_id=result_id, allow_unbound_live=True)
        assert db.human_failed_recovery_context(**params)[0] == 'eligible'

        # Rows written by the pre-removal build; the reader must keep them informational.
        for action in ('eligible', 'started', 'failed_before_start'):
            db.insert_audit_log('TASK-child', 'worker', 'native_launch_attempt_' + action,
                                {'session_id': observed_session, 'attempt_id': 'synthetic-historical'})
        evidence = rows(db)
        disposition, context = db.human_failed_recovery_context(**params)
        assert disposition == 'eligible', 'observational native rows must not block selected recovery'
        assert context['selected_row']['id'] == result_id
        assert context['episode']['recovery_session_id'] == 'sess-recovery'
        for changed in ({'agent': 'foreign'}, {'session_id': 'sess-foreign'}, {'result_row_id': result_id + 1}):
            assert db.human_failed_recovery_context(**{**params, **changed}) == ('lost_owner', None)

        # A near-prefix action must not acquire an informational exemption.
        db.insert_audit_log('TASK-child', 'foreign', 'native_launch_attempt_unknown',
                            {'session_id': 'sess-foreign'})
        assert db.human_failed_recovery_context(**params) == ('ambiguous_history', None)
        assert rows(db)[:3] == evidence, 'recovery reads must preserve native audit rows and payloads'
    finally:
        db.close()


@pytest.mark.parametrize('case', ['exception', 'survivors', 'measurement', 'query', 'replacement', 'foreign', 'principal'])
def test_task_teardown_cause(case, monkeypatch):
    """T2. A bound original finish owns at most one durable failure observation."""
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupError, HostCleanupRecord, HostCleanupStore
    from runtime.orchestrator.host_supervisor import _AttemptContext
    from runtime.platform.process_census import ProcessObservation
    from scripts.test_thread_startup_release import HostCleanupObservationTests, HostCleanupServiceTests

    fixture = HostCleanupServiceTests()
    with HostCleanupObservationTests().native() as native, fixture.service(native) as service:
        recovery = service.recovery
        owner = CleanupOwner(runtime=str(native.root), org='synthetic', database=str(native.root / 'org.db'),
            agent_id='worker', session_id='sess-original', preparation_id='prep', attempt_id='attempt')
        record = fixture.record(native, owner=owner, bound_only=True)
        recovery._live[record.record_id] = record
        logical_id = 'a' * 64
        handle = replace(native.running, invocation_kind='task',
                         request_id='b' * 64 if case == 'foreign' else logical_id)
        agent = 'other' if case == 'principal' else owner.agent_id
        ctx = _AttemptContext(logical_id, 0, time.monotonic, move_identity=(owner.org, agent, logical_id))
        ctx._cleanup_record = record
        ctx.bind_running(handle, 1.0)
        ctx.freeze_terminal(TerminalReason.CANCELLED)
        if case == 'measurement':
            ctx.note_sample_error()
        if case == 'query':
            native.error = 'timeout'
        if case in ('survivors', 'replacement'):
            native.processes[456] = ProcessObservation(456, 1, 456, '22', state='S')
            (native.cg / 'cgroup.procs').write_text('456\n')
            (native.cg / 'cgroup.events').write_text('populated 1\n')
            if case == 'replacement':
                native.generation = 'b' * 32

        finish = native.backend.finish
        calls = []

        def backend_finish(*args, **kwargs):
            calls.append(args[0])
            if case in ('exception', 'foreign', 'principal'):
                raise RuntimeError('synthetic teardown exception')
            return finish(*args, **kwargs)

        monkeypatch.setattr(native.backend, 'finish', backend_finish)
        start = threading.Barrier(2, timeout=5)

        def reconcile():
            start.wait()
            service.supervisor._finish_and_reconcile(ctx)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(reconcile) for _ in range(2)]
            for result in results:
                result.result(timeout=10)
        assert calls == [handle]
        saved = HostCleanupStore(native.root, native.root).read(record.record_id)
        assert (saved.owner, saved.target, saved.phase) == (owner, record.target, 'unresolved')
        assert saved.generation == record.generation + 1, 'one backend finish published twice'
        facts = [c for c in saved.causes if c.code.startswith('task_teardown_')]
        if case in ('exception', 'survivors'):
            assert [c.code for c in facts] == ['task_teardown_' + case]
            fact = facts[0]
            assert fact.version == 1 and fact.generation == saved.generation
            assert fact.request_id == logical_id
            identity = dict(backend=handle.backend, request_id=logical_id, token=handle.token)
            assert fact.handle_digest == sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            corrupt = saved.to_bytes().replace(fact.handle_digest.encode(), b'0' * 64)
            with pytest.raises(HostCleanupError):
                HostCleanupRecord.parse(corrupt)
        else:
            assert not facts, 'uncertainty or foreign identity cannot be teardown proof'
