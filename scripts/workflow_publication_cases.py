"""D35 fair candidate-first publication in the existing private schema venue."""
from __future__ import annotations

import sqlite3
from unittest.mock import patch

from runtime.orchestrator.workflow_continuation import WorkflowContinuation
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
from scripts.workflow_run_baseline import _batch, _finish, _measure
from scripts.workflow_run_write_cases import _damage


def publication_cases(ns: dict) -> None:
    if ns.get('pr2_classic'):
        with ns['s5fixture']() as f:
            ns['s5release'](f)
            f.queue = ns['TaskQueue']()
            f.org.orchestrator._queue = f.queue
            bridge = WorkflowContinuation(f.org)
            bridge.rediscover(diagnostics=False)
            assert f.ids.visit_task_id in ns['s6queue'](f)
            assert not hasattr(bridge, '_publication_cursor'), 'classic changed discovery mode'
        print('PASS PR3 publication classic original pending publication', flush=True)
        return
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        for index in range(32):
            _batch(ns, f, 'publication-history-%04d' % index)
            _finish(ns, f)
        target_tag = 'publication-pending-tail'
        remaining = f.remaining
        f.remaining = (remaining, remaining)
        _batch(ns, f, target_tag, count=2)
        ns['s5release'](f)
        expected = {item.visit_task_id for item in f.batch_ids}
        def reset_queue() -> None:
            f.queue = ns['TaskQueue']()
            f.org.orchestrator._queue = f.queue
        reset_queue()
        _damage(f.conn, 'workflow_seq_runs', "UPDATE workflow_seq_runs SET state='held', progress=NULL, "
            "terminal_outcome=NULL, held_node_id='develop', held_event_id=last_event_id WHERE state='finished'", ())
        # 32 non-candidates precede the two real pending candidates by insertion key.
        # Display projections only: this does not claim34 admitted live runs.
        ordered = [row[0] for row in f.conn.execute('SELECT rowid FROM workflow_seq_runs ORDER BY rowid')]
        assert len(ordered) == 34 and len(expected) == 2
        for restart in (False, True):
            bridge = WorkflowContinuation(f.org)
            bridge.rediscover(diagnostics=False)
            assert expected.isdisjoint(ns['s6queue'](f)), 'publication skipped ahead of its candidate page'
            assert bridge._publication_cursor == ordered[31], 'non-candidates did not advance cursor'
            if restart:
                bridge = WorkflowContinuation(f.org)
                bridge.rediscover(diagnostics=False)
                assert bridge._publication_cursor == ordered[31]
            bridge.rediscover(diagnostics=False)
            assert expected <= set(ns['s6queue'](f)), 'pending candidate starved behind Held runs'
            assert bridge._publication_cursor == 0, 'end page did not wrap'
            reset_queue()
            bridge.rediscover(diagnostics=False)
            assert expected.isdisjoint(ns['s6queue'](f)), 'wrap did not restart first page'
        # A current executing projection is also a non-candidate, before LIMIT.
        # Preserve row constraints and references using each run's real visit.
        _damage(f.conn, 'workflow_seq_visits', "UPDATE workflow_seq_visits SET selected=1,state='running' WHERE run_id IN "
            "(SELECT id FROM workflow_seq_runs WHERE state='held')", ())
        _damage(f.conn, 'workflow_seq_runs', "UPDATE workflow_seq_runs SET state='running',progress='executing', "
            "active_visit_id=(SELECT id FROM workflow_seq_visits WHERE run_id=workflow_seq_runs.id LIMIT 1), "
            "held_node_id=NULL,held_event_id=NULL WHERE state='held'", ())
        bridge = WorkflowContinuation(f.org)
        reset_queue()
        bridge.rediscover(diagnostics=False)
        assert expected.isdisjoint(ns['s6queue'](f)) and bridge._publication_cursor == ordered[31]
        bridge.rediscover(diagnostics=False)
        assert expected <= set(ns['s6queue'](f))
        # Even a malformed selected identity is contained to that candidate;
        # the cursor uses its bounded native rowid, never the damaged bytes.
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                _damage(f.conn, 'workflow_seq_runs', 'UPDATE workflow_seq_runs SET id=? WHERE rowid=?',
                    ('malformed\x00id', ordered[0]))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            try:
                bridge = WorkflowContinuation(f.org)
                reset_queue()
                bridge.rediscover(diagnostics=False)
                assert bridge._publication_cursor == ordered[31]
                bridge.rediscover(diagnostics=False)
                assert expected <= set(ns['s6queue'](f)), 'malformed candidate blocked later sound candidates'
            finally:
                saved.backup(f.conn)
        # A real candidate refusal leaves the other real candidate publishable.
        reset_queue()
        bridge._publication_cursor = ordered[31]
        first, second = sorted(expected)
        notify = f.dispatcher.notify_queued
        def one_refuses(task_id: str, queue: object) -> None:
            if task_id == first:
                raise ValueError('synthetic candidate refusal')
            notify(task_id, queue)
        with patch.object(f.dispatcher, 'notify_queued', side_effect=one_refuses):
            bridge.rediscover(diagnostics=False)
        assert first not in ns['s6queue'](f) and second in ns['s6queue'](f)
        # A native change after discovery is caught by the original exact gate.
        reset_queue()
        bridge._publication_cursor = ordered[31]
        def changed(task_id: str, queue: object) -> None:
            f.db.update_task(task_id, status='in_progress')
            notify(task_id, queue)
        with patch.object(f.dispatcher, 'notify_queued', side_effect=changed):
            bridge.rediscover(diagnostics=False)
        assert expected.isdisjoint(ns['s6queue'](f)), 'stale candidate escaped exact admission recheck'
    publication_cost(ns)
    print('PASS PR3 publication Held/executing32, pending tail, restart/wrap, one refusal, exact recheck', flush=True)


def publication_cost(ns: dict) -> None:
    from runtime.workflows.sequential_publication import publication_page
    for dimension, sizes in (('finished', (0, 4, 12)), ('unfinished', (0, 1, 2))):
        records = []
        for size in sizes:
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                target_tag = 'publication-fixed-target'
                for index in range(size):
                    tag = 'publication-growth-%04d' % index
                    _batch(ns, f, tag)
                    if dimension == 'finished':
                        _finish(ns, f)
                target = _batch(ns, f, target_tag)
                position = f.conn.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (target.run_id,)).fetchone()[0]
                cursor = position - 1
                def scan() -> None:
                    with ns['s5reopen'](f) as conn:
                        budget = _ReadBudget()
                        with _sql_budget(conn, budget):
                            keys, continuation = publication_page(conn, 'scratch', cursor, budget)
                        assert keys == [position] and continuation == 0
                record = _measure(dimension, size, 'publication_scan', scan)
                assert record['status'] == 'returned', record
                records.append(record)
        for counter in ('consumed', 'traversed', 'accepted_rows', 'sql_steps'):
            assert len({row['totals'][counter] for row in records}) == 1, (dimension, counter, records)
