"""Read-only projection of the current task escalation episode."""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.infrastructure.database import Database

from pydantic import BaseModel


class EscalationReason(BaseModel):
    """Founder-facing reason for the current escalation episode."""

    primary: str | None
    refusal_code: str | None
    secondary: str | None
    decision_requested: str | None = None
    recommendation: str | None = None


AUTHORITY_V2_REFUSAL_EXPLANATIONS: dict[str, str] = {
    "policy_no_continue": "The recorded assessment did not authorize automatic continuation.",
    "interrupted_pre_final": (
        "Automatic continuation was interrupted before it finished, so this was escalated to you."
    ),
    "claim_failed": (
        "The authority attempt couldn't claim its decision record, so this was escalated to you."
    ),
    "claim_audit_missing": (
        "The authority attempt's claim audit couldn't be confirmed, so this was escalated to you."
    ),
    "evaluation_failed": (
        "The authority evaluation couldn't be completed, so this was escalated to you."
    ),
    "evaluation_audit_missing": (
        "The authority evaluation audit couldn't be confirmed, so this was escalated to you."
    ),
    "consume_failed": (
        "The authority decision couldn't be consumed, so this was escalated to you."
    ),
    "consume_audit_missing": (
        "The authority decision's consume audit couldn't be confirmed, "
        "so this was escalated to you."
    ),
    "final_commit_failed": (
        "Automatic continuation couldn't be committed, so this was escalated to you."
    ),
    "identity_mismatch": (
        "The authority attempt no longer matched the active task session, "
        "so this was escalated to you."
    ),
    "owner_lost": (
        "The authority attempt lost ownership before it finished, so this was escalated to you."
    ),
    "cancelled": (
        "The task was cancelled before automatic continuation finished, "
        "so this was escalated to you."
    ),
    "decision_dispatch_interrupted": (
        "Automatic decision dispatch was interrupted, so this was escalated to you."
    ),
}


def escalation_preview(payload: dict, *, mask_prose: Callable[[str], str] = str) -> str:
    """Keep transcript previews bounded per field, including the automatic explanation."""
    group = payload.get("escalation_reason")
    if not isinstance(group, dict):
        reason = payload.get("reason")
        return mask_prose(reason).strip()[:240] if isinstance(reason, str) else ""
    return "\n".join(
        f"{label}: {mask_prose(group[key])[:240]}" for key, label in (
            ("primary", "Reason"), ("decision_requested", "Decision requested"),
            ("recommendation", "Recommendation"), ("secondary", "Automatic escalation"),
        ) if isinstance(group.get(key), str) and group[key]
    )


def escalation_result(db: Database, audit: dict) -> dict | None:
    """Bind the committed episode, never the last result or last authored ask."""
    payload = audit.get("payload") or {}
    tid, agent = audit["task_id"], audit["agent"]
    sid, result_id = payload.get("session_id"), payload.get("result_id")
    if payload.get("reason") == "authority_v2_refusal":
        attempt_id = payload.get("attempt_id")
        if not isinstance(attempt_id, str):
            return None
        proof = db.fetch_one_readonly(
            "SELECT result_id FROM authority_policy_v2_attempts WHERE attempt_id=? AND root_task_id=?",
            (attempt_id, tid))
        if not proof or not db.escalation_read_fits(tid, result_id=proof["result_id"]):
            return None
        attempt = db.get_authority_policy_v2_attempt_for_result(proof["result_id"], for_display=True)
        if (not attempt or attempt.attempt_id != attempt_id or attempt.root_task_id != tid
                or attempt.manager_agent != agent or attempt.finalization_state != "refused"
                or attempt.refusal_code != payload.get("refusal_code")):
            return None
        sid, result_id = attempt.manager_session_id, attempt.result_id
    elif type(result_id) is int and not db.escalation_read_fits(tid, result_id=result_id):
        return None
    if not isinstance(sid, str) or type(result_id) is not int:
        return None
    row = db.fetch_one_readonly(
        """SELECT r.*, t.orchestration_step_count AS current_step FROM task_results r JOIN tasks t ON t.id=r.task_id
           WHERE r.id=? AND r.task_id=? AND r.agent=? AND r.session_id=?
             AND t.assigned_agent=r.agent AND t.current_session_id=r.session_id
             AND t.status='escalated' AND t.parent_task_id IS NULL""",
        (result_id, tid, agent, sid))
    return dict(row) if row else None


def _legacy_summary_reason(result: dict, rows: Sequence[dict], current: dict) -> str | None:
    """Only the old JSON fallback, corroborated by this exact logged step."""
    from runtime.models import NextStep
    try:
        carrier = json.loads(result["decision_json"] or "{}")
        if not isinstance(carrier, dict) or carrier.keys() - {"_manager_self_evaluation", "_authority_v2_admission"}:
            return None
        decision = NextStep.model_validate(json.loads(result["output_summary"]))
    except (ValueError, TypeError, RecursionError):
        return None
    if decision.action != "escalate" or not decision.reason or decision.escalation:
        return None
    for row in reversed(rows):
        if row["id"] >= current["id"]:
            continue
        if row["action"] == "escalation":
            break
        if row["action"] == "orchestration_step":
            step = row.get("payload") or {}
            if not isinstance(step, dict):
                return None
            logged = step.get("decision")
            if (row.get("agent") == "orchestrator" and type(step.get("step_number")) is int
                    and step["step_number"] == result["current_step"] and isinstance(logged, dict)
                    and logged.get("action") == "escalate" and logged.get("reason") == decision.reason
                    and not logged.get("escalation")):
                return decision.reason
            break
    return None


def derive_current_escalation_reason(
    *,
    task_status: str,
    audit_rows: Sequence[dict],
    db: Database | None = None,
    proof: tuple[int, dict | None] | None = None,
) -> EscalationReason | None:
    """Derive only from the current escalation episode.

    Prefer the exact committed result. Only historical episodes can
    consult preceding steps within consecutive escalation audit IDs.
    """
    if task_status != "escalated":
        return None

    rows = sorted(audit_rows, key=lambda row: int(row.get("id", 0)))
    escalations = [row for row in rows if row.get("action") == "escalation"]
    if not escalations:
        return EscalationReason(primary=None, refusal_code=None, secondary=None)

    current = escalations[-1]
    unavailable = (f"Could not verify the current escalation for {current['task_id']}. "
                   "Inspect the original task result and audit before resolving.")
    if current.get("unavailable"):
        return EscalationReason(primary=None, refusal_code=None, secondary=unavailable)
    payload = current.get("payload") or {}
    stored_reason = payload.get("reason") or payload.get("question")
    ordinary_reason = stored_reason if isinstance(stored_reason, str) and stored_reason else None
    if payload.get("reason_code") in ("invalid_escalation", "unreadable_completion"):
        return EscalationReason(primary=None, refusal_code=None, secondary=ordinary_reason)
    if db is not None and ("attempt_id" in payload or "result_id" in payload):
        result = proof[1] if proof and proof[0] == current["id"] else escalation_result(db, current)
        code = payload.get("refusal_code")
        explanation = AUTHORITY_V2_REFUSAL_EXPLANATIONS.get(code, code) if isinstance(code, str) else None
        if result:
            from runtime.orchestrator.orchestrator import completion_report_from_result_row
            try:
                decision = completion_report_from_result_row(current["task_id"], result).decision
            except (ValueError, TypeError, RecursionError):
                return EscalationReason(primary=None, refusal_code=code,
                    secondary=explanation or "The stored escalation result could not be read.")
            if decision is None and code:
                return EscalationReason(primary=_legacy_summary_reason(result, rows, current),
                                        secondary=explanation, refusal_code=code)
            if decision and decision.action == "escalate":
                parts = decision.escalation
                if parts and parts.reason == decision.reason and (code or ordinary_reason == parts.reason):
                    return EscalationReason(primary=parts.reason, refusal_code=code, secondary=explanation,
                                            decision_requested=parts.decision_requested,
                                            recommendation=parts.recommendation)
                if code and not parts:
                    return EscalationReason(primary=decision.reason, secondary=explanation, refusal_code=code)
        return EscalationReason(primary=None, refusal_code=code,
                                secondary=explanation or unavailable)
    if ordinary_reason != "authority_v2_refusal":
        return EscalationReason(
            primary=ordinary_reason,
            refusal_code=None,
            secondary=None,
        )

    refusal_code_value = payload.get("refusal_code")
    refusal_code = (
        refusal_code_value
        if isinstance(refusal_code_value, str) and refusal_code_value
        else None
    )
    previous_escalation_id = (
        int(escalations[-2].get("id", 0)) if len(escalations) > 1 else 0
    )
    current_escalation_id = int(current.get("id", 0))
    primary: str | None = None
    for row in reversed(rows):
        row_id = int(row.get("id", 0))
        if not (previous_escalation_id < row_id < current_escalation_id):
            continue
        if row.get("action") != "orchestration_step":
            continue
        decision = (row.get("payload") or {}).get("decision")
        if not isinstance(decision, dict) or decision.get("action") != "escalate":
            continue
        if decision.get("escalation") is not None:
            break  # Structured decisions require a proven result, even on interruption.
        reason = decision.get("reason")
        if isinstance(reason, str) and reason:
            primary = reason
            break

    secondary = (
        AUTHORITY_V2_REFUSAL_EXPLANATIONS.get(refusal_code, refusal_code)
        if refusal_code is not None
        else None
    )
    return EscalationReason(
        primary=primary,
        refusal_code=refusal_code,
        secondary=secondary,
    )
