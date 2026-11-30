"""Current native terminal observations; retired Coding execution is removed."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from runtime.workflows.coding_saved_records import _check


def stamp() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _native_value(value: Any) -> Any:
    """Bounded dataclass observations, never exception prose or opaque controls."""
    from enum import Enum
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _native_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native_value(v) for v in value]
    _check(value is None or type(value) in (str, bool, int, float))
    return value


def terminal_observation(outcome: Any) -> dict | None:
    if outcome is None:
        return None
    request = outcome.request
    return dict(request=dict(org=request.org, invocation_kind=request.invocation_kind,
            logical_id=request.logical_id, executor_profile=request.executor_profile,
            enqueued_at=request.enqueued_at, retry_attempt=request.retry_attempt, agent_id=request.agent_id),
        terminal_reason=outcome.terminal_reason.value, attempt=outcome.attempt,
        receipt=None if outcome.receipt is None else _native_value(asdict(outcome.receipt)),
        cleanup_error=outcome.cleanup_error)
