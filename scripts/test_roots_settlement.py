"""Focused synthetic checks, without daemon lifespan or a live org."""
from __future__ import annotations

from contextlib import closing, nullcontext
import logging
import re
from pathlib import Path
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from runtime.infrastructure.workflow_schema import _canonical_connection, _candidate_structure
from runtime.orchestrator import workflow_continuation as continuation
from runtime.workflows import sequential_history as history
from scripts.test_agent_retirement import fixture


def test_complete_reference() -> None:
    history.prepare_layout_references()
    layout = history.SequentialLayout('F', False, False, 0, False)
    with _canonical_connection('F', coding_extension=False, owner_indexed=False) as conn:
        fresh = history._ReadBudget()
        with history._sql_budget(conn, fresh):
            structure = _candidate_structure(conn, fresh)[0]
        assert history._literal_reference(layout).structure == structure
        # No additional literal database should be built under the reader lock.
        with patch.object(history, '_canonical_connection', side_effect=AssertionError('rebuilt literal')):
            history._read_layout(conn, history._ReadBudget(), history._ReadBudget(), history._ReadBudget())
        replay = history._ReadBudget()
        assert history._read_layout(conn, history._ReadBudget(), replay, history._ReadBudget())[0] == layout
        assert replay.consumed == fresh.consumed
        assert replay.accepted_rows == fresh.accepted_rows
        assert replay.sql_steps == fresh.sql_steps
        assert replay.traversed == 1 + fresh.traversed + 2 * sum(map(len, structure))
        conn.execute('ALTER TABLE workflow_contexts ADD COLUMN unexpected TEXT')
        with pytest.raises(ValueError, match='workflow_seq_complete_layout_mismatch'):
            history._read_layout(conn, history._ReadBudget(), history._ReadBudget(), history._ReadBudget())


def test_terminal_warning(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.executescript("""
            CREATE TABLE workflow_seq_source_wait_sets(source_task_id TEXT);
            INSERT INTO workflow_seq_source_wait_sets VALUES ('source');
            CREATE TABLE workflow_seq_outbox(kind TEXT,task_id TEXT);
            CREATE TABLE tasks(id TEXT,status TEXT);
        """)
        db = SimpleNamespace(_lock=threading.RLock(), coherent_read_view=lambda: nullcontext(conn))
        org = SimpleNamespace(db=db, slug=tmp_path.name, root=tmp_path, orchestrator=None)
        bridge = continuation.WorkflowContinuation(org)
        bridge.wake = Mock()
        terminal = dict(pending=True, disposition='initiator_terminal', has_unfinished=True)
        missing = dict(pending=True, disposition='unavailable', has_unfinished=True)
        cases = [
            (dict(terminal, has_unfinished=False), None),
            (dict(missing, has_unfinished=False), None),
            (missing, 'unavailable'),
            (missing, 'unavailable'),
            (terminal, 'initiator_terminal'),
            (terminal, None),
            (dict(pending=False, disposition='pending', has_unfinished=True), None),
            (terminal, 'initiator_terminal'),
        ]
        with patch.object(continuation, 'observation', return_value=None) as observe:
            for state, expected in cases:
                observe.return_value = state
                caplog.clear()
                bridge.rediscover()
                warnings = [r.message for r in caplog.records if r.levelno >= logging.WARNING]
                assert warnings == ([] if expected is None else [
                    f'initiator_unavailable org={org.slug} task=source reason={expected}'])
        assert observe.call_count == bridge.wake.call_count == len(cases)


@pytest.mark.asyncio
async def test_closed_roots_refusal(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    async with fixture(tmp_path / 'fixture', workers=('worker',)) as (org, client):
        with closing(sqlite3.connect(':memory:')) as conn:
            with pytest.raises(sqlite3.OperationalError) as fault:
                conn.execute('SELECT * FROM private_table')
        ids = set()
        for suffix in ('', '/export'):
            caplog.clear()
            with patch.object(org.db, 'root_attribute_definitions', side_effect=fault.value):
                response = await client.get('/api/v1/orgs/alpha/tasks/roots' + suffix,
                                            params={'assigned_agent': 'private_parameter'})
            assert response.status_code == 503
            assert response.json() == {'detail': {'code': 'attribute_storage_unavailable'}}
            lines = [r.message for r in caplog.records if r.levelno == logging.WARNING and
                     r.name == 'happyranch.tasks.roots']
            assert len(lines) == 1
            match = re.fullmatch(
                r'\d{4}-\d\d-\d\dT[\d:.]+\+00:00 roots_refusal route=/api/v1/orgs/\{slug\}/tasks/roots'
                + suffix + r' status=503 code=attribute_storage_unavailable exception=OperationalError'
                r' sqlite_code=1 correlation_id=([0-9a-f]{32})', lines[0])
            assert match, lines
            ids.add(match[1])
        assert len(ids) == 2


@pytest.mark.asyncio
async def test_roots_conflicts(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    from runtime.daemon.org_state import _OrgBusyError
    from runtime.daemon.state import DaemonState
    from runtime.infrastructure.task_pause_controls import PauseControlError
    from runtime.infrastructure.team_move_store import TeamMoveError
    from runtime.models import TaskRecord
    from runtime.orchestrator.team_move import DeferredTeamMove

    async with fixture(tmp_path / 'fixture') as (org, client):
        org.db.insert_task(TaskRecord(id='TASK-example', assigned_agent='worker', brief='private_body'))
        for owner, method, fault, code in (
            (DaemonState, 'is_idle', None, 'no_active_runtime'),
            (DaemonState, 'capture_orgs', _OrgBusyError('attachment_retiring'), 'attachment_retiring'),
            (DaemonState, 'capture_orgs', _OrgBusyError('attachment_changed_during_read'),
             'attachment_changed_during_read'),
            (org.db._task_pause_store, 'projection', PauseControlError('pause_control_unavailable'),
             'pause_control_unavailable'),
            (org.db, 'list_roots', TeamMoveError('team_move_native_held'), 'team_move_native_held'),
            (org.db, 'list_roots', DeferredTeamMove('private_detail'), 'team_move_conflict'),
        ):
            caplog.clear()
            with patch.object(owner, method, True if fault is None else Mock(side_effect=fault)):
                response = await client.get('/api/v1/orgs/alpha/tasks/roots')
            assert response.status_code == 409
            lines = [r.message for r in caplog.records if r.name == 'happyranch.tasks.roots']
            assert len(lines) == 1
            name = type(fault).__name__ if fault else 'HTTPException'
            assert f' status=409 code={code} exception={name} ' in lines[0]
            assert 'private_' not in lines[0]
