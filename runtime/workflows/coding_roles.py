"""Append-only org role defaults and nonallocating exact-subject selection.

Existing native authority/session/Pause owners admit publication. Descriptors
carry identity only; agents use their existing authorized repository tools.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, AsyncIterator, Iterator

from runtime.orchestrator import prompt_loader
from runtime.orchestrator.org_config import load_org_config
from runtime.workflows.authority import AuthorityAdmissionCapture, WorkflowAuthorityError
from runtime.workflows.profile_coordinator import ProfileCoordinatorError


if TYPE_CHECKING:
    from runtime.infrastructure.workflow_coding_schema import _CodingInventory
    from runtime.workflows._coding_registered_release import RegisteredCodingRelease
