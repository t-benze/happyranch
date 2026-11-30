"""Internal human and agent receipts with separate current admission and saved proof."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, StrictInt, ValidationError

from runtime.infrastructure.workflow_schema import _records, _stored_json
from runtime.workflows.activation import _id
from runtime.workflows.artifacts import document_from_submission, require_document_subject, review_family
from runtime.workflows.draft_dispatch import canonical_bytes, digest
from runtime.workflows.submissions import _record


def _validate_submission_subject(conn: sqlite3.Connection, submission: dict, scope: dict) -> None:
    """Supply stored namespace/provenance to the pure adapter, with caller-owned errors."""
    code = 'workflow_review_receipt_storage_corrupt'
    try:
        operations = _records(conn, 'SELECT * FROM workflow_submission_operations WHERE submission_id=?',
                              (submission['id'],))
        links = _records(conn, 'SELECT * FROM workflow_submission_result_links WHERE submission_id=?',
                         (submission['id'],))
        if len(operations) != 1 or len(links) != 1:
            raise ValueError(code)
        contributors = tuple(_records(conn, 'SELECT * FROM workflow_instance_contributors WHERE instance_id=?',
                                      (submission['instance_id'],)))
        artifact = document_from_submission(submission, org_namespace=operations[0]['org_slug'],
            pins={key: scope[key] for key in ('template', 'activation', 'authorization',
                                              'binding_snapshot_id', 'context_id')},
            source_result_id=links[0]['task_result_id'], contributors=contributors)
        require_document_subject(artifact, scope)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(code) from exc


def _record_bridge(conn: sqlite3.Connection, request_id: str) -> dict:
    rows = _records(conn, 'SELECT * FROM workflow_request_task_bridges WHERE request_id=?', (request_id,))
    if len(rows) != 1:
        raise ValueError('workflow_review_receipt_storage_corrupt')
    return rows[0]


def _receipt_rows(request: dict, scope: dict, proof: dict, result: dict, terminal: dict) -> dict[str, dict]:
    raw = canonical_bytes(proof)
    result_raw = canonical_bytes(result)
    receipt_id = _id('workflow-review-receipt', request['id'], request['assignment_generation'])
    native_id = str(result['id'])  # Only the genuine authenticated INTEGER result enters the TEXT bridge.
    identity = dict(instance_id=scope['instance_id'], task_id=result['task_id'], session_id=result['session_id'])
    assignment = dict(**identity, role_key=scope['role'], principal=result['agent'], result_id=native_id,
                      generation=request['assignment_generation'], lifecycle='completed')
    return {
        'workflow_instance_tasks': dict(**identity, role_key=scope['role'],
                                       generation=request['assignment_generation'], state='completed'),
        'workflow_task_results': dict(**identity, id=native_id, principal=result['agent'],
                                     generation=request['assignment_generation'], lifecycle='completed',
                                     result_bytes=result_raw, result_digest=digest(result_raw)),
        'workflow_current_assignments': assignment,
        'workflow_review_receipts': dict(id=receipt_id, request_id=request['id'], submission_id=scope['submission_id'],
            submission_digest=scope['submission_digest'], assignment_generation=request['assignment_generation'],
            request_scope_digest=request['request_scope_digest'], proof_bytes=raw, proof_digest=digest(raw),
            outcome=proof['outcome'], supersedes_receipt_id=None, created_at=terminal['created_at']),
        'workflow_receipt_evidence': dict(receipt_id=receipt_id, signer_principal=result['agent'],
            task_id=result['task_id'], session_id=result['session_id'], result_id=native_id,
            context_id=scope['context_id'], binding_snapshot_id=scope['binding_snapshot_id'],
            round_revision=scope['revision'], proof_bytes=raw, proof_digest=digest(raw)),
    }
