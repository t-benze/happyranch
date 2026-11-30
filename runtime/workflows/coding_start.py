"""Shared Coding error boundary; retired start service has been removed."""
from __future__ import annotations

import sqlite3
from typing import Any
from dataclasses import asdict
from datetime import datetime, timezone

from runtime.models import BlockKind, CompletionReport, NextStep, TaskRecord, TaskStatus
from runtime.infrastructure.db.tasks import RetryClaim
from runtime.workflows.authority import AuthorityAdmissionCapture
from runtime.orchestrator import prompt_loader
from runtime.orchestrator.org_config import load_org_config
from runtime.orchestrator.task_pause import current_invocation
from runtime.workflows.sequential_release import SequentialReleaseUnavailable, refuse_legacy_fresh_start


class CodingStartError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
