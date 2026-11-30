"""F5 request owner using the unchanged native host lifecycle interface."""
from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, StrictInt, ValidationError

from runtime.infrastructure.workflow_schema import _records, _stored_json
from runtime.workflows.activation import ClosedRecord, SHA256, Token
from runtime.workflows.artifacts import review_family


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
