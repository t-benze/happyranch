"""Current engine-2 visit job admission and native wait continuations.

Jobs and native sessions retain their original owners. A wait is native evidence,
never a workflow node result; only an authentic closed segment can be resumed.
"""
from __future__ import annotations

import hashlib
import asyncio
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget

WAIT = 'workflow_sequential_job_wait'
CLOSED = 'workflow_sequential_job_wait_closed'
RESUMED = 'workflow_sequential_job_wait_resumed'
REFUSAL = 'workflow_sequential_job_continuation_refused'
FAILURE = 'workflow_sequential_job_continuation_failure'
TERMINAL = frozenset(('completed', 'failed', 'rejected'))


def _digest(value: Any) -> str:
    return hashlib.sha256(_bytes(value)).hexdigest()


def _pins(run: dict, visit: dict, sid: str) -> dict:
    return dict(org=run['org_slug'], engine=2, run_id=run['id'], visit_id=visit['id'],
        task_id=visit['task_id'], principal=visit['principal'], assignment_id=visit['assignment_id'],
        assignment_generation=visit['assignment_generation'], origin_session_id=sid,
        input_selection_digest=visit['input_selection_digest'])


# A None result ID represents invalid JSON, matching every result for that
# action. A None audit ID represents multiple candidates for the same key.
_Receipts = dict[str, dict[int | None, int | None]]


def _receipt_ids(conn: sqlite3.Connection, task_id: str, agent: str, budget: _ReadBudget) -> _Receipts:
    """Locate candidates once for this visit. Only the ordered reader can refuse a match."""
    _require(conn.in_transaction, 'job_wait_receipt_bounds')
    budget.reserve(512)
    receipts: _Receipts = {WAIT: {}, CLOSED: {}, RESUMED: {}}
    # Disqualify the action-only index. The cheap lower bound skips progress
    # and job traffic before the IN test (all three actions start with WAIT).
    # Only numeric IDs can match a wait PK, including true and 1.0 but not "1".
    query = """
        SELECT id, action, CASE WHEN json_valid(payload) THEN json_extract(payload,'$.wait_result_id') END
        FROM audit_log AS audit
        WHERE task_id=? AND +action>=? AND +action IN (?,?,?)
          AND CASE WHEN json_valid(payload) THEN
            typeof(json_extract(payload,'$.wait_result_id')) IN ('integer','real')
            AND EXISTS (SELECT 1 FROM task_results AS result
                        WHERE result.id=json_extract(audit.payload,'$.wait_result_id')
                          AND result.id>0 AND result.task_id=audit.task_id AND result.agent=?
                          AND result.waiting_on_job_ids IS NOT NULL)
          ELSE 1 END
    """
    with closing(conn.execute(query, (task_id, WAIT, WAIT, CLOSED, RESUMED, agent))) as rows:
        for identity, action, result_id in rows:
            matches = receipts[action]
            if result_id in matches:
                budget.step()
                matches[result_id] = None
            else:
                budget.reserve(256)
                matches[result_id] = identity
    return receipts


def _receipt(conn: sqlite3.Connection, task_id: str, action: str, result_id: int,
             budget: _ReadBudget | None = None, *,
             receipts: _Receipts | None = None) -> tuple[int, dict] | None:
    budget = budget or _ReadBudget()
    budget.step()
    query = ('SELECT id,agent,typeof(payload),length(CAST(payload AS BLOB)) FROM audit_log '
        'WHERE task_id=? AND action=? AND CASE WHEN json_valid(payload) THEN '
        'json_extract(payload,\'$.wait_result_id\')=? ELSE 1 END')
    args = (task_id, action, result_id)
    if receipts is not None:
        matches = receipts[action]
        if None in matches:
            _require(result_id not in matches, 'job_wait_receipt_conflict')
            identity = matches[None]
        elif result_id in matches:
            identity = matches[result_id]
        else:
            return None
        _require(identity is not None, 'job_wait_receipt_conflict')
        query += ' AND id=?'
        args += (identity,)
    with closing(conn.execute(query + ' ORDER BY id LIMIT 2', args)) as cursor:
        rows = cursor.fetchall()
    _require(len(rows) == 1 or (receipts is None and not rows), 'job_wait_receipt_conflict')
    if not rows:
        return None
    identity, agent, kind, size = rows[0]
    _require(kind == 'text' and type(size) is int and 0 < size <= 16384, 'job_wait_receipt_bounds')
    budget.reserve(24 * size + 512)
    with closing(conn.execute('SELECT payload FROM audit_log WHERE id=?', (identity,))) as cursor:
        raw = cursor.fetchone()[0]
    value = json.loads(raw)
    _require(type(value) is dict and value.get('wait_result_id') == result_id
        and value.get('task_id') == task_id and value.get('principal') == agent
        and raw.encode('utf8') == _bytes(value), 'job_wait_receipt_conflict')
    return identity, value


def _append(conn: sqlite3.Connection, action: str, value: dict) -> int:
    return _append_with_status(conn, action, value)[0]


def _append_with_status(conn: sqlite3.Connection, action: str, value: dict) -> tuple[int, bool]:
    """Return the receipt ID and whether this transaction inserted it."""
    _require(conn.in_transaction and len(_bytes(value)) <= 16384, 'job_wait_receipt_bounds')
    prior = _receipt(conn, value['task_id'], action, value['wait_result_id'])
    if prior is not None:
        _require(prior[1] == value, 'job_wait_receipt_conflict')
        return prior[0], False
    identity = conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
        (value['task_id'], value['principal'], action, _bytes(value).decode('utf8'),
         datetime.now(timezone.utc).isoformat())).lastrowid
    return identity, True


def job_ids(value: Any) -> list[str]:
    _require(type(value) is list and 0 < len(value) <= 64
        and all(type(item) is str and 0 < len(item) <= 128 for item in value), 'job_wait_ids_invalid')
    result = sorted(set(value))
    _require(len(json.dumps(result).encode('utf8')) <= 8192, 'job_wait_ids_invalid')
    return result


def _row(conn: sqlite3.Connection, visit: dict, sid: str, *, wait_only: bool = False) -> dict | None:
    from runtime.workflows.sequential_dispatch import _native_result
    rows = conn.execute('SELECT id,waiting_on_job_ids IS NULL FROM task_results WHERE task_id=? AND agent=? AND session_id=? '
        'ORDER BY id DESC LIMIT 2', (visit['task_id'], visit['principal'], sid)).fetchall()
    _require(len(rows) <= 1, 'job_wait_result_conflict')
    return None if not rows or (wait_only and rows[0][1]) else _native_result(conn, rows[0][0])


def accepted_wait(conn: sqlite3.Connection, run: dict, visit: dict, row: dict,
                  budget: _ReadBudget | None = None, *,
                  receipts: _Receipts | None = None) -> tuple[int, dict] | None:
    if row['waiting_on_job_ids'] is None:
        return None
    receipt = _receipt(conn, visit['task_id'], WAIT, row['id'], budget, receipts=receipts)
    _require(receipt is not None, 'job_wait_acceptance_missing')
    value = receipt[1]
    ids = job_ids(json.loads(row['waiting_on_job_ids']))
    _require(row['status'] == 'blocked' and all(row[key] is None for key in
        ('decision_json', 'verdict', 'local_ci')) and ids == json.loads(row['waiting_on_job_ids'])
        and (row['task_id'], row['agent']) == (visit['task_id'], visit['principal'])
        and all(value.get(key) == item for key, item in _pins(run, visit, row['session_id']).items())
        and value.get('format') == 'workflow-sequential-job-wait@1'
        and type(value.get('origin_count')) is int and value['origin_count'] >= 1
        and value.get('result_digest') == _digest(row), 'job_wait_acceptance_conflict')
    return receipt


def discover_result(conn: sqlite3.Connection, run: dict, visit: dict,
                    budget: _ReadBudget | None = None, *, wait_only: bool = False) -> dict | None:
    """Authenticate native wait lineage, retaining final results unless wait_only."""
    from runtime.workflows.sequential_dispatch import _native_result
    budget = budget or _ReadBudget()
    cursor, sid, final, count = 0, None, None, None
    receipts = None
    with _sql_budget(conn, budget):
        while True:
            # History owns ordinary callback proofs separately; only actual
            # waits enter strict native validation for that caller.
            with closing(conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? AND id>? '
                    + ('AND waiting_on_job_ids IS NOT NULL ' if wait_only else '')
                    + 'ORDER BY id LIMIT 32', (visit['task_id'], visit['principal'], cursor))) as rows:
                ids = rows.fetchall()
            if not ids:
                break
            for (identity,) in ids:
                budget.step()
                row = _native_result(conn, identity)
                budget.reserve(8 * len(row['output_summary'].encode('utf8')) + 32768)
                _require(final is None and (sid is None or sid == row['session_id']), 'job_wait_lineage_conflict')
                if receipts is None and wait_only and budget._snapshot is not None and budget._snapshot[0] is conn:
                    receipts = _receipt_ids(conn, visit['task_id'], visit['principal'], budget)
                wait = accepted_wait(conn, run, visit, row, budget, receipts=receipts)
                if wait is None:
                    _require(row['session_id'] == visit['session_id'], 'job_wait_lineage_conflict')
                    final = row
                else:
                    _require(count is None or count == wait[1]['origin_count'], 'job_wait_lineage_conflict')
                    count = wait[1]['origin_count']
                    closed = _receipt(conn, visit['task_id'], CLOSED, identity, budget, receipts=receipts)
                    resumed = _receipt(conn, visit['task_id'], RESUMED, identity, budget, receipts=receipts)
                    if resumed is not None:
                        _require(closed is not None and resumed[1].get('closed_id') == closed[0]
                            and resumed[1].get('closed_digest') == _digest(closed[1])
                            and resumed[1].get('origin_session_id') == row['session_id']
                            and resumed[1].get('step_count') == count + 1
                            and resumed[1].get('format') == 'workflow-sequential-job-wait-resumed@1'
                            and all(resumed[1].get(key) == item for key, item in _pins(run, visit, row['session_id']).items())
                            and type(resumed[1].get('session_id')) is str
                            and resumed[1]['session_id'] != row['session_id'], 'job_wait_lineage_conflict')
                        sid = resumed[1]['session_id']
                        count += 1
                    else:
                        _require(row['session_id'] == visit['session_id'] and identity == ids[-1][0],
                            'job_wait_lineage_conflict')
                        sid = row['session_id']
                cursor = identity
        _require(sid is None or sid == visit['session_id'], 'job_wait_lineage_conflict')
    return final


def accept_wait(dispatcher: Any, conn: sqlite3.Connection, run: dict, visit: dict,
                *, task_id: str, agent: str, session_id: str, payload: dict, capture: Any) -> bool:
    from runtime.workflows.sequential_dispatch import _native_metadata, _native_result
    pins = allocation_pins(dispatcher, task_id, agent, session_id)
    if pins is None or payload['status'] != 'blocked' or any(payload.get(key) is not None
            for key in ('decision_json', 'verdict', 'local_ci_json')) or capture is None:
        return False
    ids = job_ids(payload['waiting_on_job_ids'])
    _require(all(dispatcher.org.db.get_job_owner_task_id(jid) == task_id for jid in ids),
        'job_wait_job_owner_conflict')
    dispatcher.org.workflow_authority._validate_admission_uncommitted(conn, capture)
    _native_metadata(task_id, agent, session_id, payload)
    _require(len(payload['output_summary'].encode('utf8')) <= 16384, 'job_wait_report_bounds')
    dispatcher.org.db._insert_task_result(task_id=task_id, agent=agent, session_id=session_id, **payload)
    row = _native_result(conn, conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    _append(conn, WAIT, dict(format='workflow-sequential-job-wait@1',
        **_pins(run, visit, session_id), wait_result_id=row['id'], result_digest=_digest(row),
        origin_count=dispatcher.org.db.get_task(task_id).orchestration_step_count))
    return True


def terminal_wait(dispatcher: Any, invocation: Any, outcome: Any, expected_request: Any) -> bool:
    """Intercept waits before either final terminal-proof writer."""
    if outcome is None or outcome.terminal_reason.value not in ('success', 'cancelled'):
        # A reported wait cannot suppress a real failed native end. The
        # original terminal/outer proof path owns its causal Hold or cancel.
        return False
    with dispatcher._reader() as conn:
        # An ordinary end owes its original proof before any definition read.
        # Only an actual wait needs the business context below.
        row = _row(conn, dict(task_id=invocation.task.id, principal=invocation.agent),
            invocation.session_id, wait_only=True)
        if row is None:
            return False
        run, visit, _ = dispatcher._entry(conn, invocation.task.id)
        if run.get('engine_version', 1) != 2:
            return False
        if accepted_wait(conn, run, visit, row) is None:
            return False
        _require(invocation is dispatcher._invocation(invocation.task.id, invocation.session_id),
            'job_wait_native_owner_conflict')
        _require(outcome is not None and outcome.request is expected_request
            and expected_request is invocation.coding_request and outcome.attempt == 0,
            'job_wait_native_owner_conflict')
        invocation.sequential_job_wait_result = row['id']
        return True


def closed_wait(conn: sqlite3.Connection, run: dict, visit: dict,
                budget: _ReadBudget | None = None) -> tuple[dict, int, dict] | None:
    # Ordinary results retain the original Hold proof path and its validation.
    row = _row(conn, visit, visit['session_id'], wait_only=True)
    if row is None or accepted_wait(conn, run, visit, row, budget) is None:
        return None
    closed = _receipt(conn, visit['task_id'], CLOSED, row['id'], budget)
    if closed is None:
        return None
    value = closed[1]
    _require(value.get('format') == 'workflow-sequential-job-wait-closed@1'
        and all(value.get(key) == item for key, item in _pins(run, visit, row['session_id']).items())
        and value.get('result_digest') == _digest(row)
        and value.get('positive') is True and value.get('tracker_clear') is True
        and value.get('native_phase') == 'result_processing'
        and value.get('close_removed') is True and value.get('release_removed') is True
        and value.get('execution_unknown') is False, 'job_wait_closure_conflict')
    receipt, request = value.get('receipt'), value.get('request')
    _require(type(request) is dict and request.get('org') == run['org_slug']
        and request.get('agent_id') == visit['principal'] and request.get('retry_attempt') == 0
        and request.get('logical_id') == _digest(dict(visit_id=visit['id'], invocation_id=value.get('invocation_id')))
        and type(receipt) is dict and receipt.get('backend') in ('linux-systemd-cgroup-v2', 'macos-process-group')
        and receipt.get('terminal_reason') in ('success', 'cancelled')
        and receipt.get('quiescent') is True and receipt.get('survivors') == []
        and receipt.get('cleanup_status') in ('clean', 'term', 'kill'), 'job_wait_closure_conflict')
    _require(_receipt(conn, visit['task_id'], RESUMED, row['id'], budget) is None, 'job_wait_already_consumed')
    return row, closed[0], value


def _no_native_obligation(dispatcher: Any, conn: sqlite3.Connection, task_id: str,
                          invocation: Any = None) -> bool:
    store = dispatcher.org.db._task_pause_store
    control = store.row_uncommitted(store.root_uncommitted(task_id)['id'])
    if control is None:
        return True
    for entry in control['journal']['entries']:
        if entry['task_id'] != task_id or entry['owner'] == 'job':
            continue
        if (invocation is None or entry['id'] != invocation.identity
                or entry['phase'] != 'prepared' or entry['context'].get('execution_unknown')):
            return False
    return True


def ready(dispatcher: Any, conn: sqlite3.Connection, run: dict, visit: dict,
          invocation: Any = None) -> tuple[dict, int, dict] | None:
    from runtime.workflows.sequential_dispatch import _cancelled
    if (run.get('engine_version', 1) != 2 or run['state'] != 'running'
            or run['progress'] != 'executing' or run['active_visit_id'] != visit['id']
            or visit['state'] != 'running' or visit['selected'] != 1 or visit['result_id'] is not None
            or _cancelled(conn, run, visit)):
        return None
    task = dispatcher.org.db.get_task(visit['task_id'])
    if (task is None or task.status.value != 'in_progress' or task.cancelled_at is not None
            or task.block_kind is None or task.block_kind.value != 'blocked_on_job'
            or task.completed_at is not None or dispatcher.org.sessions.get_active(task.id, task.assigned_agent) is not None
            or (task.assigned_agent, task.current_session_id) != (visit['principal'], visit['session_id'])):
        return None
    wait = closed_wait(conn, run, visit)
    if wait is None or wait[2]['receipt']['terminal_reason'] != 'success':
        return None
    if (dispatcher._launch_failure_owners.get(task.id) is not None
            or _receipt(conn, task.id, FAILURE + '_intent', wait[0]['id']) is not None
            or _receipt(conn, task.id, REFUSAL + '_3', wait[0]['id']) is not None):
        return None
    ids = job_ids(json.loads(wait[0]['waiting_on_job_ids']))
    _require(json.loads(task.blocked_on_job_ids or 'null') == ids, 'job_wait_park_conflict')
    if any(dispatcher.org.db.get_job_owner_task_id(jid) != task.id
            or dispatcher.org.db.get_job_status(jid) not in TERMINAL for jid in ids):
        return None
    store = dispatcher.org.db._task_pause_store
    root = store.root_uncommitted(task.id)
    control = store.row_uncommitted(root['id'])
    if control and control['held'] and root['status'] not in ('completed', 'failed', 'cancelled', 'superseded'):
        return None
    if not _no_native_obligation(dispatcher, conn, task.id, invocation):
        return None
    from runtime.orchestrator.producer_move import owner_for
    admission = owner_for(dispatcher.org.db)
    if admission is not None:
        admission.check_uncommitted(agents=(task.assigned_agent,), teams=(task.team,))
    return wait


def notify(dispatcher: Any, task_id: str, queue: Any) -> bool:
    if queue is None:
        return False
    with dispatcher._reader() as conn:
        run, visit, _ = dispatcher._entry(conn, task_id)
        if ready(dispatcher, conn, run, visit) is None:
            return False
    # Publication is outside DB/root locks. This is the sole visit reservation.
    return bool(queue.enqueue_if_absent(dispatcher.org.slug, task_id))


def continuation_context(dispatcher: Any, conn: sqlite3.Connection, run: dict, visit: dict) -> dict | None:
    from runtime.orchestrator.task_pause import fingerprint
    wait = ready(dispatcher, conn, run, visit)
    if wait is None:
        return None
    return dict(wait_result_id=wait[0]['id'], closed_id=wait[1], closed_digest=_digest(wait[2]),
        origin_session_id=visit['session_id'], native_fingerprint=fingerprint(dispatcher.org.db.get_task(visit['task_id'])))


def claim(dispatcher: Any, invocation: Any, conn: sqlite3.Connection, run: dict, visit: dict, compiled: Any) -> None:
    from runtime.orchestrator.task_pause import fingerprint
    from runtime.workflows.sequential_document_access import generic_binding_context
    context = invocation.sequential_job_wait
    wait = ready(dispatcher, conn, run, visit, invocation)
    _require(wait is not None and wait[0]['id'] == context['wait_result_id'] and wait[1] == context['closed_id']
        and _digest(wait[2]) == context['closed_digest'] and visit['session_id'] == context['origin_session_id']
        and fingerprint(dispatcher.org.db.get_task(visit['task_id'])) == context['native_fingerprint'],
        'job_wait_claim_conflict')
    generic_binding_context(conn, run, visit, compiled, invocation.sequential_capture, _ReadBudget())
    task = dispatcher.org.db.get_task(visit['task_id'])
    changed = conn.execute("UPDATE tasks SET block_kind=NULL,blocked_on_job_ids=NULL,executor_pid=NULL,"
        "orchestration_step_count=orchestration_step_count+1 WHERE id=? AND assigned_agent=? AND current_session_id=? "
        "AND status='in_progress' AND block_kind='blocked_on_job' AND blocked_on_job_ids=? "
        'AND orchestration_step_count=? AND cancelled_at IS NULL AND completed_at IS NULL',
        (task.id, invocation.agent, context['origin_session_id'], task.blocked_on_job_ids, task.orchestration_step_count))
    _require(changed.rowcount == 1, 'job_wait_claim_conflict')
    invocation.sequential_before = (run, visit, compiled)


def bind(dispatcher: Any, invocation: Any, conn: sqlite3.Connection) -> None:
    run, visit, _ = invocation.sequential_before
    context = invocation.sequential_job_wait
    native = conn.execute('SELECT current_session_id FROM tasks WHERE id=?', (visit['task_id'],)).fetchone()
    _require(native is not None and native[0] == invocation.session_id, 'job_wait_claim_conflict')
    changed = conn.execute('UPDATE workflow_seq_visits SET session_id=? WHERE id=? AND session_id=? '
        "AND state='running' AND selected=1 AND result_id IS NULL",
        (invocation.session_id, visit['id'], context['origin_session_id']))
    _require(changed.rowcount == 1, 'job_wait_claim_conflict')
    _append(conn, RESUMED, dict(format='workflow-sequential-job-wait-resumed@1',
        **_pins(run, visit, context['origin_session_id']), wait_result_id=context['wait_result_id'],
        closed_id=context['closed_id'], closed_digest=context['closed_digest'],
        native_fingerprint_digest=_digest(context['native_fingerprint']),
        step_count=context['native_fingerprint']['count'] + 1,
        session_id=invocation.session_id, invocation_id=invocation.identity))


def replay(dispatcher: Any, conn: sqlite3.Connection, run: dict, visit: dict,
           agent: str, sid: str, payload: dict) -> bool | None:
    from runtime.infrastructure.database import completion_result_payload_matches
    if run.get('engine_version', 1) != 2 or agent != visit['principal']:
        return None
    row = _row(conn, visit, sid)
    if row is None or accepted_wait(conn, run, visit, row) is None:
        return None
    return completion_result_payload_matches(row, **payload)


def outcomes(dispatcher: Any, context: dict) -> str:
    from runtime.workflows.sequential_dispatch import _native_result
    with dispatcher._reader() as conn:
        row = _native_result(conn, context['wait_result_id'])
        jobs = []
        for jid in job_ids(json.loads(row['waiting_on_job_ids'])):
            record = dispatcher.org.db.get_job(jid)
            _require(record is not None and record.task_id == row['task_id'], 'job_wait_job_owner_conflict')
            jobs.append(dict(id=record.id, status=record.status.value, exit_code=record.exit_code,
                reason=record.reason, duration_ms=record.duration_ms))
    return ('\nBLOCKED-JOBS-RESULTS (actual job receipts; inspect outputs before claiming success; '
        'a nonzero or unknown exit may leave partial effects; do not automatically resubmit):\n'
        + _bytes(dict(jobs=jobs)).decode('utf8'))


def refusal(dispatcher: Any, task_id: str, sid: str) -> None:
    """Commit the original preparation-free refusal before any business Hold."""
    with dispatcher._writer() as conn:
        run, visit, compiled = dispatcher._entry(conn, task_id)
        wait = ready(dispatcher, conn, run, visit)
        _require(wait is not None, 'job_wait_refusal_conflict')
        count = 0
        for ordinal in range(1, 4):
            prior = _receipt(conn, task_id, REFUSAL + '_' + str(ordinal), wait[0]['id'])
            if prior is not None:
                _require(prior[1].get('ordinal') == ordinal, 'job_wait_refusal_conflict')
                count += 1
        _require(count < 3, 'job_wait_refusal_conflict')
        _append(conn, REFUSAL + '_' + str(count + 1), dict(
            format='workflow-sequential-job-continuation-refused@1', **_pins(run, visit, visit['session_id']),
            wait_result_id=wait[0]['id'], closed_id=wait[1], closed_digest=_digest(wait[2]),
            prospective_session_id=sid, ordinal=count + 1, preparation_created=False))
    if count != 2:
        return
    capture = dispatcher._capture_authority(task_id)

    async def hold() -> None:
        async with dispatcher.org.workflow_authority._async_writer_lock, dispatcher.org.teams_lock, dispatcher.org.db_lock:
            with dispatcher.org.workflow_authority.admission_writer(capture) as conn:
                current, current_visit, compiled = dispatcher._entry(conn, task_id)
                if current['state'] != 'running' or current['progress'] == 'cancelling':
                    return
                from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                hold_and_wake_uncommitted(conn, dispatcher.org.db, org_slug=dispatcher.org.slug,
                    run_id=current['id'], visit_id=current_visit['id'], expected_cas=current['cas'], compiled=compiled,
                    authority=dispatcher.org.workflow_authority, capture=capture, launch_refused=True)
    dispatcher._on_loop(hold())


def no_launch_closure(conn: sqlite3.Connection, run: dict, visit: dict,
                      budget: _ReadBudget) -> dict | None:
    wait = closed_wait(conn, run, visit, budget)
    if wait is None:
        return None
    row, closed_id, closed = wait
    failure = _receipt(conn, visit['task_id'], FAILURE + '_closed', row['id'], budget)
    intent = _receipt(conn, visit['task_id'], FAILURE + '_intent', row['id'], budget)
    unsettled = _receipt(conn, visit['task_id'], FAILURE + '_unsettled', row['id'], budget)
    _require(unsettled is None, 'job_wait_continuation_unsettled')
    if intent is not None:
        _require(failure is not None and failure[1].get('intent_id') == intent[0]
            and failure[1].get('intent_digest') == _digest(intent[1])
            and failure[1].get('native_closed') is True and failure[1].get('reservation_released') is True,
            'job_wait_continuation_unsettled')
        return dict(kind='job_wait_continuation_no_launch', result_id=None, wait_result_id=row['id'],
            closed_id=closed_id, closed_digest=_digest(closed), receipt_id=failure[0],
            receipt_digest=_digest(failure[1]), cause='launch_failed_before_start')
    last = _receipt(conn, visit['task_id'], REFUSAL + '_3', row['id'], budget)
    if last is not None:
        for ordinal in range(1, 4):
            prior = _receipt(conn, visit['task_id'], REFUSAL + '_' + str(ordinal), row['id'], budget)
            _require(prior is not None and prior[1].get('ordinal') == ordinal
                and prior[1].get('preparation_created') is False
                and prior[1].get('closed_id') == closed_id
                and prior[1].get('closed_digest') == _digest(closed), 'job_wait_refusal_conflict')
        return dict(kind='job_wait_continuation_no_launch', result_id=None, wait_result_id=row['id'],
            closed_id=closed_id, closed_digest=_digest(closed), receipt_id=last[0],
            receipt_digest=_digest(last[1]), cause='launch_refused')
    return dict(kind='job_wait_closed', result_id=None, wait_result_id=row['id'],
        closed_id=closed_id, closed_digest=_digest(closed))


def job_membership(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> str:
    """Pin immutable identities before Stop. Status and registration can still change."""
    digest = hashlib.sha256()
    count = 0
    # Stream in task-index order without sorting or materializing job payloads.
    # Rowid supplies order only and is never retained as an owner identity.
    with closing(conn.execute(
            "SELECT CASE WHEN typeof(id)='text' AND length(CAST(id AS BLOB)) BETWEEN 1 AND 512 THEN id END, "
            "agent_name=?, CASE WHEN typeof(created_at)='text' AND length(CAST(created_at AS BLOB)) "
            "BETWEEN 1 AND 128 THEN created_at END FROM jobs INDEXED BY jobs_task_id_idx "
            "WHERE task_id=? ORDER BY rowid", (visit['principal'], visit['task_id']))) as rows:
        while True:
            budget.reserve(4096)
            row = rows.fetchone()
            if row is None:
                break
            budget.candidate()
            jid, owner, created = row
            _require(jid is not None and owner == 1 and created is not None, 'cancellation_clock_conflict')
            digest.update(_bytes([jid, created]))
            count += 1
    return _digest([count, digest.hexdigest()])


def drained_jobs(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget, *, db: Any = None) -> str:
    """Digest the original terminal census. A live publisher also checks registration."""
    digest = hashlib.sha256()
    cursor = ''
    while True:
        with closing(conn.execute("SELECT CASE WHEN typeof(id)='text' AND length(CAST(id AS BLOB)) BETWEEN 1 AND 512 "
                "THEN id END, CASE WHEN status IN ('completed','failed','rejected') THEN status END "
                "FROM jobs WHERE task_id=? AND id>? ORDER BY id LIMIT 32", (visit['task_id'], cursor))) as rows:
            count = 0
            for jid, status in rows:
                budget.step()
                budget.reserve(2048)
                _require(type(jid) is str and jid > cursor, 'job_wait_native_conflict')
                _require(status in TERMINAL, 'job_wait_jobs_unsettled')
                if db is not None:
                    from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RETAINED_SETTLEMENTS, _RUNNER_TASKS
                    with _REGISTRATION_LOCK:
                        _require((db, jid) not in _RUNNER_TASKS and (db, jid) not in _RETAINED_SETTLEMENTS,
                                 'job_wait_jobs_unsettled')
                digest.update(_bytes([jid, status]))
                cursor = jid
                count += 1
        if count < 32:
            return digest.hexdigest()


def require_job_drain(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget, *,
                      db: Any = None) -> str:
    """A job status alone cannot certify its original finalizer/containment drain."""
    from runtime.infrastructure.task_pause_controls import decode_journal, MAX_JOURNAL_BYTES
    census = drained_jobs(conn, visit, budget, db=db)
    current, seen = visit['task_id'], set()
    while current is not None:
        budget.step()
        _require(current not in seen and len(seen) < 256, 'job_wait_native_conflict')
        seen.add(current)
        from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
        if sharing_journal(conn, budget):
            acquired = read_journal(conn, current, budget)
            journal = acquired[1] if acquired is not None else None
        else:
            journal = None
            with closing(conn.execute('SELECT typeof(admission_journal_json),length(CAST(admission_journal_json AS BLOB)) '
                    'FROM task_pause_controls WHERE root_task_id=?', (current,))) as rows:
                row = rows.fetchone()
            if row is not None:
                _require(row[0] == 'text' and row[1] <= MAX_JOURNAL_BYTES, 'job_wait_native_conflict')
                from runtime.workflows._read_exhaustion import journal_charge
                with journal_charge(budget):
                    budget.reserve(24 * row[1] + 512)
                with closing(conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                        (current,))) as rows:
                    journal = decode_journal(rows.fetchone()[0])
        if journal is not None:
            _require(not any(entry['task_id'] == visit['task_id'] for entry in journal['entries']),
                'job_wait_jobs_unsettled')
        budget.reserve(2048)
        with closing(conn.execute("SELECT CASE WHEN typeof(parent_task_id)='text' AND "
                "length(CAST(parent_task_id AS BLOB))<=512 THEN parent_task_id END, "
                "typeof(parent_task_id) FROM tasks WHERE id=?", (current,))) as rows:
            parent = rows.fetchone()
        _require(parent is not None and (parent[1] == 'null' or type(parent[0]) is str), 'job_wait_native_conflict')
        current = parent[0]
    return census


def job_drain_ready(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget, *, db: Any) -> bool:
    from runtime.workflows.sequential_refusals import HistoryRefusal
    try:
        require_job_drain(conn, run, visit, budget, db=db)
    except HistoryRefusal as exc:
        if exc.code == 'job_wait_jobs_unsettled':
            return False  # The original job/native finalizer still owns closure.
        raise
    return True


def capture_jobs(org: Any, conn: sqlite3.Connection, tasks: dict, journals: dict,
                 budget: _ReadBudget, *, cancelling: bool = False) -> tuple[dict, bool]:
    from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RUNNER_TASKS, _validate_registration
    from runtime.daemon.routes.jobs import _authenticated_pending_submission
    captured, unknown = {}, False
    for task_id in tasks:
        # A terminal writer can have removed the journal while the registered
        # runner is still publishing its result. Capture it for observation
        # only, without loading the output of every historical job.
        if cancelling:
            agent = tasks[task_id]['assigned_agent']
            with closing(conn.execute(
                    "SELECT CASE WHEN typeof(id)='text' AND length(CAST(id AS BLOB)) BETWEEN 1 AND 512 THEN id END, "
                    "agent_name=? FROM jobs INDEXED BY jobs_task_id_idx WHERE task_id=? "
                    "AND status IN ('completed','failed','rejected') ORDER BY rowid",
                    (agent, task_id))) as rows:
                for jid, same_agent in rows:
                    budget.reserve(2048)
                    _require(jid is not None and same_agent == 1, 'job_wait_native_conflict')
                    with _REGISTRATION_LOCK:
                        original = _RUNNER_TASKS.get((org.db, jid))
                    if original is None:
                        continue
                    valid = (original.db is org.db and original.org_slug == org.slug
                        and (original.job_id, original.task_id, original.agent_id) == (jid, task_id, agent))
                    captured[jid] = dict(record=None, entry=None, registration=original, valid=valid,
                        task_id=task_id, agent=agent)
                    unknown |= not valid
        cursor = ''
        while True:
            with closing(conn.execute('SELECT id FROM jobs WHERE task_id=? AND status IN (\'pending\',\'running\') '
                    'AND id>? ORDER BY id LIMIT 32', (task_id, cursor))) as page:
                rows = page.fetchall()
            if not rows:
                break
            for (jid,) in rows:
                budget.step()
                cursor = jid
                record = org.db.get_job(jid)
                entries = [entry for entry in journals.values() if entry['owner'] == 'job'
                    and entry['owner_identity'].get('job_id') == jid and entry['task_id'] == task_id]
                with _REGISTRATION_LOCK:
                    original = _RUNNER_TASKS.get((org.db, jid))
                valid = len(entries) == 1
                if record.status.value == 'pending':
                    valid = valid and original is None and _authenticated_pending_submission(org, record, entries[0])
                elif original is not None:
                    try:
                        valid = valid and _validate_registration(original) is original
                    except (ValueError, RuntimeError):
                        valid = False
                else:
                    valid = False
                captured[jid] = dict(record=record, entry=entries[0] if len(entries) == 1 else None,
                    registration=original, valid=valid, task_id=task_id, agent=record.agent_name)
                unknown |= not valid
    for entry in journals.values():
        if entry['owner'] == 'job' and entry['task_id'] in tasks:
            jid = entry['owner_identity'].get('job_id')
            if jid not in captured or captured[jid]['record'] is None:
                # A terminal row never retires an unknown/finalizing journal.
                unknown = True
    return captured, unknown


def jobs_drained(org: Any, jobs: dict) -> bool:
    from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RETAINED_SETTLEMENTS, _RUNNER_TASKS
    with org.db._lock:
        for jid, saved in jobs.items():
            with _REGISTRATION_LOCK:
                if (org.db, jid) in _RUNNER_TASKS or (org.db, jid) in _RETAINED_SETTLEMENTS:
                    return False
            record = org.db.execute("SELECT status IN ('completed','failed','rejected'), task_id=?, agent_name=? "
                "FROM jobs WHERE id=?", (saved['task_id'], saved['agent'], jid)).fetchone()
            original = saved['registration']
            if (not saved['valid'] or record is None or tuple(record) != (1, 1, 1)
                    or original is not None and not original.released):
                return False
            store = org.db._task_pause_store
            control = store.row_uncommitted(store.root_uncommitted(saved['task_id'])['id'])
            if control and any(entry['owner'] == 'job' and entry['owner_identity'].get('job_id') == jid
                    for entry in control['journal']['entries']):
                return False
    return True


def _pending_original(org: Any, conn: sqlite3.Connection, task_id: str, jid: str,
                      root: str, budget: _ReadBudget) -> Any:
    """A pending index entry is only a hint. Bind it back to the fenced visit."""
    from runtime.daemon.routes.jobs import _authenticated_pending_submission
    from runtime.workflows import sequential_cancel_clock as clock
    from runtime.workflows.sequential_cancellation_tail import shutdown_visit
    from runtime.workflows.sequential_definition import _unique_object

    db = org.db
    run, visit, _ = org.workflow_sequential_dispatch._entry(conn, task_id, budget=budget)
    if run.get('engine_version') != 2 or visit.get('engine_version') != 2:
        return None
    if run['state'] == 'running' and run['progress'] == 'cancelling':
        if not visit['selected'] or run['active_visit_id'] != visit['id']:
            return None
        _, bracket = clock._fence(conn, run, visit, run['last_event_id'], budget)
        if not bracket or 'confirmed' in bracket:
            return None
    elif run['state'] == 'finished' and run['terminal_outcome'] == 'failed':
        shutdown_visit(conn, run, visit['id'], budget)
        if clock._drain_row(conn, visit, budget) is not None:
            return None
    else:
        return None
    records = clock._receipts(conn, task_id, budget)
    if clock._INTENT not in records:
        return None
    from runtime.workflows.sequential_proof import require_fenced_task
    require_fenced_task(conn, run, visit, budget, allow_prior=True)
    control = db._task_pause_store.row_uncommitted(root)
    entries = [] if control is None else [e for e in control['journal']['entries']
        if e['owner'] == 'job' and e['owner_identity'].get('job_id') == jid]
    if len(entries) != 1:
        return None
    entry = entries[0]
    proof = entry['context'].get('job_submission')
    if (not proof or entry['id'] != 'job:' + jid or entry['root_task_id'] != root
            or entry['started_at'] is not None or entry['context'].get('execution_unknown')
            or proof['audit_id'] >= records[clock._INTENT][0]):
        return None
    with closing(conn.execute(
            "SELECT length(CAST(payload AS BLOB)) FROM audit_log WHERE id=? AND action='job_submitted' "
            "AND task_id=? AND agent=? AND typeof(payload)='text' "
            "AND length(CAST(payload AS BLOB)) BETWEEN 1 AND 1048576",
            (proof['audit_id'], task_id, visit['principal']))) as rows:
        budget.candidate()
        row = rows.fetchone()
        if row is None:
            return None
        budget.reserve(24 * row[0] + 512)
    # Native job audits use ordinary JSON rather than canonical event bytes.
    with closing(conn.execute("SELECT payload FROM audit_log WHERE id=?", (proof['audit_id'],))) as rows:
        budget.candidate()
        pins = json.loads(rows.fetchone()[0], object_pairs_hook=_unique_object).get('visit_admission')
    expected = dict(org=org.slug, engine=2, run_id=run['id'], visit_id=visit['id'],
        task_id=task_id, principal=visit['principal'], assignment_id=visit['assignment_id'],
        assignment_generation=visit['assignment_generation'], origin_session_id=entry['session_id'])
    if _bytes(pins) != _bytes(expected):
        return None
    record = db.get_job(jid)
    if (record is None or record.status.value != 'pending' or record.task_id != task_id
            or record.agent_name != visit['principal'] or record.started_at is not None
            or record.stdout_path is not None or record.stderr_path is not None
            or not _authenticated_pending_submission(org, record, entry)):
        return None
    return record


def retire_pending_job(org: Any, task_id: str, jid: str, *, deadline: float | None = None,
                       captured: dict | None = None) -> None:
    """Initial and recovered local rejection share the original pending CAS.

    Recovery never waits on a busy root or connection. A passive scan has
    no native effect or Stop claim to replay, even after a lost reply.
    """
    from runtime.daemon import jobs_runner
    from runtime.daemon.routes.jobs import cancel_pending_visit_job
    from runtime.workflows.recovery import classify_task

    db = org.db
    store = getattr(db, '_task_pause_store', None)
    initial = captured is not None
    if store is None or not db._lock.acquire(blocking=initial):
        return
    try:
        task = db.execute("SELECT 1 FROM tasks WHERE id=? AND ((status='cancelled' AND cancelled_at IS NOT NULL) "
                          "OR (status IN ('completed','failed') AND completed_at IS NOT NULL AND cancelled_at IS NULL))",
                          (task_id,)).fetchone()
        if task is None or classify_task(db, task_id, org_slug=org.slug).kind != 'seq_visit':
            return
        root = store.root_uncommitted(task_id)['id']
    finally:
        db._lock.release()
    gate = store.gate(root)
    if deadline is not None and time.monotonic() >= deadline:
        return
    if not gate.acquire(blocking=initial):
        return
    try:
        if not db._lock.acquire(blocking=initial):
            return
        try:
            if (org.db is not db or db.in_transaction or jobs_runner._JOBS_SHUTTING_DOWN
                    or store.root_uncommitted(task_id)['id'] != root):
                return
            jobs_runner._require_job_attachment(db, org.slug)
            budget = _ReadBudget() if deadline is None else _ReadBudget(deadline=deadline)
            with db.coherent_read_view() as conn, _sql_budget(conn, budget):
                original = _pending_original(org, conn, task_id, jid, root, budget)
            if original is None or time.monotonic() >= budget.deadline:
                return
            # Keep the root gate and DB lock through the existing pending
            # writer. Registration installation observes this same exclusion.
            saved = captured if initial else dict(record=original)
            admitted = False
            try:
                with jobs_runner._retained_job_registration_slot(db, jid) as admitted:
                    if admitted:
                        cancel_pending_visit_job(org, saved)
            finally:
                # The first postcommit observer still saw our reservation.
                # Resolve a lost reply by durable state before DB unlock.
                if admitted and db.get_job_status(jid) == 'rejected':
                    committed_job_drain(org, task_id)
        finally:
            db._lock.release()
    finally:
        gate.release()


def start_job_drain(owner: Any) -> None:
    """Postcommit original registration delivery; never signal saved PIDs."""
    if not owner.jobs:
        return
    org = owner.org
    loop = org.orchestrator._main_loop
    _require(loop is not None and loop.is_running(), 'job_wait_native_owner_unavailable')

    async def drain() -> None:
        from runtime.daemon.jobs_runner import _RUNNER_TASKS, terminate_jobs_for_task
        from runtime.infrastructure.async_work import joined_thread
        first_error = None
        # Settle unstarted submissions before waiting on any native owner.
        for jid, saved in sorted(owner.jobs.items(), key=lambda pair: pair[1]['registration'] is not None):
            try:
                if not saved['valid'] or saved['record'] is None:
                    continue
                record = org.db.get_job(jid)
                if record is None or record.status.value in TERMINAL:
                    continue
                if record.status.value == 'pending':
                    await joined_thread(retire_pending_job, org, saved['task_id'], jid, captured=saved)
                    continue
                registration = saved['registration']
                if registration is None:
                    continue  # A later registration is not the captured owner.
                # A committed run can still be awaiting its real Process. The
                # exact original task, never an absent PID, owns that boundary.
                while (_RUNNER_TASKS.get((org.db, jid)) is registration
                        and registration.process is None and not registration.task.done()):
                    await asyncio.sleep(0.01)
                if _RUNNER_TASKS.get((org.db, jid)) is registration and registration.process is not None:
                    await terminate_jobs_for_task(record.task_id, db=org.db, org_slug=org.slug,
                        inflight_to_task={jid: record.task_id})
                if not registration.task.done():
                    await asyncio.shield(registration.task)
                current = org.db.get_job(jid)
                if current is not None and current.status.value == 'pending':
                    await joined_thread(retire_pending_job, org, saved['task_id'], jid, captured=saved)
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            with org.db._lock:
                owner.unknown = True
        await joined_thread(owner._drain)
        for task_id in {item['task_id'] for item in owner.jobs.values()}:
            await joined_thread(cancel_recheck, org, task_id)
        if first_error is not None:
            raise first_error
    future = asyncio.run_coroutine_threadsafe(drain(), loop)
    owner.job_drain_future = future


def terminal_job_drain(dispatcher: Any, invocation: Any) -> None:
    """A real final native owner requests its original leftover job drain."""
    if getattr(invocation, 'sequential_terminal_jobs_requested', False):
        return
    org = dispatcher.org
    with dispatcher._reader() as conn:
        task = org.db.get_task(invocation.task.id)
        if (task is None or task.status.value not in ('completed', 'failed')
                or (task.assigned_agent, task.current_session_id) != (invocation.agent, invocation.session_id)):
            return
        control = invocation.store.row_uncommitted(invocation.store.root_uncommitted(task.id)['id'])
        journals = {} if control is None else {entry['id']: entry for entry in control['journal']['entries']}
        jobs, unknown = capture_jobs(org, conn, {task.id: {}}, journals, _ReadBudget())
        if unknown or not jobs:
            return  # Preserve the actual unresolved owner; never use a row-only backstop.
    invocation.sequential_terminal_jobs_requested = True

    async def drain() -> None:
        from runtime.daemon.jobs_runner import _RUNNER_TASKS, terminate_jobs_for_task
        from runtime.daemon.routes.jobs import cancel_pending_visit_job
        from runtime.infrastructure.async_work import joined_thread
        with org._runner_lifetime() as admitted:
            if not admitted:
                return
            for jid, saved in jobs.items():
                original = saved['registration']
                if original is None:
                    await joined_thread(cancel_pending_visit_job, org, saved)
                    continue
                while (_RUNNER_TASKS.get((org.db, jid)) is original and original.process is None
                        and not original.task.done()):
                    await asyncio.sleep(0.01)
                if _RUNNER_TASKS.get((org.db, jid)) is original and original.process is not None:
                    await terminate_jobs_for_task(task.id, db=org.db, org_slug=org.slug,
                        inflight_to_task={jid: task.id})
                if not original.task.done():
                    await asyncio.shield(original.task)
                current = org.db.get_job(jid)
                if current is not None and current.status.value == 'pending':
                    await joined_thread(cancel_pending_visit_job, org, saved)
    future = asyncio.run_coroutine_threadsafe(drain(), org.orchestrator._main_loop)
    retained = getattr(org, '_sequential_job_wakes', None)
    if retained is None:
        retained = org._sequential_job_wakes = set()
    retained.add(future)
    def finished(done: Any) -> None:
        retained.discard(done)
        if not done.cancelled():
            done.exception()
    future.add_done_callback(finished)


def _observe_job_drain(org: Any, task_id: str) -> str | None:
    from runtime.workflows.recovery import classify_task
    if classify_task(org.db, task_id, org_slug=org.slug).kind != 'seq_visit':
        return
    dispatcher = org.workflow_sequential_dispatch
    with dispatcher._reader() as conn:
        run, visit, _ = dispatcher._entry(conn, task_id)
        # Held/terminal receipts are deliberately quiet no-op wakes.
        if (run.get('engine_version', 1) != 2 or run['state'] != 'running'
                or run['progress'] != 'cancelling' or visit['state'] != 'running'):
            return
    from runtime.workflows.sequential_cancel_clock import observe_confirmation
    # Observe this job's own member even if it is beyond the current source page.
    observe_confirmation(dispatcher, run['id'], settlement=True)
    return run['source_task_id']


def committed_job_drain(org: Any, task_id: str) -> None:
    """Observe under the original DB lock. Never undo a committed job on loss."""
    try:
        _observe_job_drain(org, task_id)
    except Exception:
        import logging
        logging.getLogger(__name__).warning('Job drain observation unavailable for %s', task_id)


def cancel_recheck(org: Any, task_id: str) -> None:
    from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
    source = _observe_job_drain(org, task_id)
    if source is not None:
        drain_source_cancellations(org, source, settlement=True)


def job_terminal(org: Any, job_id: str) -> None:
    """Deliver a cancellation recheck outside the terminal writer and event loop."""
    from runtime.workflows.recovery import classify_task
    record = org.db.get_job(job_id)
    if record is None or record.status.value not in TERMINAL or classify_task(
            org.db, record.task_id, org_slug=org.slug).kind != 'seq_visit':
        return
    _schedule_job_recheck(org, record.task_id)


def _retire_original(owner: Any, original: Any) -> bool:
    """Only a released registration handed off by its own done callback."""
    from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RUNNER_TASKS
    org = owner.org
    with original.db._lock:
        with _REGISTRATION_LOCK:
            pending = getattr(original.db, '_cancelled_job_retirements', {})
            if (org.db is not original.db or original.cancel_owner is not owner
                    or owner.jobs[original.job_id]['registration'] is not original
                    or not original.released or pending.get(original) is not owner
                    or _RUNNER_TASKS.get(original.key) is not original):
                return False
            del pending[original]
            del _RUNNER_TASKS[original.key]
            original.cancel_owner = None
        committed_job_drain(org, original.task_id)
    # A concurrent Stop handoff may already have checked the still
    # registered job. Do not dispose the root under either lock.
    owner._drain()
    return True


def retire_cancelled_job(owner: Any, original: Any) -> None:
    _schedule_job_recheck(owner.org, original.task_id, retire=lambda: _retire_original(owner, original))


def _schedule_job_recheck(org: Any, task_id: str, *, retire: Any = None) -> None:
    db = org.db

    async def deliver() -> None:
        from runtime.infrastructure.async_work import joined_thread
        with org._runner_lifetime() as admitted:
            if admitted and org.db is db:
                if retire is not None and not await joined_thread(retire):
                    return
                await joined_thread(cancel_recheck, org, task_id)
    loop = org.orchestrator._main_loop
    if loop is None or not loop.is_running():
        return
    retained = getattr(org, '_sequential_job_wakes', None)
    if retained is None:
        retained = org._sequential_job_wakes = set()
    future = asyncio.run_coroutine_threadsafe(deliver(), loop)
    retained.add(future)
    def finished(done: Any) -> None:
        retained.discard(done)
        # Consume the actual exception; the durable sequential sweep retains
        # unresolved closure and supplies its existing bounded diagnostics.
        if not done.cancelled():
            done.exception()
    future.add_done_callback(finished)


def continuation_failure(invocation: Any, *, cleanup: Any, failed: bool, prepare_frame: bool) -> bool:
    """Only the original prepare/outer frame may retire a no-launch attempt."""
    dispatcher = invocation.workflow_dispatcher
    if getattr(invocation, 'sequential_failure_settled', False):
        return True
    context = invocation.sequential_job_wait
    with dispatcher._reader() as conn:
        run, visit, compiled = dispatcher._entry(conn, invocation.task.id)
        # A genuinely launched non-success end still uses its original final
        # terminal/outer owner. A consumed wait can never be unconsumed.
        if invocation.admitted:
            from runtime.workflows.sequential_dispatch import _evidence
            if not failed and cleanup is not None and cleanup.kind == 'safe' and _evidence(conn, run['id'], visit['id'], 'terminal'):
                return False
        body = dict(format='workflow-sequential-job-continuation-failure@1',
            **_pins(run, visit, context['origin_session_id']), wait_result_id=context['wait_result_id'],
            invocation_id=invocation.identity, prospective_session_id=invocation.session_id,
            native_fingerprint_digest=_digest(context['native_fingerprint']), closed_id=context['closed_id'],
            closed_digest=context['closed_digest'])
        unconsumed = _receipt(conn, invocation.task.id, RESUMED, context['wait_result_id']) is None
    reservation = invocation.move_reservation
    p0 = not invocation.reserve_entered and not invocation.journal_entered and reservation is None and prepare_frame
    p1 = (invocation.prepare_complete and reservation is not None and not reservation.cleanup_failed
        and not reservation.possible_launch and not reservation.repository_obligations
        and cleanup is not None and cleanup.kind == 'safe' and not cleanup.processes)
    positive = (unconsumed and not invocation.admitted and not invocation.launch_observed
        and not invocation.unsettled and not invocation.preparation_effects_entered and (p0 or p1))
    with invocation.store.writer(invocation.task.id):
        intent_id = _append(invocation.store.db._conn, FAILURE + '_intent', body)
    if not positive:
        invocation.sequential_failure_retained = True
        if reservation is not None:
            reservation.failed_cleanup()
        with invocation.store.writer(invocation.task.id) as (root, control):
            control = control or invocation.store.ensure_uncommitted(root['id'])
            entries = control['journal']['entries']
            entry = next((item for item in entries if item['id'] == invocation.identity), None)
            if entry is None:
                from runtime.orchestrator.task_pause import fingerprint
                entry = dict(id=invocation.identity, org=run['org_slug'], root_task_id=root['id'],
                    task_id=invocation.task.id, agent=invocation.agent, session_id=invocation.session_id,
                    owner='sequential', owner_identity={}, fingerprint=fingerprint(invocation.task),
                    generation=control['generation'], phase='unknown', retry={}, context={},
                    started_at=None, captured_generation=None)
                entries.append(entry)
            entry['phase'] = 'unknown'
            entry['context']['execution_unknown'] = True
            entry['started_at'] = entry['captured_generation'] = None
            invocation.store.save_journal_uncommitted(control)
            _append(invocation.store.db._conn, FAILURE + '_unsettled', dict(body,
                intent_id=intent_id, intent_digest=_digest(body), native_closed=False, reservation_released=False))
        invocation.store.register_live(invocation)
        invocation.sequential_failure_settled = True
        return True
    if p1:
        close = invocation.close(cleanup=cleanup)
        _require(close['removed'] is True, 'job_wait_continuation_unsettled')
        with invocation.store.db._lock:
            owned = invocation.orch._team_moves._reservations.get(invocation.identity) is reservation
            invocation.orch._team_moves.release_task(invocation, failed=False)
            _require(owned and not reservation.owner_live and not reservation.cleanup_failed
                and not reservation.possible_launch and not invocation.unsettled
                and invocation.orch._team_moves._reservations.get(invocation.identity) is None,
                'job_wait_continuation_unsettled')
    with invocation.store.writer(invocation.task.id):
        _append(invocation.store.db._conn, FAILURE + '_closed', dict(body,
            intent_id=intent_id, intent_digest=_digest(body), native_closed=True, reservation_released=True,
            boundary='before_reservation' if p0 else 'before_preparation_effects'))
    invocation.sequential_failure_settled = invocation.sequential_failure_closed = True
    invocation.store.remove_live(invocation)
    dispatcher._launch_failure_owners.pop(invocation.task.id, None)
    if run['state'] == 'running' and run['progress'] != 'cancelling':
        capture = dispatcher._capture_authority(invocation.task.id)

        async def hold() -> None:
            async with dispatcher.org.workflow_authority._async_writer_lock, dispatcher.org.teams_lock, dispatcher.org.db_lock:
                with dispatcher.org.workflow_authority.admission_writer(capture) as conn:
                    current, current_visit, compiled = dispatcher._entry(conn, invocation.task.id)
                    if current['state'] == 'running' and current['progress'] != 'cancelling':
                        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                        hold_and_wake_uncommitted(conn, dispatcher.org.db, org_slug=dispatcher.org.slug,
                            run_id=current['id'], visit_id=current_visit['id'], expected_cas=current['cas'], compiled=compiled,
                            authority=dispatcher.org.workflow_authority, capture=capture)
        dispatcher._on_loop(hold())
    else:
        from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
        drain_source_cancellations(dispatcher.org, run['source_task_id'], settlement=True)
    return True


def outer_wait(dispatcher: Any, invocation: Any, *, failed: bool, cleanup: Any,
               native_entry: dict | None, close_disposition: dict | None,
               release_disposition: dict | None) -> bool:
    identity = getattr(invocation, 'sequential_job_wait_result', None)
    if identity is None:
        return False
    capture = getattr(invocation, 'native_terminal_capture', None)
    running, request = getattr(invocation, 'coding_running', None), getattr(invocation, 'coding_request', None)
    safe = (not failed and cleanup is not None and cleanup.kind == 'safe' and not cleanup.processes
        and not invocation.unsettled and native_entry is not None and native_entry['phase'] == 'result_processing'
        and not native_entry['context'].get('execution_unknown')
        and close_disposition is not None and close_disposition['removed'] is True
        and release_disposition is not None and release_disposition['removed'] is True
        and release_disposition['owner_id'] == invocation.identity and not release_disposition['owner_live']
        and not release_disposition['cleanup_failed'] and release_disposition['quiescent']
        and dispatcher.org.sessions.get_active(invocation.task.id, invocation.agent) is None
        and type(capture) is dict and capture['cleanup_error'] is None and capture['attempt'] == 0
        and running is not None and request is not None and capture['receipt'] is not None)
    if not safe:
        return True  # The original native obligation remains unresolved.
    receipt = capture['receipt']
    if (receipt['backend'] != running.backend or receipt['backend'] not in ('linux-systemd-cgroup-v2', 'macos-process-group')
            or receipt['terminal_reason'] not in ('success', 'cancelled') or receipt['quiescent'] is not True
            or receipt['survivors'] or receipt['cleanup_status'] not in ('clean', 'term', 'kill')):
        return True
    from runtime.workflows.sequential_cancel_clock import observe_confirmation, prepare_clock
    prepare_clock()
    # The closed wait can be the last proof. Observe this member under
    # the same lock even when the next source page will not include it.
    with dispatcher.org.db._lock:
        with dispatcher._writer() as conn:
            run, visit, _ = dispatcher._entry(conn, invocation.task.id)
            row = _row(conn, visit, invocation.session_id)
            _require(row is not None and row['id'] == identity and accepted_wait(conn, run, visit, row) is not None
                and (native_entry['id'], native_entry['task_id'], native_entry['agent'], native_entry['session_id'], native_entry['owner'])
                    == (invocation.identity, invocation.task.id, invocation.agent, invocation.session_id, 'sequential')
                and running.request_id == request.logical_id, 'job_wait_native_owner_conflict')
            closed = dict(format='workflow-sequential-job-wait-closed@1', **_pins(run, visit, invocation.session_id),
                wait_result_id=identity, result_digest=_digest(row), invocation_id=invocation.identity,
                request=capture['request'], receipt=receipt,
                handle_digest=_digest(dict(token=running.token, request_id=running.request_id, backend=running.backend)),
                positive=True, tracker_clear=True, native_phase=native_entry['phase'], close_removed=True,
                release_removed=True, execution_unknown=False)
            record_id = getattr(invocation, 'sequential_host_record_id', None)
            if record_id is not None:
                from runtime.workflows.sequential_cancel_teardown import expected_attempt
                closed['host_attempt'] = expected_attempt(record_id, invocation.refusal_attempt_id, closed)
            _, inserted = _append_with_status(conn, CLOSED, closed)
            if inserted and record_id is not None:
                # The wait bypassed terminal_proof. Preserve its own host
                # dependency in the same commit, before any fence can observe it.
                from runtime.workflows.sequential_cancel_teardown import expect_finish
                expect_finish(conn, run, visit, record_id, invocation.refusal_attempt_id, closed)
            if run['state'] == 'running' and run['progress'] == 'executing' and visit['state'] == 'running':
                conn.execute("UPDATE tasks SET block_kind='blocked_on_job',blocked_on_job_ids=?,executor_pid=NULL "
                    "WHERE id=? AND status='in_progress' AND current_session_id=? AND cancelled_at IS NULL",
                    (row['waiting_on_job_ids'], invocation.task.id, invocation.session_id)).close()
        if run['state'] == 'running' and run['progress'] == 'cancelling':
            observe_confirmation(dispatcher, run['id'], settlement=True)
    if run['state'] == 'running' and run['progress'] == 'cancelling':
        from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
        drain_source_cancellations(dispatcher.org, run['source_task_id'], settlement=True)
    elif run['state'] == 'running' and run['progress'] == 'executing':
        notify(dispatcher, invocation.task.id, dispatcher.org.orchestrator._queue)
    return True


def allocation_pins(dispatcher: Any, task_id: str, agent: str, sid: str) -> dict | None:
    """Prove a live allocation owner without changing ordinary admission order."""
    from runtime.workflows.sequential_dispatch import _cancelled

    try:
        with dispatcher._reader() as conn:
            run, visit, _ = dispatcher._entry(conn, task_id)
            task = dispatcher.org.db.get_task(task_id)
            if (run.get('engine_version', 1) != 2 or visit.get('engine_version', 1) != 2
                    or run['state'] != 'running' or run['progress'] != 'executing'
                    or run['active_visit_id'] != visit['id'] or visit['state'] != 'running'
                    or visit['selected'] != 1 or visit['result_id'] is not None
                    or (visit['principal'], visit['session_id']) != (agent, sid)
                    or task is None or task.status.value != 'in_progress' or task.block_kind is not None
                    or task.cancelled_at is not None or task.completed_at is not None
                    or (task.assigned_agent, task.current_session_id) != (agent, sid)
                    or _cancelled(conn, run, visit)):
                return None
            store = getattr(dispatcher.org.db, '_task_pause_store', None)
            live = [] if store is None else [inv for _, inv in store.live_for_task(task_id)
                if inv.owner == 'sequential' and inv.workflow_dispatcher is dispatcher
                and inv.agent == agent and inv.session_id == sid and inv.admitted]
            if (len(live) != 1 or dispatcher.org.sessions.get_active(task_id, agent) != sid
                    or dispatcher.org.sessions.is_recovery_session(task_id, agent, sid)
                    or conn.execute('SELECT 1 FROM task_results WHERE task_id=? AND agent=? '
                        'AND session_id=? LIMIT 1', (task_id, agent, sid)).fetchone() is not None):
                return None
            return dict(org=run['org_slug'], engine=2, run_id=run['id'], visit_id=visit['id'],
                task_id=task_id, principal=agent, assignment_id=visit['assignment_id'],
                assignment_generation=visit['assignment_generation'], origin_session_id=sid)
    except (ValueError, TypeError, KeyError, sqlite3.Error):
        return None


def deferred_delivery(org: Any, record: Any, entry: dict | None) -> bool:
    """Reoffer only the exact originally admitted job; ended SIDs confer no new work."""
    from runtime.workflows.recovery import classify_task
    from runtime.workflows.sequential_dispatch import _cancelled
    kind = classify_task(org.db, record.task_id, org_slug=org.slug).kind
    if kind == 'legacy':
        return True
    if kind != 'seq_visit' or entry is None:
        return False
    try:
        proof = entry['context']['job_submission']
        audit = org.db._conn.execute('SELECT payload FROM audit_log WHERE id=?', (proof['audit_id'],)).fetchone()
        if audit is None:
            return False
        pins = json.loads(audit[0]).get('visit_admission')
        dispatcher = org.workflow_sequential_dispatch
        with dispatcher._reader() as conn:
            run, visit, _ = dispatcher._entry(conn, record.task_id)
            task = org.db.get_task(record.task_id)
            expected = dict(org=org.slug, engine=2, run_id=run['id'], visit_id=visit['id'],
                task_id=record.task_id, principal=record.agent_name, assignment_id=visit['assignment_id'],
                assignment_generation=visit['assignment_generation'], origin_session_id=entry['session_id'])
            return (pins == expected and run.get('engine_version', 1) == 2
                and run['state'] == 'running' and run['progress'] == 'executing'
                and run['active_visit_id'] == visit['id'] and visit['state'] == 'running'
                and visit['selected'] == 1 and visit['result_id'] is None and task is not None
                and task.status.value == 'in_progress' and task.cancelled_at is None
                and task.assigned_agent == record.agent_name and not _cancelled(conn, run, visit))
    except (ValueError, TypeError, KeyError, sqlite3.Error):
        return False
