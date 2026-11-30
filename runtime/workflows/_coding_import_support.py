"""Native admission support for fixed release import; no capability producer.

Preserve Founder admission and SELECT-only snapshot ordering. Central scoped
storage validation retains supported historical families without requiring
issuance. Generic authority keeps its independent whole-database references.
"""
from __future__ import annotations

import base64
import hashlib
import sqlite3
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Iterator

from runtime.workflows.authority import AuthorityAdmissionCapture, WorkflowAuthorityError
from runtime.workflows.profile_coordinator import ProfileCoordinatorError

if TYPE_CHECKING:
    from runtime.infrastructure.workflow_coding_schema import _CodingInventory
    from runtime.workflows.coding_authority_history import _Budget
