"""Founder-authorized exact-version activation and authentic initial task admission."""
from __future__ import annotations

from runtime.org_secrets.content import admit, workflow_content

from runtime.workflows.authority import snapshot_team_agents, validate_authority_snapshot

import base64
import json
import sqlite3
from datetime import datetime, timezone
from typing import Annotated, Literal, Any, NoReturn

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from runtime.infrastructure.task_attachment_store import TaskAttachmentStore
from runtime.infrastructure.workflow_schema import _schema_snapshot, validate_workflow_schema
from runtime.models import TaskRecord
from runtime.orchestrator._paths import OrgPaths
