"""Current native terminal observations; retired Coding execution is removed."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from typing import Any

from pydantic import BaseModel

from runtime.workflows.coding_saved_records import _check


def _native_value(value: Any) -> Any:
    """Bounded dataclass observations, never exception prose or opaque controls."""
    from enum import Enum
    if isinstance(value, BaseModel):
        return _native_value(value.model_dump(mode="python"))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _native_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native_value(v) for v in value]
    _check(value is None or type(value) in (str, bool, int, float))
    return value


def _summary(value: Any) -> dict:
    """Digest complete canonical data, never a prefix masquerading as a census."""
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True, allow_nan=False).encode("ascii")
    return dict(summarized=True, count=len(value), sha256=hashlib.sha256(raw).hexdigest())


def receipt_observation(receipt: Any) -> dict | None:
    """Compact observational carrier; the original receipt remains authoritative.

    Collection cardinality and path length cannot expand this projection. In
    particular, survivors is [] iff the complete original collection is empty.
    Summaries grant no cleanup or process-signalling authority.
    """
    if receipt is None:
        return None
    value = _native_value(asdict(receipt))
    for key in ("sample_gaps", "enforcement_events", "survivors"):
        items = value[key]
        value[key] = [] if not items else [_summary(items)]
    observation = value["cleanup_observation"]
    if observation is not None:
        summary = _summary(observation)
        # Fixed scalar facts retain every input to the observation's quiescence
        # predicate. Long identities/paths and individual processes are digested.
        for key in ("started_at", "finished_at", "active_state", "sub_state", "unit_result",
                    "unit_terminal", "membership", "cgroup_result", "identity_matches",
                    "process_checks_complete"):
            summary[key] = observation[key]
        summary["members_count"] = len(observation["members"])
        for key in ("original_checks", "survivor_checks"):
            summary[key] = {result: sum(p["result"] == result for p in observation[key])
                for result in ("absent", "dead", "different_process", "live", "unreadable")}
        summary["quiescent"] = receipt.cleanup_observation.quiescent
        value["cleanup_observation"] = summary
    return value


def terminal_observation(outcome: Any) -> dict | None:
    if outcome is None:
        return None
    request = outcome.request
    observation = dict(request=dict(org=request.org, invocation_kind=request.invocation_kind,
            logical_id=request.logical_id, executor_profile=request.executor_profile,
            enqueued_at=request.enqueued_at, retry_attempt=request.retry_attempt, agent_id=request.agent_id),
        terminal_reason=outcome.terminal_reason.value, attempt=outcome.attempt,
        receipt=None if outcome.receipt is None else receipt_observation(outcome.receipt),
        cleanup_error=outcome.cleanup_error)

    from runtime.workflows.sequential_dispatch import _native_metadata
    _native_metadata(request.logical_id, request.agent_id, "", observation)
    return observation
