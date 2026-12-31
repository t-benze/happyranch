"""Working-hours endpoints: founder list/show + the agent spawn callback.

Founder-facing GET routes (``status``/``list``/``show``) mirror the dream read
routes and get TypeScript mirrors under ``web/src/lib/api/``. The agent
``spawn`` callback is the single-line ``happyranch work-hours spawn --from-file``
target: it is **single-use and slot-scoped** (accepts only a ``running``
WORKHOUR-NNN), creates one root task per routine **targeted to the waking agent
as executor on its own team** (Q2: pre-set ``assigned_agent`` honored by
run_step), records the spawned ids on the work-hours row, and marks it
``completed``. Like the dream/thread callbacks it is not browser-callable,
so it has no web mirror.
"""
from __future__ import annotations

from runtime.org_secrets.content import admit_async
from runtime.org_secrets.output import current_snapshot, mask_db_text

from runtime.orchestrator.team_move import DeferredTeamMove

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from runtime.daemon.auth import require_token
from runtime.daemon.routes._org_dep import OrgDep
from runtime.daemon.runner import enqueue_task
from runtime.daemon.scheduled_spawn import insert_root, live_owner, occurrence_writer, recheck_owner, spawn_team
from runtime.daemon.scheduled_transcripts import Publication, write_transcript
from runtime.daemon.state import DaemonState
from runtime.daemon.work_hours_scheduler import next_wake_slots
from runtime.models import WorkHourRecord, WorkHourStatus
from runtime.orchestrator.org_config import (
    OrgConfigError,
    WorkingHoursConfig,
    resolve_org_setting_working_hours,
)
from runtime.orchestrator.routine_parser import MAX_ROUTINES_PER_WAKE

router = APIRouter(dependencies=[require_token()])


def _wh_to_dict(wh: WorkHourRecord) -> dict:
    return {
        "work_hour_id": wh.id,
        "agent_name": wh.agent_name,
        "local_date": wh.local_date,
        "slot": wh.slot,
        "mode": wh.mode.value,
        "scheduled_for": wh.scheduled_for.isoformat(),
        "started_at": wh.started_at.isoformat() if wh.started_at else None,
        "ended_at": wh.ended_at.isoformat() if wh.ended_at else None,
        "status": wh.status.value,
        "routine_count": wh.routine_count,
        "spawned_task_ids": wh.spawned_task_ids,
        "spawned_task_count": wh.spawned_task_count,
        "summary": wh.summary,
        "transcript_path": wh.transcript_path,
        "session_id": wh.session_id,
        "error": wh.error,
        "created_at": wh.created_at.isoformat(),
    }


def _write_wake_transcript(
    root: Path, wh: WorkHourRecord, *, summary: str, spawned_task_ids: list[str],
    pending: Publication | None = None, receipt: int = 0,
) -> Path:
    """Write a minimal wake transcript under ``<root>/work_hours/WORKHOUR-NNN.md``.

    The wake produces no long transcript (its only job is to dispatch), so the
    body is the wake's own ``summary``; the frontmatter carries the provenance
    the spec lists. Atomic replace mirrors ``DreamStore.write_transcript``.
    """
    target_dir = root / "work_hours"
    frontmatter = {
        "work_hour_id": wh.id,
        "agent_name": wh.agent_name,
        "local_date": wh.local_date,
        "slot": wh.slot,
        "mode": wh.mode.value,
        "status": WorkHourStatus.COMPLETED.value,
        "routine_count": wh.routine_count,
        "spawned_task_count": len(spawned_task_ids),
        "spawned_task_ids": spawned_task_ids,
    }
    return write_transcript(target_dir / f"{wh.id}.md", frontmatter, summary,
                            pending=pending, receipt=receipt)


@router.get("/work-hours/status")
def work_hours_status(slug: str, org: OrgDep, agent: str | None = None) -> dict:
    rows = org.db.work_hours.list(agent=agent, limit=20)
    return {"recent": [_wh_to_dict(w) for w in rows]}


@router.get("/work-hours")
def list_work_hours(slug: str, org: OrgDep, agent: str | None = None, limit: int = 50) -> dict:
    rows = org.db.work_hours.list(agent=agent, limit=limit)
    return {"work_hours": [_wh_to_dict(w) for w in rows]}


@router.get("/work-hours/next-wakes")
def work_hours_next_wakes(
    slug: str, org: OrgDep, agent: str, count: int = 5,
) -> dict:
    """Preview the next N wake timestamps for an agent's RESOLVED effective
    schedule (THR-035 / TASK-967). Additive, read-only: reuses the scheduler's
    slot grid via ``next_wake_slots`` — no scheduling side effects.

    Registered BEFORE ``/work-hours/{work_hour_id}`` so the literal ``next-wakes``
    path is not captured by the id route. An incomplete/invalid schedule is
    surfaced as a 200 with ``error`` set + empty ``next_wakes`` (a preview, not
    a client fault).
    """
    count = max(1, min(count, 50))
    cfg = resolve_org_setting_working_hours(org.db, code_default=WorkingHoursConfig())
    team = None
    registry = getattr(org, "teams", None)
    if registry is not None:
        team = registry.team_for_agent(agent) or registry.team_for_manager(agent)
    try:
        schedule = cfg.resolve_for(agent, team)
    except OrgConfigError as exc:
        return {
            "agent": agent, "enabled": cfg.enabled, "timezone": None, "mode": None,
            "next_wakes": [], "error": str(exc),
        }
    now = datetime.now(timezone.utc)
    slots = next_wake_slots(schedule, now, count)
    return {
        "agent": agent,
        "enabled": cfg.enabled,
        "timezone": schedule.timezone,
        "mode": schedule.mode,
        "next_wakes": [dt.isoformat() for dt in slots],
        "error": None,
    }


@router.get("/work-hours/{work_hour_id}")
def show_work_hour(slug: str, work_hour_id: str, org: OrgDep) -> dict:
    wh = org.db.work_hours.get(work_hour_id)
    if wh is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "work_hour_id": work_hour_id})
    return _wh_to_dict(wh)


class SpawnRoutine(BaseModel):
    slug: str | None = None
    brief: str = Field(min_length=1)


class WorkHoursSpawnBody(BaseModel):
    summary: str = Field(min_length=1)
    routines: list[SpawnRoutine] = Field(min_length=1)


@router.post("/work-hours/{work_hour_id}/spawn")
async def spawn_work_hour(
    slug: str, work_hour_id: str, body: WorkHoursSpawnBody, org: OrgDep, request: Request,
) -> dict:
    state: DaemonState = request.app.state.daemon
    if org.teams is None:
        raise HTTPException(status_code=400, detail={"code": "unknown_team", "valid": []})
    if len(body.routines) > MAX_ROUTINES_PER_WAKE:
        raise HTTPException(
            status_code=422,
            detail={"code": "too_many_routines", "max": MAX_ROUTINES_PER_WAKE, "got": len(body.routines)},
        )

    created: list[str] = []
    partial_error = None
    async with org.db_lock:
        registry = org.teams
        selected = _running(org, work_hour_id)
        agent = selected.agent_name
        team = spawn_team(org, agent)
        owner = live_owner(org.db, "wake", work_hour_id)
        summary, briefs = body.summary, [routine.brief for routine in body.routines]
        await admit_async(org.root, summary, briefs)
        await asyncio.to_thread(current_snapshot, org.root)
        pending = Publication(org.db, org.root / "work_hours" / f"{work_hour_id}.md")
        with occurrence_writer(org.db, pending):
            wh = _running(org, work_hour_id)
            if wh != selected or summary != body.summary or briefs != [routine.brief for routine in body.routines]:
                raise HTTPException(status_code=409, detail={"code": "state_conflict"})
            recheck_owner(org, "wake", work_hour_id, agent, team, registry, owner)
            for brief in briefs:
                # A caught creation failure retains the complete prefix. A
                # failed source, receipt or writer commit aborts the entire unit.
                org.db.execute("SAVEPOINT wake_routine")
                try:
                    task_id = insert_root(org.db, agent, team, brief)
                except DeferredTeamMove:
                    raise
                except Exception as exc:
                    org.db.execute("ROLLBACK TO wake_routine")
                    org.db.execute("RELEASE wake_routine")
                    partial_error = mask_db_text(org.db, f"partial_spawn: {exc}")
                    break
                org.db.execute("RELEASE wake_routine")
                created.append(task_id)

            count = len(created)
            status = WorkHourStatus.FAILED if partial_error else WorkHourStatus.COMPLETED
            org.db.work_hours._update_uncommitted(
                work_hour_id, status=status, ended_at=datetime.now(timezone.utc),
                summary=summary, spawned_task_ids=created, spawned_task_count=count,
                transcript_path=None if partial_error else str(pending.target), error=partial_error,
            )
            audit = org.db.insert_audit_log_uncommitted
            if created:
                audit(work_hour_id, agent, "work_hour_spawned", {"task_ids": created, "spawned_task_count": count})
            if partial_error:
                audit(work_hour_id, agent, "work_hour_failed", {"reason": mask_db_text(org.db, "partial_spawn")})
            else:
                receipt = audit(work_hour_id, agent, "work_hour_completed",
                                {"spawned_task_count": count, "routine_count": wh.routine_count})
                _write_wake_transcript(org.root, wh, summary=summary, spawned_task_ids=created,
                                       pending=pending, receipt=receipt)

    for task_id in created:
        enqueue_task(state, org.slug, task_id)
    reply = {"work_hour_id": work_hour_id, "status": status.value, "spawned_task_ids": created}
    if partial_error:
        reply["error"] = partial_error
    return reply


def _running(org: OrgDep, work_hour_id: str) -> WorkHourRecord:
    row = org.db.work_hours.get(work_hour_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "work_hour_id": work_hour_id})
    if row.status != WorkHourStatus.RUNNING or row.spawned_task_ids or row.spawned_task_count:
        raise HTTPException(status_code=409, detail={"code": "work_hour_not_running", "status": row.status.value})
    return row
