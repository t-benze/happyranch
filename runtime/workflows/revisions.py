"""One explicit document r1 return, a new real author, and fresh r2 review.

Layout I owns revision admission. G owns the staged bytes. Neither admission
nor staging supplies a callback, result, human signature or execution proof.
"""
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
    _DRAFT_MUTABLE, _handoff_json, _handoff_record, _records, _stored_json,
    require_document_revision_schema, validate_workflow_schema,
)
from runtime.models import TaskRecord
from runtime.workflows.activation import AuthorityPin, ClosedRecord, SHA256, Token, WorkflowActivationError, _id
from runtime.workflows.artifacts import context_contract, review_family
from runtime.workflows.draft_dispatch import canonical_bytes, digest
from runtime.workflows.submissions import _hex, _record, validate_handoff_graph


CODE = 'workflow_document_revision_storage_corrupt'


class DocumentRevisionCommand(ClosedRecord):
    format: Literal['workflow-document-revision-command@1']
    operation_key: Token
    instance_id: Token
    activation_id: Token
    expected_revision: StrictInt = Field(ge=1, le=1)
    predecessor_submission_id: Token
    predecessor_submission_digest: SHA256
    predecessor_round_id: Token
    authority: AuthorityPin


class AuthorRevisionCommand(ClosedRecord):
    format: Literal['workflow-author-revision-command@1']
    operation_key: Token
    revision_operation_id: Token
    expected_revision: StrictInt = Field(ge=2, le=2)
    artifact_kind: Literal['document']
    submission_bytes_base64: str = Field(min_length=4, max_length=1398104)
    submission_digest: SHA256


def parse_revision(value: object, *, author: bool = False) -> dict:
    try:
        model = AuthorRevisionCommand if author else DocumentRevisionCommand
        parsed = model.model_validate(value).model_dump()
        if len(canonical_bytes(parsed)) > (2097152 if author else 1048576):
            raise ValueError('bounds')
        if author:
            content(parsed)
        return parsed
    except (ValidationError, ValueError, UnicodeError) as exc:
        raise WorkflowActivationError('workflow_document_revision_invalid_request') from exc


def content(command: dict) -> bytes:
    raw = base64.b64decode(command['submission_bytes_base64'], validate=True)
    raw.decode('utf8')
    if (not 1 <= len(raw) <= 1048576 or digest(raw) != command['submission_digest']
            or base64.b64encode(raw).decode('ascii') != command['submission_bytes_base64']):
        raise ValueError('workflow_document_revision_invalid_request')
    return raw


def exists(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_document_revision_operations'").fetchone() is not None


def successor_for_history(conn: sqlite3.Connection, instance_id: str) -> dict | None:
    """Conditional history selector; full I validation authenticates the whole successor.

    This does not recurse through the old graph or grant current effect authority.
    It checks the saved discriminator/identities before old oracles relax ONLY
    their mutable current-assignment/status assertion.
    """
    if not exists(conn):
        return None
    rows = _records(conn, 'SELECT * FROM workflow_document_revision_operations WHERE instance_id=?', (instance_id,))
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError(CODE)
    row = rows[0]
    body = _handoff_json(row['admission_bytes'], row['admission_digest'])
    intent = _record(conn, 'workflow_draft_dispatch_intents', row['draft_intent_id'])
    if (body.get('format') != 'workflow-document-revision-admission@1'
            or canonical_bytes(body.get('operation')) != canonical_bytes(_hex({k: v for k, v in row.items() if k not in ('admission_bytes', 'admission_digest')}))
            or intent['admission_kind'] != 'revision' or intent['instance_id'] != instance_id
            or intent['context_id'] != row['context_id'] or intent['activation_id'] != row['activation_id']
            or intent['request_bytes'] != row['request_bytes'] or intent['request_digest'] != row['request_digest']
            or row['expected_revision'] != 1 or row['target_revision'] != 2):
        raise ValueError(CODE)
    return row


def validate_author_history(conn: sqlite3.Connection, instance_id: str, records: list[dict]) -> None:
    """Every added author must have its own authenticated source/result closure."""
    from runtime.workflows.submissions import _reviewed_source_result
    successor = successor_for_history(conn, instance_id)
    if successor is None:
        raise ValueError(CODE)
    handoffs = _records(conn, 'SELECT * FROM workflow_author_handoffs WHERE submission_id=?', (successor['predecessor_submission_id'],))
    if len(handoffs) != 1:
        raise ValueError(CODE)
    first = handoffs[0]
    original = _record(conn, 'workflow_draft_dispatch_intents', first['intent_id'])
    result = _reviewed_source_result(conn, first, original)
    expected = [dict(instance_id=instance_id, principal=first['principal'], source_task_id=first['source_task_id'],
        source_session_id=first['source_session_id'], source_result_id=str(result['id']), contribution_kind='author')]
    intent = _record(conn, 'workflow_draft_dispatch_intents', successor['draft_intent_id'])
    links = _records(conn, 'SELECT l.* FROM workflow_submission_result_links l JOIN workflow_submissions s ON s.id=l.submission_id WHERE s.instance_id=? AND s.revision=2', (instance_id,))
    if links:
        subject = dict(submission_id=links[0]['submission_id'], source_task_id=intent['task_id'],
            source_session_id=intent['session_id'], principal=intent['assigned_principal'])
        result = _reviewed_source_result(conn, subject, intent)
        if len(links) != 1 or links[0]['task_result_id'] != result['id']:
            raise ValueError(CODE)
        expected.append(dict(instance_id=instance_id, principal=intent['assigned_principal'], source_task_id=intent['task_id'],
            source_session_id=intent['session_id'], source_result_id=str(result['id']), contribution_kind='author'))
    if canonical_bytes(sorted(records, key=lambda r: r['source_task_id'])) != canonical_bytes(sorted(expected, key=lambda r: r['source_task_id'])):
        raise ValueError(CODE)

def _predecessor(conn: sqlite3.Connection, handoff: dict, proof: dict, graph: dict) -> tuple[dict, list[dict]]:
    from runtime.workflows.review_receipts import recipient_receipt
    round_ = _record(conn, 'workflow_rounds', graph['round_id'])
    requests = [_record(conn, 'workflow_review_requests', qid) for qid in graph['request_ids']]
    if (round_['state'] != 'closed' or any(q['status'] == 'pending' for q in requests)
            or not any(q['status'] == 'changes_requested' for q in requests)):
        raise WorkflowActivationError('workflow_document_revision_predecessor_not_closed')
    receipts, feedback = [], []
    for request in requests:
        rows = _records(conn, 'SELECT * FROM workflow_review_receipts WHERE request_id=?', (request['id'],))
        if len(rows) != 1:
            raise ValueError(CODE)
        receipt = rows[0]
        scope = _stored_json(request['request_scope_bytes'], request['request_scope_digest'], code=CODE)
        safe = recipient_receipt(receipt)
        receipts.append(receipt)
        feedback.append(dict(role=scope['role'], request_id=request['id'], receipt_id=receipt['id'],
            outcome=receipt['outcome'], findings=dict(findings_bytes_base64=safe['findings_bytes_base64'],
                findings_digest=safe['findings_digest']), request_scope_digest=request['request_scope_digest'],
            receipt_digest=receipt['proof_digest']))
    return dict(handoff_id=handoff['id'], source_intent_id=handoff['intent_id'], submission_id=handoff['submission_id'],
        submission_digest=handoff['candidate_digest'], round_id=graph['round_id'], revision=1,
        request_ids=graph['request_ids'], receipt_ids=[p['id'] for p in receipts],
        receipt_digests=[p['proof_digest'] for p in receipts]), feedback


def _context(org: str, operation_id: str, source: dict, predecessor: dict, feedback: list[dict]) -> dict:
    original = _handoff_json(source['context_bytes'], source['context_digest'])
    return dict(format='workflow-document-revision-context@1', org_slug=org,
        instance_id=original['binding']['instance_id'], revision_operation_id=operation_id, target_revision=2,
        source_context_id=source['id'], source_context_digest=source['context_digest'],
        contract=context_contract(original), binding=original['binding'], authorization=original['authorization'],
        authority_snapshot=original['authority_snapshot'], inputs=original['inputs'],
        predecessor=predecessor, revision_feedback=feedback)


def revision_brief(context: dict, candidate: bytes) -> str:
    author = context['contract']['author_role']
    return ('Workflow document revision. Revise the immutable predecessor using all collected findings. '
        'Only your originally addressed inputs are supplied. Stage the exact new UTF8 bytes before '
        'your actual final callback; no delegation, coding, merge or signature authority follows.\n\n'
        + canonical_bytes(dict(revision_operation_id=context['revision_operation_id'], revision=2,
            output=context['contract']['output'], predecessor=context['predecessor'],
            submission_bytes_base64=base64.b64encode(candidate).decode('ascii'),
            revision_feedback=context['revision_feedback'],
            inputs=[item for item in context['inputs'] if author in item['pin']['recipients']])).decode())


def _pins(proof: dict, context: dict, intent: dict) -> dict:
    return dict(proof['pins'], context=dict(id=context['id'], bytes_hex=context['context_bytes'].hex(), digest=context['context_digest']),
        scope=dict(id=intent['task_id'], bytes_hex=intent['task_scope_bytes'].hex(), digest=intent['task_scope_digest']))


def validate_revision_record(conn: sqlite3.Connection, row: dict, *, expected_org_slug: str | None) -> dict:
    """Closed admission/context/task reader; no current pointer, writer or allocation."""
    try:
        command = parse_revision(_handoff_json(row['request_bytes'], row['request_digest']))
        proof = _handoff_json(row['admission_bytes'], row['admission_digest'])
        if (set(proof) != {'format', 'operation', 'client_request', 'predecessor', 'pins', 'admission_authority'}
                or proof['format'] != 'workflow-document-revision-admission@1'
                or canonical_bytes(command) != row['request_bytes'] or canonical_bytes(command) != canonical_bytes(proof['client_request'])
                or row['org_slug'] != expected_org_slug or row['principal'] != 'human:founder'
                or row['id'] != _id('workflow-document-revision', row['org_slug'], row['principal'], row['operation_key'])
                or canonical_bytes(proof['operation']) != canonical_bytes(_hex({k: v for k, v in row.items() if k not in ('admission_bytes', 'admission_digest')}))):
            raise ValueError(CODE)
        old = _records(conn, 'SELECT * FROM workflow_author_handoffs WHERE submission_id=?', (row['predecessor_submission_id'],))
        if len(old) != 1:
            raise ValueError(CODE)
        old = old[0]
        oldproof = _handoff_record(conn, old, expected_org_slug=expected_org_slug)
        graph = validate_handoff_graph(conn, old, oldproof)
        if graph is None:
            raise ValueError(CODE)
        predecessor, feedback = _predecessor(conn, old, oldproof, graph)
        first = _record(conn, 'workflow_draft_dispatch_intents', old['intent_id'])
        intent = _record(conn, 'workflow_draft_dispatch_intents', row['draft_intent_id'])
        source = _record(conn, 'workflow_contexts', first['context_id'])
        ctx = _context(row['org_slug'], row['id'], source, predecessor, feedback)
        context = _record(conn, 'workflow_contexts', row['context_id'])
        task = _record(conn, 'tasks', intent['task_id'])
        scope = dict(assigned_agent=first['assigned_principal'], team=_record(conn, 'tasks', first['task_id'])['team'],
                     brief=revision_brief(ctx, old['candidate_bytes']))
        admission = dict(org_slug=row['org_slug'], instance_id=row['instance_id'], activation_id=row['activation_id'],
            activation_revision=1, attempt_sequence=2, predecessor_intent_id=first['id'], admission_principal=row['principal'],
            operation_key=row['operation_key'], request_digest=row['request_digest'])
        expected_immutable = {k: v for k, v in first.items() if k not in _DRAFT_MUTABLE}
        expected_immutable.update(id=digest(canonical_bytes(admission)), attempt_sequence=2, predecessor_intent_id=first['id'],
            admission_kind='revision', operation_key=row['operation_key'], request_bytes=row['request_bytes'],
            request_digest=row['request_digest'], task_id=task['id'], context_id=context['id'], assignment_generation=2,
            task_scope_bytes=canonical_bytes(scope), task_scope_digest=digest(canonical_bytes(scope)),
            effect_key=f"workflow-initial-draft:{row['instance_id']}:2",
            host_execution_key='workflow-draft-host:' + row['draft_intent_id'], created_at=row['created_at'])
        if (canonical_bytes(_hex(expected_immutable)) != canonical_bytes(_hex({k: v for k, v in intent.items() if k not in _DRAFT_MUTABLE}))
                or context != dict(id=_id('workflow-context', row['instance_id'], digest(canonical_bytes(ctx))),
                    binding_snapshot_id=first['binding_snapshot_id'], context_bytes=canonical_bytes(ctx),
                    context_digest=digest(canonical_bytes(ctx)), source_kind='document-revision', source_id=row['id'])
                or len(context['context_bytes']) > 1048576 or len(row['admission_bytes']) > 16777216
                or row['activation_id'] != first['activation_id'] or row['instance_id'] != first['instance_id']
                or row['binding_snapshot_id'] != first['binding_snapshot_id']
                or row['authorization_revision_id'] != oldproof['pins']['authorization']['id']
                or row['predecessor_round_id'] != graph['round_id'] or first['is_current'] != 0
                or first['state'] != 'completed'
                or task['brief'] != scope['brief'] or task['assigned_agent'] != scope['assigned_agent']
                or task['team'] != scope['team'] or task['task_type'] != 'subtask' or task['parent_task_id'] is not None
                or task['active_chain'] is not None or task['active_fanout'] is not None
                or command != dict(format='workflow-document-revision-command@1', operation_key=row['operation_key'],
                    instance_id=row['instance_id'], activation_id=row['activation_id'], expected_revision=1,
                    predecessor_submission_id=old['submission_id'], predecessor_submission_digest=old['candidate_digest'],
                    predecessor_round_id=graph['round_id'], authority=dict(namespace='org/' + row['org_slug'],
                        generation=first['authority_generation'], snapshot_digest=first['authority_digest']))
                or canonical_bytes(proof['predecessor']) != canonical_bytes(predecessor)
                or canonical_bytes(proof['pins']) != canonical_bytes(_pins(oldproof, context, intent))
                or canonical_bytes(proof['admission_authority']) != canonical_bytes(dict(oldproof['admission_authority'],
                    actions=revision_actions(ctx)))):
            raise ValueError(CODE)
        from runtime.workflows.submissions import _reviewed_source_result
        _reviewed_source_result(conn, old, first)
        return proof
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise ValueError(CODE) from exc


def revision_actions(context: dict) -> list[str]:
    contract = context_contract(context)
    names = ('stage-immutable-artifact', 'submit-immutable-artifact') if contract['format'] == 'workflow-artifact-contract@4' else ('stage-immutable-document', 'submit-immutable-document')
    draft = 'draft-artifact' if contract['format'] == 'workflow-artifact-contract@4' else 'draft-document'
    return sorted({'return-to-author', draft, 'collect-review', 'approve-planning-input', *names})


def _stage(conn: sqlite3.Connection, row: dict, intent: dict) -> tuple[dict, dict, dict] | None:
    rows = _records(conn, 'SELECT * FROM workflow_submission_operations WHERE instance_id=? AND source_task_id=?',
                    (row['instance_id'], intent['task_id']))
    if not rows:
        if conn.execute('SELECT 1 FROM workflow_submissions WHERE instance_id=? AND revision=2', (row['instance_id'],)).fetchone():
            raise ValueError(CODE)
        return None
    if len(rows) != 1:
        raise ValueError(CODE)
    operation = rows[0]
    submission = _record(conn, 'workflow_submissions', operation['submission_id'])
    provenance = _handoff_json(operation['provenance_bytes'], operation['provenance_digest'])
    request = _handoff_json(bytes.fromhex(provenance['request_bytes']), operation['request_digest'])
    original = dict(request, format='workflow-author-revision-command@1')
    for key in ('submission_id', 'instance_id', 'revision'):
        original.pop(key)
    command = parse_revision(original, author=True)
    sid = _id('workflow-submission', row['instance_id'], 2, row['org_slug'], intent['assigned_principal'],
              command['operation_key'], 'workflow-author-revision@1')
    expected = dict(command, format='workflow-author-revision-request@1', submission_id=sid, instance_id=row['instance_id'], revision=2)
    if (canonical_bytes(request) != canonical_bytes(expected) or command['revision_operation_id'] != row['id']
            or submission != dict(id=sid, instance_id=row['instance_id'], revision=2, submission_bytes=content(command),
                submission_digest=command['submission_digest'], storage_ref=None, source_task_id=intent['task_id'],
                source_session_id=intent['session_id'], source_result_id=None, author_principal=intent['assigned_principal'])
            or operation['operation_key'] != command['operation_key'] or operation['org_slug'] != row['org_slug']
            or operation['principal'] != intent['assigned_principal']):
        raise ValueError(CODE)
    stamp = datetime.strptime(operation['created_at'], '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=timezone.utc)
    if operation['created_at'] != stamp.strftime('%Y-%m-%dT%H:%M:%S.%fZ'):
        raise ValueError(CODE)
    launches = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind='launch_reserved'", (intent['id'],))
    callbacks = _records(conn, "SELECT * FROM workflow_draft_dispatch_events WHERE intent_id=? AND event_kind IN ('callback_recorded','cancel_requested')", (intent['id'],))
    if (len(launches) != 1 or stamp < datetime.fromisoformat(launches[0]['created_at'])
            or any(stamp > datetime.fromisoformat(e['created_at']) for e in callbacks)):
        raise ValueError(CODE)
    return submission, operation, command


def review_row(conn: sqlite3.Connection, operation: dict) -> dict | None:
    """Internal revision subject adapter; never persists or invents an H row."""
    intent = _record(conn, 'workflow_draft_dispatch_intents', operation['draft_intent_id'])
    stage = _stage(conn, operation, intent)
    if stage is None:
        return None
    submission, staged, _ = stage
    return dict(id=operation['id'], intent_id=intent['id'], instance_id=operation['instance_id'], org_slug=operation['org_slug'],
        principal=intent['assigned_principal'], source_task_id=intent['task_id'], source_session_id=intent['session_id'],
        operation_key=staged['operation_key'], submission_id=submission['id'], revision=2,
        candidate_bytes=submission['submission_bytes'], candidate_digest=submission['submission_digest'],
        request_bytes=bytes.fromhex(_handoff_json(staged['provenance_bytes'], staged['provenance_digest'])['request_bytes']),
        request_digest=staged['request_digest'], created_at=operation['created_at'])


def selected_subject(conn: sqlite3.Connection, scope: dict) -> tuple[dict, dict]:
    if review_family(scope) == 3:
        operation = _record(conn, 'workflow_document_revision_operations', scope['revision_operation_id'])
        proof = validate_revision_record(conn, operation, expected_org_slug=scope['org_slug'])
        row = review_row(conn, operation)
        if row is None:
            raise ValueError(CODE)
        return row, proof
    row = _record(conn, 'workflow_author_handoffs', scope['handoff_id'])
    return row, _handoff_record(conn, row, expected_org_slug=scope['org_slug'])


def revision_review_scope(*, row: dict, proof: dict, context: dict, contract: dict, role: str,
                          request_id: str, round_id: str, binding: dict, generation: int) -> dict:
    pins = proof['pins']
    return dict(format='workflow-review-request@3', org_slug=row['org_slug'], instance_id=row['instance_id'],
        revision_operation_id=row['id'], submission_id=row['submission_id'], submission_digest=row['candidate_digest'],
        revision=2, round_id=round_id, request_id=request_id, role=role, kind=contract['role_kinds'][role],
        principal=binding['principal'], team=binding['team'], assignment_generation=generation,
        template=pins['template'], activation=pins['activation'], authorization=pins['authorization']['id'],
        binding_snapshot_id=pins['binding']['id'], context_id=pins['context']['id'], output=contract['output'],
        outcomes=contract['outcomes'], purpose='Independently review the pinned immutable artifact; requests remain unsigned.',
        allowed_actions=['collect-review'], inputs=[i for i in context['inputs'] if role in i['pin']['recipients']],
        repository_resolution=None, artifact=dict(identity=dict(org_namespace=row['org_slug'], instance_id=row['instance_id'], output_slot='output'),
            submission_id=row['submission_id'], revision=2, kind='document', bytes_digest=row['candidate_digest'],
            subject=dict(content_digest=row['candidate_digest'])))
