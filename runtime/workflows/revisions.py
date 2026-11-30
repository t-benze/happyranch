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
from runtime.workflows.artifacts import context_contract, review_family
