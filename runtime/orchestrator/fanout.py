"""Native fan-out (parallel) — state model + pure-logic helpers.

A task owner declares parallel children in one decision. The orchestrator
parks the parent while the children run and wakes it once to see their
outcomes. Dispatch and database reads live in fanout_dispatch.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass


# --- Constants (founder-ratified) ---

MAX_FANOUT_WIDTH = 8   # hard cap, parse-time rejection, no silent truncation (resource bound)


# --- FanoutState (in-flight metadata stored on tasks.active_fanout) ---


@dataclass
class FanoutState:
    """In-flight fan-out metadata stored as JSON on tasks.active_fanout.

    Set atomically with child spawns; cleared on successful join claim
    or terminal parent close. Exists so the manager's wake prompt can
    reconstruct structured join context without re-deriving it from raw
    task records.

    The persisted status is ``"spawned"`` while the parent waits for the join.
    """
    children_ids: list[str]
    children_details: list[dict]  # Full child payloads in children_ids order.
    width: int
    manager_agent: str
    join_summary: str | None = None
    status: str = "spawned"

    def serialize(self) -> str:
        return json.dumps({
            "children_ids": self.children_ids,
            "children_details": self.children_details,
            "width": self.width,
            "manager_agent": self.manager_agent,
            "join_summary": self.join_summary,
            "status": self.status,
        })

    @classmethod
    def deserialize(cls, payload: str) -> FanoutState:
        data = json.loads(payload)
        return cls(
            children_ids=list(data["children_ids"]),
            children_details=list(data.get("children_details", [])),
            width=data["width"],
            manager_agent=data["manager_agent"],
            join_summary=data.get("join_summary"),
            status=data.get("status", "spawned"),
        )

    @classmethod
    def child_ids(cls, payload: str) -> list[str]:
        """Read ordered child IDs for membership, indexing and join checks."""
        return cls.deserialize(payload).children_ids


# --- Join context rendering ---


@dataclass
class ChildJoinInfo:
    """Per-child result collected from the DB for join context rendering."""
    id: str
    agent: str
    status: str
    verdict: str | None
    confidence: int
    summary_excerpt: str | None
    output_dir: str | None
    failure_note: str | None


def build_fanout_join_context(
    *,
    parent_task_id: str,
    fanout: FanoutState,
    child_results: list[ChildJoinInfo],
) -> str:
    """Render the structured join context block appended to the manager's
    wake prompt after all fan-out children are terminal.

    The block lists each child with its outcome (status, agent, verdict,
    confidence, summary excerpt, output_dir, and failure note where
    relevant). The manager uses this to ground its next decision.
    """
    lines: list[str] = [
        "=== FAN-OUT JOIN CONTEXT (system) ===",
        f"All {fanout.width} fan-out children of {parent_task_id} are terminal.",
        "",
    ]
    for i, child in enumerate(child_results, start=1):
        lines.append(f"  [{i}/{fanout.width}] {child.id} ({child.agent})")
        lines.append(f"       Status: {child.status}")
        if child.verdict:
            lines.append(f"       Verdict: {child.verdict}")
        lines.append(f"       Confidence: {child.confidence}")
        if child.summary_excerpt:
            lines.append(f"       Summary: {child.summary_excerpt}")
        if child.output_dir:
            lines.append(f"       Output dir: {child.output_dir}")
        if child.failure_note:
            lines.append(f"       Failure: {child.failure_note}")
        lines.append("")
    if fanout.join_summary:
        lines.append(f"Manager's join directive: {fanout.join_summary}")
        lines.append("")
    lines.append(
        "Inspect any child via `happyranch details <id>` or "
        "`happyranch audit <id>`. Decide the next step (delegate, "
        "done, escalate, or fanout again) based on these outcomes."
    )
    lines.append("")
    lines.append(
        "IMPORTANT: When re-delegating (retrying) any FAILED child above, "
        "you MUST set `revisit_of_task_id` on your delegate decision to "
        "the FAILED child's task id. Example: "
        '{"action": "delegate", "agent": "...", "prompt": "...", '
        '"revisit_of_task_id": "<FAILED child id>"}. '
        "Omitting this field when re-delegating to a failed-slice agent "
        "is a HARD REJECT — the orchestrator will deny the delegate and "
        "ask you to retry with the field set."
    )
    lines.append("=========================================")
    return "\n".join(lines)


def collect_child_join_info(
    children: list,
    *,
    child_reports: dict[str, dict | None] | None = None,
) -> list[ChildJoinInfo]:
    """Collect structured join info from a list of TaskRecord children.

    ``children`` is a list of TaskRecord objects for the fan-out's child
    tasks, fetched from the DB. Returns one ChildJoinInfo per child in the
    order provided (caller maintains fan-out ordering).

    ``child_reports`` is an optional dict mapping child task_id to its
    latest task_results row (as a dict). When provided, verdict and
    confidence are read from the persisted completion report instead of
    defaulting to None/80. This ensures the manager's join context reflects
    the actual child outcomes.
    """
    reports = child_reports or {}
    result: list[ChildJoinInfo] = []
    for child in children:
        # Summary excerpt: first 200 chars of note, or "(no summary)".
        note = child.note or ""
        excerpt = note[:200] if note else None
        report = reports.get(child.id)
        verdict = report.get("verdict") if report else None
        confidence = report.get("confidence_score", 80) if report else 80
        result.append(ChildJoinInfo(
            id=child.id,
            agent=child.assigned_agent or "unknown",
            status=child.status.value if hasattr(child.status, 'value') else str(child.status),
            verdict=verdict,
            confidence=confidence,
            summary_excerpt=excerpt,
            output_dir=child.final_output_dir,
            failure_note=note if child.status.value == "failed" else None,
        ))
    return result


# --- Validation helpers ---


def validate_fanout_decision(
    decision,  # NextStep
) -> str | None:
    """Validate a fanout decision. Returns None on success or an error string.

    Checks:
    - child count is between 2 and MAX_FANOUT_WIDTH
    - width_cap_ack matches actual child count
    - each nested then leg has an agent and prompt
    """
    n = len(decision.children)
    if n == 0:
        return "fanout requires at least one child"
    if n == 1:
        return "fanout with a single child: use delegate instead"
    if n > MAX_FANOUT_WIDTH:
        return f"fanout width {n} exceeds max {MAX_FANOUT_WIDTH}"
    if decision.width_cap_ack is None:
        return "fanout requires width_cap_ack to match child count"
    if decision.width_cap_ack != n:
        return (
            f"width_cap_ack ({decision.width_cap_ack}) does not match "
            f"actual child count ({n})"
        )
    for i, child in enumerate(decision.children):
        for j, leg in enumerate(child.then):
            if not leg.agent:
                return f"fanout child {i + 1}, then leg {j + 1}: missing agent"
            if not leg.prompt:
                return f"fanout child {i + 1}, then leg {j + 1}: missing prompt"
    return None


def fanout_child_targets(decision) -> list[str]:
    """Return direct child targets for team-scope validation."""
    return [child.agent for child in (decision.children or [])]
