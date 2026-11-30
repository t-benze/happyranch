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
from runtime.workflows.draft_dispatch import canonical_bytes, digest


Token = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]
SHA256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class WorkflowActivationError(ValueError):
    def __init__(self, code: str, *, owner: str | None = None, required_action: str | None = None) -> None:
        self.code = code
        self.owner = owner
        self.required_action = required_action
        super().__init__(code)


class ClosedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AuthorityPin(ClosedRecord):
    namespace: str = Field(min_length=1, max_length=256)
    generation: StrictInt = Field(gt=0)
    snapshot_digest: SHA256


def _id(kind: str, *parts: object) -> str:
    return f"{kind}:{digest(canonical_bytes(list(parts)))}"
