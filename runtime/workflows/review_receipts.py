"""Internal human and agent receipts with separate current admission and saved proof."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, StrictInt, ValidationError

from runtime.infrastructure.workflow_schema import _records, _stored_json
from runtime.workflows.artifacts import document_from_submission, require_document_subject, review_family
