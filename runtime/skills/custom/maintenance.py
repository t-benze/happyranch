"""Roster-based custom-skill maintenance and atomic ownership audit."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from runtime.orchestrator.teams import TeamsRegistry

logger = logging.getLogger(__name__)


def owner_team_for_agent(teams: TeamsRegistry, agent: str | None) -> str | None:
    """Prefer a manager's unambiguous managed team; never guess among teams."""
    if not isinstance(agent, str) or not agent.strip():
        return None
    managed = teams.teams_for_manager(agent)
    if managed:
        return managed[0] if len(managed) == 1 else None
    return teams.team_for_agent(agent)


def authorization_basis(row: Mapping[str, Any], agent: str | None, teams: TeamsRegistry) -> str | None:
    """Explain append authority using current roster IDs, not display names."""
    if not isinstance(agent, str) or not agent.strip():
        return None
    if row["origin_kind"] == "agent":
        if row["origin_agent"] == agent and teams.team_for_agent(agent) is not None:
            return "origin"
        owner_team = row["owner_team"]
        if owner_team in teams.teams() and teams.executable_manager_for_team(owner_team) == agent:
            return "team_manager"
    if row["maintainer_agent"] == agent:
        return "maintainer"
    return None


def audit_change(db: Any, row: Mapping[str, Any], *, actor: str, reason: str,
                 owner_team: str | None, maintainer_agent: str | None) -> None:
    """Use the existing skills config scope; caller owns commit/rollback."""
    db.insert_audit_log_uncommitted(
        task_id="config:skills", agent=actor, action="custom_skill_maintenance_changed",
        payload={
            "skill_id": row["id"], "org_slug": row["org_slug"], "slug": row["slug"],
            "reason": reason,
            "before": {"owner_team": row["owner_team"], "maintainer_agent": row["maintainer_agent"]},
            "after": {"owner_team": owner_team, "maintainer_agent": maintainer_agent},
        },
    )


def backfill_owner_teams(db: Any, teams: TeamsRegistry, *, org_slug: str) -> int:
    """Idempotently attribute legacy agent rows after the startup roster loads."""
    changed = 0
    with db._lock:
        conn = db._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute(
                "SELECT * FROM custom_skills WHERE org_slug=? AND origin_kind='agent' AND owner_team IS NULL",
                (org_slug,),
            ).fetchall()
            for row in rows:
                team = owner_team_for_agent(teams, row["origin_agent"])
                if team is None:
                    logger.warning("Custom skill %s: owner team unresolved for origin %s",
                                   row["id"], row["origin_agent"])
                    continue
                conn.execute("UPDATE custom_skills SET owner_team=? WHERE id=? AND owner_team IS NULL",
                             (team, row["id"]))
                audit_change(db, row, actor="system", reason="owner_team_backfill",
                             owner_team=team, maintainer_agent=row["maintainer_agent"])
                changed += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return changed
