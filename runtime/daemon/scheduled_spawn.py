"""The shared, synchronous writer for scheduled fires and work-hour wakes."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import TYPE_CHECKING

from fastapi import HTTPException

from runtime.models import TaskRecord
from runtime.orchestrator.producer_move import owner_for
from runtime.orchestrator.team_move import DeferredTeamMove
from runtime.task_attribute_admission import validate_initial_attributes, write_initial_attributes_uncommitted

if TYPE_CHECKING:
    from runtime.daemon.scheduled_transcripts import Publication
    from runtime.daemon.org_state import OrgState
    from runtime.infrastructure.database import Database


@contextmanager
def occurrence_writer(db: Database, publication: Publication | None = None) -> Iterator[None]:
    """Serialize final selection through commit. Never adopt a caller's transaction."""
    move = getattr(db, "_team_move_coordinator", None)
    with move.gate if move is not None else nullcontext(), db._lock:
        db.execute("BEGIN IMMEDIATE")
        try:
            yield
            db.commit()
        except BaseException:
            db.rollback()
            if publication is not None:
                publication.publish(aborted=True)
            raise
    # The callback still holds org.db_lock. Release the native writer
    # before destination I/O, including when the filesystem is unavailable.
    if publication is not None:
        publication.publish()


def spawn_team(org: OrgState, agent: str) -> str:
    registry = org.teams
    if registry is None:
        raise HTTPException(status_code=400, detail={"code": "unknown_team", "valid": []})
    team = registry.team_for_agent(agent) or registry.team_for_manager(agent)
    if team is None:
        raise HTTPException(status_code=409, detail={"code": "agent_team_unresolved", "agent": agent})
    return team


def live_owner(db: Database, kind: str, key: str) -> object | None:
    with db._lock:
        admission = owner_for(db)
        return admission.live.get((kind, key)) if admission else None


def recheck_owner(org: OrgState, kind: str, key: str, agent: str, team: str,
                  registry: object, owner: object | None) -> None:
    """The registry can be replaced or its contents changed during admission."""
    current = spawn_team(org, agent)
    if org.teams is not registry or team != current or live_owner(org.db, kind, key) is not owner:
        raise DeferredTeamMove("team_move_producer_owner_changed")
    admission = owner_for(org.db)
    if owner is not None:
        admission.revalidate_uncommitted(owner)
    elif admission is not None:
        # On restart live is empty even for a deferred or uncertain producer.
        # Reuse the native source-filtered decoder (its keyword is historical).
        try:
            states = admission.store.history_uncommitted(dream_id=key)
        except (ValueError, TypeError) as exc:
            raise DeferredTeamMove("team_move_producer_evidence_unavailable") from exc
        if admission.preserve_uncommitted(kind, key, agent, states=states):
            raise DeferredTeamMove("team_move_producer_owner_unsettled")


def insert_root(db: Database, agent: str, team: str, brief: str) -> str:
    """Mirror insert_task's creation path without its unconditional commit."""
    validate_initial_attributes(db, {})
    task = TaskRecord(id=db.next_task_id(), brief=brief, team=team, assigned_agent=agent)
    db._insert_task_uncommitted(task)
    write_initial_attributes_uncommitted(db, task.id, {}, actor_id="daemon", actor_kind="system")
    return task.id
