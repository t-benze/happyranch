"""Independent closed cancellation replay; no writer after-image is authority."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any


def defer_ancestry(actual: dict, historical: dict, storage: Any, budget: Any) -> None:
    """Retain an unresolved equality obligation, never a validated row cache.

    Full replay can encounter an older graph before the later ancestor batch.
    Original predicates still use the unchanged capture. Complete batch closure
    below must authenticate the sole overlay and freshly reread current SQL.
    """
    from runtime.workflows.coding_start_history import same
    # This census is independent of mutation cascade and includes unchanged
    # causal rows. The actual locked cancellation writer consumes it too.
    budget.step()
    storage.cancellation_dependencies.add(historical['id'])
    if same(actual, historical):
        return
    from runtime.workflows.coding_revision import _copy_allowance
    _copy_allowance(historical, budget)
    storage.cancellation_comparisons.append(historical)
