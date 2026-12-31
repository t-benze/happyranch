"""Attach a conservative deadline to an authenticated pre-clock cancellation."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3

from runtime.workflows.sequential_cancel_clock import _CONFLICT, _INTENT, _digest, _insert
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require


def _utc(stamp: str | None) -> int | None:
    # No boot clock was recorded. An undated intent is due immediately.
    if stamp:
        try:
            value = datetime.fromisoformat(stamp)
            if value.tzinfo is not None and value.isoformat() == stamp:
                delta = value - datetime(1970, 1, 1, tzinfo=timezone.utc)
                return max(0, (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds)
        except (ValueError, OverflowError):
            pass
    return None


def _manager(conn: sqlite3.Connection, run: dict, event: str, body: dict, budget: _ReadBudget) -> tuple[str, int | None]:
    # Selected replay checks the request, reducer, actor and receipt. Rejoin
    # the exact integer result also when reading a previously attached clock.
    actor = body.get('actor')
    _require(type(actor) is dict and type(actor.get('result_id')) is int
             and 0 < actor['result_id'] < 2**63 and actor.get('task_id') == run['source_task_id']
             and actor.get('principal') == run['source_principal'], _CONFLICT)
    budget.reserve(4096)
    with closing(conn.execute(
            "SELECT CASE WHEN typeof(r.created_at)='text' AND length(CAST(r.created_at AS BLOB))<=128 "
            "THEN r.created_at END FROM main.workflow_seq_controls c JOIN main.task_results r "
            "ON r.id=c.actor_result_id AND r.task_id=c.actor_task_id AND r.agent=c.actor_principal "
            "AND r.session_id=c.actor_session_id WHERE c.run_id=? AND c.event_id=? AND c.action='cancel' "
            "AND c.actor_result_id=? AND c.actor_task_id=? AND c.actor_principal=? AND c.actor_session_id=? "
            "AND c.request_digest=? AND c.operation_key=? AND c.expected_cas=? AND c.new_visit_id IS NULL "
            "AND r.status='completed' LIMIT 2",
            (run['id'], event, actor['result_id'], run['source_task_id'], run['source_principal'],
             actor.get('session_id'), body.get('command_digest'), body['operation_key'], body['sequence'] - 2))) as rows:
        budget.candidate()
        row = rows.fetchone()
        _require(row is not None and row[0] is not None and rows.fetchone() is None, _CONFLICT)
    return _digest([actor, row[0]]), _utc(row[0])


def _native(conn: sqlite3.Connection, run: dict, visit: dict, body: dict, budget: _ReadBudget) -> tuple[str, int | None]:
    # The step overlay is authoritative even if a later cascade stamps
    # its carrier. An already terminal step requires the carrier overlay.
    origin = body.get('origin')
    _require(type(origin) is dict and origin.get('source_task_id') == run['source_task_id']
             and body.get('visit_id') == visit['id'], _CONFLICT)
    for task in (visit['task_id'], run['carrier_task_id']):
        # Measure the original UTF-8 copies before acquiring them. The old
        # serializer escapes non-ASCII, so its JSON can dwarf the native note.
        budget.reserve(1024)
        with closing(conn.execute(
                "SELECT t.status IN ('completed','failed','superseded'),t.status='cancelled',"
                "CASE WHEN typeof(t.cancelled_at)='text' AND length(CAST(t.cancelled_at AS BLOB))<=128 "
                "THEN t.cancelled_at END,a.id,"
                "CASE WHEN typeof(t.note)='text' THEN length(CAST(t.note AS BLOB)) END,"
                "CASE WHEN typeof(a.agent)='text' THEN length(CAST(a.agent AS BLOB)) END,"
                "CASE WHEN typeof(a.payload)='text' THEN length(CAST(a.payload AS BLOB)) END "
                "FROM main.tasks t LEFT JOIN main.audit_log a INDEXED BY idx_audit_log_task_id "
                "ON a.task_id=t.id AND a.action='task_cancelled' WHERE t.id=? LIMIT 2", (task,))) as rows:
            budget.candidate()
            row = rows.fetchone()
            _require(row is not None and rows.fetchone() is None, _CONFLICT)
        terminal, cancelled, stamp, key, note_bytes, actor_bytes, audit_bytes = row
        if task == visit['task_id'] and terminal and key is None:
            continue
        _require(cancelled and key and stamp is not None and all(
            type(n) is int and 0 < n <= 1048576 for n in (note_bytes, actor_bytes, audit_bytes)), _CONFLICT)
        budget.reserve(8 * (note_bytes + actor_bytes) + 24 * audit_bytes + 512)
        budget.candidate()
        with closing(conn.execute(
                "SELECT t.note,a.agent,a.payload FROM main.tasks t JOIN main.audit_log a ON a.task_id=t.id "
                "WHERE t.id=? AND a.id=? AND a.action='task_cancelled'", (task, key))) as rows:
            note, actor, raw = rows.fetchone()
        # Preserve the old serializer's spelling, field order and whitespace.
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            payload = None
        from runtime.workflows.coding_authority_history import _decoded
        _decoded(payload, budget)
        _require(type(payload) is dict and list(payload) == ['rationale', 'cascade']
                 and type(payload['cascade']) is bool and type(payload['rationale']) is str
                 and json.dumps(payload) == raw, _CONFLICT)
        # Both mixed writers set the task note and audit together. The actor
        # is advisory, but a conflicting copy cannot anchor a legacy clock.
        rationale = payload['rationale']
        _require(note == (f'cancelled by {actor}: {rationale}' if rationale else f'cancelled by {actor}'), _CONFLICT)
        if origin.get('kind') == 'source_terminal':
            _require(actor == run['source_principal'] and payload == dict(rationale='initiator_terminal', cascade=True),
                     _CONFLICT)
        return _digest([task, stamp, key, actor, raw]), _utc(stamp)
    raise AssertionError('unreachable carrier state')


def _capture(conn: sqlite3.Connection, run: dict, visit: dict, event: str, body: dict,
             budget: _ReadBudget, *, before: int | None) -> dict:
    from runtime.workflows.sequential_cancel_teardown import binding_at_fence
    from runtime.workflows.sequential_jobs import job_membership
    if body['kind'] == 'control':
        source, utc = _manager(conn, run, event, body, budget)
    else:
        source, utc = _native(conn, run, visit, body, budget)
    budget.reserve(8192 + 2 * len(_bytes(body)))
    return dict(version=2, event=event, body=_digest(body), source=source, utc_us=utc,
                owner=_digest([run['org_slug'], run['id'], visit['id'], visit['task_id'],
                               visit['assignment_id'], visit['principal'], visit['session_id']]),
                jobs=job_membership(conn, visit, budget),
                host=binding_at_fence(conn, run, visit, budget, before=before))


def attach(conn: sqlite3.Connection, run: dict, visit: dict, event: str, body: dict, budget: _ReadBudget) -> None:
    from runtime.workflows.sequential_run_validation import _validate_lifecycle
    _require(conn.in_transaction and run['progress'] == 'cancelling' and event == run['last_event_id']
             and run['active_visit_id'] == visit['id'] and visit['selected'] == 1, _CONFLICT)
    _validate_lifecycle(conn, org_slug=run['org_slug'], run_id=run['id'], scope='cancel',
                        evidence_ids=(), visit_id=None, event_id=None, budget=budget)
    value = _capture(conn, run, visit, event, body, budget, before=None)
    if body['kind'] == 'control':
        task = _engine_rows(conn, 'tasks', budget, 'id=?', (visit['task_id'],),
                            columns=('status', 'cancelled_at', 'completed_at'))[0]
        if task['status'] in ('pending', 'in_progress'):
            _require(task['completed_at'] is None and task['cancelled_at'] is None, _CONFLICT)
            stamp = datetime.now(timezone.utc).isoformat()
            with closing(conn.execute(
                    "UPDATE tasks SET status='cancelled',block_kind=NULL,cancelled_at=?,updated_at=? "
                    "WHERE id=? AND status=? AND assigned_agent=? AND current_session_id IS ?",
                    (stamp, stamp, visit['task_id'], task['status'], visit['principal'], visit['session_id']))) as changed:
                _require(changed.rowcount == 1, _CONFLICT)
            value['recovered_at'] = stamp
        else:
            _require(task['status'] in ('completed', 'failed', 'superseded', 'cancelled'), _CONFLICT)
    raw = _bytes(value)
    _require(len(raw) <= 1024, _CONFLICT)
    _insert(conn, visit, _INTENT, raw.decode())


def recovered(conn: sqlite3.Connection, run: dict, visit: dict, event: str, body: dict,
              receipt: tuple[int, str, bytes], budget: _ReadBudget) -> dict:
    ordinal, agent, raw = receipt
    value = _decode(raw, budget)
    _require(agent == visit['principal'] and type(value) is dict and value.get('version') == 2, _CONFLICT)
    expected = _capture(conn, run, visit, event, body, budget, before=ordinal)
    if 'recovered_at' in value:
        task = _engine_rows(conn, 'tasks', budget, 'id=?', (visit['task_id'],),
                            columns=('status', 'cancelled_at'))[0]
        _require(body['kind'] == 'control' and task['status'] == 'cancelled' and task['cancelled_at'], _CONFLICT)
        expected['recovered_at'] = task['cancelled_at']
    _require(raw == _bytes(expected), _CONFLICT)
    return dict(version=2, lower=dict(utc_us=expected['utc_us'], elapsed_us=0, boot=None),
                upper=None, legacy=ordinal, provenance=_digest(expected))
