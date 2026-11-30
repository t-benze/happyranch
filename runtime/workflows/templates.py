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


def _stable_id(kind: str, *parts: object) -> str:
    digest = hashlib.sha256(
        _canonical_json([kind, *parts], code="invalid_template_request")
    ).hexdigest()
    return f"{kind}:{digest}"
