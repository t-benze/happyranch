"""D14-D16 cases in the existing private schema-load venue."""
from __future__ import annotations

import json
from typing import Any

from runtime.infrastructure.db.tasks import RetryClaim, Committed
from runtime.models import TaskRecord, ChainLeg
from runtime.orchestrator.chain import ChainState
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget


def _chain_ids(ns: dict[str, Any]) -> None:
    from runtime.workflows.sequential_source_questions import chain_join_ids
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


def _source_questions(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _finish, _measure
    from runtime.orchestrator.workflow_continuation import observation
    from runtime.workflows.sequential_initiator import observe_dependencies
    from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
    from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
    from types import SimpleNamespace
    results = []
    dimensions = {'finished_consumed_sessions': (1, 2, 40), 'terminal_siblings': (1, 40, 10000),
        'source_payload_bytes': (0, 100000, 1000000), 'prior_sessions': (1, 40, 10000)}
    for dimension, sizes in dimensions.items():
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            f.conn.execute('INSERT INTO task_results(id,task_id,agent,session_id,status,created_at) VALUES (1000000,?,?,?,?,?)',
                (f.source.id, f.source.assigned_agent, 'question-anchor', 'completed', '2026-12-03T00:00:00+00:00'))
            f.conn.commit()
            previous, seeded = 0, False
            for size in sizes:
                histories = size - previous if dimension == 'finished_consumed_sessions' else int(not seeded)
                for count in range(histories):
                    _batch(ns, f, 'questions-%05d' % (previous + count))
                    _finish(ns, f)
                    sid = 'questions-consume-%05d' % (previous + count)
                    ns['s5newsession'](f, sid)
                    assert len(ns['s5page'](f, sid, write=True)['notifications']) == 1
                    ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
                seeded = True
                if dimension == 'source_payload_bytes':
                    f.conn.execute('UPDATE tasks SET brief=?,note=?,final_output_dir=? WHERE id=?',
                        ('B' * size, 'N' * size, 'P' * size, f.source.id))
                    f.conn.commit()
                elif dimension == 'terminal_siblings':
                    with f.db.workflow_schema_transaction():
                        for index in range(previous, size):
                            f.db._insert_task_row_uncommitted(TaskRecord(id='question-terminal-%05d' % index,
                                parent_task_id=f.source.id, status='completed', brief='Private terminal history'))
                elif dimension == 'prior_sessions':
                    with f.db.workflow_schema_transaction():
                        for index in range(previous, size):
                            f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,created_at) VALUES (?,?,?,?,?,?)',
                                (f.source.id, f.source.assigned_agent, 'old-session-%05d' % index,
                                    'completed', 'private prior payload', '2026-12-03T00:00:00+00:00'))
                ns['s5newsession'](f, 'questions-current-empty')
                def observe() -> None:
                    state = observation(f.db, f.source.id)
                    assert state is not None and not state['unfinished_runs'] and not state['pending'], state
                    assert state['runs'] == [], 'finished history leaked into source view'
                def member() -> None:
                    with f.db.coherent_read_view() as conn:
                        state = observe_dependencies(conn, f.db, f.source.id, addressed_run_ids=(f.ids.run_id,))
                    assert state['run_ids'] == [f.ids.run_id] and not state['unfinished_runs'], state
                def prompt() -> None:
                    text = f.db._workflow_continuation.prompt_context(SimpleNamespace(id=f.source.id))
                    assert '"runs": []' in text or '"runs":[]' in text, text
                for operation, call in (('source_empty_done', observe), ('addressed_finished_member', member),
                        ('source_empty_prompt', prompt), ('cancellation_tail_discovery', lambda: drain_source_cancellations(f.org, f.source.id))):
                    from unittest.mock import patch
                    # Existing reopen fixture gives each independent call the
                    # same fresh VM tick phase; no budget/counter is changed.
                    with ns['s5reopen'](f) as fresh, patch.object(f.db, '_conn', fresh):
                        measured = _measure(dimension, size, operation, call)
                    assert measured['status'] == 'returned', measured
                    results.append(measured)
                f.db.update_task(f.source.id, status='failed')
                with ns['s5reopen'](f) as fresh, patch.object(f.db, '_conn', fresh):
                    measured = _measure(dimension, size, 'terminal_source_outer_questions',
                        lambda: assert_fenced(fence_terminal_source(f.org, f.source.id)))
                assert measured['status'] == 'returned', measured
                results.append(measured)
                f.db.update_task(f.source.id, status='in_progress')
                previous = size
    for dimension in dimensions:
        for operation in {row['operation'] for row in results}:
            rows = [row for row in results if (row['dimension'], row['operation']) == (dimension, operation)]
            for field in ('consumed', 'traversed', 'accepted_rows'):
                assert len({row['totals'][field] for row in rows}) == 1, (dimension, operation, field, [r['totals'] for r in rows])
            ticks = [row['totals']['sql_steps'] for row in rows]
            assert max(ticks) - min(ticks) <= 2000, (dimension, operation, ticks)
    print('PASS flat source questions across real consumed history, terminal siblings, sessions and source payloads', flush=True)


def assert_fenced(value: bool) -> None:
    assert value is True, value


def _source_receipt_damage(ns: dict[str, Any]) -> None:
    from contextlib import closing
    from hashlib import sha256
    import sqlite3
    from unittest.mock import patch

    from runtime.workflows import sequential_initiator as initiator
    from runtime.workflows.sequential_task_audit import audit_task_copy
    from scripts.workflow_run_baseline import _finish
    from scripts.workflow_run_write_cases import _damage, _refused

    with ns['s5fixture'](width=1) as f:
        source, actor = f.source.id, f.source.assigned_agent
        start = f.source.current_session_id
        assert f.actor.result_row_id == 1
        with f.db.workflow_schema_transaction() as conn:
            assert not initiator.snapshot_delivery(conn, source, actor, start)['notifications']
            initiator.consume_decision_uncommitted(conn, initiator_task_id=source, principal=actor,
                session_id=start, result_id=1, decision=f.decision,
                apply=lambda: dict(action='workflow_start', run_ids=[f.ids.run_id]))
        _finish(ns, f)
        sid = 'delivered-without-result'
        ns['s5newsession'](f, sid)
        notice, = ns['s5page'](f, sid, write=True)['notifications']
        key = notice['notification_id']
        copy, manifest = f.root / 'receipt-copy.db', f.root / 'receipt-witness.json'
        with closing(sqlite3.connect(copy)) as dest:
            f.conn.backup(dest)

        def audit(delivered_actor: str) -> str:
            sessions = [
                dict(actor=actor, sid=start, count=1, result=1, status='completed',
                     action='workflow_start', receipt_required=True, page=[]),
                dict(actor=delivered_actor, sid=sid, count=2, result=None, status=None,
                     action=None, receipt_required=False, page=[key]),
            ]
            manifest.write_text(json.dumps(dict(org='scratch', task=source, capture='delivery',
                                                coverage='complete', sessions=sessions)))
            result = audit_task_copy(copy, org='scratch', source=source, capture='delivery', witness_path=manifest)
            assert result['outcome'] in ('clean', 'integrity_failure'), result
            return result['reason']

        assert audit(actor) == 'complete'
        wrong_actor = audit(f.agents['s3_other_manager'].name)
        with closing(sqlite3.connect(copy)) as dest:
            dest.execute('PRAGMA foreign_keys=ON')
            raw, = dest.execute('SELECT receipt_bytes FROM workflow_seq_consumption_receipts').fetchone()
            changed = raw.replace(b'"result_id":1', b'"result_id":true')
            assert changed != raw
            _damage(dest, 'workflow_seq_consumption_receipts',
                    'UPDATE workflow_seq_consumption_receipts SET receipt_bytes=?, receipt_digest=?',
                    (changed, sha256(changed).hexdigest()))
        boolean_id = audit(actor)

        ns['s5consume'](f, sid, dict(action='workflow_wait', consume_notifications=[key]),
                        lambda: dict(action='workflow_wait'))
        _damage(f.conn, 'workflow_seq_consumed_notifications',
                'DELETE FROM workflow_seq_consumed_notifications WHERE notification_id=?', (key,))
        with f.db.coherent_read_view() as conn, patch.object(initiator, '_wake_body', wraps=initiator._wake_body) as deep:
            _refused(lambda: initiator.observe_dependencies(conn, f.db, source, ordinary_wake=True,
                     reuse_validated_page=True), 'workflow_seq_initiator_pending_conflict')
        observed = wrong_actor, boolean_id, deep.call_count
        assert observed == ('initiator_identity_conflict', 'initiator_receipt_conflict', 0), observed
        print('PASS delivery without result, typed receipt, missing spend without reconstruction', flush=True)


def _source_damage(ns: dict[str, Any]) -> None:
    _source_receipt_damage(ns)
    from scripts.workflow_run_baseline import _batch, _finish
    from scripts.workflow_run_write_cases import _damage, _refused
    from runtime.workflows.sequential_initiator import observe_dependencies
    from runtime.orchestrator.workflow_continuation import observation
    import sqlite3
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        finished = _batch(ns, f, 'question-finished')
        _finish(ns, f)
        ns['s5newsession'](f, 'question-finished-page')
        page = ns['s5page'](f, 'question-finished-page', write=True)
        state = observation(f.db, f.source.id)
        assert {row['run_id'] for row in page['notifications']} <= {row['run_id'] for row in state['runs']}
        prompt = f.db._workflow_continuation.prompt_context(f.db.get_task(f.source.id))
        assert finished.run_id in prompt
        ns['s5consume'](f, 'question-finished-page', dict(action='workflow_wait'), lambda: dict(wait=True))
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                _damage(f.conn, 'workflow_seq_consumed_notifications',
                    "UPDATE workflow_seq_consumed_notifications SET session_id='wrong-session' WHERE initiator_task_id=?",
                    (f.source.id,))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            _refused(lambda: observation(f.db, f.source.id), 'workflow_seq_foreign_key_invalid')
            saved.backup(f.conn)
        live = _batch(ns, f, 'question-live')
        ns['s5newsession'](f, 'question-live-empty')
        def read() -> None:
            state = observation(f.db, f.source.id)
            assert state['unfinished_runs'] == [live.run_id]
        read()
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            _damage(f.conn, 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_digest=? WHERE run_id=?',
                ('0' * 64, live.run_id))
            # D17 clause c: unfinished events are the run writer's dependency.
            read()
            command = ns['s4command'](f, 'cancel')
            f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
            result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) VALUES (?,?,?,?,?,?)',
                (f.source.id, f.source.assigned_agent, 'question-live-empty', 'completed',
                 ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(), '2026-12-04T00:00:00+00:00')).lastrowid
            f.conn.commit()
            f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
            before = tuple(f.conn.iterdump())
            _refused(lambda: ns['s4apply'](f, command),
                'workflow_seq_digest_invalid')
            assert tuple(f.conn.iterdump()) == before, 'damaged addressed control wrote rows'
            saved.backup(f.conn)
            for mutation in ('DELETE FROM workflow_seq_source_memberships WHERE run_id=?',
                    "UPDATE workflow_seq_source_memberships SET start_operation_key='wrong-key' WHERE run_id=?"):
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_source_memberships', mutation, (live.run_id,))
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
                assert f.conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
                before = tuple(f.conn.iterdump())
                _refused(read, 'workflow_seq_initiator_membership_conflict')
                assert tuple(f.conn.iterdump()) == before
                saved.backup(f.conn)
            _damage(f.conn, 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_digest=? WHERE run_id=?',
                ('0' * 64, finished.run_id))
            # Clause c: consumed finished history no longer vetoes this source
            # question; unfinished membership damage above still refuses.
            read()
            with f.db.coherent_read_view() as conn:
                addressed = observe_dependencies(conn, f.db, f.source.id, addressed_run_ids=(finished.run_id,))
                assert finished.run_id in addressed['run_ids']
            saved.backup(f.conn)
    print('PASS source membership damage, finished-member address and page run-name custody', flush=True)


def _payload_cancel(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _measure
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    import sqlite3, time
    records = []
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'payload-cancel')
        ns['s5release'](f)
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            for size in (0, 100000, 1000000):
                saved.backup(f.conn)
                f.conn.execute('UPDATE tasks SET note=?,brief=?,final_output_dir=? WHERE id=?',
                    ('N' * size, 'B' * size, 'P' * size, f.source.id))
                f.conn.commit()
                capture = f.org.workflow_authority.capture_admission()
                def cancel() -> None:
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                            origin='founder_cancel', deadline=time.monotonic() + 5)
                record = _measure('source_payload_bytes', size, 'native_cancel_fence', cancel)
                assert record['status'] == 'returned', record
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                records.append(record)
        for field in ('consumed', 'traversed', 'accepted_rows'):
            assert len({row['totals'][field] for row in records}) == 1, (field, records)
    print('PASS native cancel fence ignores growing source note/brief/payload columns', flush=True)


def _unit_costs(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _measure
    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    import time
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'unit-cost')
        ns['s5release'](f)
        ns['s4closed'](f, f.ids.visit_id)
        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        capture = f.org.workflow_authority.capture_admission()
        def hold() -> None:
            with f.org.workflow_authority.admission_writer(capture) as conn:
                hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                    visit_id=f.ids.visit_id, expected_cas=run['cas'], compiled=f.compiled,
                    authority=f.org.workflow_authority, capture=capture)
        record = _measure('stage2c_unit_empty_journal', 1, 'one_hold', hold)
        assert record['status'] == 'returned' and ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['state'] == 'held'
        capture = f.org.workflow_authority.capture_admission()
        def cancel() -> None:
            with f.org.workflow_authority.admission_writer(capture) as conn:
                native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                    origin='founder_cancel', deadline=time.monotonic() + 5)
        record = _measure('stage2c_unit_empty_journal', 1, 'one_held_cancel', cancel)
        assert record['status'] == 'returned' and ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
    print('MEASURED one hold and one held cancel; every independent ledger retained separately', flush=True)


def _unfinished_questions(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _finish, _measure
    from runtime.orchestrator.workflow_continuation import observation
    from unittest.mock import patch
    import sqlite3
    records = []
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        f.conn.execute('INSERT INTO task_results(id,task_id,agent,session_id,status,created_at) VALUES (1000000,?,?,?,?,?)',
            (f.source.id, f.source.assigned_agent, 'd17-anchor', 'completed', '2026-12-04T00:00:00+00:00'))
        f.conn.commit()
        remaining = f.remaining
        previous = 0
        for finished in (1, 2, 40):
            for index in range(previous, finished):
                _batch(ns, f, 'd17-done-%05d' % index)
                _finish(ns, f)
                sid = 'd17-consume-%05d' % index
                ns['s5newsession'](f, sid)
                assert len(ns['s5page'](f, sid, write=True)['notifications']) == 1
                ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
            with sqlite3.connect(':memory:') as saved:
                f.conn.backup(saved)
                for width in (1, 2, 3):
                    saved.backup(f.conn)
                    f.remaining = tuple(remaining for _ in range(width))
                    _batch(ns, f, 'd17-live-00000', count=width)
                    ns['s5newsession'](f, 'd17-current')
                    def read() -> None:
                        state = observation(f.db, f.source.id)
                        assert state['has_unfinished'] and len(state['unfinished_runs']) == width and not state['pending'], state
                    def prompt() -> None:
                        text = f.db._workflow_continuation.prompt_context(f.db.get_task(f.source.id))
                        assert all(ids.run_id in text for ids in f.batch_ids), text
                    def unfinished_fact() -> None:
                        from runtime.workflows.sequential_source_questions import has_unfinished
                        with f.db.coherent_read_view() as conn:
                            budget = _ReadBudget()
                            with _sql_budget(conn, budget):
                                assert has_unfinished(conn, f.source.id, budget)
                    for operation, call in (('done', read), ('prompt', prompt), ('has_unfinished', unfinished_fact)):
                        with ns['s5reopen'](f) as fresh, patch.object(f.db, '_conn', fresh):
                            record = _measure('d17-finished', finished, operation + '-live-' + str(width), call)
                        assert record['status'] == 'returned', record
                        records.append(record)
                saved.backup(f.conn)
            f.remaining = remaining
            previous = finished
    for operation in {row['operation'] for row in records}:
        rows = [row for row in records if row['operation'] == operation]
        for counter in ('consumed', 'traversed', 'accepted_rows'):
            assert len({row['totals'][counter] for row in rows}) == 1, (operation, counter, rows)
        ticks = [row['totals']['sql_steps'] for row in rows]
        assert max(ticks) - min(ticks) <= 2000, (operation, ticks)
    for finished in (1, 2, 40):
        for operation, byte_delta_cap in (('done', 1048576), ('prompt', 2 * 1048576)):
            rows = sorted((row for row in records if row['size'] == finished
                and row['operation'].startswith(operation + '-')), key=lambda row: row['operation'])
            assert len(rows) == 3
            # One fixed member row, never an additional full replay ledger.
            assert len({row['meter_count'] for row in rows}) == 1, (operation, finished, rows)
            deltas = [b['totals']['consumed'] - a['totals']['consumed'] for a, b in zip(rows, rows[1:])]
            assert 0 < deltas[0] == deltas[1] <= byte_delta_cap, (operation, finished, deltas)
    print('PASS D17 1/2/3 unfinished and 1/2/40 finished-consumed; prompt names every unfinished run')

    facts = [row for row in records if row['operation'].startswith('has_unfinished-')]
    for counter in ('consumed', 'traversed', 'accepted_rows', 'sql_steps'):
        assert len({row['totals'][counter] for row in facts}) == 1, (counter, facts)
    print('PASS independent indexed has_unfinished cost flat at 1/2/3 live and 1/2/40 finished', flush=True)
