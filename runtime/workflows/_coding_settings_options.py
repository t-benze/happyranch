"""Bounded configuration selectors, never repository observations or grants."""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from runtime.infrastructure.workflow_coding_schema import _CodingInventory
    from runtime.workflows.authority import AuthorityAdmissionCapture
    from runtime.workflows.coding_settings import CodingSettingsStore
