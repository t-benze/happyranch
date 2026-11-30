"""Workflow-owned initial drafting intent and canonical lifecycle events."""
from __future__ import annotations

import hashlib
import json
import asyncio
import threading
import uuid
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from runtime.infrastructure.workflow_schema import _DRAFT_MUTABLE, _DRAFT_PROJECTION, validate_workflow_schema

if TYPE_CHECKING:
    import sqlite3
    from runtime.daemon.org_state import OrgState
    from runtime.platform.session_backend import RunningHandle
    from runtime.workflows.authority import AuthorityAdmissionCapture


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
