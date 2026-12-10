"""Read ordinary-session timeout evidence without reconstructing configuration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.infrastructure.database import Database
    from runtime.daemon.sessions import SessionTracker


class SessionDeadlineUnavailable(ValueError):
    """No authentic, current ordinary attempt deadline is available."""


def read_session_deadline(
    db: Database, sessions: SessionTracker, *, org_slug: str, task_id: str, agent: str, session_id: str,
) -> dict:
    # Same binding lease as existing live-session readers. Never treat the
    # persisted current_session_id (which survives terminal) as running proof.
    with sessions.binding_lease(task_id, agent), db._memory_collection_read_budget(), db.coherent_read_view():
        context = sessions.get_context_by_session(session_id)
        if context is None:
            raise SessionDeadlineUnavailable("session_missing_or_not_running")
        if context != (org_slug, task_id, agent):
            raise SessionDeadlineUnavailable("session_task_or_agent_mismatch")
        if sessions.is_recovery_session(task_id, agent, session_id):
            raise SessionDeadlineUnavailable("ordinary_session_required")
        task = db.execute(
            "SELECT status, assigned_agent, current_session_id FROM tasks WHERE id = ?", (task_id,),
        ).fetchone()
        if task is None or task["status"] != "in_progress":
            raise SessionDeadlineUnavailable("task_missing_or_not_running")
        if task["assigned_agent"] != agent or task["current_session_id"] != session_id:
            raise SessionDeadlineUnavailable("session_task_or_agent_mismatch")
        row = db.execute(
            "SELECT id, payload FROM audit_log WHERE task_id = ? AND agent = ? "
            "AND action = 'session_communicate_deadline' ORDER BY id DESC LIMIT 1", (task_id, agent),
        ).fetchone()
        if row is None:
            raise SessionDeadlineUnavailable("session_deadline_evidence_missing")
        try:
            if not isinstance(row["payload"], str) or len(row["payload"].encode()) > 16384:
                raise ValueError
            evidence = json.loads(row["payload"])
            if not isinstance(evidence, dict):
                raise ValueError
            if evidence.get("task_id") != task_id or evidence.get("session_id") != session_id:
                raise SessionDeadlineUnavailable("session_deadline_evidence_mismatch")
            pid = evidence["executor_pid"]
            if type(pid) is not int or pid <= 0 or pid != sessions.get_pid(task_id, agent):
                raise SessionDeadlineUnavailable("session_deadline_attempt_mismatch")
            attempt = evidence["attempt_id"]
            timeout = evidence["timeout_seconds"]
            if (not isinstance(attempt, str) or len(attempt) != 32
                    or any(char not in "0123456789abcdef" for char in attempt)
                    or type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout <= 0):
                raise ValueError
            observed = datetime.fromisoformat(evidence["observed_at"])
            deadline = datetime.fromisoformat(evidence["deadline_at"])
            if (observed.utcoffset() is None or deadline.utcoffset() is None
                    or deadline != observed + timedelta(seconds=timeout)):
                raise ValueError
            if deadline <= datetime.now(timezone.utc):
                raise SessionDeadlineUnavailable("session_deadline_expired")
        except SessionDeadlineUnavailable:
            raise
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise SessionDeadlineUnavailable("session_deadline_evidence_malformed") from exc
        return {**evidence, "agent": agent, "audit_id": row["id"]}
