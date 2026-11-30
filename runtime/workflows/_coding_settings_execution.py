"""Private version-selected execution predicates over local coding inventories.

No storage, transaction, readiness or authority owner lives here. Callers must
reconstruct mappings/imports in their own snapshot; no result is cached.
"""
from __future__ import annotations

from typing import Any

from runtime.workflows._read_exhaustion import check as _budget_check

from runtime.workflows.coding_saved_records import _check


def _read_json(raw: bytes, budget: Any, limit: int = 1048576) -> Any:
    """Reserve bounded decoded/canonical copies BEFORE nested JSON expansion."""
    from runtime.workflows.coding_authority_history import _decoded
    from runtime.workflows.coding_saved_records import _json
    _check(type(raw) is bytes and 0 < len(raw) <= limit)
    charge = 4 * len(raw)
    _budget_check(charge <= budget.remaining_bytes, _check, budget, 'bytes', charge, budget.remaining_bytes)
    budget.consumed += charge
    return _decoded(_json(raw, limit), budget)


def _settings_family(command: dict) -> bool:
    tag = command['format']
    _check(tag in ('workflow-coding-start@1', 'workflow-coding-start@2'))
    _check(('settings' in command) == (tag == 'workflow-coding-start@2'))
    return tag == 'workflow-coding-start@2'


def _configuration(mapping: dict, snapshot: dict, command: dict, budget: Any) -> None:
    if _settings_family(command):
        from runtime.workflows._coding_settings_records import human_configuration
        human_configuration(mapping, snapshot, budget)
    else:
        from runtime.workflows._coding_role_records import configuration
        configuration(mapping, snapshot)
