"""Original-current author reservations and proof-bound same-operation consumption."""
from __future__ import annotations

from runtime.org_secrets.content import admit, workflow_content

import asyncio
import base64
import json
import sqlite3
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, StrictBool, StrictInt, ValidationError

from runtime.infrastructure.workflow_schema import (
    _DRAFT_MUTABLE, _handoff_record, _records, _stored_json,
    require_author_handoff_schema, validate_workflow_schema,
)
from runtime.models import TaskRecord
from runtime.workflows.activation import ClosedRecord, Token, WorkflowActivationError, _id
from runtime.workflows.artifacts import (
    document_from_handoff, document_from_submission, document_review_brief, document_review_scope,
    artifact_review_scope, artifact_review_brief, context_contract, review_family,
)
from runtime.workflows.draft_dispatch import canonical_bytes, digest
from runtime.workflows.templates import _review_contract


class AuthorHandoffGraph(ClosedRecord):
    submission_id: Token
    round_id: Token
    request_ids: list[Token] = Field(min_length=1, max_length=3)
    reviewer_task_ids: list[Token] = Field(max_length=3)


def _record(conn: sqlite3.Connection, table: str, identity: str) -> dict:
    rows = _records(conn, f'SELECT * FROM {table} WHERE id=?', (identity,))
    if len(rows) != 1:
        raise WorkflowActivationError('workflow_author_handoff_storage_corrupt')
    return rows[0]


def _hex(record: dict) -> dict:
    return {k: v.hex() if isinstance(v, bytes) else v for k, v in record.items()}


def _insert(conn: sqlite3.Connection, table: str, record: dict) -> None:
    conn.execute(f"INSERT INTO {table} ({','.join(record)}) VALUES ({','.join('?' for _ in record)})",
                 tuple(record.values()))


def _source_result(conn: sqlite3.Connection, intent: dict) -> dict | None:
    """Authenticate the original INTEGER callback and committed terminal, never PID absence."""
    if intent['state'] != 'completed' or type(intent['final_result_id']) is not int:
        return None
    rows = _records(conn, 'SELECT * FROM task_results WHERE id=?', (intent['final_result_id'],))
    if len(rows) != 1:
        return None
    result = rows[0]
    if (result['task_id'] != intent['task_id'] or result['agent'] != intent['assigned_principal']
            or result['session_id'] != intent['session_id'] or result['status'] != 'completed'):
        return None
    callback = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind='callback_recorded'",
                        (intent['id'],))
    terminal = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind IN ('completed','host_reconciled') ORDER BY event_seq",
                        (intent['id'],))
    if len(callback) != 1 or not terminal:
        return None
    accepted = _stored_json(callback[0]['event_bytes'], callback[0]['event_digest'],
                            code='workflow_author_handoff_storage_corrupt')['result']
    last = _stored_json(terminal[-1]['event_bytes'], terminal[-1]['event_digest'],
                        code='workflow_author_handoff_storage_corrupt')
    task = _record(conn, 'tasks', intent['task_id'])
    if (callback[0]['result_id'] != result['id'] or callback[0]['callback_accepted'] != 1
            or canonical_bytes(accepted['record']) != canonical_bytes(result) or type(accepted['id']) is not int or accepted['id'] != result['id']
            or accepted['digest'] != digest(canonical_bytes(result))
            or last['after']['state'] != 'completed' or last['after']['final_result_id'] != result['id']
            or canonical_bytes(last['terminal_evidence']) != canonical_bytes({'host_quiescent': True})
            or last['result'] != accepted or task['status'] != 'completed'
            or intent['cancellation_requested'] or task['cancelled_at'] is not None
            or task['current_session_id'] != intent['session_id'] or task['assigned_agent'] != intent['assigned_principal']):
        return None
    return result


def _reviewed_source_result(conn: sqlite3.Connection, row: dict, intent: dict) -> dict:
    """Authenticate the retained successful source; never reinterpret it as current validity."""
    from runtime.workflows.review_dispatch import _same_value
    code = 'workflow_author_handoff_storage_corrupt'
    links = _records(conn, 'SELECT * FROM workflow_submission_result_links WHERE submission_id=?', (row['submission_id'],))
    if len(links) != 1 or type(links[0]['task_result_id']) is not int or links[0]['task_result_id'] <= 0:
        raise ValueError(code)
    link = links[0]
    result = _record(conn, 'task_results', link['task_result_id'])
    callbacks = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind='callback_recorded'",
                         (intent['id'],))
    terminals = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind IN ('completed','host_reconciled')",
                         (intent['id'],))
    if (len(callbacks) != 1 or result['status'] != 'completed'
            or result['task_id'] != row['source_task_id'] or result['agent'] != row['principal']
            or result['session_id'] != row['source_session_id'] or intent['final_result_id'] != result['id']
            or link['source_task_id'] != result['task_id'] or link['source_session_id'] != result['session_id']
            or not _same_value(_stored_json(link['result_bytes'], link['result_digest'], code=code), result)):
        raise ValueError(code)
    callback = _stored_json(callbacks[0]['event_bytes'], callbacks[0]['event_digest'], code=code)
    accepted = callback['result']
    if (type(accepted) is not dict or set(accepted) != {'id', 'digest', 'record', 'accepted', 'disposition'}
            or type(accepted['accepted']) is not int or accepted['accepted'] != 1
            or accepted['disposition'] not in ('accepted', 'pending_host_acknowledgment')
            or not _same_value(accepted['id'], result['id'])
            or not _same_value(accepted['record'], result)
            or accepted['digest'] != digest(canonical_bytes(result))
            or type(callbacks[0]['callback_accepted']) is not int or callbacks[0]['callback_accepted'] != 1
            or not _same_value(callbacks[0]['result_id'], result['id'])):
        raise ValueError(code)
    witnessed = False
    for terminal in terminals:
        body = _stored_json(terminal['event_bytes'], terminal['event_digest'], code=code)
        if (body['after']['state'] == 'completed' and _same_value(body['after']['final_result_id'], result['id'])
                and _same_value(body['terminal_evidence'], {'host_quiescent': True})
                and _same_value(body['result'], accepted)):
            witnessed = True
    if not witnessed:
        raise ValueError(code)
    return result


def review_scope(*, row: dict, proof: dict, context: dict, contract: dict, role: str,
                 request_id: str, round_id: str, binding: dict, generation: int = 1) -> dict:
    if row['revision'] == 2:
        from runtime.workflows.revisions import revision_review_scope
        return revision_review_scope(row=row, proof=proof, context=context, contract=contract, role=role,
            request_id=request_id, round_id=round_id, binding=binding, generation=generation)
    serializer = artifact_review_scope if contract['format'] == 'workflow-artifact-contract@4' else document_review_scope
    return serializer(row=row, proof=proof, context=context, contract=contract,
                                 role=role, request_id=request_id, round_id=round_id, binding=binding)


def subject_proof(conn: sqlite3.Connection, row: dict) -> dict:
    if row['revision'] == 2:
        from runtime.workflows.revisions import validate_revision_record
        operation = _record(conn, 'workflow_document_revision_operations', row['id'])
        return validate_revision_record(conn, operation, expected_org_slug=row['org_slug'])
    return _handoff_record(conn, row, expected_org_slug=row['org_slug'])


def history_successor(conn: sqlite3.Connection, instance_id: str, *, fulfilled: bool = False) -> bool:
    from runtime.workflows.revisions import successor_for_history
    row = successor_for_history(conn, instance_id)
    if row is None:
        return False
    if not fulfilled:
        return True
    return conn.execute('SELECT 1 FROM workflow_submission_result_links l JOIN workflow_submissions s ON s.id=l.submission_id WHERE s.instance_id=? AND s.revision=2', (instance_id,)).fetchone() is not None


def validate_handoff_graph(conn: sqlite3.Connection, row: dict, proof: dict) -> dict | None:
    try:
        return _validate_handoff_graph(conn, row, proof)
    except (KeyError, TypeError, AttributeError, ValueError, sqlite3.DatabaseError) as exc:
        raise ValueError('workflow_author_handoff_storage_corrupt') from exc


def _validate_handoff_graph(conn: sqlite3.Connection, row: dict, proof: dict) -> dict | None:
    """Closed graph oracle: all declared requests and all actual agent tasks in role order."""
    code = 'workflow_author_handoff_storage_corrupt'
    revision = row['revision']
    generation = 2 if revision == 2 else 1
    operations = _records(conn, 'SELECT * FROM workflow_submission_operations WHERE submission_id=?', (row['submission_id'],))
    rounds = _records(conn, 'SELECT * FROM workflow_rounds WHERE instance_id=? AND current_revision=?', (row['instance_id'], revision))
    if revision == 2 and not conn.execute('SELECT 1 FROM workflow_submission_result_links WHERE submission_id=?', (row['submission_id'],)).fetchone():
        if rounds:
            raise ValueError(code)
        return None
    if not operations:
        if rounds or conn.execute('SELECT 1 FROM workflow_submissions WHERE id=?', (row['submission_id'],)).fetchone():
            raise ValueError(code)
        return None
    if len(operations) != 1 or len(rounds) != 1:
        raise ValueError(code)
    intent = _record(conn, 'workflow_draft_dispatch_intents', row['intent_id'])
    # A saved review graph uses immutable linked source evidence. Current
    # source validity belongs to mutation/approved-use admission, not history.
    result = _reviewed_source_result(conn, row, intent)
    # Pure integrity projection only; keep full H/F5/receipt oracles in their callers.
    contributors = tuple(_records(conn, 'SELECT * FROM workflow_instance_contributors WHERE instance_id=?',
                                  (row['instance_id'],)))
    candidate = (document_from_submission(_record(conn, 'workflow_submissions', row['submission_id']),
        org_namespace=row['org_slug'], pins=proof['pins'], source_result_id=result['id'], contributors=contributors)
        if revision == 2 else document_from_handoff(row, proof, source_result_id=result['id'], contributors=contributors))
    submission = document_from_submission(_record(conn, 'workflow_submissions', row['submission_id']),
        org_namespace=operations[0]['org_slug'], pins=proof['pins'], source_result_id=result['id'],
        contributors=contributors)
    if candidate.review_key != submission.review_key:
        raise ValueError(code)
    round_ = rounds[0]
    if (round_['submission_id'] != row['submission_id'] or round_['state'] not in ('reviewing', 'closed')
            or round_['id'] != _id('workflow-round', row['instance_id'], revision, row['submission_id'])):
        raise ValueError(code)
    context = json.loads(_record(conn, 'workflow_contexts', intent['context_id'])['context_bytes'])
    contract = context_contract(context)
    bindings = context['binding']['bindings']
    requests = _records(conn, 'SELECT * FROM workflow_review_requests WHERE round_id=?', (round_['id'],))
    expected = []
    tasks = []
    if len(requests) != len(contract['reviewer_roles']):
        raise ValueError(code)
    for role in contract['reviewer_roles']:
        principal = bindings[role]['principal']
        selected = [q for q in requests if q['principal'] == principal and q['assignment_generation'] == generation]
        if len(selected) != 1:
            raise ValueError(code)
        q = selected[0]
        scope = review_scope(row=row, proof=proof, context=context, contract=contract, role=role,
                             request_id=q['id'], round_id=round_['id'], binding=bindings[role], generation=generation)
        if (q['id'] != _id('workflow-request', round_['id'], role, principal, generation)
                or q['status'] not in ('pending', 'approved', 'changes_requested') or q['supersedes_request_id'] is not None
                or canonical_bytes(scope) != q['request_scope_bytes']
                or digest(q['request_scope_bytes']) != q['request_scope_digest']):
            raise ValueError(code)
        expected.append(q['id'])
        bridges = _records(conn, 'SELECT * FROM workflow_request_task_bridges WHERE request_id=?', (q['id'],))
        dispatch = _records(conn, 'SELECT * FROM workflow_dispatch_operations WHERE request_id=?', (q['id'],))
        if contract['role_kinds'][role] == 'human':
            if bridges or dispatch:
                raise ValueError(code)
            from runtime.workflows.review_receipts import validate_human_receipt
            validate_human_receipt(conn, q, scope, proof)
            continue
        if len(bridges) != 1 or len(dispatch) != 1:
            raise ValueError(code)
        bridge, op = bridges[0], dispatch[0]
        task = _record(conn, 'tasks', bridge['task_id'])
        outbox = _records(conn, 'SELECT * FROM workflow_dispatch_outbox WHERE request_id=?', (q['id'],))
        brief = review_brief(scope, row['candidate_bytes'])
        if (len(outbox) != 1 or outbox[0]['operation_id'] != op['id'] or bridge['operation_id'] != op['id']
                or op['id'] != _id('workflow-dispatch', q['id'], generation) or op['operation_key'] != q['id']
                or outbox[0]['id'] != _id('workflow-outbox', op['id'])
                or outbox[0]['effect_key'] != 'workflow-review:' + q['id']
                or outbox[0]['host_execution_key'] != 'workflow-review-host:' + op['id']
                or outbox[0]['recovery_owner'] != 'workflow_recovery' or outbox[0]['artifact_revision'] != revision
                or any(outbox[0][k] != intent[k] for k in ('authority_namespace', 'authority_generation', 'authority_digest'))
                or bridge['instance_id'] != row['instance_id'] or bridge['assigned_principal'] != principal
                or bridge['assignment_generation'] != generation or task['assigned_agent'] != principal
                or task['team'] != bindings[role]['team'] or op['org_slug'] != row['org_slug']
                or task['brief'] != brief or task['task_type'] != 'subtask'
                or task['active_chain'] is not None or task['active_fanout'] is not None
                or task['parent_task_id'] is not None
                or (task['current_session_id'] != bridge['session_id']
                    and not (outbox[0]['state'] in ('claimed', 'cancelled', 'uncertain')
                             and not outbox[0]['host_launch_started']
                             and bridge['session_id'] is None))
                or op['principal'] != principal or op['instance_id'] != row['instance_id']
                or op['round_id'] != round_['id'] or op['request_digest'] != q['request_scope_digest']):
            raise ValueError(code)
        tasks.append(task['id'])
        from runtime.workflows.review_receipts import validate_agent_receipt
        validate_agent_receipt(conn, q, scope)
    if len(tasks) > 3 or len(set(tasks)) != len(tasks) or len(set(expected)) != len(expected):
        raise ValueError(code)
    events = _records(conn, "SELECT * FROM workflow_events WHERE instance_id=? AND revision=? AND event_kind='submitted'",
                      (row['instance_id'], revision))
    links = _records(conn, 'SELECT * FROM workflow_submission_result_links WHERE submission_id=?', (row['submission_id'],))
    if len(events) != 1 or len(links) != 1 or links[0]['task_result_id'] != intent['final_result_id']:
        raise ValueError(code)
    event = json.loads(events[0]['event_bytes'])
    graph = dict(submission_id=row['submission_id'], round_id=round_['id'], request_ids=expected, reviewer_task_ids=tasks)
    if event != dict(event_kind='submitted', instance_id=row['instance_id'], revision=revision,
                     submission_digest=row['candidate_digest'], **graph):
        raise ValueError(code)
    contributor = dict(principal=row['principal'], source_task_id=row['source_task_id'],
                       source_session_id=row['source_session_id'], source_result_id=str(intent['final_result_id']),
                       contribution_kind='author')
    for table, key in (('workflow_submission_contributors', 'submission_id'),
                       ('workflow_instance_contributors', 'instance_id')):
        identity = row['submission_id'] if key == 'submission_id' else row['instance_id']
        records = _records(conn, f'SELECT * FROM {table} WHERE {key}=? AND contribution_kind=?',
                           (identity, 'author'))
        if key == 'instance_id' and history_successor(conn, row['instance_id']):
            from runtime.workflows.revisions import validate_author_history
            validate_author_history(conn, row['instance_id'], records)
            records = [r for r in records if r['source_task_id'] == row['source_task_id']]
        if records != [{key: identity, **contributor}]:
            raise ValueError(code)
    from runtime.workflows.review_join import validate_collection
    validate_collection(conn, row, proof, graph)
    return graph


def review_brief(scope: dict, candidate: bytes) -> str:
    if review_family(scope) == 3:
        return ('Workflow revision review. Independently assess the pinned r2 and only your selected inputs. '
            'Stage workflow-review-stage-command@3 under one stable key before your genuine final callback. '
            'No task, callback or stage is a signature; no delegation/coding/merge grant follows.\n\n'
            + canonical_bytes(dict(scope=scope, submission_bytes_base64=base64.b64encode(candidate).decode('ascii'))).decode())
    return artifact_review_brief(scope, candidate) if review_family(scope) == 2 else document_review_brief(scope, candidate)
