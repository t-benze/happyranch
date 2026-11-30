"""Private version-selected execution predicates over local coding inventories.

No storage, transaction, readiness or authority owner lives here. Callers must
reconstruct mappings/imports in their own snapshot; no result is cached.
"""
from __future__ import annotations

from typing import Any

from runtime.workflows._read_exhaustion import check as _budget_check
