"""F5 request owner using the unchanged native host lifecycle interface."""
from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, StrictInt, ValidationError

from runtime.infrastructure.workflow_schema import _records, _stored_json
from runtime.workflows.activation import ClosedRecord, SHA256, Token, WorkflowActivationError
from runtime.workflows.draft_dispatch import canonical_bytes, digest
from runtime.workflows.artifacts import review_family
from runtime.workflows.submissions import _record


_OUTBOX_MUTABLE = {'state', 'claim_token', 'claim_owner', 'host_launch_started',
                   'host_execution_id', 'last_error', 'updated_at'}
_BRIDGE_MUTABLE = {'state', 'session_id', 'result_id'}


class ReviewStageCommand(ClosedRecord):
    format: Literal['workflow-review-stage-command@1']
    action: Literal['stage-review']
    operation_key: Token
    request_id: Token
    expected_revision: StrictInt = Field(ge=1, le=1)
    request_scope_digest: SHA256
    outcome: Literal['approved', 'changes_requested']
    findings_bytes_base64: str = Field(min_length=4, max_length=1398104)
    findings_digest: SHA256


class ArtifactReviewStageCommand(ReviewStageCommand):
    format: Literal['workflow-review-stage-command@2']


class RevisionReviewStageCommand(ReviewStageCommand):
    format: Literal['workflow-review-stage-command@3']
    expected_revision: StrictInt = Field(ge=2, le=2)


def parse_stage(command: dict) -> dict:
    try:
        model = ({'workflow-review-stage-command@1': ReviewStageCommand,
                  'workflow-review-stage-command@2': ArtifactReviewStageCommand,
                  'workflow-review-stage-command@3': RevisionReviewStageCommand}.get(command.get('format'), ReviewStageCommand)
                 if isinstance(command, dict) else ReviewStageCommand)
        parsed = model.model_validate(command).model_dump()
        raw = base64.b64decode(parsed['findings_bytes_base64'], validate=True)
        raw.decode('utf8')
        if (not 1 <= len(raw) <= 1048576 or digest(raw) != parsed['findings_digest']
                or base64.b64encode(raw).decode('ascii') != parsed['findings_bytes_base64']):
            raise ValueError('findings')
        return parsed
    except (ValidationError, ValueError, UnicodeError) as exc:
        raise WorkflowActivationError('workflow_review_stage_invalid_request') from exc


def validate_stage(conn: sqlite3.Connection, body: dict, *, outbox: dict, bridge: dict) -> dict:
    """Closed pure-data stage; the exact retained request selects the reviewer kind."""
    code = 'workflow_review_storage_corrupt'
    stage = body['stage']
    if type(stage) is not dict or set(stage) != {'command', 'request_digest', 'scope', 'outbox_id', 'session_id'}:
        raise ValueError(code)
    command = parse_stage(stage['command'])
    request = _record(conn, 'workflow_review_requests', bridge['request_id'])
    scope = _stored_json(request['request_scope_bytes'], request['request_scope_digest'], code=code)
    before = body['before']
    if (command['format'] != f'workflow-review-stage-command@{review_family(scope)}'
            or not _same_value(stage['scope'], scope) or scope['kind'] != 'agent'
            or command['outcome'] not in scope['outcomes']
            or command['request_id'] != request['id'] or command['expected_revision'] != scope['revision']
            or command['request_scope_digest'] != request['request_scope_digest']
            or stage['request_digest'] != digest(canonical_bytes(command))
            or stage['outbox_id'] != outbox['id'] or stage['session_id'] != before['bridge']['session_id']
            or scope['principal'] != bridge['assigned_principal']
            or not _same_value(scope['assignment_generation'], bridge['assignment_generation'])
            or not stage['session_id'] or before['bridge']['result_id'] is not None
            or before['outbox']['host_launch_started'] != 1
            or before['outbox']['state'] not in ('claimed', 'running')
            or not _same_value(before, body['after'])
            or body['result'] is not None or body['terminal_evidence'] is not None):
        raise ValueError(code)
    matches = _stages_for_key(conn, org_slug=body['org_slug'], principal=scope['principal'],
                              operation_key=command['operation_key'])
    if len(matches) != 1 or matches[0]['operation_id'] != bridge['operation_id']:
        raise ValueError(code)
    return stage


def _stages_for_key(conn: sqlite3.Connection, *, org_slug: str, principal: str, operation_key: str) -> list[dict]:
    rows = _records(conn, "SELECT e.* FROM workflow_dispatch_events e JOIN workflow_dispatch_operations o "
                    "ON o.id=e.operation_id WHERE o.org_slug=? AND o.principal=? AND e.event_kind='review_staged'",
                    (org_slug, principal))
    return [e for e in rows if _stored_json(e['event_bytes'], e['event_digest'],
            code='workflow_review_storage_corrupt')['stage']['command']['operation_key'] == operation_key]


def _same_value(left: Any, right: Any) -> bool:
    """Compare new F5 witnesses recursively without Python's bool/int coercion."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_value(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_value(a, b) for a, b in zip(left, right))
    return left == right


def _validate_projection(projection: dict, *, outbox: dict, bridge: dict) -> None:
    """Anchor every witness, including intermediate rows, to retained native values."""
    code = 'workflow_review_storage_corrupt'
    if (type(projection) is not dict or set(projection) != {'outbox', 'bridge'}
            or type(projection['outbox']) is not dict or type(projection['bridge']) is not dict
            or set(projection['outbox']) != set(outbox) or set(projection['bridge']) != set(bridge)):
        raise ValueError(code)
    projected_outbox, projected_bridge = projection['outbox'], projection['bridge']
    if (any(not _same_value(projected_outbox[k], outbox[k]) for k in outbox if k not in _OUTBOX_MUTABLE)
            or any(not _same_value(projected_bridge[k], bridge[k]) for k in bridge if k not in _BRIDGE_MUTABLE)
            or type(projected_outbox['host_launch_started']) is not int
            or projected_outbox['host_launch_started'] not in (0, 1)
            or any(type(projected_outbox[k]) is not str for k in ('state', 'updated_at'))
            or type(projected_bridge['state']) is not str
            or any(projected_outbox[k] is not None and type(projected_outbox[k]) is not str
                   for k in ('claim_token', 'claim_owner', 'host_execution_id', 'last_error'))
            or any(projected_bridge[k] is not None and type(projected_bridge[k]) is not str
                   for k in ('session_id', 'result_id'))):
        raise ValueError(code)


def validate_review_dispatch_storage(conn: sqlite3.Connection, *, request_id: str) -> None:
    try:
        _validate_review_dispatch_storage(conn, request_id=request_id)
    except (KeyError, TypeError, AttributeError, ValueError, sqlite3.DatabaseError) as exc:
        raise ValueError('workflow_review_storage_corrupt') from exc


def _validate_transition(body: dict, *, cancelled: bool) -> None:
    """Closed lifecycle grammar; event hashes alone are not ownership proof."""
    code = 'workflow_review_storage_corrupt'
    kind = body['event_kind']
    before, after = body['before'], body['after']
    old, new = before['outbox'], after['outbox']
    old_bridge, new_bridge = before['bridge'], after['bridge']
    changes = {
        'claimed': ({'state', 'claim_token', 'claim_owner', 'updated_at'}, {'state'}),
        'launch_reserved': ({'host_launch_started', 'updated_at'}, {'session_id'}),
        'requeued': ({'state', 'claim_token', 'claim_owner', 'updated_at'}, {'state'}),
        'running': ({'state', 'host_execution_id', 'updated_at'}, {'state'}),
        'callback_recorded': (set(), {'result_id'}),
        'uncertain': ({'state', 'last_error', 'updated_at'}, {'state'}),
        'failed': ({'state', 'last_error', 'updated_at'}, {'state'}),
        'cancel_requested': (set(), set()),
        'cancelled': ({'state', 'updated_at'}, {'state'}),
        'completed': ({'state', 'updated_at'}, {'state'}),
    }
    edges = {
        'claimed': {('queued', 'claimed')}, 'launch_reserved': {('claimed', 'claimed')},
        'requeued': {('claimed', 'queued')}, 'running': {('claimed', 'running')},
        'callback_recorded': {(s, s) for s in ('claimed', 'running')},
        'uncertain': {(s, 'uncertain') for s in ('claimed', 'running')},
        'failed': {(s, 'uncertain') for s in ('claimed', 'running', 'uncertain')},
        'cancel_requested': {(s, s) for s in ('queued', 'claimed', 'running', 'uncertain')},
        'cancelled': {(s, 'cancelled') for s in ('queued', 'claimed', 'running', 'uncertain')},
        'completed': {(s, 'completed') for s in ('running', 'uncertain')},
    }
    if (kind not in changes or (old['state'], new['state']) not in edges[kind]
            or old['state'] != old_bridge['state'] or new['state'] != new_bridge['state']
            or any(not _same_value(old[k], new[k]) for k in old if k not in changes[kind][0])
            or any(not _same_value(old_bridge[k], new_bridge[k]) for k in old_bridge if k not in changes[kind][1])
            or type(new['host_launch_started']) is not int
            or new['host_launch_started'] not in (0, 1)):
        raise ValueError(code)
    if kind == 'claimed' and (not isinstance(new['claim_token'], str) or not new['claim_token']
                              or new['claim_owner'] != 'workflow_dispatcher' or old['host_launch_started']):
        raise ValueError(code)
    if kind == 'requeued' and (old['host_launch_started'] or new['claim_token'] is not None
                               or new['claim_owner'] is not None or new_bridge['session_id'] is not None):
        raise ValueError(code)
    if kind == 'launch_reserved' and (old['host_launch_started'] != 0 or new['host_launch_started'] != 1
                                      or old_bridge['session_id'] is not None
                                      or not isinstance(new_bridge['session_id'], str) or not new_bridge['session_id']):
        raise ValueError(code)
    if kind == 'running' and (not old['host_launch_started'] or old['host_execution_id'] is not None
                              or not new_bridge['session_id'] or not isinstance(new['host_execution_id'], str)
                              or len(new['host_execution_id']) != 64):
        raise ValueError(code)
    if kind == 'callback_recorded' and (cancelled or not old['host_launch_started']
                                       or not old_bridge['session_id'] or old_bridge['result_id'] is not None):
        raise ValueError(code)
    if kind == 'cancel_requested' and cancelled:
        raise ValueError(code)
    if kind == 'cancelled' and not cancelled:
        raise ValueError(code)
    if kind == 'completed' and cancelled:
        raise ValueError(code)
    if kind not in ('callback_recorded', 'completed') and body['result'] is not None:
        raise ValueError(code)
    if kind not in ('completed', 'cancelled', 'failed') and body['terminal_evidence'] is not None:
        raise ValueError(code)
    if kind in ('cancelled', 'failed') and not _same_value(body['terminal_evidence'],
            {'host_quiescent': True} if old['host_launch_started'] else None):
        raise ValueError(code)


def _validate_review_dispatch_storage(conn: sqlite3.Connection, *, request_id: str) -> None:
    """Authenticate the entire sequenced F5 owner, full callbacks and terminal evidence."""
    code = 'workflow_review_storage_corrupt'
    bridges = _records(conn, 'SELECT * FROM workflow_request_task_bridges WHERE request_id=?', (request_id,))
    operations = _records(conn, 'SELECT * FROM workflow_dispatch_operations WHERE request_id=?', (request_id,))
    outboxes = _records(conn, 'SELECT * FROM workflow_dispatch_outbox WHERE request_id=?', (request_id,))
    if len(bridges) != 1 or len(operations) != 1 or len(outboxes) != 1:
        raise ValueError(code)
    bridge, operation, outbox = bridges[0], operations[0], outboxes[0]
    retained = {'outbox': outbox, 'bridge': bridge}
    _validate_projection(retained, outbox=outbox, bridge=bridge)
    initial = dict(outbox=dict(outbox, state='queued', claim_token=None, claim_owner=None,
                              host_launch_started=0, host_execution_id=None, last_error=None,
                              updated_at=outbox['created_at']),
                   bridge=dict(bridge, state='queued', session_id=None, result_id=None))
    events = _records(conn, 'SELECT * FROM workflow_dispatch_events WHERE operation_id=? ORDER BY event_seq', (operation['id'],))
    previous = None
    accepted = None
    cancelled = False
    staged = False
    for seq, event in enumerate(events, start=1):
        body = _stored_json(event['event_bytes'], event['event_digest'], code=code)
        _validate_projection(body['before'], outbox=outbox, bridge=bridge)
        _validate_projection(body['after'], outbox=outbox, bridge=bridge)
        is_stage = body['event_kind'] == 'review_staged'
        keys = {'format', 'org_slug', 'operation_id', 'request_id', 'task_id', 'event_seq', 'event_kind',
                'previous_digest', 'before', 'after', 'terminal_evidence', 'result'}
        if (set(body) != keys | ({'stage'} if is_stage else set())
                or body['format'] != ('workflow-review-stage@1' if is_stage else 'workflow-review-dispatch-event@1')
                or body['org_slug'] != operation['org_slug']
                or body['operation_id'] != operation['id'] or body['request_id'] != request_id
                or body['task_id'] != bridge['task_id'] or body['event_kind'] != event['event_kind']
                or body['event_seq'] != seq or type(body['event_seq']) is not int or event['event_seq'] != seq
                or event['id'] != f"{operation['id']}:{seq}"
                or body['before']['outbox']['state'] != event['state_before']
                or body['after']['outbox']['state'] != event['state_after']
                or body['previous_digest'] != (None if previous is None else previous[0]['event_digest'])
                or not _same_value(body['before'], initial if previous is None else previous[1]['after'])):
            raise ValueError(code)
        if is_stage:
            if cancelled or staged:
                raise ValueError(code)
            validate_stage(conn, body, outbox=outbox, bridge=bridge)
            staged = True
        else:
            _validate_transition(body, cancelled=cancelled)
        cancelled = cancelled or body['event_kind'] == 'cancel_requested'
        if body['event_kind'] == 'callback_recorded':
            if (accepted is not None or not isinstance(body['result'], dict)
                    or set(body['result']) != {'id', 'record', 'digest', 'accepted', 'disposition'}
                    or type(body['result']['id']) is not int
                    or type(body['result']['accepted']) is not int or body['result']['accepted'] != 1):
                raise ValueError(code)
            accepted = body['result']
            result = _record(conn, 'task_results', accepted['id'])
            if (not _same_value(accepted['record'], result)
                    or accepted['digest'] != digest(canonical_bytes(result))
                    or result['task_id'] != bridge['task_id'] or result['agent'] != bridge['assigned_principal']
                    or result['session_id'] != body['after']['bridge']['session_id']
                    or body['after']['bridge']['result_id'] != str(result['id'])):
                raise ValueError(code)
            if accepted['disposition'] != ('accepted' if body['before']['outbox']['state'] == 'running'
                                            else 'pending_host_acknowledgment'):
                raise ValueError(code)
        if body['event_kind'] == 'completed' and (
                accepted is None or accepted['record']['status'] != 'completed'
                or not _same_value(body['terminal_evidence'], {'host_quiescent': True})
                or not _same_value(body['result'], accepted)
                or not body['after']['outbox']['host_execution_id']):
            raise ValueError(code)
        previous = event, body
    if previous is None:
        if not _same_value(retained, initial):
            raise ValueError(code)
    elif not _same_value(previous[1]['after'], retained):
        raise ValueError(code)
    callbacks = _records(conn, 'SELECT * FROM workflow_dispatch_callbacks WHERE outbox_id=?', (outbox['id'],))
    if len(callbacks) != int(accepted is not None):
        raise ValueError(code)
    if callbacks:
        callback = callbacks[0]
        if (callback['task_id'] != bridge['task_id'] or callback['session_id'] != bridge['session_id']
                or callback['result_id'] != bridge['result_id'] or callback['result_digest'] != accepted['digest']
                or type(callback['accepted']) is not int or callback['accepted'] != 1
                or type(callback['observed_revision']) is not int or callback['observed_revision'] != outbox['artifact_revision']
                or callback['disposition'] != accepted['disposition']
                or callback['id'] != f"{operation['id']}:callback:{accepted['id']}"):
            raise ValueError(code)
    effects = _records(conn, 'SELECT * FROM workflow_dispatch_effects WHERE outbox_id=?', (outbox['id'],))
    if len(effects) != int(outbox['host_execution_id'] is not None):
        raise ValueError(code)
    if effects and (effects[0]['host_execution_id'] != outbox['host_execution_id']
                    or effects[0]['task_id'] != bridge['task_id'] or effects[0]['session_id'] != bridge['session_id']
                    or effects[0]['id'] != f"{operation['id']}:host"
                    or effects[0]['effect_key'] != outbox['effect_key']
                    or effects[0]['effect_kind'] != 'host_launch_observed'):
        raise ValueError(code)
    expected_state = 'cancelled' if cancelled else 'completed' if outbox['state'] == 'completed' else 'admitted'
    if outbox['state'] != bridge['state'] or operation['state'] != expected_state:
        raise ValueError(code)
