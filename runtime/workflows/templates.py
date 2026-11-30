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
