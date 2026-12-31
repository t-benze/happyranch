"""Original queue return and proof before any preparation effects."""
from __future__ import annotations

from contextlib import closing
from functools import partial
import hashlib
import sqlite3
from typing import Any
from weakref import ref

from runtime.workflows.sequential_cancel_clock import _digest, _fence, _insert, _link
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget

_CONFLICT = 'cancelled_preparation_conflict'
_CLOSE = ('sequential_cancel_prepared_registered', 'sequential_cancel_prepared_closed')
_RELEASE = 'sequential_cancel_prepared_released'
_RETIRED = 'sequential_cancel_prepared_retired'
_STAGES = (*_CLOSE, _RELEASE, _RETIRED)


def _payload(stage: str, custody: dict, previous: int, raw: bytes) -> bytes:
    return _bytes(dict(version=1, stage=stage, owner=custody['owner'], generation=custody['generation'],
                       previous=previous, digest=hashlib.sha256(raw).hexdigest()))


def validate_close(conn: sqlite3.Connection, visit: dict, link: dict, intent: bytes, budget: _ReadBudget) -> None:
    """Registration and close are atomic. Release and retirement follow in order."""
    previous, raw = link['intent'], intent
    custody = link['custody']
    count = 0
    with closing(conn.execute(
            "SELECT id,agent=?,action,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 2048 THEN payload END FROM audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action IN (?,?,?,?) ORDER BY id LIMIT 5",
            (visit['principal'], visit['task_id'], *_STAGES))) as rows:
        while True:
            budget.reserve(8192)
            row = rows.fetchone()
            if row is None:
                break
            budget.candidate()
            key, own, kind, payload = row
            _require(count < len(_STAGES) and kind == _STAGES[count] and own == 1 and key > previous
                     and custody is not None and 'owner' in custody and 'stop' not in link
                     and 'host' not in link and not custody['repositories']['count'], _CONFLICT)
            raw = _payload(('registered', 'closed', 'released', 'retired')[count], custody, previous, raw)
            _require(payload == raw.decode(), _CONFLICT)
            previous = key
            count += 1
    _require(count != 1, _CONFLICT)


def retirement_proof(conn: sqlite3.Connection, run: dict, visit: dict, link: dict, budget: _ReadBudget,
                     *, before: int = 2**63) -> str | None:
    tail = _retirement(conn, run, visit, link, budget, before)
    return tail[0] if tail else None


def drain_record(conn: sqlite3.Connection, run: dict, visit: dict, link: dict, budget: _ReadBudget,
                 terminal: int, *, before: int = 2**63) -> str | None:
    """Passive observation after business close. Never a claim or a new outcome."""
    _require(visit['state'] == 'cancelled' and visit['selected'] == 0 and run['state'] == 'finished'
             and visit['ordinal'] == run['visit_count'] and link['intent'] < terminal < before, _CONFLICT)
    tail = _retirement(conn, run, visit, link, budget, before)
    if tail is None:
        return None
    proof, previous, payload = tail
    budget.reserve(8192)
    raw = _bytes(dict(version=1, run=run['id'], visit=visit['id'], event=run['last_event_id'],
                      intent=link['intent'], terminal=terminal, proof=proof,
                      retired=dict(receipt=previous, digest=hashlib.sha256(payload.encode()).hexdigest())))
    _require(len(raw) <= 1024, _CONFLICT)
    return raw.decode()


def _retirement(conn: sqlite3.Connection, run: dict, visit: dict, link: dict, budget: _ReadBudget,
                before: int) -> tuple[str, int, str] | None:
    """Read the tail of the chain validated by validate_clock in this same snapshot."""
    from runtime.workflows.sequential_business_hold import generic_closed_visit
    from runtime.workflows.sequential_cancel_close import CancelCloseError, _journal, _no_admission, _root
    from runtime.workflows.sequential_refusals import HistoryRefusal

    custody = link.get('custody')
    if not custody or 'owner' not in custody:
        return None
    budget.reserve(8192)
    with closing(conn.execute(
            "SELECT id,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) BETWEEN 1 AND 2048 "
            "THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            'WHERE task_id=? AND action=? LIMIT 1', (visit['task_id'], _RETIRED))) as rows:
        budget.candidate()
        row = rows.fetchone()
    if row is None:
        return None
    _require(conn.in_transaction and row[1] is not None and visit['session_id'] is None and link['intent'] < row[0] < before
             and generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
                 == dict(kind='never_launched', result_id=None), _CONFLICT)
    try:
        task = _no_admission(conn, visit, budget)
        root = _root(conn, task, budget)
        _, generation = _journal(conn, run['org_slug'], task, root, budget, retired_owner=custody['owner'])
    except CancelCloseError:
        raise HistoryRefusal(_CONFLICT) from None
    _require(generation >= custody['generation'], _CONFLICT)
    # Other owners may still update this journal. Bind only the original
    # commitment, native step and exact retirement, never unrelated entries.
    return _digest([link, task, root, row[0], row[1]]), row[0], row[1]


def _original(dispatcher: Any, conn: sqlite3.Connection, owner: dict, inv: Any, entry: dict,
              budget: _ReadBudget, *, released: bool = False, retired: bool = False) -> tuple[dict, dict]:
    from runtime.workflows.sequential_dispatch import _native_task
    from runtime.workflows.sequential_business_hold import generic_closed_visit

    org, key = dispatcher.org, inv.task.id
    owners = dispatcher._queue_live.get(key, {})
    reservation = inv.move_reservation
    original = owner.get('cancelled_original')
    _require(original is not None and original[0] is owner and original[1] is inv
             and original[2] is reservation and owner['invocation'] is inv
             and (not owners if retired else len(owners) == 1 and owners.get(id(owner)) is owner)
             and owner['binding'] == dict(owner_id=inv.identity, claim_identity=inv.identity,
                 queue_generation=entry['generation'], native=entry)
             and entry['id'] == inv.identity and entry['session_id'] == inv.session_id
             and entry['agent'] == inv.agent and entry['task_id'] == key and entry['phase'] == 'prepared' and not entry['context']
             and inv.prepare_complete and not inv.preparation_effects_entered and not inv.commit_entered
             and not inv.admitted and not inv.attempt_committed and not inv.unsettled and not inv.launch_observed
             and not inv.preparation_cause and not getattr(inv, 'sequential_failure', False)
             and not getattr(inv, 'cancel_control', None) and not inv._repository_preparations
             and not inv._repository_worker_active and not inv._repository_effect_intervals
             and not inv._repository_retained_effects and reservation.owner_live is (not released)
             and reservation.coordinator is inv.orch._team_moves and reservation.owner_id == inv.identity
             and reservation.session_id == inv.session_id and reservation.identity.agent_id == inv.agent
             and reservation.identity.org_slug == org.slug and reservation.task_id == key
             and not reservation.cleanup_failed and not reservation.possible_launch
             and not reservation.repository_obligations and not reservation.repository_evidence
             and (inv.identity not in inv.orch._team_moves._reservations if released else
                  inv.orch._team_moves._reservations.get(inv.identity) is reservation)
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
             and 'host' not in link and 'stop' not in link, _CONFLICT)
    with closing(conn.execute('SELECT 1 FROM jobs WHERE task_id=? LIMIT 1', (key,))) as rows:
        budget.candidate()
        _require(rows.fetchone() is None, _CONFLICT)
    _require(generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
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
            _require(_digest(link) == saved and link['custody']['journal'] == _digest([_digest(entry)]), _CONFLICT)
            with closing(conn.execute('SELECT 1 FROM audit_log INDEXED BY idx_audit_log_task_id '
                    'WHERE task_id=? AND action IN (?,?,?,?) LIMIT 1', (inv.task.id, *_STAGES))) as rows:
                budget.candidate()
                _require(rows.fetchone() is None, _CONFLICT)
            previous, _, raw = _receipts(conn, inv.task.id, budget)[_INTENT]
            for action, stage in zip(_CLOSE, ('registered', 'closed'), strict=True):
                raw = _payload(stage, link['custody'], previous, raw)
                previous = _insert(conn, visit, action, raw.decode())
            budget.check()
            # This pin alone cannot establish that the enclosing journal writer
            # committed. The returning worker must read the close back by ID.
            inv._cancelled_close = (ref(work), saved, previous, raw)


def record_release(inv: Any, cleanup: Any, entry: dict, close: dict, release: dict) -> None:
    """Publish the actual release in the original frame, before worker retirement."""
    from runtime.daemon.queue import _worker_frame

    worker, saved, previous, raw = inv._cancelled_close
    work = worker()
    dispatcher = inv.workflow_dispatcher
    _require(work is not None and getattr(_worker_frame, 'work', None) is work
             and work.attachment is dispatcher.org and work in dispatcher.org._native_task_users
             and work.owner[0] is dispatcher and work.item[:2] == (dispatcher.org.slug, inv.task.id)
             and cleanup is not None and cleanup.kind == 'safe' and not cleanup.processes
             and entry is not None and close is not None and close['removed'] is True
             and close['invocation'] is entry and release is not None and release['removed'] is True
             and release == dict(owner_id=inv.identity, task_id=inv.task.id, agent=inv.agent,
                 session_id=inv.session_id, removed=True, owner_live=False, cleanup_failed=False,
                 possible_launch=False, quiescent=False), _CONFLICT)
    key, payload = _record_return(inv, work.owner[1], entry, saved, previous, raw, retired=False)
    inv._cancelled_release = (worker, work.owner[1], entry, saved, key, payload)


def queue_removed(dispatcher: Any, task_id: str, owner: dict, inv: Any) -> None:
    """Called only by the exact owner's non-fallback queue_finished path."""
    worker, original, entry, saved, key, payload = inv._cancelled_release
    work = worker()
    _require(original is owner and work is not None and work.owner[1] is owner and work.owner[0] is dispatcher
             and inv.workflow_dispatcher is dispatcher and work.attachment is dispatcher.org
             and work.item[:2] == (dispatcher.org.slug, task_id) and task_id == inv.task.id
             and work.publish_retirement is None, _CONFLICT)
    work.publish_retirement = partial(_record_return, inv, owner, entry, saved, key, payload, retired=True)
    del inv._cancelled_release


def _record_return(inv: Any, owner: dict, entry: dict, saved: str, previous: int, raw: bytes,
                   *, retired: bool) -> tuple[int, bytes]:
    dispatcher = inv.workflow_dispatcher
    prior, action, stage = (_RELEASE, _RETIRED, 'retired') if retired else (_CLOSE[-1], _RELEASE, 'released')
    with dispatcher._writer() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            visit, link = _original(dispatcher, conn, owner, inv, entry, budget, released=True, retired=retired)
            _require(_digest(link) == saved and link['custody']['journal'] == _digest([_digest(entry)])
                     and not inv.store.live_for_task(inv.task.id) and not inv.move_reservation.quiescent, _CONFLICT)
            row = inv.store.row_uncommitted(inv.store.root_uncommitted(inv.task.id)['id'])
            _require(row is not None, _CONFLICT)
            for current in row['journal']['entries']:
                budget.step()
                _require(current['task_id'] != inv.task.id and current['id'] != inv.identity, _CONFLICT)
            # _fence validated every existing stage including any duplicate
            # observation. Require the exact predecessor this worker committed.
            budget.reserve(1024)
            with closing(conn.execute(
                    'SELECT (SELECT id FROM audit_log INDEXED BY idx_audit_log_task_id '
                    'WHERE task_id=? AND action=?) FROM audit_log WHERE id=? AND task_id=? AND action=? AND payload=?',
                    (inv.task.id, action, previous, inv.task.id, prior, raw.decode()))) as rows:
                budget.candidate()
                result = rows.fetchone()
            _require(result is not None, _CONFLICT)
            payload = _payload(stage, link['custody'], previous, raw)
            key = result[0]
            if key is None:
                key = _insert(conn, visit, action, payload.decode())
            budget.check()
            return key, payload
