"""Template-driven collection and service join; history grants no current authority."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from runtime.infrastructure.workflow_schema import _handoff_record, _records, _stored_json, require_author_handoff_schema
