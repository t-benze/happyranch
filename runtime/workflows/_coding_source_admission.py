"""Private D1 source-operation replay and complete cold native composition.

An operation is metadata joining original command bytes to an already genuine
P mint. It grants no access and does not replace or recapture the ORIGINAL source.
All mixed-family work uses the caller's single bounded inventory and budget.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime

from runtime.workflows.coding_authority_history import _decoded, _digest
from runtime.workflows.coding_saved_records import (
    _closed, _token, _timestamp, read_saved_source_command,
)
from runtime.workflows.coding_source_history import _check, _json


def decode_operation(audit, org_slug, budget):
    body = _closed(_json(audit._value('payload'), budget),
        'format org_slug principal authorization_id admission_id session_id command_bytes_base64 command_digest created_at')
    _check(body['format'] == 'workflow-coding-source-operation@1' and body['org_slug'] == org_slug)
    for key in ('authorization_id', 'admission_id', 'session_id'):
        _token(body[key])
    _timestamp(body['created_at'])
    _timestamp(audit._text('timestamp'))
    _check(body['principal'] == 'agent:' + audit._text('agent')
           and datetime.fromisoformat(body['created_at'].replace('Z', '+00:00')) <=
               datetime.fromisoformat(audit._text('timestamp').replace('Z', '+00:00')))
    encoded = body['command_bytes_base64']
    _check(type(encoded) is str and len(encoded) <= 4 * ((65536 + 2) // 3))
    raw = base64.b64decode(encoded, validate=True)
    _check(base64.b64encode(raw).decode('ascii') == encoded and _digest(raw) == body['command_digest'])
    from runtime.workflows._coding_source_capture import _copy_bytes
    _copy_bytes(raw, budget)
    read_saved_source_command(raw, expected_org_slug=org_slug)
    body = dict(body, command_bytes=raw, command=_decoded(json.loads(raw), budget))
    return body
