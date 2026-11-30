"""Canonical Founder coding configuration; publication never enables execution.

No YAML, schema installer, task/session impersonation or launch owner belongs
here. The native reservation and authority lease retain their own boundaries.
"""
from __future__ import annotations

from runtime.org_secrets.content import workflow_content

import sqlite3
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from runtime.orchestrator.producer_move import native_writer
from runtime.workflows.authority import WorkflowAuthorityError
from runtime.workflows.profile_coordinator import ProfileCoordinatorError

if TYPE_CHECKING:
    from runtime.workflows.templates import WorkflowTemplatePrincipal
