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
from runtime.workflows.activation import WorkflowActivationError
from runtime.workflows.artifacts import (
    document_from_handoff, document_from_submission, document_review_brief, document_review_scope,
    artifact_review_scope, artifact_review_brief, context_contract, review_family,
)


def _record(conn: sqlite3.Connection, table: str, identity: str) -> dict:
    rows = _records(conn, f'SELECT * FROM {table} WHERE id=?', (identity,))
    if len(rows) != 1:
        raise WorkflowActivationError('workflow_author_handoff_storage_corrupt')
    return rows[0]
