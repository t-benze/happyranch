"""Remaining dimensional evidence in the existing private schema venue."""
from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from typing import Any, Iterator
from unittest.mock import patch


_OPERATIONS = ('start', 'advance', 'hold_then_retry', 'single_run_cancel',
    'initiator_done_check', 'source_settlement')
_COUNTERS = ('consumed', 'traversed', 'accepted_rows', 'sql_steps')


def _anchor(f: Any) -> None:
    # Native result INTEGER width is owned input, not historical volume.
    f.conn.execute('INSERT INTO task_results(id,task_id,agent,session_id,status,created_at) '
        'VALUES (1000000,?,?,?,?,?)', (f.source.id, f.source.assigned_agent,
            'acceptance-width-anchor', 'completed', '2026-12-04T00:00:00+00:00'))
    f.conn.commit()


def _flat(rows: list[dict], *, field: str = 'totals') -> None:
    for operation in {row['operation'] for row in rows}:
        group = [row[field] for row in rows if row['operation'] == operation]
        for counter in _COUNTERS[:-1]:
            values = [row[counter] for row in group]
            assert len(set(values)) == 1, (operation, field, counter, values)
        sql = [row['sql_steps'] for row in group]
        assert max(sql) - min(sql) <= 10000, (operation, field, 'sql_steps', sql)


@contextmanager
def _headroom_cost() -> Iterator[dict[str, int]]:
    """Observe original H acquisition/reservation; forward every call unchanged."""
    from runtime.workflows import sequential_history as history
    from runtime.workflows import sequential_task_history as selected
    totals = dict.fromkeys(_COUNTERS, 0)
    totals['org_acquisitions'] = 0

    def observed(function: Any, *args: Any, **kwargs: Any) -> Any:
        budget = kwargs['budget'] if 'budget' in kwargs else args[1]
        before = {key: getattr(budget, key) for key in _COUNTERS}
        if function is acquire:
            totals['org_acquisitions'] += 1
        try:
            return function(*args, **kwargs)
        finally:
            for key in _COUNTERS:
                totals[key] += getattr(budget, key) - before[key]

    reserve, acquire = history._reserve_generic_cancellation, selected.read_cancellation_headroom
    with patch.object(history, '_reserve_generic_cancellation',
            side_effect=lambda *a, **k: observed(reserve, *a, **k)), patch.object(
            selected, 'read_cancellation_headroom', side_effect=lambda *a, **k: observed(acquire, *a, **k)):
        yield totals


def _unfinished(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _measure, _operations, _source
    records = []
    for operation in _OPERATIONS:
        for width in ((1, 2, 3) if ns['pr2_classic'] else (1, 2, 3, 8)):
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                _anchor(f)
                target = f.source.id
                for index in range(width - 1):
                    _source(f, 'acceptance-foreign-source-%02d' % index)
                    _batch(ns, f, 'foreign-%02d' % index)
                _source(f, target)
                # D33 cap removal: eligible samples include eight admitted runs.
                if operation != 'start':
                    _batch(ns, f, 'target-000')
                name, prepare, call = next(row for row in _operations(ns, f) if row[0] == operation)
                prepare()
                with _headroom_cost() as headroom:
                    record = _measure('unfinished_org_runs', width, name, call)
                assert record['status'] == 'returned', record
                if not ns['pr2_classic']:
                    assert headroom['org_acquisitions'] == 0, 'D33 cap removal: eligible operation acquired org H'
                remainder = {key: record['totals'][key] - headroom[key] for key in _COUNTERS}
                assert all(value >= 0 for value in remainder.values()), (record, headroom)
                record.update(headroom=dict(headroom), non_headroom=remainder)
                records.append(record)
                print('UNFINISHED_COST', json.dumps(dict(width=width, operation=name,
                    totals=record['totals'], headroom=headroom, non_headroom=remainder), sort_keys=True), flush=True)
    if ns['pr2_classic']:
        _flat(records, field='non_headroom')
        for operation in _OPERATIONS:
            group = [row for row in records if row['operation'] == operation]
            h = [row['headroom']['consumed'] for row in group]
            assert h == [0, 0, 0] or h[0] < h[1] < h[2], (operation, h)
    else:
        # D33 cap removal: TOTAL cost, including every nested meter/reserve.
        _flat(records)
        assert all(row['headroom']['org_acquisitions'] == 0 for row in records), 'D33 cap removal: eligible org H acquired'
    print('PASS acceptance1 D33 cap removal; total eligible cost flat, compatibility H grows', flush=True)


def _ordinary(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_write_cases import _flat_cases
    _flat_cases(ns, source_only=False, dimensions={
        'unrelated_ordinary_tasks': (0, 50, 500),
        'unrelated_ordinary_results': (0, 50, 500),
        'unrelated_ordinary_audits': (0, 50, 500)})


def _notifications(ns: dict[str, Any]) -> None:
    from runtime.models import TaskRecord
    from scripts.workflow_run_baseline import _batch, _finish, _measure
    from runtime.workflows.sequential_initiator import observe_dependencies
    # THR-427 msg11: 100,000 real runs would take an estimated 11.5 hours
    # against a two-hour cap. The first checkpoint covers the former smoke case.
    sizes = (100, 1000, 10000)
    records, pending, count = [], set(), 0
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _anchor(f)
        # Two task IDs per run stay five digits wide through TASK-30000.
        # Otherwise a wider ID adds a byte at every occurrence in the evidence.
        f.db.insert_task(TaskRecord(id='TASK-10000', assigned_agent='s3_manager', team='engineering',
            task_type='task', status='completed', brief='Notification task ID width anchor'))
        f.confidence_through = 0  # This seed appends AUTOINCREMENT results in order.

        def equal_pending() -> None:
            actual = {row[0] for row in f.conn.execute(
                'SELECT notification_id FROM workflow_seq_pending WHERE initiator_task_id=?', (f.source.id,))}
            assert actual == pending, (count, actual, pending)

        def session(tag: str) -> str:
            sid = ('acceptance-' + tag).ljust(64, 'x')
            ns['s5newsession'](f, sid)
            return sid

        def done() -> Any:
            with f.db.coherent_read_view() as conn:
                value = observe_dependencies(conn, f.db, f.source.id)
                assert value is not None and not value['unfinished_runs']
                return value

        for size in sizes:
            while count < size:
                _batch(ns, f, 'notification-%06d' % count)
                _finish(ns, f)
                key = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox WHERE run_id=?',
                    (f.ids.run_id,)).fetchone()[0]
                count += 1
                pending.add(key)
                # Preserve three genuinely old obligations while real writers
                # finish and consume every subsequent run. No cloned history.
                if len(pending) > 3:
                    sid = session('seed-%06d' % count)
                    page = ns['s5page'](f, sid, write=True)
                    assert {item['notification_id'] for item in page['notifications']} == pending
                    _, raw = ns['s5consume'](f, sid, dict(action='workflow_wait', consume_notifications=[key]),
                        lambda: dict(wait=True))
                    assert json.loads(raw)['consume_notifications'] == [key]
                    pending.remove(key)
                equal_pending()
                if count % 1000 == 0:
                    print('NOTIFICATION_SEED', count, 'real finished runs; pending', len(pending), flush=True)
            assert len(pending) == 3
            assert not f.conn.execute('SELECT 1 FROM task_results WHERE id<=? AND confidence_score IS NULL LIMIT 1',
                (f.confidence_through,)).fetchone()
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == size
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == size - 3
            sid = session('sparse-%06d' % size)
            pages = []
            record = _measure('notification_history', size, 'delivery_sparse',
                lambda: pages.append(ns['s5page'](f, sid, write=True)))
            assert record['status'] == 'returned', record
            records.append(record)
            page = pages[0]
            assert {item['notification_id'] for item in page['notifications']} == pending
            assert len({item['run_id'] for item in page['notifications']}) == 3
            assert page['cursor'] == sorted(pending)[-1]
            equal_pending()
            # Real delivery writes on three later fixture session identities.
            # This is explicitly synthetic current-session provenance, not a
            # claim of host admission; the native fixture owns that boundary.
            for ordinal in range(2):
                sid = session('repeat-%06d-%d' % (size, ordinal))
                assert ns['s5page'](f, sid, write=True) == page
                equal_pending()
            record = _measure('notification_history', size, 'done_sparse', done)
            assert record['status'] == 'returned', record
            records.append(record)
            receipts = []
            record = _measure('notification_history', size, 'consume_default_mixed_page',
                lambda: receipts.append(ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))))
            assert record['status'] == 'returned', record
            records.append(record)
            assert json.loads(receipts[0][1])['consume_notifications'] == sorted(pending)
            pending.clear()
            equal_pending()
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == size
            sid = session('empty-%06d' % size)
            empty = []
            record = _measure('notification_history', size, 'delivery_all_consumed',
                lambda: empty.append(ns['s5page'](f, sid, write=True)))
            assert record['status'] == 'returned' and empty == [dict(notifications=[], cursor=None)], record
            records.append(record)
            record = _measure('notification_history', size, 'done_all_consumed', done)
            assert record['status'] == 'returned', record
            records.append(record)
            equal_pending()
            print('NOTIFICATION_CHECKPOINT', size, 'full operations; exact page/receipt/pending; all real writers', flush=True)
        _flat(records)
    print('PASS acceptance1a full-operation notification history', sizes, flush=True)


def run_acceptance_cases(ns: dict[str, Any], selected: str) -> None:
    if selected == 'acceptance-unfinished':
        connect = sqlite3.connect
        def uncached(*args: Any, **kwargs: Any) -> Any:
            # Match the existing paired compatibility measurement: all fresh
            # connections compile the same statements instead of comparing
            # different cache warmth left by1/2/3 seed admissions.
            return connect(*args, **dict(kwargs, cached_statements=0))
        with patch.object(sqlite3, 'connect', side_effect=uncached):
            _unfinished(ns)
    elif selected == 'acceptance-ordinary':
        _ordinary(ns)
    else:
        assert selected == 'acceptance-notifications'
        _notifications(ns)
