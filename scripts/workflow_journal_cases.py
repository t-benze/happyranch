"""Shared-journal cases in the existing private schema-load venue."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import sqlite3
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from contextlib import closing, contextmanager

from runtime.models import TaskRecord
from runtime.infrastructure.task_pause_controls import JournalCapacity, MAX_JOURNAL_BYTES, _journal_peak
from runtime.orchestrator.task_pause import (
    DeferredRootPause, TaskInvocation, fingerprint, release_live, settle_live,
)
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
    (intent_id, raw), (_, closed_raw) = f.conn.execute(
        "SELECT id,payload FROM audit_log WHERE task_id=? AND action='workflow_seq_native_launch_failure' ORDER BY id",
        (task.id,)).fetchall()
    intent, closed = json.loads(raw), json.loads(closed_raw)
    assert [intent['stage'], closed['stage']] == ['intent', 'closed']
    assert closed['intent_id'] == intent_id and closed['intent_digest'] == hashlib.sha256(raw.encode()).hexdigest()
    assert all(closed[k] == v for k, v in intent.items() if k != 'stage')
    expected = dict(invocation_id=inv.identity, task_id=task.id, principal=task.assigned_agent,
                    prospective_session_id=inv.session_id)
    assert all(intent[k] == v for k, v in expected.items())
    assert closed['native_close'] == closed['native_release'] == dict(expected, disposition='not_created')
    assert (intent['run_id'], intent['visit_id'], intent['boundary']) == (
        f.ids.run_id, f.ids.visit_id, 'before_reservation')
    assert not inv.reserve_entered and not inv.launch_observed and not inv.commit_entered


def _candidate(f: Any, ordinal: int, width: int = 60000) -> TaskInvocation:
    task = TaskRecord(id='journal-sibling-%03d' % ordinal, parent_task_id=f.source.id,
        assigned_agent='s3_manager', team='engineering', task_type='task',
        status='in_progress', brief='Private ordinary journal sibling',
        active_fanout=json.dumps(dict(children_ids=['ordinary-join'], width=1,
            manager_agent='s3_manager', status='spawned', join_summary=None,
            children_details=[dict(agent='s3_author', prompt='x' * width)])))
    f.db.insert_task(task)
    inv = TaskInvocation(f.org.orchestrator, task, task.assigned_agent,
        'journal-sibling-session-%03d' % ordinal)
    return inv


def _sibling(f: Any, ordinal: int, *, width: int = 60000) -> TaskInvocation:
    inv = _candidate(f, ordinal, width)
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
def _served_fixture(ns: dict[str, Any], history: bool, *, seed: Any = None) -> Any:
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_contracts import GenericLimits
    definition = deepcopy(ns['s3_definition']())
    definition['limits'].update(max_visits=64, max_events=4096, max_recoveries=32)
    if history:
        for node in definition['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
    with patch.dict(ns, {'s3_definition': lambda: definition}), ns['s5fixture'](admitted=False, recoveries=32) as f:
        f.remaining = GenericLimits(max_visits=64, max_events=4096, max_recoveries=64)
        if seed is None:
            _batch(ns, f, 'journal-target')
            ns['s5release'](f)
        else:
            original, checkpoint = seed
            assert f.compiled.pin == original.compiled.pin
            checkpoint.backup(f.conn)
            f.ids = original.ids
            f.source = f.db.get_task(original.source.id)
            assert ns['storage_snapshot'](f.conn) == ns['storage_snapshot'](checkpoint)
            assert f.source.parent_task_id == 's5-parent'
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


def _owners(f: Any) -> tuple:
    store = f.db._task_pause_store
    with f.db._lock:
        reservations = {k: (id(r), deepcopy({a: v for a, v in vars(r).items() if a != 'coordinator'}))
                        for k, r in f.org.orchestrator._team_moves._reservations.items()}
        live = {k: (id(v), v.task.id, v.session_id, v.unsettled, v.admitted, v.launch_observed)
                for k, v in store._live.items()}
        tasks = {k: {key: id(v) for key, v in group.items()} for k, group in store._live_tasks.items()}
        return reservations, live, tasks, dict(store._promises)


def _state(ns: dict[str, Any], f: Any) -> tuple:
    q = f.queue
    assert q is f.org.orchestrator._queue and not f.db.in_transaction
    with q._admission_lock:
        queue = (id(q), deepcopy(tuple(q._queue._queue)), dict(q._pending_counts),
                 set(q._admission_reservations), dict(q._native_publication_puts))
    with f.db._lock:
        return ns['storage_snapshot'](f.conn), _owners(f), queue


def _journal(f: Any) -> tuple[int, list]:
    raw, size = f.conn.execute('SELECT admission_journal_json,length(CAST(admission_journal_json AS BLOB)) '
                              "FROM task_pause_controls WHERE root_task_id='s5-parent'").fetchone()
    data = json.loads(raw)
    assert raw == json.dumps(data, sort_keys=True, separators=(',', ':')) and size == len(raw.encode())
    return size, data['entries']


def _registered(inv: TaskInvocation) -> None:
    r = inv.move_reservation
    assert inv.prepare_complete and r.owner_live and not inv.launch_observed
    assert inv.orch._team_moves._reservations[inv.identity] is r
    assert inv.store._live[inv.identity] is inv.store._live_tasks[inv.task.id][inv.identity] is inv
    assert (r.owner_id, r.task_id, r.session_id, r.identity.agent_id) == (
        inv.identity, inv.task.id, inv.session_id, inv.agent)


def _defer(ns: dict[str, Any], f: Any, ordinal: int) -> TaskInvocation:
    loser = _candidate(f, ordinal)
    before = _state(ns, f)
    size, entries = _journal(f)
    peak = _journal_peak(entries, loser.store._promises)
    try:
        loser.prepare()
    except DeferredRootPause as exc:
        assert str(exc) == 'shared launch capacity busy' and isinstance(exc.__cause__, JournalCapacity)
    else:
        raise AssertionError(('admitted over capacity', ordinal, peak))
    assert not loser.reserve_entered and loser.move_reservation is None and _state(ns, f) == before
    assert peak[1] + 192042 > MAX_JOURNAL_BYTES
    print('PR2_JOURNAL_DEFER', ordinal, size, peak, len(loser.store._promises), flush=True)
    return loser


def _tail(f: Any, inv: TaskInvocation, *, failed: bool = False) -> int:
    from runtime.orchestrator.team_move import _task_tail
    _registered(inv)
    size, entries = _journal(f)
    prior, = [e for e in entries if e['id'] == inv.identity]
    tail = []
    token = _task_tail.set(tail)
    try:
        release_live(inv, failed=failed)
    finally:
        _task_tail.reset(token)
    assert tail == [(inv, failed)] and inv.identity not in inv.store._live
    assert inv.task.id not in inv.store._live_tasks and inv.move_reservation.owner_live
    cleanup = SimpleNamespace(kind='safe', processes=(), reason='synthetic empty')
    if failed:
        cleanup = SimpleNamespace(kind='unknown', reason='cleanup_or_report_unsettled',
            processes=[dict(pid=999999, argv=['x'*2000]*4)])
    with patch.object(f.dispatcher, 'outer_settled', wraps=f.dispatcher.outer_settled) as observed:
        settle_live(inv, failed=failed, cleanup=cleanup)
    observed.assert_called_once()
    assert observed.call_args.args[0] is inv
    result = observed.call_args.kwargs
    assert result['failed'] is failed and result['cleanup'] is cleanup
    after, retained = _journal(f)
    close, release = result['close_disposition'], result['release_disposition']
    assert close['removed'] is release['removed'] is (not failed)
    assert release == dict(owner_id=inv.identity, task_id=inv.task.id, agent=inv.agent, session_id=inv.session_id,
        owner_live=False, possible_launch=False, cleanup_failed=failed, quiescent=False, removed=not failed)
    assert not inv.move_reservation.repository_obligations
    assert result['native_entry'] == close['invocation']
    assert (inv.identity, inv.session_id) not in inv.store._promises
    reservations = inv.orch._team_moves._reservations
    if not failed:
        assert inv.identity not in reservations and close['invocation'] == prior and prior['phase'] == 'prepared'
        print('PR2_JOURNAL_RELEASE', inv.task.id, close['removed'], release, flush=True)
        assert retained == [e for e in entries if e['id'] != inv.identity]
        return after - size
    assert reservations[inv.identity] is inv.move_reservation and inv.move_reservation.cleanup_failed
    assert not inv.move_reservation.owner_live and not inv.unsettled
    current = close['invocation']
    assert current['phase'] == 'unknown' and current['context']['execution_unknown'] is True
    assert current['context']['producer_settled'] is True
    line, = current['context']['cleanup']['suffix_lines']
    assert line.startswith('\nProducer tail cleanup unknown: ')
    assert json.loads(line.split(': ', 1)[1]) == dict(reason=cleanup.reason, processes=cleanup.processes)
    assert retained == [current if e['id'] == inv.identity else e for e in entries]
    print('PR2_JOURNAL_DIAGNOSTIC', inv.task.id, size, after, after - size, flush=True)
    assert 8000 <= after - size <= 9000, (size, after)
    return after - size


def _promises(ns: dict[str, Any], history: bool, seed: tuple) -> None:
    for commit in (False, True):
        with _served_fixture(ns, history, seed=seed) as f:
            task = TaskRecord(id='journal-leaf', parent_task_id=f.source.id, assigned_agent='s3_manager',
                              team='engineering', task_type='task', status='pending', brief='Private leaf')
            f.db.insert_task(task)
            leaf = TaskInvocation(f.org.orchestrator, task, task.assigned_agent, 'journal-leaf-session')
            leaf.prepare()
            key = leaf.identity, leaf.session_id
            if commit:
                assert leaf.commit() and leaf.unsettled
                current = f.db.get_task(task.id)
                assert current.status == 'in_progress' and current.current_session_id == leaf.session_id
                assert current.orchestration_step_count == task.orchestration_step_count + 1
                assert leaf.store._promises[key] == (False, False, False)
            leaf.failed_cleanup()
            _registered(leaf)
            for ordinal in range(1, 5 if commit else 6):
                _registered(_sibling(f, ordinal))
            if commit:
                _defer(ns, f, 5)
            entry = _journal(f)[1][0]
            assert entry['id'] == leaf.identity and entry['phase'] == 'unknown'
            assert entry['context']['execution_unknown'] and (key in leaf.store._promises) is commit
            assert leaf.move_reservation.cleanup_failed and leaf.move_reservation.owner_live
            assert leaf.store._promises == ({key: (False, False, False)} if commit else {})
            print('PASS PR2 journal promise', commit, 'fits', 4 if commit else 5, flush=True)


def _history(ns: dict[str, Any], f: Any, pending: bool) -> None:
    for ordinal, size in enumerate((1048576, 245760 if pending else 800000)):
        if pending and ordinal == 1:
            from runtime.workflows.sequential_refusals import diagnostic
            from runtime.workflows.sequential_dispatch import SequentialDispatcher
            from runtime.workflows.sequential_history_allowance import HistoryAllowanceExhausted
            # Exercise the same real candidate writer beneath s4baccept.
            # Its dispatcher wrapper deliberately converts refusal to Held;
            # here the original admission transaction must roll back whole.
            initial = _state(ns, f)
            with closing(sqlite3.connect(':memory:')) as checkpoint:
                f.conn.backup(checkpoint)
                ns['s4closed'](f, f.ids.visit_id,
                    summary=ns['s4bsummary']('ready', content=b'x' * 800000), terminal='success')
                f.conn.execute('UPDATE task_results SET confidence_score=80 WHERE confidence_score IS NULL')
                f.conn.commit()
                before = _state(ns, f)
                capture = f.org.workflow_authority.capture_admission()
                try:
                    with f.org.workflow_authority.admission_writer(capture) as writer:
                        SequentialDispatcher(f.org)._accept_generic_candidate(writer,
                            run_id=f.ids.run_id, visit_id=f.ids.visit_id, capture=capture)
                except HistoryAllowanceExhausted as exc:
                    assert diagnostic(exc).cause.value == 'history_allowance_exhausted'
                else:
                    raise AssertionError('pending reservation admitted original 800000 second seed')
                assert _state(ns, f) == before, 'refused history candidate changed storage or row counts'
                checkpoint.backup(f.conn)
                assert _state(ns, f) == initial
            print('PASS PR2 journal pending original second seed refused whole', flush=True)
        print('PR2_JOURNAL_HISTORY_SEED', ordinal, size, flush=True)
        ns['s4closed'](f, f.ids.visit_id,
            summary=ns['s4bsummary']('ready', content=b'x' * size), terminal='success')
        successor = ns['s4baccept'](f)
        assert successor and successor != f.ids.visit_task_id
        current = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        visit = ns['s4row'](f, 'workflow_seq_visits', current['active_visit_id'])
        assert visit['task_id'] == successor and visit['id'] != f.ids.visit_id and visit['state'] == 'queued'
        assert [tuple(r) for r in f.conn.execute(
            "SELECT o.content_bytes,e.id FROM workflow_seq_outputs o JOIN workflow_seq_events e "
            "ON e.source_visit_id=o.visit_id WHERE o.visit_id=? AND e.kind='transition'", (f.ids.visit_id,)
        )] == [(b'x'*size, visit['predecessor_event_id'])]
        f.ids = SimpleNamespace(**dict(vars(f.ids), visit_id=visit['id'], visit_task_id=visit['task_id']))


def _charge(error: BaseException, stage: str) -> int:
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.sequential_refusals import diagnostic
    reason = diagnostic(error)
    cause = error
    while cause.__cause__ is not None and not isinstance(cause, ReadExhaustion):
        cause = cause.__cause__
    assert isinstance(cause, ReadExhaustion), (stage, error, cause)
    ledger = cause.allowance
    print('PR2_JOURNAL_CAUSE', stage, reason, cause.dimension, cause.journal_charge,
          cause.requested, cause.remaining, type(ledger).__name__, ledger.consumed,
          ledger.traversed, ledger.accepted_rows, ledger.sql_steps, flush=True)
    assert cause.dimension == 'bytes' and cause.journal_charge and cause.requested > cause.remaining >= 0
    assert ledger.consumed == 67108864 - cause.remaining + cause.requested
    assert reason.cause.value == 'root_journal_exhausted'
    assert type(reason.journal_bytes) is int and reason.journal_bytes == cause.journal_bytes > 0
    return reason.journal_bytes


def _related(f: Any) -> tuple:
    return tuple(tuple(tuple(r) for r in f.conn.execute(query)) for query in (
        "SELECT * FROM tasks WHERE id LIKE 'journal-%' ORDER BY id",
        "SELECT * FROM audit_log WHERE action='workflow_seq_native_launch_failure' ORDER BY id",
        "SELECT root_task_id,admission_journal_json FROM task_pause_controls ORDER BY root_task_id"))


def _finish(f: Any, run: dict) -> str:
    current = f.conn.execute('SELECT state,terminal_outcome,cas,last_event_id FROM workflow_seq_runs WHERE id=?',
                             (run['id'],)).fetchone()
    assert tuple(current)[:3] == ('finished', 'cancelled', run['cas'] + 1)
    assert [tuple(r) for r in f.conn.execute(
        "SELECT e.id,i.initiator_task_id FROM workflow_seq_events e LEFT JOIN workflow_seq_inbox i "
        "ON i.event_id=e.id WHERE e.run_id=? AND e.kind='cancellation_finished'", (run['id'],)
    )] == [(current[3], f.source.id)]
    assert f.db.get_task(f.ids.carrier_task_id).status == 'cancelled'
    return current[3]


def _served(f: Any, run: dict) -> None:
    before = _related(f), _owners(f)
    assert f.queue is f.org.orchestrator._queue
    live = sorted(r[0] for r in f.conn.execute(
        "SELECT id FROM tasks WHERE (id=? OR parent_task_id=?) "
        "AND status NOT IN ('completed','failed','cancelled','superseded')", (f.ids.carrier_task_id,)*2))
    assert f.ids.carrier_task_id in live
    last = f.conn.execute('SELECT max(id) FROM audit_log').fetchone()[0]
    assert _route(f) is not None
    _finish(f, run)
    assert [tuple(r) for r in f.conn.execute(
        "SELECT task_id,agent FROM audit_log WHERE id>? AND action='task_cancelled' ORDER BY task_id", (last,)
    )] == [(key, 'founder') for key in live]
    assert all(f.db.get_task(key).status == 'cancelled' for key in live)
    assert (_related(f), _owners(f)) == before
    assert f.queue is f.org.orchestrator._queue
    with f.queue._admission_lock:
        published = [item[:2] for item in f.queue._queue._queue]
        assert published.count(('scratch', f.source.id)) <= 1
        assert f.queue._pending_counts[('scratch', f.source.id)] == published.count(('scratch', f.source.id))
        assert not f.queue._admission_reservations


def _trial(ns: dict[str, Any], f: Any, run: dict, size: int) -> int:
    from fastapi import HTTPException
    from runtime.daemon.queue import TaskQueue
    from scripts.workflow_run_baseline import observe_meters, _totals
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted, validate_control_write

    class ProbeRollback(Exception):
        '''Rollback only after a successful real native fence.'''

    before = _state(ns, f)
    capture = f.org.workflow_authority.capture_admission()
    meter = _ReadBudget()
    charge = 0
    with observe_meters() as acquisition:
        stage = 'validation'
        try:
            with f.org.workflow_authority.admission_writer(capture) as conn, _sql_budget(conn, meter):
                validate_control_write(conn, org_slug='scratch', deadline=meter.deadline,
                    run_ids=frozenset((run['id'],)), source_ids=frozenset((run['source_task_id'],)))
                stage = 'fence'
                event = native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                    origin='founder_cancel', deadline=meter.deadline)
                assert event and _finish(f, run) == event
                raise ProbeRollback()
        except ProbeRollback:
            pass
        except ValueError as exc:
            charge = _charge(exc, stage)
    assert _state(ns, f) == before
    # SQLite backup does not rewind queue publication. Give this trial its
    # own queue at both bindings, then check the original after restoration.
    queue = TaskQueue()
    with closing(sqlite3.connect(':memory:')) as saved, patch.object(f, 'queue', queue), patch.object(
            f.org.orchestrator, '_queue', queue):
        f.conn.backup(saved)
        trial = _state(ns, f)
        with observe_meters() as meters:
            try:
                _served(f, run)
            except HTTPException as exc:
                assert exc.status_code == 409 and charge > 0, exc.detail
                assert _charge(exc.__context__, 'served') == charge
                assert exc.detail == dict(code='sequential_cancellation_reconciliation_required',
                                          cause='root_journal_exhausted', journal_bytes=charge)
                assert _state(ns, f) == trial
            else:
                assert not charge, 'served cancellation bypassed acquisition failure'
                saved.backup(f.conn)
    assert _state(ns, f) == before
    print('PR2_JOURNAL', json.dumps(dict(stored_bytes=size, charge=charge, stage=stage,
        acquisition_consumed=meter.consumed, acquisition_journal=getattr(meter, '_journal_bytes', 0),
        acquisition_totals=_totals(acquisition), totals=_totals(meters),
        acquisition=[m['final'] for m in acquisition], served=[m['final'] for m in meters])), flush=True)
    return charge


def _crossing(ns: dict[str, Any], f: Any, run: dict, newest: TaskInvocation, charge: int, unknown: bool) -> None:
    from fastapi import HTTPException
    from runtime.workflows.sequential_settlement import settle_closed_visits
    from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
    if not unknown:
        _tail(f, newest)
        _served(f, run)
    saved = _state(ns, f)
    for _ in range(3 if unknown else 1):
        try:
            _route(f)
        except HTTPException as exc:
            expected = 'root_journal_exhausted' if unknown else 'unclassified'
            assert exc.status_code == 409 and exc.detail == dict(
                code='sequential_cancellation_reconciliation_required', cause=expected,
                journal_bytes=charge if unknown else 0), exc.detail
        else:
            raise AssertionError('repeat unexpectedly cancelled')
        assert _state(ns, f) == saved
        if unknown:
            asyncio.run(settle_closed_visits(f.org, f.org.orchestrator._queue))
            assert _state(ns, f) == saved
            drain_source_cancellations(f.org, f.source.id, settlement=True)
            assert _state(ns, f) == saved
        else:
            _finish(f, run)
    print('PASS PR2 journal', 'unknown three unchanged cycles' if unknown else 'clean release, one cancel, inert repeat',
          flush=True)


def _size(f: Any, owners: list, target: int) -> int:
    size, entries = _journal(f)
    assert size == target and len(entries) == len(owners), (size, target, len(entries))
    assert not f.db._task_pause_store._promises
    for owner, entry in zip(owners, entries, strict=True):
        assert (entry['id'], entry['task_id'], entry['session_id'], entry['fingerprint']) == (
            owner.identity, owner.task.id, owner.session_id, fingerprint(owner.task))
        if owner.move_reservation.cleanup_failed:
            assert entry['phase'] == 'unknown' and entry['context']['execution_unknown'] is True
        else:
            assert entry['phase'] == 'prepared'
        if owner.move_reservation.owner_live:
            _registered(owner)
        else:
            assert entry['context']['producer_settled'] is True
            assert owner.orch._team_moves._reservations[owner.identity] is owner.move_reservation
            assert owner.identity not in owner.store._live and owner.task.id not in owner.store._live_tasks
    print('PR2_JOURNAL_SIZE', len(owners), size, flush=True)
    return size


def _late(f: Any, n: int, target: int, width: int) -> list:
    # The first real failed producer measures the retained diagnostic.
    # Remaining tails go through that same path after the last prepare.
    owners = [_sibling(f, 1, width=50000)]
    owners[0].failed_cleanup()
    delta = _tail(f, owners[0], failed=True)
    for i in range(2, n + 1):
        prompt = width - delta if i < n else target - _journal(f)[0] - 786 - (n-1)*delta
        assert prompt > 0
        inv = _sibling(f, i, width=prompt)
        _registered(inv)
        inv.failed_cleanup()
        owners.append(inv)
    for owner in owners[1:]:
        assert _tail(f, owner, failed=True) == delta
    print('PR2_JOURNAL_TAIL', n, delta, prompt, flush=True)
    return owners


def _cancel(ns: dict[str, Any], *, history: bool = False, unknown: bool = False,
            pending: bool = False) -> None:
    classic = history and not pending
    width = 60000 if unknown else 59977
    def target(n: int) -> int:
        return 25 + (width + 786)*n if n < 18 else MAX_JOURNAL_BYTES

    with _served_fixture(ns, history) as f, closing(sqlite3.connect(':memory:')) as checkpoint:
        if history:
            _history(ns, f, pending)
        _closed_failure(ns, f)
        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        f.conn.backup(checkpoint)
        seed = f, checkpoint
        print('PR2_JOURNAL_LAYOUT', history, pending, unknown, flush=True)
        assert not _trial(ns, f, run, 0)
        print('PASS PR2 journal fitting route commits', 'history' if history else 'small', flush=True)
        if pending and unknown:
            _promises(ns, history, seed)
        owners = []
        limit = 15 if unknown else 5
        largest = 0
        for n in range(1, (12 if classic else limit) + 1):
            inv = _sibling(f, n, width=width if classic and n > 1 else 60000)
            owners.append(inv)
            _registered(inv)
            if unknown:
                inv.failed_cleanup()
            size = _size(f, owners, target(n))
            charge = _trial(ns, f, run, size)
            if charge:
                assert classic
                print('PR2_JOURNAL_LARGEST_FITTING', largest, flush=True)
                _crossing(ns, f, run, inv, charge, unknown)
                return
            largest = size
            if classic and not unknown:
                inv.failed_cleanup()
        assert not classic, 'classic fit through 12 requires review'
        assert _journal_peak(_journal(f)[1], inv.store._promises) == (limit, 911815 if unknown else 960235)
        loser = _defer(ns, f, limit + 1)
        if not unknown:
            _tail(f, owners[0])
            loser.prepare()
            _registered(loser)
            assert _journal(f)[1][-1]['id'] == loser.identity
            _size(f, owners[1:] + [loser], target(limit))
            print('PASS PR2 journal same capacity loser prepared after release', flush=True)
            with _served_fixture(ns, history, seed=seed) as middle:
                retained = []
                for n in range(1, 16):
                    owner = _sibling(middle, n, width=width)
                    _registered(owner)
                    owner.failed_cleanup()
                    retained.append(owner)
                    if n > limit:
                        size = _size(middle, retained, target(n))
                        assert not _trial(ns, middle, run, size)
        for n in (16, 17, 18):
            with _served_fixture(ns, history, seed=seed) as late:
                retained = _late(late, n, target(n), width)
                largest = _size(late, retained, target(n))
                assert not _trial(ns, late, run, largest)
                if n == 18 and pending:
                    _served(late, run)
                    print('PASS PR2 journal pending history reservation fits maximum and commits', flush=True)
        assert largest == MAX_JOURNAL_BYTES
        print('PR2_JOURNAL_LARGEST_FITTING', largest, flush=True)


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
