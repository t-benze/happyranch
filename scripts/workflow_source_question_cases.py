"""D14-D16 cases in the existing private schema-load venue."""
from __future__ import annotations

import json
from typing import Any

from runtime.infrastructure.db.tasks import RetryClaim, Committed
from runtime.models import TaskRecord, ChainLeg
from runtime.orchestrator.chain import ChainState
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
from runtime.workflows.sequential_source_questions import chain_join_ids


def _chain_ids(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _finish
    from scripts.workflow_run_write_cases import _refused
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'before-chain')
        _finish(ns, f)
        f.db.update_task(f.source.id, block_kind=None)
        chain = ChainState(0, None, [ChainLeg(agent='s3_reviewer', prompt='Second')], 0)
        legacy = chain.serialize()
        assert 'current_child_id' not in json.loads(legacy)
        assert ChainState.deserialize(legacy).serialize() == legacy
        child = TaskRecord(id='ordinary-first', parent_task_id=f.source.id,
            assigned_agent='s3_developer', team='engineering', task_type='subtask', brief='First')
        assert isinstance(f.db.try_delegate(f.source.id, child, parent_note='chain',
            active_chain_json=legacy, expected_claim=RetryClaim.from_task(f.db.get_task(f.source.id))), Committed)
        def check(stage: str) -> None:
            with f.db.coherent_read_view() as conn:
                task = dict(conn.execute('SELECT * FROM tasks WHERE id=?', (f.source.id,)).fetchone())
                expected = [row[0] for row in conn.execute('SELECT id FROM tasks WHERE parent_task_id=? AND NOT EXISTS '
                    '(SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) '
                    'ORDER BY created_at DESC,rowid DESC LIMIT 1', (f.source.id,))]
                for narrow in (False, True):
                    budget = _ReadBudget()
                    with _sql_budget(conn, budget):
                        assert chain_join_ids(conn, task, budget, narrow=narrow) == expected, stage
                assert json.loads(task['active_chain'])['current_child_id'] == expected[0], stage
            print('PASS chain join equality', stage, expected, flush=True)
        check('first live')
        _batch(ns, f, 'after-first')
        _finish(ns, f)
        check('first live with later finished batch')
        for status in ('completed', 'failed', 'cancelled'):
            f.db.update_task(child.id, status=status)
            check('first ' + status + ' unconsumed')
        old = f.db.get_task(f.source.id).active_chain
        f.db.update_task(f.source.id, block_kind='delegated')
        second = child.model_copy(update={'id': 'ordinary-second', 'status': 'pending'})
        # A real TaskRecord normalizes status; retain the genuine next-child shape.
        second = TaskRecord(id=second.id, parent_task_id=f.source.id,
            assigned_agent='s3_reviewer', team='engineering', task_type='subtask', brief='Second')
        chain = ChainState.deserialize(old)
        chain.step_index = 1
        assert f.db.try_advance_chain(f.source.id, chain.serialize(), second, expected_active_chain_json=old)
        check('second live')
        f.db.update_task(second.id, status='completed')
        check('last finished')
        # Unchanged-main ChainState ignores unknown keys and drops them when
        # advancing. Load its exact blob, never a test-side reimplementation.
        import os
        root = os.environ.get('PR2_OLD_READER_ROOT')
        if root:
            import subprocess, sys
            before = f.db.get_task(f.source.id).active_chain
            legacy_program = """
import sys
from runtime.infrastructure.database import Database
from runtime.orchestrator.chain import ChainState, compute_advance_action
from runtime.models import TaskRecord, CompletionReport
from datetime import datetime, timezone
from pathlib import Path
db=Database(Path(sys.argv[1]))
db._task_ownership_org="scratch"
raw=db.get_task(sys.argv[2]).active_chain
chain=ChainState.deserialize(raw)
assert 'current_child_id' not in chain.serialize()
chain.step_index=0
action=compute_advance_action(chain=chain, report=CompletionReport(task_id='old',agent='s3_developer',status='completed',confidence=90,output_summary='old code advancement'))
assert action.kind=='advance'
chain.step_index=action.next_step_index
child=TaskRecord(id='old-main-next',parent_task_id=sys.argv[2],assigned_agent='s3_reviewer',team='engineering',task_type='subtask',brief='Old next')
assert db.try_advance_chain(sys.argv[2],chain.serialize(),child,expected_active_chain_json=raw)
assert 'current_child_id' not in db.get_task(sys.argv[2]).active_chain
db.close()
"""
            result = subprocess.run([sys.executable, '-c', legacy_program, str(f.db.db_path), f.source.id],
                cwd=root, env={**os.environ, 'PYTHONPATH': root}, capture_output=True, text=True)
            assert result.returncode == 0, (result.stdout, result.stderr)
            with f.db.coherent_read_view() as conn:
                task = dict(conn.execute('SELECT * FROM tasks WHERE id=?', (f.source.id,)).fetchone())
                assert chain_join_ids(conn, task, _ReadBudget(), narrow=True) == ['old-main-next']
            f.db.update_task_active_chain(f.source.id, before)
            second = f.db.get_task('old-main-next')
            print('PASS unchanged-main advance drops key; new fallback reads actual next child', flush=True)
        for bad in ('missing-task', 's5-parent', f.ids.carrier_task_id, 7):
            raw = json.loads(f.db.get_task(f.source.id).active_chain)
            raw['current_child_id'] = bad
            task = {'id': f.source.id, 'active_chain': json.dumps(raw)}
            with f.db.coherent_read_view() as conn:
                _refused(lambda: chain_join_ids(conn, task, _ReadBudget(), narrow=True), 'workflow_seq_initiator_dependency_missing')
        # Query-only bulk carriers: real chain and batches above own business
        # parity. These extra valid native keys measure the lookup, not replay.
        from scripts.workflow_pending_layout_cases import _insert
        template_run = dict(f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (f.ids.run_id,)).fetchone())
        template_event = dict(f.conn.execute('SELECT * FROM workflow_seq_events WHERE id=?', (template_run['last_event_id'],)).fetchone())
        costs = []
        for size in (1, 40, 1000, 10000):
            with f.db.coherent_read_view() as conn:
                task = dict(conn.execute('SELECT id,active_chain FROM tasks WHERE id=?', (f.source.id,)).fetchone())
                ticks = [0]
                conn.set_progress_handler(lambda: ticks.__setitem__(0, ticks[0] + 1) or 0, 1)
                try:
                    assert chain_join_ids(conn, task, _ReadBudget(), narrow=True) == [second.id]
                finally:
                    conn.set_progress_handler(None, 0)
                costs.append((ticks[0],))
                assert abs(costs[-1][0] - costs[0][0]) <= 64, costs
                print('CHAIN QUERY COST', size, ticks[0], flush=True)
            if size < 10000:
                target = {1: 40, 40: 1000, 1000: 10000}[size]
                template = f.db.get_task(f.ids.carrier_task_id)
                # No fake workflow membership is used by a business reader.
                with f.db.workflow_schema_transaction() as conn:
                    for index in range(size, target):
                        key = 'query-carrier-%05d' % index
                        f.db._insert_task_row_uncommitted(template.model_copy(update={'id': key,
                            'parent_task_id': f.source.id}), ownership=('seq_carrier', key))
                        _insert(conn, 'workflow_seq_runs', dict(template_run, id=key, carrier_task_id=key,
                            start_operation_key=key, last_event_id=key, visit_count=0, event_count=1))
                        _insert(conn, 'workflow_seq_events', dict(template_event, id=key, run_id=key,
                            sequence=1, operation_key=key, kind='held', source_visit_id=None, source_result_id=None))
                    assert conn.execute('PRAGMA foreign_key_check').fetchone() is None
