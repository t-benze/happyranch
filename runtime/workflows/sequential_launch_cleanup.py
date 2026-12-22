"""Cleanup of failed, unbound launches. Never admits work or certifies release."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from runtime.infrastructure.async_work import joined_thread
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget
from runtime.workflows.sequential_initiator import launch_hold
from runtime.workflows.sequential_launch_failures import ACTION as FAILURE_ACTION, history

ACTION = 'workflow_seq_launch_cleanup'
DELAYS = (5, 30, None)
ISSUES = ('original_owner_unavailable', 'preparation_unverified', 'repository_stop_pending')
logger = logging.getLogger(__name__)


def _page(org: Any, cursor: str, size: int) -> tuple[list[tuple], str]:
    """Keyset over unfinished runs, even when no matching visit is selected."""
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        if not conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_seq_runs'").fetchone():
            return [], ''
        # Page before filtering so a sparse set of failures does not require a
        # whole history scan. The join only supplies hints for the root writer.
        rows = conn.execute("""
            SELECT CASE WHEN length(CAST(r.id AS BLOB)) BETWEEN 1 AND 256 THEN r.id END,
                CASE WHEN length(CAST(v.task_id AS BLOB)) BETWEEN 1 AND 256 THEN v.task_id END
            FROM workflow_seq_runs r
            LEFT JOIN workflow_seq_events e ON r.state='held' AND r.engine_version=2
                AND e.id=r.held_event_id AND e.run_id=r.id AND e.kind='held'
            LEFT JOIN workflow_seq_visits v ON v.id=e.source_visit_id AND v.run_id=r.id
                AND v.session_id IS NULL AND v.selected=0 AND v.state='held'
            WHERE r.org_slug=? AND r.state IN ('running','held') AND r.id>?
            ORDER BY r.id LIMIT ?""", (org.slug, cursor, size+1)).fetchall()
        budget.reserve(len(rows)*4096)
        _require(all(type(row[0]) is str for row in rows), 'settlement_discovery_invalid')
        return ([(run, task) for run, task in rows[:size] if type(task) is str],
                rows[size-1][0] if len(rows) > size else '')


def _claims(conn: Any, task: str, agent: str, cause: dict, budget: _ReadBudget) -> list[dict]:
    rows = conn.execute("""SELECT agent, CASE WHEN typeof(payload)='text' AND
        length(CAST(payload AS BLOB))<=2048 THEN payload END FROM audit_log
        WHERE task_id=? AND action=? ORDER BY id LIMIT ?""", (task, ACTION, len(DELAYS)+1)).fetchall()
    _require(len(rows) <= len(DELAYS), 'launch_failure_conflict')
    result = []
    for index, (principal, raw) in enumerate(rows):
        budget.step()
        _require(principal == agent and type(raw) is str, 'launch_failure_conflict')
        budget.reserve(len(raw)*48+512)
        item = json.loads(raw)
        _require(type(item) is dict and type(item.get('at')) is int
            and item.get('issue') in ISSUES and (not result or item['at'] >= result[-1]['due']),
            'launch_failure_conflict')
        expected = _claim(cause, index, item['at'], item['issue'])
        _require(raw.encode() == _bytes(expected), 'launch_failure_conflict')
        result.append(expected)
    return result


def _claim(cause: dict, index: int, now: int, issue: str) -> dict:
    delay = DELAYS[index]
    return dict(cause, attempt=index+1, at=now, due=None if delay is None else now+delay*1000, issue=issue)


def _original_owner(org: Any, fact: dict, invocation: Any, row: dict) -> None:
    """Recheck the live and durable owners under the native gates."""
    task = fact['task_id']
    store = org.db._task_pause_store
    dispatcher = org.workflow_sequential_dispatch
    owners = store._live_tasks.get(task, {})
    queued = dispatcher._queue_live.get(task, {})
    _require(dispatcher._launch_failure_owners.get(task) is invocation
        and store._live.get(fact['invocation_id']) is invocation
        and len(owners) == 1 and owners.get(fact['invocation_id']) is invocation
        and (not queued or len(queued) == 1 and next(iter(queued.values()))['invocation'] is invocation)
        and org.sessions.get_active(task, fact['principal']) is None
        and org.sessions.get_by_session(fact['prospective_session_id']) is None,
        'launch_failure_native_conflict')
    entry = invocation._entry(row)
    _require(entry['generation'] == row['generation'] and not entry['owner_identity'] and not entry['retry']
        and entry['phase'] == 'unknown' and fact['boundary'] == 'preparation_effects'
        and fact['stage'] == 'unsettled', 'launch_failure_native_conflict')
    reservation = invocation.move_reservation
    _require(invocation.owner == 'sequential' and invocation.workflow_dispatcher is org.workflow_sequential_dispatch
        and invocation.store is org.db._task_pause_store and invocation.task.id == task
        and invocation.agent == fact['principal'] and invocation.session_id == fact['prospective_session_id']
        and invocation.identity == fact['invocation_id'] and not invocation.admitted
        and not invocation.launch_observed and not invocation.commit_entered and not invocation.attempt_committed
        and getattr(invocation, 'sequential_failure_recorded', False), 'launch_failure_native_conflict')
    _require(reservation is not None and reservation.owner_live and not reservation.possible_launch
        and reservation.identity.org_slug == org.slug and reservation.coordinator is invocation.orch._team_moves
        and reservation.coordinator._reservations.get(invocation.identity) is reservation
        and (reservation.owner_id, reservation.task_id, reservation.session_id, reservation.identity.agent_id)
            == (invocation.identity, task, invocation.session_id, invocation.agent), 'launch_failure_native_conflict')
    task_record = org.db.get_task(task)
    _require(task_record is not None and reservation.coordinator._task_execution_agent_uncommitted(task_record)
        == invocation.agent, 'launch_failure_native_conflict')


def _original_child(invocation: Any, evidence: Any, started: dict) -> Any:
    key, request = started['obligation'], started['request_ref']
    reservation = invocation.move_reservation
    db = invocation.store.db
    binding = started['owner']
    child = evidence.children.get(request)
    _require(evidence.owner is invocation and evidence.db is db and evidence.obligation == key
        and invocation._repository_preparations.get(key) is evidence
        and reservation.repository_evidence.get(key) is evidence and reservation.repository_obligations.get(key) is False
        and not evidence.closed and evidence.binding == binding and started['repository'] == evidence.repository
        and (binding['kind'], binding['org'], binding['agent'], binding['session_id'], binding['invocation_id'],
             binding['attempt_id'], binding['boot_id']) == ('task', invocation.store.org_slug, invocation.agent,
             invocation.session_id, invocation.identity, invocation.refusal_attempt_id,
             db._memory_collection_context.memory_collection.boot_id)
        and child is not None and child.invocation_kind == 'repository_preparation' and child.request_id == request
        and child.process is not None and child.process.pid == child.root_pid == started['pid']
        and child.start_identity and hashlib.sha256(child.start_identity.encode()).hexdigest() == started['start_pin']
        and hashlib.sha256(child.token.encode()).hexdigest() == started['handle_ref'], 'launch_failure_native_conflict')
    return child


def _retained_stops(org: Any, fact: dict, invocation: Any, row: dict) -> list[Any]:
    """Only signal an original Git worker's own request. No PID-based fallback."""
    _original_owner(org, fact, invocation, row)
    if not invocation._repository_worker_active or not invocation._repository_preparations:
        return []
    records = org.db.repository_preparation_history_uncommitted(fact['task_id'])
    latest = {r['event']['obligation']: r for r in records}
    stops = []
    for key, evidence in invocation._repository_preparations.items():
        record = latest.get(key)
        if record is None or record['event']['phase'] != 'started':
            continue
        event = record['event']
        request = event['request_ref']
        child = _original_child(invocation, evidence, event)
        control = evidence.active_request
        _require(record['id'] == evidence.last_receipt and not evidence.worker_returned and not evidence.uncertain
            and evidence.pending == {request} and evidence.sequence == event['sequence']+1
            and control is not None and control[0] is child and control[1] is evidence.cancellation,
            'launch_failure_native_conflict')
        stops.append(control[1])
    return stops


def require_worker_receipt(invocation: Any, evidence: Any, body: dict) -> None:
    """Finishing facts only. The repository writer already owns the SQL meter."""
    from runtime.workflows.sequential_engine import _engine_rows
    dispatcher = invocation.workflow_dispatcher
    org = dispatcher.org
    task = invocation.task.id
    budget = _ReadBudget()
    with dispatcher._reader() as conn:
        visit, = _engine_rows(conn, 'workflow_seq_visits', budget, 'task_id=?', (task,))
        run, = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (visit['run_id'],))
        hold = launch_hold(conn, run, budget)
        _require(run['engine_version'] == 2 and run['org_slug'] == org.slug and hold is not None
            and not hold['released'] and hold['visit_id'] == visit['id'], 'launch_failure_native_conflict')
        (_, fact, _), = history(conn, run, visit, budget)
        store = invocation.store
        _original_owner(org, fact, invocation, store.row_uncommitted(store.root_uncommitted(task)['id']))
        stream = [r for r in org.db.repository_preparation_history_uncommitted(task)
                  if r['event']['obligation'] == evidence.obligation]
        phase = body['phase']
        previous = {'consumed': 'started', 'finished': 'consumed', 'worker_returned': 'finished'}
        _require(stream and stream[-1]['id'] == evidence.last_receipt
            and stream[-1]['event']['phase'] == previous[phase] and evidence.finishing
            and len(stream) == evidence.sequence == body['sequence'] and body['obligation'] == evidence.obligation
            and getattr(invocation, '_repository_completion_active', False), 'launch_failure_native_conflict')
        started = next(r['event'] for r in reversed(stream) if r['event']['phase'] == 'started')
        child = _original_child(invocation, evidence, started)
        returned = phase == 'worker_returned'
        _require(evidence.worker_returned is returned and invocation._repository_worker_active is not returned
            and child.process.returncode is not None and child.process.returncode ==
                (stream[-1]['event']['returncode'] if returned else body['returncode']),
            'launch_failure_native_conflict')
        if returned:
            _require(evidence.active_request is None and not evidence.pending, 'launch_failure_native_conflict')
        else:
            control = evidence.active_request
            _require(control is not None and control[0] is child and control[1] is evidence.cancellation
                and body['request_ref'] == started['request_ref'] and evidence.pending == {body['request_ref']},
                'launch_failure_native_conflict')
        budget.check()


def _due(org: Any, task: str) -> bool:
    """Avoid reacquiring the Pause writer on ordinary, closed and sleeping holds.

    This is only a scheduling hint. Under the root gate we check the entire
    bounded claim chain and recompute the deadline before any mutation.
    """
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        failure = conn.execute("""SELECT CASE WHEN length(CAST(payload AS BLOB))<=8192
            THEN instr(payload, '"stage":"closed"') END FROM audit_log
            WHERE task_id=? AND action=? ORDER BY id DESC LIMIT 1""", (task, FAILURE_ACTION)).fetchone()
        if failure is None or failure[0] != 0:
            return False
        latest = conn.execute("""SELECT CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=2048
            THEN payload END FROM audit_log WHERE task_id=? AND action=? ORDER BY id DESC LIMIT 1""",
            (task, ACTION)).fetchone()
        if latest is None:
            return True
        budget.reserve(2048*48+512)
        due = json.loads(latest[0])['due']
        return due is not None and time.time_ns()//1_000_000 >= due


def _probe(org: Any, run_id: str, task: str) -> None:
    if not _due(org, task):
        return
    dispatcher = org.workflow_sequential_dispatch
    store = org.db._task_pause_store
    stops: list[Any] = []

    def committed() -> None:
        # Signal only. The polling worker calls its own opaque cancel control
        # and consumes its original Popen outside these locks. No release here.
        for token in stops:
            token.signal()

    # Borrow the dispatcher's locked snapshot inside the existing Pause
    # transaction. Only the outer writer owns commit and publication.
    with store.writer(task, admission=True, committed=committed) as (_, row), dispatcher._reader() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            run, visit, _ = dispatcher._entry(conn, task, budget=budget)
            _require(run['id'] == run_id and run['engine_version'] == 2, 'settlement_selection_changed')
            hold = launch_hold(conn, run, budget)
            if not hold or hold['released'] or hold['step_task_id'] != task:
                return
            failure_id, fact, digest = history(conn, run, visit, budget)[0]
            cause = dict(version=1, run_id=run_id, visit_id=visit['id'], held_event_id=run['held_event_id'],
                failure_id=failure_id, failure_digest=digest)
            prior = _claims(conn, task, visit['principal'], cause, budget)
            now = time.time_ns()//1_000_000
            if prior and (prior[-1]['due'] is None or now < prior[-1]['due']):
                return
            _require(org.sessions.get_active(task, visit['principal']) is None
                and org.sessions.get_by_session(fact['prospective_session_id']) is None, 'launch_failure_native_conflict')
            invocation = dispatcher._launch_failure_owners.get(task)
            live = store._live.get(fact['invocation_id'])
            issue = 'original_owner_unavailable'
            if invocation is not None or live is not None or store._live_tasks.get(task):
                _require(live is not None and invocation is live and row is not None, 'launch_failure_native_conflict')
                owners = store._live_tasks.get(task, {})
                _require(len(owners) == 1 and owners.get(fact['invocation_id']) is live,
                    'launch_failure_native_conflict')
                entry = invocation._entry(row)
                _require(entry['generation'] == row['generation'] and not entry['owner_identity'] and not entry['retry'],
                    'launch_failure_native_conflict')
                if fact['boundary'] == 'preparation_effects' and entry['phase'] == 'unknown':
                    stops.extend(_retained_stops(org, fact, invocation, row))
                issue = 'repository_stop_pending' if stops else 'preparation_unverified'
            claim = _claim(cause, len(prior), now, issue)
            conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
                (task, visit['principal'], ACTION, _bytes(claim).decode(), datetime.now(timezone.utc).isoformat())).close()


async def sweep(org: Any, state: Any, size: int) -> None:
    rows, state.cleanup_cursor = await joined_thread(_page, org, state.cleanup_cursor, size)
    for run, task in rows:
        try:
            await joined_thread(_probe, org, run, task)
        except Exception as exc:
            logger.warning('launch_cleanup_unverified org=%s reason=%s', org.slug, type(exc).__name__)
