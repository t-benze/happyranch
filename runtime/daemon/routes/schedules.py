"""Agent Todos — schedule management and fire-spawn callback (THR-105).

Management surface (founder/operator): list, show, pause, cancel, edit.
Fire path (agent callback): single-use record-scoped spawn that creates
exactly one root task from the stored normalized_brief.

User-facing label: Todos.  Internal primitive: Schedule / SCHEDULE-NNN.
"""
from __future__ import annotations

from runtime.org_secrets.output import current_snapshot

from runtime.org_secrets.content import admit, admit_async, fields

from runtime.orchestrator.team_move import DeferredTeamMove

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from runtime.daemon.auth import require_token
from runtime.daemon.routes._org_dep import OrgDep
from runtime.daemon.runner import enqueue_task
from runtime.daemon.scheduled_spawn import insert_root, live_owner, occurrence_writer, recheck_owner, spawn_team
from runtime.daemon.scheduled_transcripts import Publication, write_transcript
from runtime.daemon.state import DaemonState
from runtime.models import ScheduleKind, ScheduleStatus, ScheduleRecord
from runtime.orchestrator.schedule_rules import (
    next_recurring_occurrence,
    next_weekly_occurrence,
    recurrence_until_exhausted,
)
from runtime.orchestrator.schedule_service import ScheduleService, ScheduleServiceError

router = APIRouter(dependencies=[require_token()])


# ── helpers ─────────────────────────────────────────────────────────────

def _schedule_to_dict(record) -> dict:
    return {
        "schedule_id": record.id,
        "agent_name": record.agent_name,
        "team": record.team,
        "kind": record.kind.value,
        "fire_at": record.fire_at.isoformat(),
        "recurrence": record.recurrence,
        "timezone": record.timezone,
        "normalized_brief": record.normalized_brief,
        "source_instruction": record.source_instruction,
        "status": record.status.value,
        "active": record.active,
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
        "indefinite": record.indefinite,
        "spawned_task_ids": record.spawned_task_ids,
        "last_fired_at": record.last_fired_at.isoformat() if record.last_fired_at else None,
        "fire_count": record.fire_count,
        "error": record.error,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
    }


# ── create ─────────────────────────────────────────────────────────────

class ScheduleCreateBody(BaseModel):
    """Payload for the agent schedule create callback.

    The creating agent is bound server-side through session validation
    (task_id + session_id + agent), not through payload fields.  The
    payload must carry the explicit instruction and a normalized brief;
    natural-language-only arming is refused.
    """
    model_config = {"extra": "forbid"}

    task_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    agent: str = Field(min_length=1)
    source_instruction: str = Field(min_length=1)
    normalized_brief: str = Field(min_length=1)
    kind: str = Field(
        min_length=1,
        description='Schedule kind: "one_shot", "weekly", or "recurring".',
    )
    fire_at: str | SkipJsonSchema[None] = Field(
        None,
        description=(
            "ISO-8601 next fire. Required except a native recurring create with "
            "start_date, where the server derives the first occurrence."
        ),
    )
    recurrence: dict | SkipJsonSchema[None] = Field(None)
    timezone: str = Field(default="UTC")
    start_date: str | SkipJsonSchema[None] = Field(
        None,
        description=(
            "Optional canonical YYYY-MM-DD local phase for native recurring schedules. "
            "The server validates the selected recurrence and DST, derives fire_at, "
            "and stores only its managed anchor_date."
        ),
    )


class RecurringValidationErrorDetail(BaseModel):
    code: Literal[
        "invalid_freq_fields", "invalid_byday", "monthly_selector_missing",
        "monthly_selector_conflict", "invalid_interval", "anchor_date_not_settable",
        "invalid_until", "invalid_count", "end_condition_conflict", "invalid_time",
        "invalid_timezone", "invalid_start_date",
    ]


class RecurringValidationErrorResponse(BaseModel):
    detail: RecurringValidationErrorDetail


_RECURRING_VALIDATION_CODES = frozenset({
    "invalid_freq_fields", "invalid_byday", "monthly_selector_missing",
    "monthly_selector_conflict", "invalid_interval", "anchor_date_not_settable",
    "invalid_until", "invalid_count", "end_condition_conflict", "invalid_time",
    "invalid_timezone", "invalid_start_date",
})


@router.post(
    "/schedules",
    responses={422: {"model": RecurringValidationErrorResponse, "description": "Named recurring-rule validation failure."}},
)
def create_schedule(
    slug: str,
    body: ScheduleCreateBody,
    org: OrgDep,
    request: Request,
) -> dict:
    """Create a new schedule (Todo) — agent autonomous arming callback.

    Self-target only: the agent is resolved from the session context
    (task_id + session_id + agent).  The payload cannot choose another
    agent.
    """
    # ── self-target: session validation ──
    expected_session = org.sessions.get_active(body.task_id, body.agent)
    if expected_session is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "unknown_session",
                "task_id": body.task_id,
                "agent": body.agent,
            },
        )
    if expected_session != body.session_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "session_mismatch",
                "active": expected_session,
                "got": body.session_id,
            },
        )
    if org.sessions.is_recovery_session(body.task_id, body.agent, body.session_id):
        raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})

    # ── resolve team ──
    registry = org.teams
    if registry is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "unknown_team", "valid": []},
        )
    team = registry.team_for_agent(body.agent) or registry.team_for_manager(body.agent)
    if team is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "agent_team_unresolved", "agent": body.agent},
        )

    # ── parse kind ──
    try:
        kind = ScheduleKind(body.kind)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_kind",
                "got": body.kind,
                "valid": [k.value for k in ScheduleKind],
            },
        )
    if body.start_date is not None and kind != ScheduleKind.RECURRING:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_start_date", "message": "start_date is only valid for recurring schedules"},
        )

    if any(getattr(body, field) is None for field in body.model_fields_set & {"fire_at", "start_date"}):
        raise HTTPException(status_code=422, detail={"code": "explicit_null"})
    if body.fire_at is None and not (kind == ScheduleKind.RECURRING and body.start_date is not None):
        raise HTTPException(status_code=422, detail={"code": "invalid_fire_at", "message": "fire_at is required"})
    fire_at = None
    if body.fire_at is not None:
        try:
            fire_at = datetime.fromisoformat(body.fire_at)
        except ValueError:
            raise HTTPException(status_code=422, detail={"code": "invalid_fire_at", "got": body.fire_at})
        if fire_at.tzinfo is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_fire_at", "got": body.fire_at, "message": "fire_at must include a timezone offset (e.g., +00:00, +08:00, Z)"},
            )

    admit(org.root, *fields(body, "source_instruction", "normalized_brief", "recurrence", "timezone"))
    # ── call service ──
    svc = ScheduleService(org.db)
    try:
        record = svc.create(
            agent_name=body.agent,
            team=team,
            kind=kind,
            fire_at=fire_at,
            recurrence=body.recurrence,
            timezone=body.timezone,
            normalized_brief=body.normalized_brief,
            source_instruction=body.source_instruction,
            start_date=body.start_date,
        )
    except ScheduleServiceError as exc:
        if kind == ScheduleKind.RECURRING and str(exc) in _RECURRING_VALIDATION_CODES:
            raise HTTPException(status_code=422, detail={"code": str(exc)})
        raise HTTPException(
            status_code=409,
            detail={"code": "create_failed", "message": str(exc)},
        )

    return _schedule_to_dict(record)


# ── list ────────────────────────────────────────────────────────────────

@router.get("/schedules")
def list_schedules(
    slug: str,
    org: OrgDep,
    agent: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    """List Todos with optional filtering by agent and/or status."""
    svc = ScheduleService(org.db)
    status_val: ScheduleStatus | None = None
    if status is not None:
        try:
            status_val = ScheduleStatus(status)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_status",
                    "got": status,
                    "valid": [s.value for s in ScheduleStatus],
                },
            )
    records = svc.list(agent=agent, status=status_val, limit=limit)
    return {"schedules": [_schedule_to_dict(r) for r in records]}


# ── show ────────────────────────────────────────────────────────────────

@router.get("/schedules/{schedule_id}")
def show_schedule(slug: str, schedule_id: str, org: OrgDep) -> dict:
    """Show a single Todo by its SCHEDULE-NNN id."""
    svc = ScheduleService(org.db)
    record = svc.get(schedule_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "schedule_id": schedule_id},
        )
    return _schedule_to_dict(record)


# ── pause ───────────────────────────────────────────────────────────────

@router.post("/schedules/{schedule_id}/pause")
def pause_schedule(
    slug: str, schedule_id: str, org: OrgDep, request: Request,
) -> dict:
    """Pause a Todo — suspend it without deleting.  Idempotent."""
    svc = ScheduleService(org.db)
    # Use org slug as the acting agent for audit provenance.
    acting_agent = f"operator@{slug}"
    try:
        record = svc.pause(schedule_id, agent_name=acting_agent)
    except ScheduleServiceError as exc:
        raise HTTPException(status_code=409, detail={"code": "state_conflict", "message": str(exc)})
    return _schedule_to_dict(record)


# ── cancel ──────────────────────────────────────────────────────────────

@router.post("/schedules/{schedule_id}/cancel")
def cancel_schedule(
    slug: str, schedule_id: str, org: OrgDep, request: Request,
) -> dict:
    """Cancel a Todo — permanent termination."""
    svc = ScheduleService(org.db)
    acting_agent = f"operator@{slug}"
    try:
        record = svc.cancel(schedule_id, agent_name=acting_agent)
    except ScheduleServiceError as exc:
        raise HTTPException(status_code=409, detail={"code": "state_conflict", "message": str(exc)})
    return _schedule_to_dict(record)


# ── renew ───────────────────────────────────────────────────────────────

class ScheduleRenewBody(BaseModel):
    model_config = {"extra": "forbid"}

    indefinite: bool = False


@router.post(
    "/schedules/{schedule_id}/renew",
    responses={409: {"description": "Schedule cannot be renewed from its current state."}},
)
def renew_schedule(
    slug: str,
    schedule_id: str,
    org: OrgDep,
    request: Request,
    body: ScheduleRenewBody = ScheduleRenewBody(),
) -> dict:
    """Renew a Todo review window without changing its cadence."""
    svc = ScheduleService(org.db)
    acting_agent = f"operator@{slug}"
    try:
        record = svc.renew(schedule_id, agent_name=acting_agent, indefinite=body.indefinite)
    except ScheduleServiceError as exc:
        raise HTTPException(status_code=409, detail={"code": "state_conflict", "message": str(exc)})
    return _schedule_to_dict(record)


# ── edit ────────────────────────────────────────────────────────────────

class ScheduleEditBody(BaseModel):
    model_config = {"extra": "forbid"}

    fire_at: str | SkipJsonSchema[None] = Field(
        None,
        description=(
            "ISO-8601 datetime for the next fire. For a native recurring "
            "recurrence/timezone edit, omit this field and the server derives "
            "the next eligible occurrence; when supplied it must exactly match "
            "the server-computed occurrence."
        ),
    )
    recurrence: dict | SkipJsonSchema[None] = Field(
        None,
        description=(
            "Weekly or native recurring rule patch. A recurring editor may set "
            "inactive byday, bymonthday, and ordinal selectors to null; the "
            "server removes those explicit clears after merge before validation "
            "and persistence."
        ),
    )
    timezone: str | SkipJsonSchema[None] = Field(
        None, description="IANA timezone string"
    )
    start_date: str | SkipJsonSchema[None] = Field(
        None,
        description=(
            "Optional canonical YYYY-MM-DD native recurring rephase. The server "
            "derives the first fire; supplied fire_at is assertion-only."
        ),
    )


@router.patch("/schedules/{schedule_id}")
def edit_schedule(
    slug: str, schedule_id: str, body: ScheduleEditBody, org: OrgDep, request: Request,
) -> dict:
    """Edit mutable Todo fields.

    Native recurring recurrence/timezone/start_date edits may omit ``fire_at``: the
    server validates the merged rule and persists its own next occurrence.
    A supplied ``fire_at`` remains a strict exact-match assertion.
    An editor may explicitly null inactive recurrence selectors; they are
    canonicalized away after merge before validation and persistence.
    """
    svc = ScheduleService(org.db)
    acting_agent = f"operator@{slug}"

    # Reject explicit null for every mutable edit field.
    excplicit_nulls = [
        f for f in body.model_fields_set
        if getattr(body, f) is None
    ]
    if excplicit_nulls:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "explicit_null",
                "fields": excplicit_nulls,
                "message": (
                    "fields must be omitted when not providing a value; "
                    "null is not a valid edit value"
                ),
            },
        )

    # Build keyword args from non-None body fields.
    kwargs: dict = {}
    if body.fire_at is not None:
        try:
            kwargs["fire_at"] = datetime.fromisoformat(body.fire_at)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_fire_at", "got": body.fire_at},
            )
    if body.recurrence is not None:
        kwargs["recurrence"] = body.recurrence
    if body.timezone is not None:
        kwargs["timezone"] = body.timezone
    if body.start_date is not None:
        kwargs["start_date"] = body.start_date

    admit(org.root, body.timezone, body.recurrence, body.start_date)
    try:
        record = svc.edit(schedule_id, acting_agent, **kwargs)
    except ScheduleServiceError as exc:
        if str(exc) in _RECURRING_VALIDATION_CODES:
            raise HTTPException(status_code=422, detail={"code": str(exc)})
        raise HTTPException(status_code=409, detail={"code": "state_conflict", "message": str(exc)})
    return _schedule_to_dict(record)


# ── spawn ───────────────────────────────────────────────────────────────

class ScheduleSpawnBody(BaseModel):
    """Payload for the schedule spawn callback. Only ``summary`` is accepted;
    the target agent, team, and brief come from the stored Schedule row — the
    payload cannot choose them."""
    summary: str = Field(min_length=1)


def _write_schedule_transcript(
    root: Path,
    schedule_id: str,
    agent_name: str,
    summary: str,
    spawned_task_ids: list[str],
    status: str = "fired",
    *, pending: Publication | None = None, receipt: int = 0,
) -> Path:
    """Write a schedule transcript under ``<root>/schedules/SCHEDULE-NNN.md``.

    Atomic replace mirrors ``_write_wake_transcript``.
    The ``status`` parameter reflects the true terminal final status
    (``fired`` for completed, ``expired`` for weekly expiry scenarios).
    """
    target_dir = root / "schedules"
    frontmatter = {
        "schedule_id": schedule_id,
        "agent_name": agent_name,
        "status": status,
        "spawned_task_count": len(spawned_task_ids),
        "spawned_task_ids": spawned_task_ids,
    }
    return write_transcript(target_dir / f"{schedule_id}.md", frontmatter, summary,
                            pending=pending, receipt=receipt)


def _firing(org: OrgDep, schedule_id: str) -> ScheduleRecord:
    row = org.db.schedules.get(schedule_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "schedule_id": schedule_id})
    if row.status != ScheduleStatus.FIRING:
        raise HTTPException(status_code=409, detail={"code": "schedule_not_firing", "status": row.status.value})
    return row


def _after_dispatch(row: ScheduleRecord, now: datetime, count: int) -> tuple[dict, dict | None]:
    """Source fields and the optional branch receipt, in terminal precedence order."""
    def finished(reason: str) -> tuple[dict, dict]:
        return (dict(status=ScheduleStatus.FIRED, active=0, end_reason=reason, session_id=None, error=None),
                dict(end_reason=reason))

    if row.kind == ScheduleKind.ONE_SHOT:
        return finished("one_shot_completed")
    rule = row.recurrence
    if rule is None:
        raise HTTPException(status_code=500, detail={"code": f"{row.kind.value}_no_recurrence", "schedule_id": row.id})
    if row.kind == ScheduleKind.RECURRING:
        if rule.get("count") is not None and count >= rule["count"]:
            return finished("count_exhausted")
        following = next_recurring_occurrence(rule, after=now)
        if following is None:
            if recurrence_until_exhausted(rule):
                return finished("date_ended")
            return (dict(status=ScheduleStatus.FAILED, active=0, session_id=None, error="recurrence_no_candidate"),
                    dict(reason="recurrence_no_candidate"))
    else:
        following = next_weekly_occurrence(rule["day"], rule["time"], rule["tz"], after=now)
        if following is None:
            return dict(status=ScheduleStatus.EXPIRED, active=0, session_id=None, error=None), dict(reason="no_next_occurrence")
    if row.expires_at is not None and row.indefinite != 1 and following > row.expires_at:
        return dict(status=ScheduleStatus.EXPIRED, active=0, session_id=None, error=None), dict(reason="past_expires_at")
    return dict(status=ScheduleStatus.ARMED, active=1, fire_at=following, session_id=None, error=None), None


@router.post("/schedules/{schedule_id}/spawn")
async def spawn_schedule(
    slug: str,
    schedule_id: str,
    body: ScheduleSpawnBody,
    org: OrgDep,
    request: Request,
) -> dict:
    state: DaemonState = request.app.state.daemon
    async with org.db_lock:
        registry = org.teams
        if registry is None:
            raise HTTPException(status_code=400, detail={"code": "unknown_team", "valid": []})
        selected = _firing(org, schedule_id)
        agent = selected.agent_name
        team = spawn_team(org, agent)
        owner = live_owner(org.db, "schedule", schedule_id)
        summary = body.summary
        await admit_async(org.root, summary, selected.normalized_brief)
        # Refresh the published output snapshot outside the native writer.
        await asyncio.to_thread(current_snapshot, org.root)
        pending = Publication(org.db, org.root / "schedules" / f"{schedule_id}.md")
        with occurrence_writer(org.db, pending):
            row = _firing(org, schedule_id)
            if row != selected or body.summary != summary:
                raise HTTPException(status_code=409, detail={"code": "state_conflict"})
            recheck_owner(org, "schedule", schedule_id, agent, team, registry, owner)
            try:
                created = [insert_root(org.db, agent, team, row.normalized_brief)]
            except DeferredTeamMove:
                raise
            except Exception as exc:
                raise HTTPException(status_code=500, detail={"code": "task_creation_failed", "error": str(exc)}) from exc

            now = datetime.now(timezone.utc)
            ids = row.spawned_task_ids + created
            count = row.fire_count + 1
            changes, branch = _after_dispatch(row, now, count)
            org.db.schedules._update_uncommitted(
                schedule_id, **changes, spawned_task_ids=ids, fire_count=count,
                last_fired_at=now, updated_at=now, transcript_path=str(pending.target),
            )
            audit = org.db.insert_audit_log_uncommitted
            status = changes["status"]
            if branch:
                audit(schedule_id, agent, f"schedule_{status.value}", branch)
            audit(schedule_id, agent, "schedule_spawned", {"spawned_task_ids": created})
            receipt = audit(schedule_id, agent, "schedule_completed",
                            {"spawned_task_ids": created, "summary": summary})
            completed = status in (ScheduleStatus.FIRED, ScheduleStatus.ARMED)
            _write_schedule_transcript(org.root, schedule_id, agent, summary, ids,
                                       "fired" if completed else status.value, pending=pending, receipt=receipt)

    enqueue_task(state, org.slug, created[0])
    return {"schedule_id": schedule_id, "status": "completed" if completed else status.value,
            "spawned_task_ids": created}
