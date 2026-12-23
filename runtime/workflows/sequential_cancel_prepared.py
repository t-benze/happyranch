"""Original queue return before any preparation effects. Never a shutdown grant."""
from __future__ import annotations

from contextlib import closing
import hashlib
import sqlite3
from typing import Any

from runtime.workflows.sequential_cancel_clock import _digest, _fence, _insert, _link
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget

_CONFLICT = 'cancelled_preparation_conflict'
_STAGES = ('sequential_cancel_prepared_registered', 'sequential_cancel_prepared_closed')


def _payload(stage: str, custody: dict, previous: int, raw: bytes) -> bytes:
    return _bytes(dict(version=1, stage=stage, owner=custody['owner'], generation=custody['generation'],
                       previous=previous, digest=hashlib.sha256(raw).hexdigest()))


def validate_close(conn: sqlite3.Connection, visit: dict, link: dict, intent: bytes, budget: _ReadBudget) -> None:
    """Both original observations commit with journal removal, or neither does."""
    budget.reserve(16384)
    with closing(conn.execute(
            "SELECT id,agent=?,action,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 2048 THEN payload END FROM audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action IN (?,?) ORDER BY id LIMIT 3",
            (visit['principal'], visit['task_id'], *_STAGES))) as rows:
        pair = rows.fetchall()
    if not pair:
        return
    custody = link['custody']
    _require(len(pair) == 2 and custody is not None and 'owner' in custody and 'stop' not in link
             and 'host' not in link and not custody['repositories']['count'], _CONFLICT)
    previous, raw = link['intent'], intent
    for action, stage, row in zip(_STAGES, ('registered', 'closed'), pair, strict=True):
        budget.candidate()
        key, own, kind, payload = row
        raw = _payload(stage, custody, previous, raw)
        _require(key > previous and own == 1 and kind == action and payload == raw.decode(), _CONFLICT)
        previous = key


def _original(dispatcher: Any, conn: sqlite3.Connection, owner: dict, inv: Any, entry: dict,
              budget: _ReadBudget) -> tuple[dict, dict]:
    from runtime.workflows.sequential_dispatch import _native_task
    from runtime.workflows.sequential_business_hold import generic_closed_visit

    org, key = dispatcher.org, inv.task.id
    owners = dispatcher._queue_live.get(key, {})
    reservation = inv.move_reservation
    original = owner.get('cancelled_original')
    _require(original is not None and original[0] is owner and original[1] is inv
             and original[2] is reservation and len(owners) == 1 and owners.get(id(owner)) is owner and owner['invocation'] is inv
             and owner['binding']['native'] == entry and entry['phase'] == 'prepared' and not entry['context']
             and inv.prepare_complete and not inv.preparation_effects_entered and not inv.commit_entered
             and not inv.admitted and not inv.attempt_committed and not inv.unsettled and not inv.launch_observed
             and not inv.preparation_cause and not getattr(inv, 'sequential_failure', False)
             and not getattr(inv, 'cancel_control', None) and not inv._repository_preparations
             and not inv._repository_worker_active and not inv._repository_effect_intervals
             and not inv._repository_retained_effects and reservation.owner_live
             and not reservation.cleanup_failed and not reservation.possible_launch
             and not reservation.repository_obligations and not reservation.repository_evidence
             and inv.orch._team_moves._reservations.get(inv.identity) is reservation
             and org.sessions is inv.orch._sessions and org.sessions.get_active(key, inv.agent) is None
             and not org.sessions.iter_task_cancel_controls(key) and not org.sessions.iter_task_pids(key), _CONFLICT)
    visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'task_id=?', (key,))
    _require(len(visits) == 1 and visits[0]['engine_version'] == 2 and visits[0]['session_id'] is None
             and visits[0]['principal'] == inv.agent, _CONFLICT)
    visit = visits[0]
    runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=? AND org_slug=?', (visit['run_id'], org.slug))
    _require(len(runs) == 1 and runs[0]['engine_version'] == 2, _CONFLICT)
    run = runs[0]
    if run['progress'] == 'cancelling':
        _require(run['active_visit_id'] == visit['id'] and visit['selected'] == 1 and visit['state'] == 'queued', _CONFLICT)
        event = run['last_event_id']
    else:
        _require(run['state'] == 'finished' and run['terminal_outcome'] in ('failed', 'cancelled')
                 and visit['selected'] == 0 and visit['state'] == 'cancelled' and run['visit_count'] == visit['ordinal'], _CONFLICT)
        event = _identity('event', run['id'], str(run['event_count'] - 1))
    fence, bracket = _fence(conn, run, visit, event, budget)
    _require(bool(bracket), _CONFLICT)
    link = _link(fence, bracket, budget)
    task = _native_task(conn, key)
    _require(task['cancelled_at'] is not None and task['status'] == 'cancelled'
             and 'host' not in link and 'stop' not in link
             and not conn.execute('SELECT 1 FROM jobs WHERE task_id=? LIMIT 1', (key,)).fetchone()
             and generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
                 == dict(kind='never_launched', result_id=None), _CONFLICT)
    return visit, link


def handoff(orch: Any, task_id: str) -> bool:
    """Only the exact early-returning worker can transfer to its run_step tail."""
    from runtime.daemon.queue import _worker_frame
    from runtime.orchestrator.task_pause import release_live
    from runtime.orchestrator.team_move import _task_tail
    from runtime.workflows.sequential_cancel_owners import _custody

    work = getattr(_worker_frame, 'work', None)
    if work is None or work.owner is None or _task_tail.get() is None:
        return False
    dispatcher, owner = work.owner
    inv = owner['invocation']
    if (inv is None or inv.metadata.get('engine_version') != 2 or owner['binding'] is None
            or inv.task.current_session_id is not None):
        return False
    org = dispatcher.org
    _require(work.attachment is org and work in org._native_task_users and work.item[:2] == (org.slug, task_id)
             and org.orchestrator is orch and org.workflow_sequential_dispatch is dispatcher
             and inv.task.id == task_id and inv.orch is orch, _CONFLICT)
    with dispatcher._reader() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            row = inv.store.row_uncommitted(inv.store.root_uncommitted(task_id)['id'])
            entries = []
            for entry in row['journal']['entries']:
                budget.step()
                if entry['task_id'] == task_id:
                    entries.append(entry)
            _require(len(entries) == 1 and inv.store._live.get(inv.identity) is inv
                     and len(inv.store.live_for_task(task_id)) == 1, _CONFLICT)
            _, link = _original(dispatcher, conn, owner, inv, entries[0], budget)
            census = _custody(org, entries, budget)
            _require(census.get('queue') == 'registered' and link.get('custody')
                     and _bytes(dict(link['custody'], queue='registered')) == _bytes(census), _CONFLICT)
            budget.check()
            inv._cancelled_preparation = (work, owner, inv.move_reservation, _digest(link))
            release_live(inv)
            return True


def record_close(inv: Any, entry: dict, cleanup: Any) -> None:
    """Recheck under the journal writer before committing the original close."""
    from runtime.daemon.queue import _worker_frame
    from runtime.workflows.sequential_cancel_clock import _INTENT, _receipts

    work, owner, reservation, saved = inv._cancelled_preparation
    del inv._cancelled_preparation
    dispatcher = inv.workflow_dispatcher
    _require(getattr(_worker_frame, 'work', None) is work and work.owner[1] is owner and work.owner[0] is dispatcher
             and cleanup is not None and cleanup.kind == 'safe' and not cleanup.processes
             and inv.move_reservation is reservation and not inv.store.live_for_task(inv.task.id), _CONFLICT)
    with dispatcher._reader() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            visit, link = _original(dispatcher, conn, owner, inv, entry, budget)
            _require(_digest(link) == saved and link['custody']['journal'] == _digest([_digest(entry)])
                     and not conn.execute('SELECT 1 FROM audit_log INDEXED BY idx_audit_log_task_id '
                         'WHERE task_id=? AND action IN (?,?) LIMIT 1', (inv.task.id, *_STAGES)).fetchone(), _CONFLICT)
            previous, _, raw = _receipts(conn, inv.task.id, budget)[_INTENT]
            for action, stage in zip(_STAGES, ('registered', 'closed'), strict=True):
                raw = _payload(stage, link['custody'], previous, raw)
                previous = _insert(conn, visit, action, raw.decode())
            budget.check()
