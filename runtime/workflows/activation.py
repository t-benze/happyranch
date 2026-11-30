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


DOCUMENT_REVIEW_RETIRED = "workflow_document_review_retired"
Role = Literal["product-lead", "founder", "implementer", "tester"]
Action = Literal["draft-document", "submit-immutable-document", "collect-review",
                 "approve-planning-input", "return-to-author"]
ArtifactAction = Literal["draft-artifact", "stage-immutable-artifact", "submit-immutable-artifact",
                         "collect-review", "approve-planning-input", "return-to-author"]
HandoffAction = Literal["draft-document", "stage-immutable-document", "submit-immutable-document",
                        "collect-review", "approve-planning-input", "return-to-author"]
Token = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]
SHA256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AbstractRole = Annotated[str, Field(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]*$")]


class WorkflowActivationError(ValueError):
    def __init__(self, code: str, *, owner: str | None = None, required_action: str | None = None) -> None:
        self.code = code
        self.owner = owner
        self.required_action = required_action
        super().__init__(code)


def refuse_document_review() -> NoReturn:
    raise WorkflowActivationError(DOCUMENT_REVIEW_RETIRED, owner="founder",
        required_action="The older document-review workflow is retired; no new review can start or advance.")


class ClosedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TemplatePin(ClosedRecord):
    identity_id: str = Field(min_length=1, max_length=256)
    version: StrictInt = Field(gt=0)
    definition_digest: SHA256


class AuthorityPin(ClosedRecord):
    namespace: str = Field(min_length=1, max_length=256)
    generation: StrictInt = Field(gt=0)
    snapshot_digest: SHA256


class RoleBinding(ClosedRecord):
    kind: Literal["agent", "human"]
    principal: Token
    team: str | None = Field(max_length=63)


class RoleMap(ClosedRecord):
    product_lead: RoleBinding = Field(alias="product-lead")
    founder: RoleBinding
    implementer: RoleBinding
    tester: RoleBinding


class Replacements(ClosedRecord):
    product_lead: list[RoleBinding] = Field(alias="product-lead", max_length=16)
    founder: list[RoleBinding] = Field(max_length=0)
    implementer: list[RoleBinding] = Field(max_length=16)
    tester: list[RoleBinding] = Field(max_length=16)


class Scope(ClosedRecord):
    brief: str = Field(min_length=1, max_length=16384)


class TaskInput(ClosedRecord):
    kind: Literal["task-attachment"]
    task_id: Token
    storage_key: str = Field(min_length=1, max_length=256)
    sha256: SHA256
    recipients: list[Role] = Field(min_length=1, max_length=4)


class ThreadInput(ClosedRecord):
    kind: Literal["thread-attachment"]
    thread_id: Token
    attachment_id: Token
    sha256: SHA256
    recipients: list[Role] = Field(min_length=1, max_length=4)


class ActivationRequest(ClosedRecord):
    operation_key: Token
    instance_id: str = Field(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]*$")
    expected_activation_revision: StrictInt = Field(ge=0, le=0)
    template: TemplatePin
    authority: AuthorityPin
    scope: Scope
    bindings: RoleMap
    eligible_replacements: Replacements
    allowed_actions: list[Action] = Field(min_length=1, max_length=5)
    inputs: list[Annotated[TaskInput | ThreadInput, Field(discriminator="kind")]] = Field(max_length=32)


class DocumentTaskInput(TaskInput):
    recipients: list[AbstractRole] = Field(min_length=1, max_length=4)


class DocumentThreadInput(ThreadInput):
    recipients: list[AbstractRole] = Field(min_length=1, max_length=4)


class DocumentActivationRequest(ActivationRequest):
    format: Literal["workflow-activation-request@2"]
    bindings: dict[AbstractRole, RoleBinding] = Field(min_length=2, max_length=4)
    eligible_replacements: dict[AbstractRole, Annotated[list[RoleBinding], Field(max_length=16)]] = Field(min_length=2, max_length=4)
    inputs: list[Annotated[DocumentTaskInput | DocumentThreadInput, Field(discriminator="kind")]] = Field(max_length=32)


class DocumentActivationRequest3(DocumentActivationRequest):
    format: Literal["workflow-activation-request@3"]
    allowed_actions: list[HandoffAction] = Field(min_length=1, max_length=6)


class RepositoryAccess(ClosedRecord):
    """Prospective selector grammar only. B1 never grants this capability."""
    action: Literal["read-repository-artifact"]
    repository_id: Token
    recipients: list[AbstractRole] = Field(min_length=2, max_length=4)


class ArtifactActivationRequest(DocumentActivationRequest):
    format: Literal["workflow-activation-request@4"]
    allowed_actions: list[ArtifactAction] = Field(min_length=1, max_length=6)
    repository_access: RepositoryAccess | None


def parse_request(value: object) -> ActivationRequest | DocumentActivationRequest:
    try:
        model = (ArtifactActivationRequest if isinstance(value, dict) and value.get("format") == "workflow-activation-request@4"
                 else DocumentActivationRequest3 if isinstance(value, dict) and value.get("format") == "workflow-activation-request@3"
                 else DocumentActivationRequest if isinstance(value, dict) and "format" in value else ActivationRequest)
        request = model.model_validate(value)
    except ValidationError as exc:
        raise WorkflowActivationError("workflow_activation_invalid_request") from exc
    if (not request.scope.brief.strip() or len(set(request.allowed_actions)) != len(request.allowed_actions)
            or ("draft-artifact" if isinstance(request, ArtifactActivationRequest) else "draft-document") not in request.allowed_actions):
        raise WorkflowActivationError("workflow_activation_invalid_request")
    if isinstance(request, DocumentActivationRequest) and any(
            len(set(item.recipients)) != len(item.recipients) for item in request.inputs):
        raise WorkflowActivationError("workflow_activation_invalid_request")
    return request


def _id(kind: str, *parts: object) -> str:
    return f"{kind}:{digest(canonical_bytes(list(parts)))}"


def author_capacity_blocked(conn: sqlite3.Connection, *, author: str, task_id: str | None, active_sessions: tuple[tuple[str, str, str], ...]) -> bool:
    """Captured tracker facts plus current writer facts, without a tracker lock.

    A work-hour, task or other registered invocation occupies its actual author.
    The draft's own session is excluded; occupancy cannot change role authority
    or select a fallback principal.
    """
    if any(agent == author and active_task != task_id for active_task, agent, _session in active_sessions):
        return True
    # The wake runner owns its running row and does not register a task
    # binding in SessionTracker. Read that occupancy without changing the
    # work-hour lifecycle or treating its session identity as a draft handle.
    if conn.execute("SELECT 1 FROM work_hours WHERE agent_name=? AND status='running' LIMIT 1",
                    (author,)).fetchone() is not None:
        return True
    return conn.execute(
        "SELECT 1 FROM tasks WHERE assigned_agent=? AND status='in_progress' "
        "AND block_kind IS NULL AND cancelled_at IS NULL AND current_session_id IS NOT NULL "
        "AND (? IS NULL OR id<>?) LIMIT 1", (author, task_id, task_id),
    ).fetchone() is not None
