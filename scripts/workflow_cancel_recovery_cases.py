"""Private S6 cancellation cases. Use the existing schema fixture and its own writers."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager, nullcontext
from itertools import product
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
from typing import Any, Iterator
from unittest.mock import patch

from runtime.daemon import jobs_runner
from runtime.daemon.cancellation_deadlines import _cleanup_turn
from runtime.daemon.job_recovery import JobRecovery
from runtime.daemon.org_state import OrgState
from runtime.daemon.queue import TaskQueue
from runtime.daemon.routes import jobs as route
from runtime.daemon.routes.tasks import CancelBody, cancel_task
from runtime.infrastructure.database import Database
from runtime.infrastructure.task_pause_controls import TaskPauseStore
from runtime.models import TaskRecord
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.orchestrator import Orchestrator
from runtime.orchestrator.producer_move import owner_for
from runtime.workflows import sequential_cancel_clock as clock
from runtime.workflows.profile_coordinator import ProfileCoordinator
from runtime.workflows.sequential_cancel_owners import CancelOwners
from runtime.workflows.sequential_cancellation_tail import settle_cancellation
from runtime.workflows.sequential_engine import SequentialRefusal
from runtime.workflows.sequential_history import _ReadBudget
from runtime.workflows.sequential_start import admit_batch_uncommitted, prepare_generic_batch
from scripts.workflow_history_allowance_cases import _queue_loop


@contextmanager
def _reopen(f: Any) -> Iterator[Any]:
    # Same independent Database and authority setup as held_consume_state_moved.
    db = Database(Path(f.db.path))
    db._task_ownership_org = 'scratch'
    db._task_pause_store = TaskPauseStore(db, 'scratch')
    orch = Orchestrator(db=db, settings=f.org.settings, paths=OrgPaths(f.root), slug='scratch', teams=f.org.teams)
    org = OrgState(slug='scratch', root=f.root, db=db, teams=f.org.teams, settings=f.org.settings, orchestrator=orch)
    try:
        coordinator = ProfileCoordinator(daemon_home=f.root.parents[2], orgs={'scratch': org})
        org._profile_coordinator = org.workflow_authority._profile_coordinator = coordinator
        coordinator.synchronize_all_dependencies()
        org.workflow_authority.recover_or_publish()
        orch._queue = TaskQueue()
        orch._sessions = org.sessions
        yield SimpleNamespace(**dict(vars(f), org=org, db=db, coordinator=coordinator, dispatcher=org.workflow_sequential_dispatch,
                                     conn=db._conn, queue=orch._queue))
    finally:
        org.close()


def _tick(anchor: dict, seconds: int) -> Any:
    sample = dict(anchor, utc_us=anchor['utc_us'] + seconds * 1_000_000,
                  elapsed_us=anchor['elapsed_us'] + seconds * 1_000_000)
    return patch.object(clock, '_sample', return_value=sample)


def _start(g: Any, f: Any, label: str, principal: str) -> str:
    # Independent task/result, using the same C4 writer as visit_job_conflicts.
    task = TaskRecord(id='c4-' + label, assigned_agent=f.source.assigned_agent, team='engineering',
                      task_type='task', status='in_progress', current_session_id='session-' + label,
                      brief='Independent private goal')
    f.db.insert_task(task)
    command = dict(f.command, operation_key='start-' + label)
    command['role_overrides'] = [dict(role, principal=principal) if role['role'] == 'developer' else role
                                 for role in command['role_overrides']]
    decision = g.s4bytes(dict(action='workflow_start', workflows=[command]))
    result = f.conn.execute("INSERT INTO task_results(task_id,agent,session_id,status,created_at,decision_json) "
        "VALUES (?,?,?,'completed',?,?)", (task.id, task.assigned_agent, task.current_session_id,
        task.created_at.isoformat(), decision.decode())).lastrowid
    f.conn.commit()
    actor = g.RetryClaim.from_task(task, result_row_id=result)
    captures = prepare_generic_batch(f.org, decision=decision, source=actor)
    with f.org.workflow_authority.admission_writer(captures[0].authority) as conn:
        member, = admit_batch_uncommitted(conn, f.db, org_slug='scratch', source=actor, decision=decision,
            captures=captures, authority=f.org.workflow_authority, remaining=(f.remaining,))
    assert f.db.get_task(member.visit_task_id).assigned_agent == principal
    g.s5release(SimpleNamespace(source=task, org=f.org, db=f.db, dispatcher=f.dispatcher))
    return member.visit_task_id


@contextmanager
def caller_cost(f: Any, label: str) -> Iterator[None]:
    from scripts.workflow_run_baseline import observe_meters, _totals
    lock = f.db._lock
    release = lock.release
    holds = []

    def record_release() -> None:
        # Only the outermost release ends a continuous hold. A caller
        # may have entered with the same database lock already held.
        if lock._is_owned() and lock._depth == 1:
            holds.append(time.monotonic() - max(start, lock._since))
        release()

    start = time.monotonic()
    with observe_meters() as meters, patch.object(lock, 'release', record_release):
        try:
            yield
        finally:
            end = time.monotonic()
            if lock._is_owned():
                holds.append(end - max(start, lock._since))
            total = _totals(meters)
            peak = {k: max((m['increments'][k] for m in meters), default=0) for k in total}
            print('H2 whole caller', label, 'seconds', round(end-start, 6),
                  'DB holds/count,total,max', len(holds), round(sum(holds), 6), round(max(holds, default=0), 6),
                  'ledgers', len(meters), 'total', total, 'max per ledger', peak, flush=True)


def _grant(g: Any, f: Any, pending: str, principal: str, label: str, *, historical: bool = False) -> None:
    with caller_cost(f, label + ' independent Start'):
        fresh = _start(g, f, label, principal)
    assert f.dispatcher.queue_admission_allowed(fresh)
    _grant_queued(g, f, pending, principal, label, historical=historical)
    print('C4', label, 'independent Start', fresh, 'original queued launch committed', pending)


def _grant_queued(g: Any, f: Any, pending: str, principal: str, label: str, *, historical: bool = False) -> None:
    with caller_cost(f, label + ' queued admission'):
        assert f.dispatcher.queue_admission_allowed(pending)
    with caller_cost(f, label + ' preparation'):
        inv = f.dispatcher.queue_started(pending)['invocation']
    assert inv and inv.agent == principal
    # Lose the earlier release after queue preparation. Borrow the actual
    # writer transaction so a refusal cannot be supplied by a stale queue hint.
    with f.db._lock:
        damage = [("DELETE FROM audit_log WHERE task_id=? AND action='sequential_cancel_confirmed'",
                   f.ids.visit_task_id)]
        if historical:
            damage = [("UPDATE tasks SET completed_at=NULL WHERE id=?", f.ids.visit_task_id)]
        if getattr(f, 'prepared_release', False):
            damage.extend((sql, f.ids.visit_task_id) for sql in (
                "DELETE FROM audit_log WHERE task_id=? AND action='sequential_cancel_prepared_retired'",
                "DELETE FROM audit_log WHERE task_id=? AND action GLOB 'sequential_cancel_*'"))
        if getattr(f, 'first_drain', None):
            damage.extend((statement, f.first_drain) for statement in (
                "DELETE FROM audit_log WHERE task_id=? AND action='sequential_cancel_drained'",
                "DELETE FROM audit_log WHERE task_id=? AND action GLOB 'sequential_cancel_*'",
                "UPDATE audit_log SET payload='{}' WHERE task_id=? AND action='sequential_cancel_drained'"))
        for statement, target in damage:
            f.conn.execute('BEGIN IMMEDIATE')
            try:
                count = f.conn.execute(statement, (target,)).rowcount
                assert count > 1 if 'GLOB' in statement else count == 1
                try:
                    f.dispatcher._claim_launch_uncommitted(inv)
                except SequentialRefusal as exc:
                    assert exc.code == 'sequential_queue_unavailable'
                else:
                    raise AssertionError(('C4 final launch ignored damaged original proof', statement))
                assert f.db.get_task(pending).status.value == 'pending'
            finally:
                f.conn.rollback()
    inv.publish_binding = lambda: f.org.sessions._set_active_locked(
        pending, principal, inv.session_id, org_slug='scratch', recovery=False)
    with caller_cost(f, label + ' final SID grant'):
        assert inv.commit()
    with g.s5reopen(f) as reader:
        row = reader.execute("SELECT t.status,t.orchestration_step_count,t.current_session_id,v.session_id "
            "FROM tasks t JOIN workflow_seq_visits v ON v.task_id=t.id WHERE t.id=?", (pending,)).fetchone()
        assert tuple(row) == ('in_progress', 1, inv.session_id, inv.session_id)
    assert f.org.sessions.get_active(pending, principal) == inv.session_id


async def public_release_cases(helpers: dict) -> None:
    """Use the released definition and real plural completion route, never the S5 pin."""
    g = SimpleNamespace(**helpers)

    async def start(f: Any, label: str) -> Any:
        manager, sid = 's3_manager', 'sid-' + label
        f.source = TaskRecord(id='source-' + label, assigned_agent=manager, team='engineering',
            task_type='task', status='in_progress', current_session_id=sid, brief='Independent private goal')
        f.db.insert_task(f.source)
        f.org.sessions.set_active(f.source.id, manager, sid, org_slug='scratch')
        g.s6bind_v2(f, sid)
        decision = await g.dr_compose(f)
        with caller_cost(f, label + ' public plural Start'):
            row, _ = await g.dr_post(f, decision)
        run, = f.conn.execute('SELECT * FROM workflow_seq_runs WHERE source_result_id=?', (row['id'],))
        assert run['source_task_id'] == f.source.id and run['source_session_id'] == sid
        member = g.dr_ids(f, run)
        g.s5release(f)
        assert member.visit_task_id in g.s6queue(f)
        return member

    for queued, cold in product((False, True), repeat=2):
        label = ('queued' if queued else 'fresh') + ('-cold' if cold else '-warm')
        async with g.seq_fixture() as f:
            f.org.orchestrator.attach_sessions(f.org.sessions)
            prior = await start(f, 'already-queued') if queued else None
            for index in range(4):
                member = await start(f, 'release-' + str(index))
                f.batch_ids = (member,)
                f.ids = g.s6blaunch(f, 0)
                assert f.db.get_task(member.visit_task_id).assigned_agent == 's3_author'
                before = time.time_ns() // 1000
                assert (await cancel_task(member.carrier_task_id, CancelBody(rationale='private stop'), f.org))['ok']
                anchor = json.loads(g.s6bclock(f, member, before)[1])['upper']
                g.s4closed(f, member.visit_id, native_status='cancelled', terminal='cancelled', preserve_session=True)
                with _tick(anchor, 59):
                    settle_cancellation(f.org, member.run_id, settlement=True)
                assert g.s4row(f, 'workflow_seq_runs', member.run_id)['terminal_outcome'] == 'cancelled'
            with (_reopen(f) if cold else nullcontext(f)) as target:
                state = f.app.state.daemon
                target.org.orchestrator._main_loop = asyncio.get_running_loop()
                target.org.orchestrator._host_supervisor = f.org.orchestrator._host_supervisor
                with patch.dict(state.orgs, scratch=target.org), patch.object(state, 'profile_coordinator', target.coordinator):
                    if prior is None:
                        prior = await start(target, label)
                    elif cold:
                        target.org.orchestrator._workflow_continuation.rediscover()
                    pending = prior.visit_task_id
                    items = g.s6queue(target)
                    assert items.count(pending) == 1, (label, items, pending)
                    for expected in items[:items.index(pending) + 1]:
                        assert target.queue._queue.get_nowait()[1] == expected
                    await asyncio.to_thread(_grant_queued, g, target, pending, 's3_author', label)
                    assert target.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == 5
                    print('PASS D6-C', label, 'after four original releases through final SID grant', flush=True)


async def _unbound(g: Any, f: Any, pending: str) -> None:
    """Let the actual cancelled queue worker join without ever binding its SID."""
    import threading
    from runtime.config import Settings
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.daemon.state import DaemonState
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.runtime import RuntimeDir

    state = DaemonState(runtime=RuntimeDir(f.root.parent.parent), settings=Settings())
    state.orgs['scratch'] = f.org
    orch = f.org.orchestrator
    previous = orch._main_loop
    orch._main_loop = asyncio.get_running_loop()
    orch.attach_sessions(f.org.sessions)
    key = f.ids.visit_task_id
    entered, resume = threading.Event(), threading.Event()
    prepare = TaskInvocation.prepare

    def pause(inv: Any) -> None:
        prepare(inv)
        assert inv.task.id == key and not inv.admitted
        entered.set()
        assert resume.wait(15)

    try:
        f.dispatcher.notify_queued(key, f.queue)
        item = f.queue._queue.get_nowait()
        f.queue._record_dequeue(item)
        assert item[1] == key
        with patch.object(TaskInvocation, 'prepare', pause):
            worker = asyncio.create_task(f.queue._consume(Dispatcher(state), item))
            try:
                assert await asyncio.to_thread(entered.wait, 10), 'missing registered preparation'
                assert (await cancel_task(f.ids.carrier_task_id, CancelBody(), f.org))['ok']
                assert not f.dispatcher.queue_admission_allowed(pending)
            finally:
                resume.set()
                await worker
        f.queue.assert_native_idle()
        with g.s5reopen(f) as reader:
            assert reader.execute("SELECT count(*) FROM audit_log WHERE task_id=? "
                "AND action='sequential_cancel_prepared_retired'", (key,)).fetchone()[0] == 1
            assert reader.execute("SELECT current_session_id, orchestration_step_count FROM tasks "
                "WHERE id=?", (key,)).fetchone()[:] == (None, 0)
        settle_cancellation(f.org, f.ids.run_id, settlement=True)
    finally:
        orch._main_loop = previous
        state.metrics_store.close()
        state.direct_connect_authority_store.close()


def _preclock(g: Any, f: Any, index: int) -> None:
    """Pre-deadline fixture from 6ed6fca8. No attachment or confirmation existed."""
    from runtime.workflows import sequential_control as control, sequential_cancellation_tail as tail
    from runtime.workflows.sequential_business_hold import generic_closed_visit
    from runtime.workflows.sequential_initiator import wake_uncommitted
    ids = f.ids = g.s6blaunch(f, index)
    append = control._append_event

    def old_event(*args: Any, **kwargs: Any) -> str:
        kwargs.pop('deferred_visit')
        return append(*args, **kwargs)

    with patch.object(control, '_append_event', old_event), patch.object(tail, 'settle_cancellation'):
        assert g.s6bcancel(f, ids.carrier_task_id)['ok']
    g.s4closed(f, ids.visit_id, native_status='cancelled', terminal='cancelled', preserve_session=True)
    capture = f.org.workflow_authority.capture_admission()
    with f.org.workflow_authority.admission_writer(capture) as conn:
        run = g.s4row(f, 'workflow_seq_runs', ids.run_id)
        visit = g.s4row(f, 'workflow_seq_visits', ids.visit_id)
        budget = _ReadBudget()
        proof = generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
        event = append(conn, run, kind='cancellation_finished', operation_key='cancel-finished-' + str(run['cas']),
            payload=dict(visit_id=visit['id'], closure=proof), budget=budget, resulting_state='finished', cancel=True)
        conn.execute("UPDATE workflow_seq_visits SET state='cancelled',selected=0 WHERE id=?", (visit['id'],))
        control._move(conn, run, event, state='finished', terminal_outcome='cancelled', progress=None,
                      active_visit_id=None, held_node_id=None, held_event_id=None)
        control._finish_member_carrier(conn, run)
        wake_uncommitted(conn, run, g.s4row(f, 'workflow_seq_events', event), f.compiled, {visit['id']: visit}, budget)
    assert not f.conn.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action GLOB 'sequential_cancel_*'",
                              (ids.visit_task_id,)).fetchall()


def prior_releases(helpers: dict, *, historical: bool) -> None:
    _prior_releases(helpers, historical, compatible_cold=None)
    if not helpers['pr2_classic']:
        for cold in (False, True):
            _prior_releases(helpers, historical, compatible_cold=cold)


def _prior_releases(helpers: dict, historical: bool, *, compatible_cold: bool | None) -> None:
    from runtime.workflows.sequential_history import read_sequential_layout, read_sequential_history
    from runtime.workflows.sequential_run_read_set import use_run_read_set
    from scripts.workflow_run_baseline import _batch, _source

    g = SimpleNamespace(**helpers)
    count = 4 if g.pr2_classic else 8
    with g.s6fixture(hold=False, width=3, recoveries=1) as f:
        f.agent = f.db.get_task(f.ids.visit_task_id).assigned_agent
        queued = [v.visit_task_id for v in f.batch_ids[-2:]]
        original = SimpleNamespace(**vars(f))
        f.prepared_release = not historical
        for index in range(count):
            if index % 3 == 0:
                _source(f, 'c4-prior-' + str(index))
                _batch(helpers, f, 'prior-' + str(index), count=min(3, count - index))
                g.s5release(f)
            f.ids = f.batch_ids[index % 3]
            while not f.queue._queue.empty():
                f.queue._queue.get_nowait()
            if historical:
                _preclock(g, f, index % 3)
            else:
                asyncio.run(_unbound(g, f, queued[0]))
            assert g.s4row(f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
            print('C4 prior release', index + 1, 'pre-clock' if historical else 'unbound', flush=True)
            if not f.dispatcher.queue_admission_allowed(queued[0]):
                with g.s5reopen(f) as reader:
                    _workspace_cost(reader, f.agent, index + 1)
                raise AssertionError(('C4 prior releases blocked launch', index + 1))
        compatible = compatible_cold is not None
        if compatible:
            # Compatibility sums the headroom of all unfinished members.
            # Finish two original siblings, leaving a single Held member.
            g.s5finish(original, 1)
            g.s5finish(original, 2)
            g.s5hold(original)
            g.s7legacy(f, terminal=True)
        with g.s5reopen(f) as reader:
            pending = read_sequential_layout(reader).pending
            assert pending != g.pr2_classic
            assert use_run_read_set(reader, pending, _ReadBudget()) == (pending and not compatible)
            assert f.ids.run_id in read_sequential_history(reader, expected_org_slug='scratch').run_ids
            _workspace_cost(reader, f.agent, count)
        print('C4 prior releases', count, 'historical', historical, 'Pending', pending, 'compat', compatible, flush=True)
        for cold in ((compatible_cold,) if compatible else (False, True)):
            label = ('compat-' if compatible else '') + ('cold' if cold else 'warm')
            with (_reopen(f) if cold else nullcontext(f)) as target, _queue_loop(target):
                if compatible:
                    key = _compatible_retry(g, target, original, label)
                else:
                    check, _ = g.visit_job_conflicts(target, prefix=label + '-')
                    check(False)
                    key = queued[int(cold)]
                _grant(g, target, key, f.agent, label, historical=historical)


def _compatible_retry(g: Any, f: Any, original: Any, label: str) -> str:
    from runtime.workflows.sequential_refusals import HistoryRefusal
    # A fourth unfinished member cannot fit even before charging its identity.
    before = g.s5snap(f)['workflow_seq_runs']
    try:
        g.visit_job_conflicts(f, prefix=label + '-')
    except HistoryRefusal as exc:
        assert exc.code == 'read_bytes_exhausted' and g.s5snap(f)['workflow_seq_runs'] == before
        print('PASS H2', label, 'four unfinished members refused at summed reservation')
    else:
        raise AssertionError('H2 missing compatibility reservation')
    held = SimpleNamespace(**{**vars(f), 'source': original.source, 'ids': original.ids})
    decision = dict(action='workflow_control', workflow=g.s4command(held, 'retry'))
    with caller_cost(f, label + ' retry'):
        assert g.s6land(held, label + '-sid', decision)
    with g.s5reopen(f) as reader:
        row, = reader.execute('SELECT v.task_id,v.principal FROM workflow_seq_runs r '
            'JOIN workflow_seq_visits v ON v.id=r.active_visit_id WHERE r.id=?', (held.ids.run_id,))
        assert row[0] != held.ids.visit_task_id and row[1] == f.agent and f.db.get_task(row[0]).status == 'pending'
    return row[0]


def _accumulated(g: Any, f: Any, principal: str, queued: list[str], elapsed_owners: int) -> None:
    """Build the population through admission, binding and original terminal/outer writers."""
    from runtime.orchestrator.task_pause import _invocation
    from runtime.platform.session_backend import TerminalReason
    from scripts.workflow_run_baseline import _batch, _source

    f.agent = principal
    f.org.orchestrator._sessions = f.org.sessions
    with _queue_loop(f):
        for index in range(56):
            if index % 3 == 0:
                _source(f, f'c4-history-{index}')
                with caller_cost(f, f'after {index} releases, batch Start'):
                    _batch(vars(g), f, f'c4-{index}', count=min(3, 56 - index))
                g.s5release(f)
            ids = f.ids = f.batch_ids[index % 3]
            f.task_id = ids.visit_task_id
            assert f.dispatcher.queue_admission_allowed(f.task_id), ('C4 queue veto after releases', index)
            f.owner = f.dispatcher.queue_started(f.task_id)
            inv = f.invocation = f.owner['invocation']
            assert inv.agent == principal
            f.sid = inv.session_id
            inv.publish_binding = lambda: f.org.sessions._set_active_locked(
                f.task_id, principal, f.sid, org_slug='scratch', recovery=False)
            assert inv.commit()
            token = _invocation.set(inv)
            try:
                before = time.time_ns() // 1000
                assert g.s6bcancel(f, ids.carrier_task_id)['ok']
                anchor = json.loads(g.s6bclock(f, ids, before)[1])['upper']
                if index < elapsed_owners:
                    for second in range(1, 60):
                        with _tick(anchor, second):
                            clock.observe_confirmation(f.dispatcher, ids.run_id)
                late = index % 8 == 5
                if late:
                    with _tick(anchor, 60):
                        g.s4finish(f)
                    assert not f.dispatcher.queue_admission_allowed(queued[0])
                with _tick(anchor, 61 if late else 59):
                    g.visit_job_close(f, terminal_reason=TerminalReason.CANCELLED)
                    if late:
                        clock.observe_drain(f.org, ids.run_id)
                        if index == 5:
                            f.first_drain = ids.visit_task_id
                    else:
                        settle_cancellation(f.org, ids.run_id, settlement=True)
                run = g.s4row(f, 'workflow_seq_runs', ids.run_id)
                assert run['terminal_outcome'] == ('failed' if late else 'cancelled')
            finally:
                _invocation.reset(token)
            with caller_cost(f, f'after {index + 1} releases, queued admission'):
                allowed = f.dispatcher.queue_admission_allowed(queued[0])
            if not allowed or index == 3 or index % 8 == 7:
                with g.s5reopen(f) as reader:
                    _workspace_cost(reader, principal, index + 1)
            assert allowed, ('C4 unresolved veto', index + 1)
            if index == 3:
                check, _ = g.visit_job_conflicts(f, prefix='four-warm-')
                check(False)
                with _reopen(f) as cold, _queue_loop(cold):
                    check, _ = g.visit_job_conflicts(cold, prefix='four-cold-')
                    check(False)
    with g.s5reopen(f) as reader:
        assert f.first_drain and reader.execute(
            "SELECT count(*) FROM audit_log WHERE action='sequential_cancel_drained'").fetchone()[0] == 7
        assert reader.execute("SELECT count(*) FROM audit_log WHERE action='sequential_cancel_elapsed'").fetchone()[0] == (
            59 * elapsed_owners)
        if elapsed_owners:
            distribution = list(reader.execute("SELECT task_id, count(*) FROM audit_log "
                "WHERE action='sequential_cancel_elapsed' GROUP BY task_id"))
            assert len(distribution) == elapsed_owners and all(row[1] == 59 for row in distribution)
            print('PASS C4 bound, elapsed, drains', 56, 59 * elapsed_owners, 7, flush=True)
    if elapsed_owners:
        with f.db._lock:
            for statement in ("DELETE FROM audit_log WHERE id=?",
                              "UPDATE audit_log SET payload=json_set(payload,'$.spent_us',123) WHERE id=?"):
                f.conn.execute('BEGIN IMMEDIATE')
                try:
                    middle, = f.conn.execute("SELECT id FROM audit_log WHERE task_id=? "
                        "AND action='sequential_cancel_elapsed' AND json_extract(payload,'$.count')=30",
                        (distribution[-1][0],)).fetchone()
                    assert f.conn.execute(statement, (middle,)).rowcount == 1
                    assert not f.dispatcher.queue_admission_allowed(queued[0]), 'C4 ignored intermediate checkpoint'
                finally:
                    f.conn.rollback()
                assert f.dispatcher.queue_admission_allowed(queued[0])


def _workspace_cost(reader: Any, principal: str, count: int) -> None:
    budget = _ReadBudget()
    start = time.monotonic()
    try:
        clock.require_workspace(reader, 'scratch', principal, budget)
    finally:
        print('H2 released, rows, bytes, work, SQL, seconds', count, budget.accepted_rows,
              budget.consumed, budget.traversed, budget.sql_steps, round(time.monotonic()-start, 6), flush=True)


def release_cases(helpers: dict, *, checkpoints: bool, elapsed_owners: int | None = None) -> None:
    accumulated = elapsed_owners is not None
    g = SimpleNamespace(**helpers)
    with g.s6fixture(hold=False, width=3, recoveries=int(accumulated)) as f:
        if not accumulated:
            g.s6badditional(f, 8)
        queued = [i.visit_task_id for i in f.batch_ids[-2:]]
        principal = f.db.get_task(queued[0]).assigned_agent
        if accumulated:
            print('C4 bound population 56, elapsed owners', elapsed_owners, flush=True)
            _accumulated(g, f, principal, queued, elapsed_owners)
            ids = f.ids
            other = _start(g, f, 'other', 's3_alt')
        else:
            other = _start(g, f, 'other', 's3_alt')
            for index in range(4):
                ids = f.ids = g.s6blaunch(f, index)
                assert f.db.get_task(ids.visit_task_id).assigned_agent == principal
                before = time.time_ns() // 1000
                assert g.s6bcancel(f, ids.carrier_task_id)['ok']
                assert not f.dispatcher.queue_admission_allowed(queued[0])
                assert f.dispatcher.queue_admission_allowed(other)
                anchor = json.loads(g.s6bclock(f, ids, before)[1])['upper']
                if checkpoints:
                    for second in range(1, 60):
                        with _tick(anchor, second):
                            clock.observe_confirmation(f.dispatcher, ids.run_id)
                g.s4closed(f, ids.visit_id, native_status='cancelled', terminal='cancelled', preserve_session=True)
                with _tick(anchor, 59):
                    settle_cancellation(f.org, ids.run_id, settlement=True)
                assert g.s4row(f, 'workflow_seq_runs', ids.run_id)['terminal_outcome'] == 'cancelled'
            with g.s5reopen(f) as reader:
                count = reader.execute("SELECT count(*) FROM audit_log WHERE action='sequential_cancel_elapsed'").fetchone()[0]
                assert count == (236 if checkpoints else 0), count
                _workspace_cost(reader, principal, 4)
        for damage in ("DELETE FROM audit_log WHERE task_id=? AND action='sequential_cancel_confirmed'",
                       "DELETE FROM audit_log WHERE task_id=? AND action GLOB 'sequential_cancel_*'",
                       "UPDATE audit_log SET payload='{}' WHERE task_id=? AND action='sequential_cancel_intent'"):
            with f.db._lock:
                f.conn.execute('BEGIN')
                try:
                    assert f.conn.execute(damage, (ids.visit_task_id,)).rowcount > 0, damage
                    assert not f.dispatcher.queue_admission_allowed(queued[0]), damage
                    assert f.dispatcher.queue_admission_allowed(other), damage
                finally:
                    f.conn.rollback()
        row, = f.conn.execute("SELECT rowid,* FROM workflow_seq_evidence WHERE visit_id=? AND kind='outer'",
                              (ids.visit_id,))
        g.s6bdamage(f, 'workflow_seq_evidence', "DELETE FROM workflow_seq_evidence WHERE rowid=?", (row[0],))
        try:
            assert not f.conn.execute("SELECT 1 FROM workflow_seq_evidence WHERE rowid=?", (row[0],)).fetchone()
            assert not f.dispatcher.queue_admission_allowed(queued[0])
            assert f.dispatcher.queue_admission_allowed(other)
        finally:
            columns = ','.join(row.keys())
            placeholders = ','.join('?' for _ in row)
            g.s6bdamage(f, 'workflow_seq_evidence',
                        f"INSERT INTO workflow_seq_evidence({columns}) VALUES ({placeholders})", tuple(row))
        print('C4 missing, stripped, contradictory and absent outer refused. Independent owner eligible.')
        with _queue_loop(f):
            if accumulated:
                check, _ = g.visit_job_conflicts(f, prefix='warm-')
                check(False)
            _grant(g, f, queued[0], principal, 'warm')
        with _reopen(f) as cold, _queue_loop(cold):
            with g.s5reopen(cold) as reader:
                _workspace_cost(reader, principal, 56 if accumulated else 4)
            if accumulated:
                check, _ = g.visit_job_conflicts(cold, prefix='cold-')
                check(False)
            _grant(g, cold, queued[1], principal, 'cold')
            if not accumulated:
                # Final, disposable damaged history. Both preparations precede
                # proof loss so neither can borrow queue-time clearance.
                conflict = f.batch_ids[-3].visit_task_id
                blocked = cold.dispatcher.queue_started(conflict)['invocation']
                independent = cold.dispatcher.queue_started(other)['invocation']
                assert blocked.agent == principal and independent.agent == 's3_alt'
                with cold.db._lock:
                    assert cold.conn.execute("DELETE FROM audit_log WHERE task_id=? AND "
                        "action='sequential_cancel_confirmed'", (ids.visit_task_id,)).rowcount == 1
                    cold.conn.commit()
                with caller_cost(cold, 'four releases, damaged final grant'):
                    try:
                        blocked.commit()
                    except SequentialRefusal as exc:
                        assert exc.code == 'sequential_queue_unavailable'
                    else:
                        raise AssertionError('damaged release allowed a conflicting grant')
                assert not blocked.admitted and cold.db.get_task(conflict).current_session_id is None
                with caller_cost(cold, 'four releases, independent final grant'):
                    assert independent.commit()
                with g.s5reopen(cold) as reader:
                    rows = dict(reader.execute('SELECT id,current_session_id FROM tasks WHERE id IN (?,?)',
                                               (conflict, other)))
                    assert rows == {conflict: None, other: independent.session_id}
                print('PASS D6-C missing proof bars same agent, other agent committed', flush=True)


def _business(f: Any) -> tuple:
    with f.db.coherent_read_view() as conn:
        return tuple(tuple(map(tuple, conn.execute('SELECT * FROM ' + name + ' ORDER BY rowid')))
                     for name in ('workflow_seq_runs', 'workflow_seq_visits', 'workflow_seq_events',
                                  'workflow_seq_inbox', 'task_results'))


async def _registered(org: Any, jid: str, state: Any) -> None:
    # A genuine registration, held before any execution. The registered task
    # releases itself only after recovery has had a chance to lose the race.
    release = asyncio.Event()

    async def park() -> None:
        await release.wait()
        jobs_runner._release_registration(registration)

    owner = owner_for(org.db).reserve('job', jid)
    task = asyncio.create_task(park())
    try:
        registration = jobs_runner.register_runner_task(jid, task, db=org.db, org_slug=org.slug, move_owner=owner)
        await JobRecovery().run_pass(state)
        assert org.db.get_job_status(jid) == 'pending' and not task.done()
    finally:
        release.set()
        await task
        owner.finish(deferred=True, failed=False)
    assert (org.db, jid) not in jobs_runner._RUNNER_TASKS


def pending_cases(helpers: dict, *, prior: str | None = None) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from runtime.workflows.sequential_jobs import retire_pending_job

    g = SimpleNamespace(**helpers)
    if prior is None:
        _discovery_budget(g)
    with g.visit_job_fixture(width=1, recoveries=1) as f:
        check, damaged = g.visit_job_conflicts(f)
        g.visit_job_queue(f)
        ids = [g.visit_job_submit(f, title='Pending ' + str(i))['id'] for i in range(2)]
        if prior:
            original_task = g.s6bprior_terminal(f, prior)
        else:
            g.visit_job_report(f, ids)
            g.visit_job_close(f)
        owners, attempts = [], []
        capture = CancelOwners.capture.__func__
        reject = route._reject_pending_visit_job

        def observed(cls: type, *args: Any, **kwargs: Any) -> Any:
            owner = capture(cls, *args, **kwargs)
            owners.append(owner)
            return owner

        def interrupted(org: Any, record: Any, **kwargs: Any) -> bool:
            attempts.append(record.id)
            if record.id == ids[0]:
                raise sqlite3.OperationalError('private transient before rejection')
            assert reject(org, record, **kwargs)
            raise sqlite3.OperationalError('private reply lost after commit')

        before = time.time_ns() // 1000
        with (patch.object(CancelOwners, 'capture', classmethod(observed)),
              patch.object(route, '_reject_pending_visit_job', interrupted)):
            f.call(cancel_task(f.ids.carrier_task_id if prior else f.task_id, CancelBody(), f.org))
            owner, = owners
            assert list(owner.jobs) == ids and all(x['valid'] for x in owner.jobs.values())
            try:
                owner.job_drain_future.result(10)
            except sqlite3.OperationalError as exc:
                assert 'before rejection' in str(exc)
        assert attempts == ids, ('C1 suppressed second original', attempts)
        assert [f.db.get_job_status(j) for j in ids] == ['pending', 'rejected']
        print('C1 independent rejection persisted across lost reply')
        anchor = json.loads(g.s6bclock(f, f.ids, before)[1])['upper']
        with _tick(anchor, 60):
            settle_cancellation(f.org, f.ids.run_id, settlement=True)
        check(True)
        damaged(strip=True)
        run = g.s4row(f, 'workflow_seq_runs', f.ids.run_id)
        assert (run['state'], run['terminal_outcome']) == ('finished', 'failed')
        event = g.s4row(f, 'workflow_seq_events', run['last_event_id'])
        assert json.loads(event['event_bytes'])['shutdown']['reason'] == 'Shutdown unconfirmed'
        if prior:
            g.visit_job_release(f)
            assert tuple(f.conn.execute('SELECT status,completed_at,cancelled_at FROM tasks WHERE id=?',
                (f.task_id,)).fetchone()) == original_task
        else:
            assert f.db.get_task(f.task_id).status.value == 'cancelled'
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE run_id=?',
                              (f.ids.run_id,)).fetchone()[0] == 1
        assert f.conn.execute("UPDATE tasks SET status='completed',block_kind=NULL,completed_at=created_at "
                              "WHERE id='s5-parent' AND status='in_progress'").rowcount == 1
        f.conn.commit()
        business = _business(f)
        with (_reopen(f) as cold, _tick(anchor, 61),
              patch.object(route, '_run_job_core', side_effect=AssertionError('never execute')) as execute,
              patch.object(jobs_runner, 'terminate_jobs_for_task', side_effect=AssertionError('no Stop')) as stop):
            state = SimpleNamespace(orgs_snapshot=lambda: {'scratch': cold.org})
            f.call(_registered(cold.org, ids[0], state))
            row = cold.conn.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='job_submitted' "
                                    "ORDER BY id LIMIT 1", (f.task_id,)).fetchone()
            payload = json.loads(row[1])
            assert payload['script_request_id'] == ids[0]
            payload['visit_admission']['principal'] = 's3_alt'
            cold.conn.execute("UPDATE audit_log SET payload=? WHERE id=?", (json.dumps(payload), row[0]))
            cold.conn.commit()
            try:
                f.call(JobRecovery().run_pass(state))
                assert cold.db.get_job_status(ids[0]) == 'pending'
            finally:
                cold.conn.execute("UPDATE audit_log SET payload=? WHERE id=?", (row[1], row[0]))
                cold.conn.commit()
            with g.s5reopen(cold) as reader:
                assert clock.retain_worktree(reader, 'scratch', f.task_id, time.monotonic() + 5)
            print('C3 live registration and contradictory admission both withheld rejection')
            # With intact submission evidence and no live registration,
            # contention alone defers this original. Holding the lock on the
            # caller thread also distinguishes a blocking acquire from refusal.
            store = cold.db._task_pause_store
            with cold.db._lock:
                root = store.root_uncommitted(f.task_id)['id']
            with ThreadPoolExecutor(max_workers=1) as pool:
                for lock in (store.gate(root), cold.db._lock):
                    with lock:
                        pool.submit(retire_pending_job, cold.org, f.task_id, ids[0],
                                    deadline=time.monotonic() + 5).result(timeout=2)
                    assert cold.db.get_job_status(ids[0]) == 'pending'
            print('C3 busy root and busy DB each deferred the original')
            recovery = JobRecovery()
            for _ in range(2):
                f.call(recovery.run_pass(state))
                assert [cold.db.get_job_status(j) for j in ids] == ['rejected', 'rejected']
                _cleanup_turn(cold.org, None)
            execute.assert_not_called()
            stop.assert_not_called()
            assert _business(cold) == business
        with g.s5reopen(f) as reader:
            jobs = list(map(tuple, reader.execute("SELECT id,status,started_at,stdout_path,stderr_path "
                "FROM jobs WHERE task_id=? ORDER BY id", (f.task_id,))))
            assert jobs == [(jid, 'rejected', None, None, None) for jid in ids], jobs
            if prior:
                assert tuple(reader.execute('SELECT status,completed_at,cancelled_at FROM tasks WHERE id=?',
                    (f.task_id,)).fetchone()) == original_task
            audits = [(agent, json.loads(payload)) for agent, payload in reader.execute(
                "SELECT agent,payload FROM audit_log WHERE task_id=? AND action='job_rejected' ORDER BY id", (f.task_id,))]
            assert audits == [(f.agent, dict(script_request_id=jid, reason='task_ended')) for jid in reversed(ids)]
            assert not reader.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action IN "
                "('task_resumed_from_jobs','workflow_sequential_job_wait_resumed')", (f.task_id,)).fetchone()
            assert not clock.retain_worktree(reader, 'scratch', f.task_id, time.monotonic() + 5)
        damaged(strip=True)
        damaged(strip=False)
        check(False)
        print('C1–4 cold rejection once per original, retained outcome and notice, replacement admitted')


def _discovery_budget(g: Any) -> None:
    """Measure the real keyset reads alongside pending rejection discovery."""
    from contextlib import ExitStack
    from runtime.daemon import job_recovery
    from runtime.workflows import sequential_jobs
    from runtime.models import BlockKind, JobInterpreter, JobRecord, JobStatus, TaskStatus

    with g.s5fixture(admitted=False) as first, g.s5fixture(admitted=False) as second, ExitStack() as stack:
        orgs = dict(first=first.org, second=second.org)
        projections = []
        selected = []
        for org in orgs.values():
            db = org.db
            for n in range(13):
                task_id, job_id = f'TASK-{100+n}', f'JOB-{100+n}'
                db.insert_task(TaskRecord(id=task_id, assigned_agent='s3_alt', team='synthetic',
                    brief='Discovery', status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.BLOCKED_ON_JOB,
                    blocked_on_job_ids=json.dumps([job_id])))
                db.update_task(task_id, blocked_on_job_ids=json.dumps([job_id]))
                db.insert_job(JobRecord(id=job_id, task_id=task_id, agent_name='s3_alt', title='Synthetic',
                    rationale='Discovery only', script_text='pass', interpreter=JobInterpreter.PYTHON3,
                    status=JobStatus.RUNNING if n % 4 == 3 else JobStatus.PENDING,
                    created_at='2026-12-23T00:00:00+00:00'))

            def fetch(sql: str, *args: Any, original: Any = db.fetch_all_readonly, **kwargs: Any) -> list:
                rows = original(sql, *args, **kwargs)
                projections.extend('pending' if 'jobs_status_idx' in sql else 'other' for _ in rows)
                return rows

            def status(*args: Any, original: Any = db.get_job_status, **kwargs: Any) -> Any:
                result = original(*args, **kwargs)
                if result is not None:
                    projections.append('status')
                return result

            stack.enter_context(patch.object(db, 'get_job_status', status))
            stack.enter_context(patch.object(db, 'fetch_all_readonly', fetch))
        next_job = JobRecovery._next_job

        def selection(*args: Any) -> str | None:
            result = next_job(*args)
            if result is not None:
                selected.append(result)
            return result

        stack.enter_context(patch.object(JobRecovery, '_next_job', selection))
        # Stop at each downstream handoff. No native effects or waiter launches.
        running = stack.enter_context(patch.object(job_recovery, 'recover_dead_retained_job', return_value=None))
        waiters = stack.enter_context(patch.object(jobs_runner, 'retry_terminal_job_waiter', return_value=None))
        pending = stack.enter_context(patch.object(sequential_jobs, 'retire_pending_job',
                                                   wraps=sequential_jobs.retire_pending_job))
        recovery = JobRecovery()
        state = SimpleNamespace(orgs_snapshot=lambda: orgs)
        asyncio.run(recovery.run_pass(state))
        total = len(projections) + len(selected)
        assert projections.count('pending') == 6 and 0 < len(selected) <= 8, (projections, selected)
        assert total <= 64, ('discovery metadata', total)
        print('C3 two attachments including pending discovery', total, 'of 64')

        # Identical IDs on different attachments are distinct owners. A full
        # waiter list repeatedly pointing at one running job must not consume
        # the general slot or restart pending discovery at its first key.
        for org in orgs.values():
            org.db.update_task('TASK-100', blocked_on_job_ids=json.dumps(['JOB-103'] * 64))
        peak = total
        for _ in range(7):
            projections.clear()
            selected.clear()
            asyncio.run(recovery.run_pass(state))
            peak = max(peak, len(projections) + len(selected))
            assert len(selected) <= 8 and peak <= 64, (selected, peak)
        for org in orgs.values():
            jobs = {f'JOB-{100+n}' for n in range(13)}
            active = {'JOB-103', 'JOB-107', 'JOB-111'}
            assert {c.args[1].id for c in running.call_args_list if c.args[0] is org} == active
            assert {c.args[2] for c in pending.call_args_list if c.args[0] is org} == jobs - active
            assert {c.args[1] for c in waiters.call_args_list if c.args[0] is org} == {
                f'TASK-{100+n}' for n in range(13)}
        print('C3 both attachments reached all pending, running and waiter keys, peak', peak)
