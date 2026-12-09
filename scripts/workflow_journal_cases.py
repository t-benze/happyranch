"""Shared-journal cases in the existing private schema-load venue."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from contextlib import contextmanager

from runtime.models import TaskRecord
from runtime.orchestrator.task_pause import TaskInvocation
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget


def _closed_failure(ns: dict[str, Any], f: Any) -> None:
    """Existing P0 original-owner fixture: no reservation, host or injected budget."""
    task = f.db.get_task(f.ids.visit_task_id)
    inv = TaskInvocation(f.org.orchestrator, task, task.assigned_agent,
        'journal-failure-session', owner='sequential', workflow_dispatcher=f.org.workflow_sequential_dispatch)
    held = inv.store.held_uncommitted
    calls = []
    def fail_once(key: str) -> Any:
        calls.append(key)
        if len(calls) == 1:
            raise RuntimeError('synthetic original pre-reservation failure')
        return held(key)
    async def prepare() -> None:
        f.org.orchestrator._main_loop = asyncio.get_running_loop()
        await asyncio.to_thread(inv.prepare)
    with patch.object(inv.store, 'held_uncommitted', fail_once):
        try:
            asyncio.run(prepare())
        except RuntimeError as exc:
            assert str(exc) == 'synthetic original pre-reservation failure'
        else:
            raise AssertionError('original P0 failure did not occur')
    assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['state'] == 'held', tuple(
        tuple(row) for row in f.conn.execute("SELECT action,payload FROM audit_log WHERE task_id=?", (task.id,)))
    assert [json.loads(row[0])['stage'] for row in f.conn.execute(
        "SELECT payload FROM audit_log WHERE task_id=? AND action='workflow_seq_native_launch_failure' ORDER BY id",
        (task.id,))] == ['intent', 'closed']


def _sibling(f: Any, ordinal: int, *, width: int = 60000) -> TaskInvocation:
    task = TaskRecord(id='journal-sibling-%03d' % ordinal, parent_task_id=f.source.id,
        assigned_agent='s3_manager', team='engineering', task_type='task',
        status='in_progress', brief='Private ordinary journal sibling',
        active_fanout=json.dumps(dict(children_ids=['ordinary-join'], width=1,
            manager_agent='s3_manager', status='spawned', join_summary=None,
            children_details=[dict(agent='s3_author', prompt='x' * width)])))
    f.db.insert_task(task)
    inv = TaskInvocation(f.org.orchestrator, task, task.assigned_agent,
        'journal-sibling-session-%03d' % ordinal)
    inv.prepare()
    return inv


def _route(f: Any) -> Any:
    from runtime.daemon.routes import tasks
    original = tasks._log_cancellation_refusal
    def observed(*args: Any, **kwargs: Any) -> Any:
        import traceback
        traceback.print_exception(args[2])
        return original(*args, **kwargs)
    with patch.object(tasks, '_log_cancellation_refusal', observed):
        return asyncio.run(tasks.cancel_task(f.ids.carrier_task_id,
            tasks.CancelBody(cascade=True, rationale='private journal acceptance'), f.org))


@contextmanager
def _served_fixture(ns: dict[str, Any], history: bool) -> Any:
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_contracts import GenericLimits
    definition = ns['s3_definition']()
    definition['limits'].update(max_visits=64, max_events=4096, max_recoveries=32)
    if history:
        for node in definition['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
    with patch.dict(ns, {'s3_definition': lambda: definition}), ns['s5fixture'](admitted=False, recoveries=32) as f:
        f.remaining = GenericLimits(max_visits=64, max_events=4096, max_recoveries=64)
        _batch(ns, f, 'journal-target')
        ns['s5release'](f)
        yield f


def _fresh(ns: dict[str, Any], *, once: bool = False) -> None:
    from runtime.workflows.sequential_launch_failures import closed_proof
    from runtime.workflows.sequential_control import validate_control_write
    for change in (('none',) if once else ('none', 'entry', 'session', 'negative', 'control')):
        with ns['s4fixture'](events=32) as f:
            _closed_failure(ns, f)
            sibling = _sibling(f, 1, width=1000)
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            visit = ns['s4row'](f, 'workflow_seq_visits', f.ids.visit_id)
            root = f.source.id
            budget = _ReadBudget()
            capture = f.org.workflow_authority.capture_admission()
            with f.org.workflow_authority.admission_writer(capture) as conn, _sql_budget(conn, budget):
                validate_control_write(conn, org_slug='scratch', deadline=budget.deadline,
                    run_ids=frozenset((run['id'],)))
                assert closed_proof(conn, run, visit, budget)['kind'] == 'launch_failed_before_start'
                raw = conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?', (root,)).fetchone()[0]
                charge = budget._journal_bytes
                assert charge >= 24 * len(raw.encode()) + 512, 'journal was not fully charged'
                if change == 'entry':
                    row = sibling.store.row_uncommitted(root)
                    entry = row['journal']['entries'][0]
                    entry.update(task_id=visit['task_id'], agent=visit['principal'], phase='unknown')
                    assert closed_proof(conn, run, visit, budget)['kind'] == 'launch_failed_before_start'
                    assert budget._journal_bytes == charge, 'editable native row mutated shared data before Save'
                    sibling.store.save_journal_uncommitted(row)
                elif change == 'session':
                    conn.execute('UPDATE tasks SET current_session_id=? WHERE id=?', ('changed-session', visit['task_id']))
                elif change == 'negative':
                    # A negative ancestor is a data observation too. The native
                    # control-row owner creates it; no direct SQL invalidation.
                    sibling.store.ensure_uncommitted(visit['task_id'])
                elif change == 'control':
                    sibling.store.write_control_uncommitted('UPDATE task_pause_controls SET actor=? WHERE root_task_id=?',
                        ('synthetic-control-writer', root))
                try:
                    second = closed_proof(conn, run, visit, budget)
                except ValueError as exc:
                    expected = dict(entry='workflow_seq_launch_failure_unsettled',
                        session='workflow_seq_launch_failure_native_conflict')
                    assert str(exc) == expected[change], (change, str(exc))
                else:
                    assert change in ('none', 'negative', 'control') and second['kind'] == 'launch_failed_before_start'
                if change == 'none':
                    assert budget._journal_bytes == charge, 'unchanged text charged twice'
                elif change in ('negative', 'control'):
                    assert budget._journal_bytes >= 2 * charge, 'native writer left a stale copy'
                elif change == 'entry':
                    assert budget._journal_bytes > charge, 'journal writer did not recharge'
            print('PASS PR2 journal freshness', change, 'journal_bytes', budget._journal_bytes, flush=True)


def _cancel(ns: dict[str, Any], *, history: bool = False, unknown: bool = False,
            pending: bool = False) -> None:
    from scripts.workflow_run_baseline import observe_meters, _totals
    from fastapi import HTTPException
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted, validate_control_write
    from runtime.infrastructure.task_pause_controls import MAX_JOURNAL_BYTES
    from runtime.workflows.sequential_refusals import diagnostic

    class ProbeRollback(Exception):
        """Test-only rollback AFTER a successful real fence, never exhaustion."""

    with _served_fixture(ns, history) as f:
        if history:
            for ordinal, size in enumerate((1048576, 245760 if pending else 800000)):
                if pending and ordinal == 1:
                    import sqlite3
                    from runtime.workflows.sequential_dispatch import SequentialDispatcher
                    from runtime.workflows.sequential_history_allowance import HistoryAllowanceExhausted
                    # Exercise the same real candidate writer beneath s4baccept.
                    # Its dispatcher wrapper deliberately converts refusal to Held;
                    # here the original admission transaction must roll back whole.
                    with sqlite3.connect(':memory:') as checkpoint:
                        f.conn.backup(checkpoint)
                        ns['s4closed'](f, f.ids.visit_id,
                            summary=ns['s4bsummary']('ready', content=b'x' * 800000), terminal='success')
                        f.conn.execute('UPDATE task_results SET confidence_score=80 WHERE confidence_score IS NULL')
                        f.conn.commit()
                        before = ns['storage_snapshot'](f.conn)
                        capture = f.org.workflow_authority.capture_admission()
                        try:
                            with f.org.workflow_authority.admission_writer(capture) as writer:
                                SequentialDispatcher(f.org)._accept_generic_candidate(writer,
                                    run_id=f.ids.run_id, visit_id=f.ids.visit_id, capture=capture)
                        except HistoryAllowanceExhausted as exc:
                            assert diagnostic(exc).cause.value == 'history_allowance_exhausted'
                        else:
                            raise AssertionError('pending reservation admitted original 800000 second seed')
                        assert ns['storage_snapshot'](f.conn) == before, 'refused history candidate changed storage or row counts'
                        checkpoint.backup(f.conn)
                    print('PASS PR2 journal pending original second seed refused whole', flush=True)
                print('PR2_JOURNAL_HISTORY_SEED', ordinal, size, flush=True)
                ns['s4closed'](f, f.ids.visit_id,
                    summary=ns['s4bsummary']('ready', content=b'x' * size), terminal='success')
                assert ns['s4baccept'](f) is not None
                current = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                visit = ns['s4row'](f, 'workflow_seq_visits', current['active_visit_id'])
                f.ids = SimpleNamespace(**dict(vars(f.ids), visit_id=visit['id'], visit_task_id=visit['task_id']))
        _closed_failure(ns, f)
        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        # Small fitting route first, rolled back via the existing SQLite backup
        # test fixture pattern so the run/visit/receipts remain the same target.
        import sqlite3
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            assert _route(f) is not None
            assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
            saved.backup(f.conn)
        print('PASS PR2 journal fitting route commits', 'history' if history else 'small', flush=True)
        largest = 0
        owners = []
        refused = False
        previous_size = 26
        for ordinal in range(1, 19):
            width = 60000 if ordinal < 18 else MAX_JOURNAL_BYTES - previous_size - (delta - 60000)
            owners.append(_sibling(f, ordinal, width=width))
            if unknown:
                owners[-1].phase('unknown', context=dict(execution_unknown=True))
            root = owners[-1].store.root_uncommitted(f.source.id)['id']
            raw = f.conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                (root,)).fetchone()[0]
            delta, previous_size = len(raw.encode()) - previous_size, len(raw.encode())
            if ordinal == 18:
                assert len(raw.encode()) == MAX_JOURNAL_BYTES
            capture = f.org.workflow_authority.capture_admission()
            meter = _ReadBudget()
            acquisition_error = None
            # No route has run yet at this size. The actual native/run
            # acquisition path and original product counters establish fit.
            with observe_meters() as acquisition_meters:
                try:
                    with f.org.workflow_authority.admission_writer(capture) as conn, _sql_budget(conn, meter):
                        validate_control_write(conn, org_slug='scratch', deadline=meter.deadline,
                            run_ids=frozenset((run['id'],)), source_ids=frozenset((run['source_task_id'],)))
                        native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                            origin='founder_cancel', deadline=meter.deadline)
                        raise ProbeRollback()
                except ProbeRollback:
                    pass
                except ValueError as exc:
                    acquisition_error = exc
            before = tuple(f.conn.iterdump())
            with sqlite3.connect(':memory:') as saved:
                f.conn.backup(saved)
                with observe_meters() as meters:
                    try:
                        _route(f)
                    except HTTPException as exc:
                        assert exc.status_code == 409, exc.detail
                        assert acquisition_error is not None, 'route refused before acquisition counters proved exhaustion'
                        assert tuple(f.conn.iterdump()) == before, 'refused route changed rows'
                        assert exc.detail['cause'] in ('root_journal_exhausted', 'call_budget_exhausted'), exc.detail
                        refused = True
                if not refused:
                    assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                    saved.backup(f.conn)
            print('PR2_JOURNAL', json.dumps(dict(history=history, entries=ordinal, stored_bytes=len(raw.encode()),
                acquisition_consumed=meter.consumed, acquisition_journal=getattr(meter, '_journal_bytes', 0),
                acquisition_error=str(acquisition_error) if acquisition_error else None,
                acquisition_cause=diagnostic(acquisition_error).cause.value if acquisition_error else None,
                acquisition_totals=_totals(acquisition_meters),
                acquisition_journal_bytes=diagnostic(acquisition_error).journal_bytes if acquisition_error else None,
                refused=refused, unknown=unknown, totals=_totals(meters)), sort_keys=True), flush=True)
            if refused:
                break
            largest = len(raw.encode())
        print('PR2_JOURNAL_LARGEST_FITTING', largest, flush=True)
        if not history or pending:
            assert not refused and largest == MAX_JOURNAL_BYTES
            if pending:
                assert _route(f) is not None
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                print('PASS PR2 journal pending history reservation fits maximum and commits', flush=True)
            return
        assert refused, 'genuine run history plus full journal did not demonstrate exhaustion'
        if unknown:
            from runtime.workflows.sequential_settlement import settle_closed_visits
            from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
            saved = tuple(f.conn.iterdump())
            for attempt in range(3):
                try:
                    _route(f)
                except HTTPException as exc:
                    assert exc.status_code == 409 and exc.detail['cause'] == diagnostic(acquisition_error).cause.value
                    assert exc.detail['journal_bytes'] == diagnostic(acquisition_error).journal_bytes
                else:
                    raise AssertionError('unknown journal eventually cancelled')
                asyncio.run(settle_closed_visits(f.org, f.org.orchestrator._queue))
                drain_source_cancellations(f.org, f.source.id, settlement=True)
                assert tuple(f.conn.iterdump()) == saved, 'unknown retry/sweep changed rows or proofs'
            print('PASS PR2 journal unknown three retry/sweep cycles refused unchanged', flush=True)
        else:
            from runtime.orchestrator.task_pause import settle_live
            original = owners[-1]
            settle_live(original, cleanup=SimpleNamespace(kind='safe', processes=[]))
            row = original.store.row_uncommitted(root)
            assert not any(entry['id'] == original.identity for entry in row['journal']['entries'])
            assert _route(f) is not None
            assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
            saved = tuple(f.conn.iterdump())
            # D8: unchanged main routes a finished @2 carrier repeat to its
            # retained selected-cancel refusal. Preserve that healthy answer
            # and the exactly-once durable boundary, rather than inventing 200.
            try:
                _route(f)
            except HTTPException as exc:
                assert exc.status_code == 409 and exc.detail == dict(
                    code='sequential_cancellation_reconciliation_required', cause='unclassified', journal_bytes=0)
            else:
                raise AssertionError('finished carrier repeat changed main answer')
            assert tuple(f.conn.iterdump()) == saved
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_events WHERE run_id=? AND kind='cancellation_finished'",
                (f.ids.run_id,)).fetchone()[0] == 1
            print('PASS PR2 journal original clean close enables exactly one cancel', flush=True)


def run_journal_cases(ns: dict[str, Any], selected: str) -> None:
    if selected in ('journal-fresh', 'journal-once'):
        _fresh(ns, once=selected == 'journal-once')
    else:
        history = selected in ('journal-exhausted', 'journal-unknown')
        unknown = selected == 'journal-unknown'
        if history and not ns['pr2_classic']:
            _cancel(ns, history=True, unknown=unknown, pending=True)
            from scripts.workflow_pending_layout_cases import _classic_fixture
            with patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture}):
                _cancel(ns, history=True, unknown=unknown)
        else:
            _cancel(ns, history=history, unknown=unknown)
