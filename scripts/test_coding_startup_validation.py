"""Real SQLite deadline attribution and incomplete-startup behavior, no providers."""
from __future__ import annotations

import ast
import asyncio
from contextlib import closing, contextmanager, nullcontext
import json
from pathlib import Path
import sqlite3
import sys
import time
from types import FrameType, SimpleNamespace
from typing import Any

import pytest

from runtime.daemon.coding_startup_validation import (
    CodingStartupValidation, EXHAUSTED, PENDING, deadline_interrupt, reason, require_ready,
)
from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.workflows._read_exhaustion import ReadExhaustion
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget


def interrupt(dimension: str = 'deadline') -> sqlite3.OperationalError:
    budget = _ReadBudget(deadline=time.monotonic() + .001,
                         sql_limit=0 if dimension == 'sql' else 2000000)
    with sqlite3.connect(':memory:') as conn:
        try:
            with _sql_budget(conn, budget):
                conn.execute('WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL '
                             'SELECT x+1 FROM n WHERE x<1000000) SELECT sum(x) FROM n').fetchone()
        except sqlite3.OperationalError as error:
            assert isinstance(error.__cause__, ReadExhaustion)
            return error
    raise AssertionError('synthetic SQL must exhaust its original allowance')


@pytest.mark.parametrize('dimension', ['deadline', 'sql', 'unattributed'])
def test_only_deadline_interrupt_is_degradable(dimension: str) -> None:
    error = interrupt('deadline' if dimension == 'unattributed' else dimension)
    if dimension == 'unattributed':
        error.__cause__ = None
    assert deadline_interrupt(error) is (dimension == 'deadline')


def _ordinary_tasks(db: Database) -> None:
    from runtime.infrastructure.workflow_schema import _execute_ddl, initialize_complete_org_schema
    from runtime.infrastructure.workflow_sequential_schema import AUTHOR_DDL, sequential_ddl
    from runtime.infrastructure.workflow_task_ownership import initialize_fresh_sequential_ownership
    from runtime.models import TaskRecord

    initialize_complete_org_schema(db, expected_org_slug='synthetic', layout='J')
    with db.workflow_schema_transaction() as conn:
        _execute_ddl(conn, sequential_ddl(2))
        conn.execute('INSERT INTO workflow_seq_schema_versions VALUES (2)').close()
        initialize_fresh_sequential_ownership(conn)
        _execute_ddl(conn, AUTHOR_DDL)
    db._task_ownership_org = 'synthetic'
    with db._lock, db._conn:
        db._conn.execute('BEGIN IMMEDIATE').close()
        for index in range(384):
            db._insert_task_uncommitted(TaskRecord(
                id=f'invented-{index}', assigned_agent='fiction', brief='synthetic'))


@pytest.mark.parametrize('stage', ['predicate', 'candidate'], ids=['D1', 'D2'])
def test_ownership_deadline_reaches_startup_pending(tmp_path: Path, stage: str) -> None:
    from runtime.daemon import org_state
    from runtime.infrastructure.workflow_schema_load import (
        _default_policy, org_load_validation, read_workflow_schema_for_org_load,
    )
    from runtime.workflows import sequential_history as seq
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError, _bounded_rows
    from runtime.workflows.sequential_engine import SequentialRefusal

    # Run the loader's locked first decision without entering any installer.
    # Keep the load owner live until its certificate and saved data are checked.
    source = ast.parse(Path(org_state.__file__).read_text())
    decision, = (node for node in ast.walk(source) if isinstance(node, ast.With)
                 and ast.unparse(node.items[0].context_expr) == "_startup_span('org_workflow_schema')")
    code = compile(ast.Module(body=[decision], type_ignores=[]), org_state.__file__, 'exec')
    site = seq.validate_sequential_ownership_guards if stage == 'predicate' else _bounded_rows
    scans, transactions, faults, comparisons = [], [], [], []

    def observe(statement: str) -> None:
        if statement in ('BEGIN', 'ROLLBACK'):
            transactions.append((statement, conn.in_transaction, sys.exception()))
        if statement.startswith('SELECT 1 FROM tasks WHERE NOT (') and 'current_session_id' in statement:
            name = 'predicate'
        elif (statement.startswith('WITH candidate AS (') and 'FROM "tasks"' in statement
              and 'current_session_id' in statement and 'GLOB' in statement):
            name = 'candidate'
        else:
            return
        connection, meter = seq._sql_budgets.get()[-1]
        assert connection is conn and conn.in_transaction and type(meter) is _ReadBudget
        scans.append((name, meter))
        if name == stage:
            remaining = meter.deadline - time.monotonic()
            assert 0 < remaining <= 5
            time.sleep(remaining + .005)  # The next real progress tick interrupts.

    def trace(frame: FrameType, event: str, arg: Any) -> Any:
        if frame.f_code not in (site.__code__, seq.read_sequential_layout.__code__):
            return None
        frame.f_trace_lines = False
        if event == 'exception' and frame.f_code is site.__code__ and isinstance(arg[1], sqlite3.OperationalError):
            connection, meter = seq._sql_budgets.get()[-1]
            assert connection is conn and frame.f_locals['table'] == 'tasks'
            faults.append((arg[1], meter, meter._sql_exhaustion, frame.f_locals['budget'],
                           frame.f_locals.get('cursor')))
        if event == 'return' and frame.f_code is seq.read_sequential_layout.__code__:
            comparisons.append((arg, len(transactions), conn.in_transaction))
        return trace

    def snapshot() -> tuple:
        with closing(conn.cursor()) as cursor:
            return (conn.total_changes, *(cursor.execute(f'SELECT * FROM {table}').fetchall()
                    for table in ('tasks', 'workflow_task_ownership', 'workflow_seq_runs')))

    with closing(Database(tmp_path / 'org.db')) as db, db._lock:
        _ordinary_tasks(db)
        conn = db._conn
        before = snapshot()
        assert list(map(len, before[1:])) == [384, 384, 0]
        assert _default_policy() and reason(db) is None and not conn.in_transaction
        stack, previous = seq._sql_budgets.get(), sys.gettrace()
        env = dict(db=db, slug='synthetic', attachment_owner={'startup_acquisition': True},
                   _startup_span=nullcontext, sqlite3=sqlite3, deadline_interrupt=deadline_interrupt,
                   CodingStartupValidation=CodingStartupValidation,
                   read_workflow_schema_for_org_load=read_workflow_schema_for_org_load)
        refusal = None
        with db.observe_trace(observe) as watcher, org_load_validation(db, org_slug='synthetic') as validation:
            try:
                sys.settrace(trace)
                exec(code, env)
            except CodingAuthorityHistoryError as exc:
                refusal = exc
            finally:
                sys.settrace(previous)
            assert not (watcher.failed or validation.trace.failed or validation.observer_failed)
            assert (validation.full_runs, validation.hits, validation.light_reads) == (1, 0, 0)
            assert validation.sequential_saved is validation.saved is None
            assert validation.certificate == 0 and not validation.ledgers
        (error, legacy, cause, data, cursor), = faults
        assert [name for name, _ in scans] == (['predicate'] if stage == 'predicate' else ['predicate', 'candidate'])
        assert all(meter is legacy for _, meter in scans)
        assert legacy.sql_steps < legacy.sql_limit == 32_000_000
        assert data is not legacy and data.deadline == legacy.deadline
        assert data.sql_limit == 2_000_000 and data._sql_exhaustion is None
        assert error.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT
        assert cause is legacy._sql_exhaustion and cause.allowance is legacy
        assert (cause.code, cause.dimension) == ('interrupted', 'deadline')
        if stage == 'candidate':
            with pytest.raises(sqlite3.ProgrammingError, match='closed cursor'):
                cursor.fetchone()
        assert refusal is None, f'{stage} translated the legacy deadline interrupt'
        assert error.__cause__ is cause and deadline_interrupt(error)
        assert [(sql, active) for sql, active, _ in transactions] == [('BEGIN', False), ('ROLLBACK', True)] * 2
        assert transactions[2][2] is error  # At the fresh BEGIN inside the original handler.
        (layout, count, active), = comparisons
        assert layout.sequential and layout.ownership == 2 and count == 4 and not active
        assert seq._sql_budgets.get() == stack and not conn.in_transaction
        steps = legacy.sql_steps
        assert snapshot() == before and legacy.sql_steps == steps  # Spans another progress tick.
        owner = env['deferred_coding']
        info = Path(db.db_path).stat()
        assert owner is db._coding_startup_validation and owner.identity == (info.st_dev, info.st_ino)
        assert reason(db) == PENDING
        with pytest.raises(SequentialRefusal, match=PENDING):
            require_ready(db)


def test_pending_surface_refuses_start_and_queue_without_reading() -> None:
    from runtime.workflows.sequential_dispatch import SequentialDispatcher
    from runtime.workflows.sequential_engine import SequentialRefusal
    from runtime.workflows.sequential_start import precheck_start, prepare_generic_start
    db = SimpleNamespace(_coding_startup_validation=SimpleNamespace(reason=PENDING))
    org = SimpleNamespace(db=db)
    with pytest.raises(SequentialRefusal, match=PENDING):
        precheck_start(org, {}, source_task_id='TASK-synthetic')
    with pytest.raises(SequentialRefusal, match=PENDING):
        prepare_generic_start(org, start=b'{}', source=None)
    assert SequentialDispatcher(org).queue_admission_allowed('TASK-synthetic') is False


def test_pending_recovery_keeps_workflow_owner_and_allows_ordinary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from runtime.workflows import recovery, sequential_jobs
    from unittest.mock import Mock
    db = SimpleNamespace(_coding_startup_validation=SimpleNamespace(reason=PENDING),
                         _workflow_sequential_dispatch=object())
    notify = Mock(side_effect=AssertionError('pending validation must not notify a coding run'))
    monkeypatch.setattr(sequential_jobs, 'notify', notify)
    for kind in ('legacy', 'seq_visit', 'seq_carrier', 'coding_attempt'):
        monkeypatch.setattr(recovery, 'classify_task', lambda *a, **k: recovery.WorkflowTaskOwnership(kind))
        assert recovery.recover_owned_task(db, object(), 'synthetic', 'TASK-synthetic') is (kind != 'legacy')
    notify.assert_not_called()


@pytest.mark.parametrize('outcome', ['validated', 'invalid', 'exhausted'])
def test_background_outcome_preserves_validation_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    db = initialize_fresh_org_database(tmp_path / 'happyranch.db', expected_org_slug='synthetic')
    try:
        owner = CodingStartupValidation.defer(db, 'synthetic')
        if outcome == 'invalid':
            db.insert_audit_log('', 'daemon', 'coding_unrecognized', {})
        elif outcome == 'exhausted':
            import runtime.daemon.coding_startup_validation as module
            monkeypatch.setattr(module, 'BACKGROUND_SECONDS', 0.0)
        holds = []

        @contextmanager
        def lifetime():
            yield True

        from runtime.daemon.queue import TaskQueue
        state = SimpleNamespace(_hold_startup_orgs=holds.append, queue=TaskQueue())
        org = SimpleNamespace(slug='synthetic', _runner_lifetime=lifetime,
                              thread_queue=asyncio.Queue(), orchestrator=SimpleNamespace(
                                  attach_thread_queue=lambda *a, **k: None,
                                  _rediscover_returned=lambda **k: None))
        finished = []
        monkeypatch.setattr(owner, 'finish', lambda org: finished.append(org))
        asyncio.run(owner.run(state, org))
        assert owner.seconds is not None
        assert reason(db) == {'validated': None, 'invalid': 'coding_startup_validation_invalid',
                              'exhausted': EXHAUSTED}[outcome]
        assert holds == ([{'synthetic': 'org_load_refused'}] if outcome == 'invalid' else [])
        assert finished == ([org] if outcome == 'validated' else [])
        records = db.execute("SELECT task_id,agent,payload FROM audit_log "
                             "WHERE action='workflow_startup_validation' ORDER BY id").fetchall()
        assert len(records) == 2
        assert all(tuple(row)[:2] == ('', 'daemon') for row in records)
        payload = json.loads(records[-1]['payload'])
        assert payload['outcome'] == ('validated' if outcome == 'validated' else 'unavailable')
        assert payload['reason'] == reason(db)
        assert payload['org_slug'] == 'synthetic'
        assert not db._conn.in_transaction
    finally:
        db.close()


@pytest.mark.parametrize('startup_wired', [True, False])
def test_pending_to_ready_replays_retained_parent_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, startup_wired: bool,
) -> None:
    import ast
    import hashlib
    import threading
    from types import MethodType
    from runtime.daemon.app import _attach_thread_queue_wiring
    from runtime.daemon.org_state import OrgState
    from runtime.daemon.queue import TaskQueue
    from runtime.infrastructure.audit_logger import AuditLogger
    from runtime.models import TaskRecord
    from runtime.orchestrator.orchestrator import Orchestrator
    from runtime.orchestrator.workflow_continuation import WorkflowContinuation
    from runtime.workflows import sequential_history as seq_history
    from runtime.workflows.sequential_dispatch import SequentialDispatcher
    from runtime.workflows.sequential_history import read_sequential_history
    from scripts.workflow_storage_fixture import populate_sequential

    # Reuse the supported archival fixture without executing its shell suite.
    source = Path(__file__).with_name('test-workflow-schema-load.sh').read_text()
    source = source.split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
    fixture = next(node for node in ast.parse(source).body
                   if isinstance(node, ast.FunctionDef) and node.name == 'populate_returned')
    namespace = dict(hashlib=hashlib, seq_history=seq_history,
                     read_sequential_history=read_sequential_history,
                     populate_sequential=populate_sequential)
    exec(compile(ast.Module(body=[fixture], type_ignores=[]), '<populate_returned>', 'exec'), namespace)
    db = initialize_fresh_org_database(tmp_path / 'org.db', expected_org_slug='scratch')
    try:
        namespace['populate_returned'](db)
        db.insert_task(TaskRecord(id='parent', assigned_agent='synthetic-manager',
                                 brief='Private parked parent', status='in_progress', block_kind='delegated'))
        db._conn.execute("UPDATE tasks SET parent_task_id='parent' WHERE id='source'")
        db._conn.commit()
        histories = []
        queue = TaskQueue()
        org = SimpleNamespace(db=db, slug='scratch', thread_queue=asyncio.Queue(),
                              _runner_tasks=set(), _runner_admission_closed=False)
        org._runner_lifetime = MethodType(OrgState._runner_lifetime, org)
        dispatcher = SequentialDispatcher(org)
        org.workflow_sequential_dispatch = db._workflow_sequential_dispatch = dispatcher
        orch = SimpleNamespace(_db=db, _slug='scratch', _workflow_sequential_dispatch=dispatcher,
                               _queue=queue, _audit=AuditLogger(db), _main_loop=None)
        org.orchestrator = orch
        orch._workflow_continuation = WorkflowContinuation(org)
        orch.attach_thread_queue = MethodType(Orchestrator.attach_thread_queue, orch)
        orch._rediscover_returned = MethodType(Orchestrator._rediscover_returned, orch)
        owner = CodingStartupValidation.defer(db, 'scratch')
        monkeypatch.setattr(owner, 'finish', lambda org: None)  # Unrelated preset/cutover writers only.
        state = SimpleNamespace(queue=queue, orgs_snapshot=lambda: {'scratch': org},
                                _hold_startup_orgs=lambda reasons: pytest.fail(str(reasons)))

        async def run() -> None:
            loop = asyncio.get_running_loop()
            loop_thread = threading.get_ident()

            def history(task_id: str) -> None:
                assert threading.get_ident() != loop_thread
                assert org._runner_tasks
                assert not db._conn.in_transaction
                histories.append(task_id)

            orch._update_task_history = history
            if startup_wired:
                await _attach_thread_queue_wiring(state, loop)
            assert queue._queue.empty() and histories == []
            await owner.run(state, org)  # Complete real RO validation, then the original replay.
            assert owner.reason is None
            assert queue._queue.qsize() == 1, 'validated retained return must wake its parked parent'
            assert histories == ['carrier', 'source']
            assert orch._main_loop is loop
            assert not org._runner_tasks
            await _attach_thread_queue_wiring(state, loop)
            assert queue._queue.qsize() == 1  # Original pending-item deduplication still owns replay.
            assert queue._queue.get_nowait()[:2] == ('scratch', 'parent')
            assert not org._runner_tasks

        asyncio.run(run())
    finally:
        db.close()


@pytest.mark.parametrize('dimension', ['deadline', 'sql', 'unattributed'])
def test_deadline_startup_loads_existing_org_without_passing_incomplete_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dimension: str,
) -> None:
    from runtime.config import Settings
    from runtime.daemon import org_state
    from runtime.daemon.routes.orgs import _seed_skeleton
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
    from runtime.runtime import RuntimeDir
    runtime = RuntimeDir.init(tmp_path / 'runtime')
    root = runtime.orgs_dir / 'synthetic'
    monkeypatch.setenv('HAPPYRANCH_DAEMON_HOME', str(tmp_path / 'home'))
    from runtime.daemon.paths import ensure_daemon_home
    ensure_daemon_home()
    _seed_skeleton(root, from_example=None)
    db = initialize_fresh_org_database(root / 'happyranch.db', expected_org_slug='synthetic')
    initialize_fresh_reviewer_agents(OrgPaths(root), db)
    db.close()
    original = org_state.OrgState.load(slug='synthetic', root=root, settings=Settings())
    original.close()
    failure = interrupt('deadline' if dimension == 'unattributed' else dimension)
    if dimension == 'unattributed':
        failure.__cause__ = None

    def interrupted(*args: object, **kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(org_state, 'read_workflow_schema_for_org_load', interrupted)
    attachment = {'startup_acquisition': True}
    if dimension != 'deadline':
        with pytest.raises(sqlite3.OperationalError):
            org_state.OrgState.load(slug='synthetic', root=root, settings=Settings(),
                                    attachment_owner=attachment)
        assert attachment['load_db_closed'] is True
        return
    loaded = org_state.OrgState.load(slug='synthetic', root=root, settings=Settings(),
                                     attachment_owner=attachment)
    try:
        assert reason(loaded.db) == PENDING
        assert not loaded._runner_admission_closed
        assert loaded.naming_readiness == 'ready'
        assert not loaded.db._conn.in_transaction
        owner = loaded.db._coding_startup_validation
        owner.validate()  # The full reader, never the interrupted wrapper or a partial tuple.
        assert reason(loaded.db) == PENDING  # Only the lifecycle owner may publish readiness.
        owner.finish(loaded)
    finally:
        loaded.close()
