"""Real SQLite deadline attribution and incomplete-startup behavior, no providers."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace

import pytest

from runtime.daemon.coding_startup_validation import (
    CodingStartupValidation, EXHAUSTED, PENDING, deadline_interrupt, reason,
)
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

        state = SimpleNamespace(_hold_startup_orgs=holds.append)
        org = SimpleNamespace(slug='synthetic', _runner_lifetime=lifetime)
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
