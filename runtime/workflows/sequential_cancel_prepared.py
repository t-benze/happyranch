"""Proof of original queue retirement before admission, including controlled abandonment."""
from __future__ import annotations

from contextlib import closing
from functools import partial
import hashlib
import json
import sqlite3
from typing import Any
from weakref import ref

from runtime.workflows.sequential_cancel_clock import _digest, _fence, _insert, _link
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require, _sql_budget

_CONFLICT = 'cancelled_preparation_conflict'
_CLOSE = ('sequential_cancel_prepared_registered', 'sequential_cancel_prepared_closed')
_RELEASE = 'sequential_cancel_prepared_released'
_RETIRED = 'sequential_cancel_prepared_retired'
_STAGES = (*_CLOSE, _RELEASE, _RETIRED)


def _payload(stage: str, custody: dict, previous: int, raw: bytes, *, abandoned: str | None = None) -> bytes:
    value = dict(version=1, stage=stage, owner=custody['owner'], generation=custody['generation'],
                 previous=previous, digest=hashlib.sha256(raw).hexdigest())
    if abandoned is not None:
        value['abandoned'] = abandoned
    return _bytes(value)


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
            _require(payload is not None and count < len(_STAGES) and kind == _STAGES[count] and own == 1 and key > previous
                     and custody is not None and 'owner' in custody and 'host' not in link, _CONFLICT)
            abandoned = None
            if 'stop' in link:
                _require(link.get('invocation') == custody['owner'] and custody['queue'] == 'registered'
                         and key > link['stop'], _CONFLICT)
                if count == 0:
                    value = _decode(payload.encode(), budget)
                    abandoned = value.get('abandoned')
                    _require(type(abandoned) is str and len(abandoned) == 64
                             and all(c in '0123456789abcdef' for c in abandoned), _CONFLICT)
            else:
                _require(not custody['repositories']['count'], _CONFLICT)
            raw = _payload(('registered', 'closed', 'released', 'retired')[count], custody, previous, raw,
                           abandoned=abandoned)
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


def _repositories(conn: sqlite3.Connection, run: dict, visit: dict, link: dict,
                  budget: _ReadBudget, *, worker: Any = None) -> str | None:
    """Check every original stream, including the reverse edge from the step."""
    from runtime.infrastructure.db.tasks import repository_preparation_closed
    from runtime.workflows.coding_authority_history import _bounded_rows, _decoded

    custody = link['custody']
    streams: dict[str, list[dict]] = {}
    requests = set()
    original = None
    total = 0
    digest = hashlib.sha256()
    rows = _bounded_rows(conn, 'audit_log', ('id', 'agent', 'action', 'payload'),
        (('integer',), ('text',), ('text',), ('text',)), budget,
        where="task_id=? AND substr(action,1,22)='repository_preparation'", args=(visit['task_id'],),
        selected_index='idx_audit_log_task_id', maximum=4096, value_limit=16384)
    with closing(rows):
        for row in rows:
            ordinal, agent, action, raw = row[:4]
            size = len(raw.encode())
            total += size
            _require(total <= 2 * 1048576 and 0 < ordinal < link['intent'] and 'stop' in link
                     and agent == visit['principal'] and action == 'repository_preparation', _CONFLICT)
            budget.reserve(24 * size + 512)
            try:
                value = json.loads(raw)
                _decoded(value, budget)
                _require(type(value) is dict and json.dumps(value) == raw, _CONFLICT)
                owner = value['owner']
                if original is None:
                    original = owner
                _require(owner == original and owner['kind'] == 'task' and owner['org'] == run['org_slug']
                    and owner['scope'] == visit['task_id'] and owner['agent'] == agent
                    and _digest([owner['invocation_id'], owner['session_id']]) == custody['owner'], _CONFLICT)
                if value['phase'] == 'intent':
                    _require(value['request_ref'] not in requests, _CONFLICT)
                    requests.add(value['request_ref'])
                key = value['obligation']
                streams.setdefault(key, []).append(value)
                if worker is not None and value['phase'] == 'closed':
                    # The host starts its own attempt after refresh. Match the
                    # entire original repository binding, including its attempt.
                    evidence = worker._repository_preparations[key]
                    _require(evidence is worker.move_reservation.repository_evidence[key]
                        and evidence.owner is worker and evidence.worker_returned and evidence.closed
                        and not evidence.uncertain and not evidence.pending and evidence.binding == owner
                        and evidence.repository == value['repository'] and evidence.obligation == key
                        and evidence.sequence == len(streams[key]) and evidence.last_receipt == ordinal, _CONFLICT)
                digest.update(_bytes([ordinal, value]))
            except (TypeError, KeyError, RecursionError, json.JSONDecodeError):
                _require(False, _CONFLICT)
    obligations = dict.fromkeys(streams, True)
    _require(custody['repositories'] == dict(count=len(streams), digest=_digest(obligations)), _CONFLICT)
    for events in streams.values():
        budget.work(len(events))
        try:
            complete = repository_preparation_closed(events)
        except (ValueError, TypeError, KeyError):
            complete = False
        _require(complete and events[-1]['phase'] == 'closed' and events[-2]['phase'] == 'outer_closed', _CONFLICT)
        repository = events[0]['repository']
        raw = json.dumps(repository, sort_keys=True, separators=(',', ':')).encode()
        effect = dict(path=repository['path'], disposition='retained', receipt=hashlib.sha256(raw).hexdigest())
        retained = events[-2]['inventory']['retained']
        budget.work(len(retained))
        _require(effect in retained, _CONFLICT)
    return digest.hexdigest() if streams else None


def _retirement(conn: sqlite3.Connection, run: dict, visit: dict, link: dict, budget: _ReadBudget,
                before: int) -> tuple[str, int, str] | None:
    """Read the tail of the chain validated by validate_clock in this same snapshot."""
    from runtime.workflows.sequential_business_hold import generic_closed_visit
    from runtime.workflows.sequential_cancel_close import CancelCloseError, _journal, _root, _unadmitted_task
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
        task = _unadmitted_task(conn, visit, budget)
        root = _root(conn, task, budget)
        _, generation = _journal(conn, run['org_slug'], task, root, budget, retired_owner=custody['owner'])
    except CancelCloseError:
        raise HistoryRefusal(_CONFLICT) from None
    _require(generation >= custody['generation'], _CONFLICT)
    # Other owners may still update this journal. Bind only the original
    # commitment, native step and exact retirement, never unrelated entries.
    proof = [link, task, root, row[0], row[1]]
    try:
        repositories = _repositories(conn, run, visit, link, budget)
    except HistoryRefusal as exc:
        # Withhold positive closure without preventing the original deadline
        # from expiring. Replay of an existing witness still requires equality.
        if exc.code == _CONFLICT:
            return None
        raise
    if repositories is not None:
        proof.append(repositories)
    if 'stop' in link:
        from runtime.workflows.sequential_cancel_clock import _receipts, _RETURNED
        returned = _receipts(conn, visit['task_id'], budget).get(_RETURNED)
        if returned is None or returned[0] >= before:
            return None
        value = _decode(returned[2], budget)
        if value['take'] != link['stop'] or value['result'] != 'returned':
            return None
        proof.extend((returned[0], _digest(value)))
    return _digest(proof), row[0], row[1]


def controlled_terminal(dispatcher: Any, inv: Any, outcome: Any, request: Any) -> bool:
    """Route only the captured unbound terminal away from bound session proof."""
    from runtime.platform.session_backend import TerminalReason
    if (inv is None or inv.owner != 'sequential' or inv.metadata.get('engine_version') != 2
            or inv.admitted or inv.commit_entered or inv.task.current_session_id is not None
            or outcome is None or outcome.terminal_reason != TerminalReason.CANCELLED):
        return False
    for captured in getattr(inv, '_sequential_cancel_owners', ()):
        stop = captured.stops.get(inv.task.id)
        if (captured.org is dispatcher.org and captured.committed and stop is not None
                and stop.receipt is not None and stop.control is inv.cancel_control
                and stop.identity == inv.identity and stop.session == inv.session_id
                and captured.originals[inv.identity][1] is inv
                and request is inv.coding_request and outcome.request is request
                and request.move_reservation is inv.move_reservation
                and request.cancellation.cancel == stop.control and request.cancellation.cancelled
                and request.logical_id == inv.draft_request_key and request.agent_id == inv.agent
                and request.org == dispatcher.org.slug and request.retry_attempt == outcome.attempt == 0
                and outcome.cleanup_error is None and outcome.receipt is None):
            inv._cancelled_prebind = outcome
            return True
    return False


def controlled_return(inv: Any) -> None:
    """Join host and scratch returns in the original queue worker before release_live."""
    from runtime.daemon.queue import _worker_frame
    from runtime.orchestrator.team_move import _task_tail

    work = getattr(_worker_frame, 'work', None)
    handle = getattr(inv, '_abandoned_handle', None)
    scratch = getattr(inv, '_discarded_scratch', None)
    request = inv._cancelled_prebind.request
    reservation = inv.move_reservation
    terminal = getattr(inv, 'native_terminal_capture', None)
    if (work is None or work.owner is None or _task_tail.get() is None
            or work.owner[0] is not inv.workflow_dispatcher or work.owner[1]['invocation'] is not inv
            or work.attachment is not inv.workflow_dispatcher.org or work not in work.attachment._native_task_users
            or work.item[:2] != (request.org, inv.task.id) or not scratch or handle is None
            or handle.request_id != request.logical_id or not handle.backend or not handle.token
            or not terminal or terminal['terminal_reason'] != 'cancelled' or terminal['attempt'] != 0
            or terminal['request']['logical_id'] != request.logical_id or terminal['receipt'] is not None
            or terminal['cleanup_error'] is not None or inv.unsettled or inv.commit_unknown
            or reservation.cleanup_failed or reservation.possible_launch or inv.preparation_cause
            or inv._repository_worker_active
            or inv._repository_preparations.keys() != reservation.repository_obligations.keys()
            or reservation.repository_evidence.keys() != reservation.repository_obligations.keys()
            or any(not closed or not inv._repository_preparations[key].closed
                   or inv._repository_preparations[key] is not reservation.repository_evidence[key]
                   or inv._repository_preparations[key].owner is not inv
                   for key, closed in reservation.repository_obligations.items())):
        inv.failed_cleanup()
        return
    owner = work.owner[1]
    original = owner.get('cancelled_original')
    if original is None or original[1] is not inv or original[2] is not reservation:
        inv.failed_cleanup()
        return
    from runtime.orchestrator.workspace_adapters import _repo_effect_inventory
    from runtime.infrastructure.thread_admission import ClosedInventory
    # Materialized workspace files remain. Authenticate the original closed
    # intervals and scratch manifest outside the DB writer, without retaining paths.
    inventory = ClosedInventory.model_validate_json(_bytes(_repo_effect_inventory(inv)), strict=True)
    inv._abandonment_digest = _digest([inv.identity, inv.session_id, inv.refusal_attempt_id,
        request.logical_id, handle.backend, handle.token, scratch, inventory.model_dump(mode='json'),
        reservation.repository_obligations])
    with inv.workflow_dispatcher._reader() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            _require(inv.store._live.get(inv.identity) is inv and len(inv.store.live_for_task(inv.task.id)) == 1,
                     _CONFLICT)
            entry = inv._entry(inv.store.row_uncommitted(inv.store.root_uncommitted(inv.task.id)['id']))
            _, link = _original(inv.workflow_dispatcher, conn, owner, inv, entry, budget)
            inv._cancelled_preparation = (work, owner, reservation, _digest(link))


def _original(dispatcher: Any, conn: sqlite3.Connection, owner: dict, inv: Any, entry: dict,
              budget: _ReadBudget, *, released: bool = False, retired: bool = False) -> tuple[dict, dict]:
    from runtime.workflows.sequential_dispatch import _native_task
    from runtime.workflows.sequential_business_hold import generic_closed_visit

    org, key = dispatcher.org, inv.task.id
    owners = dispatcher._queue_live.get(key, {})
    reservation = inv.move_reservation
    original = owner.get('cancelled_original')
    _require(original is not None, _CONFLICT)
    controlled = getattr(inv, '_abandonment_digest', None) is not None
    captured = original[3]
    if controlled:
        _require(captured['phase'] == 'prepared' and captured['retry'].get('boundary') == 'host'
                 and captured['retry'].get('ordinal') == 0 and entry == dict(captured, phase='result_processing')
                 and inv._cancelled_prebind.request is inv.coding_request
                 and inv.cancel_control == inv.coding_request.cancellation.cancel, _CONFLICT)
    else:
        _require(entry == captured and not inv.preparation_effects_entered and not getattr(inv, 'cancel_control', None)
                 and not inv._repository_preparations and not inv._repository_effect_intervals
                 and not inv._repository_retained_effects and not reservation.repository_obligations and not reservation.repository_evidence, _CONFLICT)
    _require(original[0] is owner and original[1] is inv
             and original[2] is reservation and owner['invocation'] is inv
             and (not owners if retired else len(owners) == 1 and owners.get(id(owner)) is owner)
             and owner['binding'] == dict(owner_id=inv.identity, claim_identity=inv.identity,
                 queue_generation=entry['generation'], native=dict(captured, retry={}) if controlled else entry)
             and entry['id'] == inv.identity and entry['session_id'] == inv.session_id
             and entry['agent'] == inv.agent and entry['task_id'] == key and captured['phase'] == 'prepared' and not entry['context']
             and inv.prepare_complete and not inv.commit_entered
             and not inv.admitted and not inv.attempt_committed and not inv.unsettled and not inv.launch_observed
             and not inv.preparation_cause and not getattr(inv, 'sequential_failure', False)
             and not inv._repository_worker_active
             and reservation.owner_live is (not released)
             and reservation.coordinator is inv.orch._team_moves and reservation.owner_id == inv.identity
             and reservation.session_id == inv.session_id and reservation.identity.agent_id == inv.agent
             and reservation.identity.org_slug == org.slug and reservation.task_id == key
             and not reservation.cleanup_failed and not reservation.possible_launch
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
             and 'host' not in link and ('stop' in link) == controlled, _CONFLICT)
    if controlled:
        custody = link['custody']
        _require(custody['queue'] == 'registered' and custody['owner'] == link['invocation']
            == _digest([inv.identity, inv.session_id]) and custody['generation'] == entry['generation']
            and custody['repositories'] == dict(count=len(reservation.repository_obligations),
                digest=_digest(reservation.repository_obligations)), _CONFLICT)
        if retired and reservation.repository_obligations:
            _repositories(conn, run, visit, link, budget, worker=inv)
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
            _require(_digest(link) == saved and link['custody']['journal'] == _digest([_digest(owner['cancelled_original'][3])]), _CONFLICT)
            with closing(conn.execute('SELECT 1 FROM audit_log INDEXED BY idx_audit_log_task_id '
                    'WHERE task_id=? AND action IN (?,?,?,?) LIMIT 1', (inv.task.id, *_STAGES))) as rows:
                budget.candidate()
                _require(rows.fetchone() is None, _CONFLICT)
            previous, _, raw = _receipts(conn, inv.task.id, budget)[_INTENT]
            for action, stage in zip(_CLOSE, ('registered', 'closed'), strict=True):
                raw = _payload(stage, link['custody'], previous, raw,
                    abandoned=getattr(inv, '_abandonment_digest', None) if stage == 'registered' else None)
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
            _require(_digest(link) == saved and link['custody']['journal'] == _digest([_digest(owner['cancelled_original'][3])])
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
