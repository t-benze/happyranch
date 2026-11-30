"""Immutable U1B workflow-template authoring and version publication.

This service is deliberately inert: it validates one closed pure-data
versioned document-review definition and stores canonical bytes.  It does not activate
templates, create workflow instances/tasks, dispatch work, or emit effects.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from runtime.infrastructure.database import Database


_COMPONENT = re.compile(r"[a-z][a-z0-9-]{0,62}")
_COMPILER_PIN = "workflow-compiler@1"
_VALIDATOR_PIN = "workflow-validator@1"
_SOURCE_PIN = "operator-input@1"


class WorkflowTemplateError(ValueError):
    """Closed machine-readable template failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class WorkflowTemplatePrincipal:
    """Server-derived authenticated publisher plus an in-commit recheck.

    The callback must be a read-only, in-memory revalidation of the already
    authenticated server state.  Routes hold the existing session-binding and
    teams locks while the store invokes it after ``BEGIN IMMEDIATE``.
    """

    principal_kind: Literal["agent", "human"]
    principal_id: str
    proof_kind: Literal["task_session", "founder_bearer"]
    org_slug: str
    team_slug: str
    task_id: str | None = None
    session_id: str | None = None
    _revalidate: Callable[[], None] = field(
        default=lambda: None, repr=False, compare=False,
    )

    @classmethod
    def agent(
        cls,
        *,
        org_slug: str,
        agent_name: str,
        team_slug: str,
        task_id: str,
        session_id: str,
        revalidate: Callable[[], None],
    ) -> WorkflowTemplatePrincipal:
        return cls(
            principal_kind="agent",
            principal_id=agent_name,
            proof_kind="task_session",
            org_slug=org_slug,
            team_slug=team_slug,
            task_id=task_id,
            session_id=session_id,
            _revalidate=revalidate,
        )

    @classmethod
    def founder(
        cls,
        *,
        org_slug: str,
        team_slug: str,
        revalidate: Callable[[], None],
    ) -> WorkflowTemplatePrincipal:
        return cls(
            principal_kind="human",
            principal_id="founder",
            proof_kind="founder_bearer",
            org_slug=org_slug,
            team_slug=team_slug,
            _revalidate=revalidate,
        )

    @property
    def operation_principal(self) -> str:
        return f"{self.principal_kind}:{self.principal_id}"

    @property
    def provenance(self) -> dict[str, str]:
        value = {
            "principal_kind": self.principal_kind,
            "principal_id": self.principal_id,
            "proof_kind": self.proof_kind,
        }
        if self.principal_kind == "agent":
            assert self.task_id is not None and self.session_id is not None
            value["task_id"] = self.task_id
            value["session_id"] = self.session_id
        return value

    def revalidate(self) -> None:
        self._revalidate()


@dataclass(frozen=True)
class WorkflowTemplateVersion:
    identity_id: str
    version_id: str
    namespace: str
    template_name: str
    version: int
    definition_bytes: bytes
    definition_digest: str
    compiler_pin: str
    validator_pin: str
    source_pin: str
    publisher: dict[str, str]
    published_at: str


def _canonical_json(value: object, *, code: str) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise WorkflowTemplateError(code) from exc


def _closed_dict(value: object, keys: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise WorkflowTemplateError("invalid_template_definition")
    return value


def _validate_legacy_definition(definition: object) -> bytes:
    root = _closed_dict(
        definition,
        {
            "kind", "schema_version", "description", "author", "reviewers",
            "approval", "request_changes",
        },
    )
    if (
        root["kind"] != "product-design"
        or type(root["schema_version"]) is not int
        or root["schema_version"] != 1
    ):
        raise WorkflowTemplateError("invalid_template_definition")
    if (
        not isinstance(root["description"], str)
        or not root["description"].strip()
        or len(root["description"]) > 2000
    ):
        raise WorkflowTemplateError("invalid_template_definition")
    author = _closed_dict(root["author"], {"role", "kind", "artifact"})
    if author != {
        "role": "product-lead",
        "kind": "agent",
        "artifact": "immutable-prd-revision",
    }:
        raise WorkflowTemplateError("invalid_template_definition")
    reviewers = root["reviewers"]
    if reviewers != [
        {"role": "founder", "kind": "human"},
        {"role": "implementer", "kind": "agent"},
        {"role": "tester", "kind": "agent"},
    ]:
        raise WorkflowTemplateError("invalid_template_definition")
    approval = _closed_dict(root["approval"], {"mode", "revision", "required_roles"})
    if approval != {
        "mode": "all",
        "revision": "current",
        "required_roles": ["founder", "implementer", "tester"],
    }:
        raise WorkflowTemplateError("invalid_template_definition")
    request_changes = _closed_dict(root["request_changes"], {"action"})
    if request_changes != {"action": "return-to-author"}:
        raise WorkflowTemplateError("invalid_template_definition")
    return _canonical_json(root, code="invalid_template_definition")


def _compile_document_definition(definition: object) -> dict:
    """Compile a matched finite document family without principal authority."""
    root = _closed_dict(definition, {
        "kind", "schema_version", "description", "author", "output", "reviewers",
        "outcomes", "approval", "request_changes", "submission",
    })
    if (type(root["schema_version"]) is not int or root["schema_version"] not in (2, 3)
            or root["kind"] != "document-review"):
        raise WorkflowTemplateError("invalid_template_definition")
    for description in (root["description"], _closed_dict(
            root["output"], {"primitive", "description"})["description"]):
        if not isinstance(description, str) or not description.strip() or len(description) > 2000:
            raise WorkflowTemplateError("invalid_template_definition")
    if root["output"]["primitive"] != "immutable-document-revision":
        raise WorkflowTemplateError("invalid_template_definition")
    author = _closed_dict(root["author"], {"role", "kind"})
    _component(author["role"], code="invalid_template_definition")
    if author["kind"] != "agent":
        raise WorkflowTemplateError("invalid_template_definition")
    reviewers = root["reviewers"]
    if not isinstance(reviewers, list) or not 1 <= len(reviewers) <= 3:
        raise WorkflowTemplateError("invalid_template_definition")
    kinds = {author["role"]: "agent"}
    reviewer_roles = []
    for value in reviewers:
        reviewer = _closed_dict(value, {"role", "kind"})
        role = _component(reviewer["role"], code="invalid_template_definition")
        if role in kinds or reviewer["kind"] not in ("agent", "human"):
            raise WorkflowTemplateError("invalid_template_definition")
        kinds[role] = reviewer["kind"]
        reviewer_roles.append(role)
    if list(kinds.values()).count("human") > 1:
        raise WorkflowTemplateError("invalid_template_definition")
    outcomes = root["outcomes"]
    if (not isinstance(outcomes, list) or not 1 <= len(outcomes) <= 2
            or any(value not in ("approved", "changes_requested") for value in outcomes)
            or len(set(outcomes)) != len(outcomes) or "approved" not in outcomes):
        raise WorkflowTemplateError("invalid_template_definition")
    approval = _closed_dict(root["approval"], {"mode", "revision", "required_roles"})
    if (approval["mode"] != "all" or approval["revision"] != "current"
            or approval["required_roles"] != reviewer_roles):
        raise WorkflowTemplateError("invalid_template_definition")
    if "changes_requested" in outcomes:
        if _closed_dict(root["request_changes"], {"action", "revision", "invalidate"}) != {
                "action": "return-to-author", "revision": "new", "invalidate": "all-prior-receipts"}:
            raise WorkflowTemplateError("invalid_template_definition")
    elif root["request_changes"] is not None:
        raise WorkflowTemplateError("invalid_template_definition")
    version = root["schema_version"]
    submission = _closed_dict(root["submission"], {"timing", "delivery"} if version == 3 else {"timing"})
    if version == 3 and submission["delivery"] != "current-author-handoff@1":
        raise WorkflowTemplateError("invalid_template_definition")
    if submission["timing"] not in ("on-completion", "while-active-or-completed"):
        raise WorkflowTemplateError("invalid_template_definition")
    # Store the operator's ordering. Neither a name nor a numerical publication
    # version participates in policy selection.
    return dict(format=f"workflow-document-contract@{version}", author_role=author["role"],
                role_kinds=kinds, reviewer_roles=reviewer_roles, output=root["output"],
                outcomes=outcomes, approval=approval, request_changes=root["request_changes"],
                submission=submission)


def _compile_artifact_definition(definition: object) -> dict:
    """Finite @4 data contract; kind selection never confers repository access."""
    root = _closed_dict(definition, {
        "kind", "schema_version", "description", "author", "output", "reviewers",
        "outcomes", "approval", "request_changes", "submission",
    })
    output = _closed_dict(root["output"], {"primitive", "description", "accepted_kinds"})
    if (type(root["schema_version"]) is not int or root["schema_version"] != 4
            or root["kind"] != "artifact-review"
            or output["primitive"] != "immutable-artifact-revision"
            or type(output["accepted_kinds"]) is not list
            or len(output["accepted_kinds"]) != 1
            or output["accepted_kinds"][0] not in ("document", "code-change")):
        raise WorkflowTemplateError("invalid_template_definition")
    # Share finite policy validation, preserving the historical compiler and
    # serializer. The @4 output remains explicit and is never content-sniffed.
    policy = _compile_document_definition(dict(root, kind="document-review", schema_version=3,
        output=dict(primitive="immutable-document-revision", description=output["description"])))
    return dict(policy, format="workflow-artifact-contract@4", output=output)


def _validate_definition(definition: object) -> bytes:
    if isinstance(definition, dict) and type(definition.get("schema_version")) is int and definition["schema_version"] == 4:
        _compile_artifact_definition(definition)
        return _canonical_json(definition, code="invalid_template_definition")
    if isinstance(definition, dict) and type(definition.get("schema_version")) is int and definition["schema_version"] in (2, 3):
        _compile_document_definition(definition)
        return _canonical_json(definition, code="invalid_template_definition")
    return _validate_legacy_definition(definition)


def _definition_pins(definition: dict) -> tuple[str, str, str]:
    if type(definition.get("schema_version")) is int and definition["schema_version"] in (2, 3, 4):
        version = definition["schema_version"]
        return f"workflow-compiler@{version}", f"workflow-validator@{version}", f"operator-input@{version}"
    return _COMPILER_PIN, _VALIDATOR_PIN, _SOURCE_PIN


def _validate_definition_pins(definition: object, *, compiler_pin: str,
                              validator_pin: str, source_pin: str) -> bytes:
    raw = _validate_definition(definition)
    if (compiler_pin, validator_pin, source_pin) != _definition_pins(definition):
        raise WorkflowTemplateError("invalid_template_definition")
    return raw


def _document_contract(template: WorkflowTemplateVersion) -> dict | None:
    """Read the retained definition and exact family, including during replay."""
    try:
        definition = json.loads(template.definition_bytes)
        raw = _validate_definition_pins(definition, compiler_pin=template.compiler_pin,
                                        validator_pin=template.validator_pin, source_pin=template.source_pin)
        if raw != template.definition_bytes:
            raise WorkflowTemplateError("template_storage_corrupt")
        if _definition_pins(definition)[0] in ("workflow-compiler@2", "workflow-compiler@3"):
            return _compile_document_definition(definition)
        if template.compiler_pin == "workflow-compiler@4":
            raise WorkflowTemplateError("template_storage_corrupt")
        return None
    except (ValueError, TypeError, UnicodeError) as exc:
        raise WorkflowTemplateError("template_storage_corrupt") from exc


def _review_contract(template: WorkflowTemplateVersion) -> dict | None:
    """Select an exact closed family; legacy documents keep their own contract."""
    if template.compiler_pin != "workflow-compiler@4":
        return _document_contract(template)
    try:
        definition = json.loads(template.definition_bytes)
        raw = _validate_definition_pins(definition, compiler_pin=template.compiler_pin,
            validator_pin=template.validator_pin, source_pin=template.source_pin)
        if raw != template.definition_bytes:
            raise ValueError("canonical bytes")
        return _compile_artifact_definition(definition)
    except (ValueError, TypeError, UnicodeError) as exc:
        raise WorkflowTemplateError("template_storage_corrupt") from exc


def _component(value: object, *, code: str) -> str:
    if not isinstance(value, str) or _COMPONENT.fullmatch(value) is None:
        raise WorkflowTemplateError(code)
    return value


def _namespace(org_slug: str, team_slug: str) -> str:
    org = _component(org_slug, code="invalid_template_namespace")
    team = _component(team_slug, code="invalid_template_namespace")
    return f"org/{org}/team/{team}"


def _stable_id(kind: str, *parts: object) -> str:
    digest = hashlib.sha256(
        _canonical_json([kind, *parts], code="invalid_template_request")
    ).hexdigest()
    return f"{kind}:{digest}"
