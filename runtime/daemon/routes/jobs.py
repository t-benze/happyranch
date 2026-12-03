"""Automatic job admission, history and nonexecuting legacy disposition."""
from __future__ import annotations

from runtime.org_secrets.content import admit_async, fields
from runtime.org_secrets.output import mask_text

from runtime.infrastructure.memory_collection import CensusReadUnavailable

from runtime.orchestrator.producer_move import owner_for
from runtime.orchestrator.team_move import DeferredTeamMove

import asyncio
import hashlib
import os
import sqlite3
import time
import json as _json
from collections import deque
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from runtime.daemon.auth import optional_bearer, require_token
from runtime.daemon.event_bus import job_topic
from runtime.daemon.routes._org_dep import OrgDep, OrgStreamDep, _stream_org_events, _stream_org_reader
from runtime.daemon.jobs_runner import run_job as _spawn_job
from runtime.daemon.jobs_runner import (
    _interpreter_binary, fire_resume_check_for_job, confirm_job_processes_empty,
)
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.orchestrator.task_pause import assert_origin_unheld, fingerprint
from runtime.infrastructure.task_pause_controls import PauseControlError, normal_session_entry
from runtime.models import (
    JobInterpreter,
    JobRecord,
    JobStatus,
)

# Two routers mounted at the same prefix. ``router`` carries the bearer-only
# routes (founder-facing surface); ``dual_router`` carries routes that accept
# either a bearer (founder) OR a valid session-binding (agent reading/acting
# on its own job).
router = APIRouter(dependencies=[require_token()])
dual_router = APIRouter()


_TERMINAL_SR_STATUSES = (
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.REJECTED,
)


def _enforce_session_or_bearer(
    record: JobRecord,
    *,
    has_bearer: bool,
    task_id: str | None,
    session_id: str | None,
    org,
    allow_recovery_read: bool = False,
) -> None:
    """Authorize a dual-auth call against a JobRecord.

    Founder path: ``has_bearer=True`` → allow.

    Agent path: ``has_bearer=False`` → ``task_id`` + ``session_id`` must
    verify the task is owned by the same agent as ``record`` AND
    ``session_id`` matches the active session for that (task, agent) pair.

    On any mismatch raises ``HTTPException(409, {"code": "session_mismatch"})``.
    """
    if has_bearer:
        return

    if not task_id or not session_id:
        raise HTTPException(
            status_code=409, detail={"code": "session_mismatch", "reason": "missing_binding"},
        )

    task = org.db.get_task(task_id)
    if task is None or task.assigned_agent != record.agent_name:
        raise HTTPException(
            status_code=409, detail={"code": "session_mismatch",
                "reason": "unknown_task" if task is None else "task_agent_mismatch"},
        )
    expected = org.sessions.get_active(task_id, record.agent_name)
    if expected is None or expected != session_id:
        raise HTTPException(
            status_code=409, detail={"code": "session_mismatch",
                "reason": "no_active_session" if expected is None else "session_mismatch"},
        )
    if org.sessions.is_recovery_session(task_id, record.agent_name, session_id):
        # Recovery is purpose-bound: it may inspect only the exact task's jobs,
        # never mutate them. Ordinary same-agent cross-task access is legacy
        # behavior and deliberately remains outside this extra restriction.
        if not allow_recovery_read or record.task_id != task_id:
            raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})


def _enforce_exact_receipt_session(
    record: JobRecord,
    *,
    task_id: str | None,
    session_id: str | None,
    org,
) -> None:
    """Authenticate a structured receipt to the job's exact live session.

    This intentionally does not accept the bearer shortcut: receipt consumers
    need proof that the supplied task/session pair was checked by the server,
    and the job must belong to that exact task rather than merely the same
    agent. Existing job endpoints retain their current authorization behavior.
    """
    try:
        if task_id is None or record.task_id != task_id:
            raise HTTPException(
                status_code=409, detail={"code": "session_mismatch",
                    "reason": "missing_binding" if not task_id else "job_task_mismatch"},
            )
        _enforce_session_or_bearer(
            record,
            has_bearer=False,
            task_id=task_id,
            session_id=session_id,
            org=org,
            allow_recovery_read=True,
        )
    except HTTPException as exc:
        if not isinstance(exc.detail, dict) or exc.detail.get("code") != "session_mismatch":
            raise
        # Explain the existing denial without accepting another task or an
        # inactive session. The expected SID is live, not a historical submit SID.
        expected = org.sessions.get_active(record.task_id, record.agent_name)
        raise HTTPException(status_code=exc.status_code, detail={
            **exc.detail,
            "expected_task_id": record.task_id,
            # A failed request must not disclose an unseen authentication SID.
            "expected_session_id": expected if expected == session_id else None,
            "expected_session_state": "active" if expected is not None else "inactive",
            "presented_task_id": task_id,
            "presented_session_id": session_id,
        }) from exc

_MAX_SCRIPT_BYTES = 65536
_MAX_TITLE_LEN = 200
_VALID_INTERPRETERS = {"bash", "sh", "zsh", "python3"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _validate_cwd_hint(cwd_hint: str | None) -> str | None:
    """Reject absolute paths or anything containing ``..`` segments."""
    if cwd_hint is None:
        return None
    if cwd_hint.startswith("/"):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_cwd_hint", "reason": "absolute_path"},
        )
    parts = [p for p in cwd_hint.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_cwd_hint", "reason": "dotdot"},
        )
    return cwd_hint


class SubmitBody(BaseModel):
    # Auth path: supply task_id + session_id from an active session.
    task_id: str | None = None
    session_id: str | None = None
    title: str
    # Optional context; authorization belongs in a thread before submission.
    rationale: str = ""
    script: str
    interpreter: str
    cwd_hint: str | None = None
    review_required: bool = Field(
        default=False, deprecated=True,
        description="Omit or set false for automatic admission. Parsed true refuses with 422 review_required_removed before allocation; obtain required authorization in a thread first.",
    )
    # Long-running flag (default False = 300s default runtime cap).
    persistent: bool = False
    # Optional explicit runtime cap; None falls back to the persistent-aware
    # default (300s when persistent=False, unbounded when persistent=True).
    max_runtime_seconds: int | None = None

    @model_validator(mode="after")
    def _exactly_one_auth_path(self) -> "SubmitBody":
        task_path = self.task_id is not None and self.session_id is not None
        partial_task = (self.task_id is not None) != (self.session_id is not None)
        if partial_task:
            raise ValueError("task_id and session_id must be supplied together")
        if not task_path:
            raise ValueError("supply task_id and session_id")
        return self


# Default runtime cap (seconds) for non-persistent auto-run jobs when the
# caller didn't pass an explicit max_runtime_seconds. Persistent jobs default
# to unbounded (None) until the founder /stop or task-terminal kill.
_DEFAULT_BOUNDED_RUNTIME_SECONDS = 300


@router.post("/jobs/submit", status_code=201, responses={
    422: {"description": "Invalid input or review_required_removed; authorize in a thread before submission"},
    409: {"description": "Session mismatch or missing cwd; post-allocation failures identify job_id and status"},
})
async def submit_job(slug: str, body: SubmitBody, org: OrgDep) -> dict:
    # §5.1 validation order. Task-path auth only.
    # SubmitBody validator guarantees both task_id and session_id.
    assert body.task_id is not None and body.session_id is not None

    # 1. Task exists.
    task = org.db.get_task(body.task_id)
    if task is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_task", "task_id": body.task_id},
        )

    # 2. Task status active (BEFORE session — completed tasks have no live session).
    if task.status.value not in ("pending", "in_progress"):
        raise HTTPException(
            status_code=400,
            detail={"code": "task_not_active", "status": task.status.value},
        )

    # 3. Session ownership.
    agent = task.assigned_agent
    active_sid = org.sessions.get_active(body.task_id, agent)
    if active_sid is None or active_sid != body.session_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_mismatch", "active": active_sid, "got": body.session_id},
        )
    if org.sessions.is_recovery_session(body.task_id, agent, body.session_id):
        raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})
    from runtime.workflows.recovery import classify_task
    if classify_task(org.db, body.task_id, org_slug=org.slug).kind != "legacy":
        raise HTTPException(status_code=403, detail={"code": "workflow_document_only"})
    await admit_async(org.root, *fields(body, "title", "rationale", "script", "cwd_hint"))
    scope_id = body.task_id

    # 4. Title.
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "empty_title"})
    if len(title) > _MAX_TITLE_LEN:
        raise HTTPException(
            status_code=422,
            detail={"code": "title_too_long", "max": _MAX_TITLE_LEN},
        )

    # 5. Refuse the obsolete mode before any job allocation, even with rationale.
    rationale = body.rationale.strip()
    if body.review_required:
        raise HTTPException(status_code=422, detail={
            "code": "review_required_removed",
            "message": "Obtain any required authorization in a thread before submitting; omit review_required or set it to false. This request was not submitted.",
        })

    # 6. Script size (check before stripping to catch payloads that are only whitespace).
    if len(body.script.encode("utf-8")) > _MAX_SCRIPT_BYTES:
        raise HTTPException(
            status_code=422,
            detail={"code": "script_too_large", "max_bytes": _MAX_SCRIPT_BYTES},
        )
    script_stripped = body.script.strip()
    if not script_stripped:
        raise HTTPException(status_code=422, detail={"code": "empty_script"})

    # 7. Interpreter.
    if body.interpreter not in _VALID_INTERPRETERS:
        raise HTTPException(
            status_code=422,
            detail={"code": "unknown_interpreter"},
        )

    # 8. cwd_hint shape (resolves under workspace root — existence not checked here).
    cwd_hint = _validate_cwd_hint(body.cwd_hint)

    # 9. Resolve effective max_runtime_seconds.
    #    Explicit override always wins; otherwise persistent → unbounded (None),
    #    non-persistent → _DEFAULT_BOUNDED_RUNTIME_SECONDS.
    if body.max_runtime_seconds is not None:
        effective_max_runtime: int | None = body.max_runtime_seconds
        if effective_max_runtime <= 0 or effective_max_runtime > 86400:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_timeout"},
            )
    elif body.persistent:
        effective_max_runtime = None
    else:
        effective_max_runtime = _DEFAULT_BOUNDED_RUNTIME_SECONDS

    # Side-effect-free prerequisites are checked before allocating an ID/row.
    _preflight_launch(
        interpreter=body.interpreter, cwd_hint=cwd_hint,
        workspace_root=org.root / "workspaces" / agent,
    )

    # The authentic submit session is persisted with the pending job. It
    # grants no exception unless captured as positively running at Pause.
    store = getattr(org.db, "_task_pause_store", None)
    async with org.db_lock:
        with org.sessions.binding_lease(scope_id, agent):
            if org.sessions.get_active(scope_id, agent) != body.session_id:
                raise HTTPException(status_code=409, detail={"code": "session_mismatch"})
            if org.sessions.is_recovery_session(scope_id, agent, body.session_id):
                raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})
            writer = store.writer(scope_id) if store is not None else nullcontext((None, None))
            with writer as (root, control):
                job_id = org.db.next_job_id()
                record = JobRecord(
                    id=job_id,
                    task_id=scope_id,
                    agent_name=agent,
                    title=title,
                    rationale=rationale,
                    script_text=body.script,
                    interpreter=JobInterpreter(body.interpreter),
                    cwd_hint=cwd_hint,
                    status=JobStatus.PENDING,
                    review_required=body.review_required,
                    persistent=body.persistent,
                    max_runtime_seconds=effective_max_runtime,
                    created_at=_now_iso(),
                )
                if store is None:
                    org.db.insert_job(record)
                else:
                    org.db._insert_job_uncommitted(record)
                    control = control or store.ensure_uncommitted(root["id"])
                    control["journal"]["entries"].append({
                        "id": f"job:{job_id}", "org": org.slug, "root_task_id": root["id"],
                        "task_id": scope_id, "agent": agent, "session_id": body.session_id,
                        "owner": "job", "owner_identity": {"job_id": job_id},
                        "fingerprint": fingerprint(org.db.get_task(scope_id)), "generation": control["generation"],
                        "phase": "pending_job", "retry": {}, "context": {}, "started_at": None,
                        "captured_generation": None})
                    digest = _job_submission_digest(record)
                    audit_id = org.db.insert_audit_log_uncommitted(scope_id, agent, "job_submitted", {
                        "script_request_id": job_id, "title": title, "interpreter": body.interpreter,
                        "cwd_hint": cwd_hint, "byte_size": len(body.script.encode("utf-8")),
                        "line_count": body.script.count("\n") + 1,
                        "submit_session_id": body.session_id, "submission_digest": digest})
                    control["journal"]["entries"][-1]["context"]["job_submission"] = {
                        "audit_id": audit_id, "digest": digest}
                    store.save_journal_uncommitted(control)
    if store is None:
        AuditLogger(org.db).log_job_submitted(
            task_id=scope_id, job_id=job_id, agent=agent, title=title,
            interpreter=body.interpreter, cwd_hint=cwd_hint,
            byte_size=len(body.script.encode("utf-8")), line_count=body.script.count("\n") + 1)

    # Automatic admission retains the original agent, session and audit proof.
    run_result = await _run_job_core(
        org, job_id=job_id, cwd_override=None, timeout_override=None,
        trigger="agent", trigger_actor=agent, submit_session_id=body.session_id,
    )

    return {
        "id": job_id,
        "status": run_result["status"],
        **({"deferred": True, "code": run_result["code"]} if run_result.get("deferred") else {}),
        "created_at": record.created_at,
        "started_at": run_result.get("started_at"),
        "cwd_resolved": run_result.get("cwd_resolved"),
        "timeout_seconds": run_result.get("timeout_seconds"),
        "events_url": run_result.get("events_url"),
        "authentication": {
            "task_id": body.task_id,
            "session_id": body.session_id,
        },
    }


_MAX_REJECT_REASON_LEN = 1000


class RejectBody(BaseModel):
    reason: str


async def reject_job_from_notification(
    org, *, job_id: str, reason: str,
) -> JobRecord:
    """In-process reject path.

    Same validation + transition + audit as POST /jobs/{job_id}/reject,
    minus the request-body parsing. Raises HTTPException on failure with
    the same status/detail shape the route returns.
    """
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_job", "job_id": job_id},
        )

    reason_stripped = reason.strip()
    if not reason_stripped:
        raise HTTPException(status_code=422, detail={"code": "empty_reason"})
    if len(reason_stripped) > _MAX_REJECT_REASON_LEN:
        raise HTTPException(
            status_code=422,
            detail={"code": "reason_too_long", "max": _MAX_REJECT_REASON_LEN},
        )

    if record.status != JobStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail={"code": "not_pending", "status": record.status.value},
        )

    await admit_async(org.root, reason, reason_stripped)
    reviewed_at = _now_iso()
    try:
        org.db.transition_job_to_rejected(
            job_id, reviewer="founder", reason=reason_stripped,
            reviewed_at=reviewed_at,
        )
    except ValueError:
        # Race: someone else acted between our read and our write.
        raise HTTPException(status_code=409, detail={"code": "not_pending"})

    AuditLogger(org.db).log_job_rejected(
        task_id=record.task_id, job_id=job_id,
        reviewer="founder", reason=reason_stripped,
    )
    # Bridge: any task blocked on this job can now be unblocked.
    fire_resume_check_for_job(org, job_id)
    return org.db.get_job(job_id)


@router.post("/jobs/{job_id}/reject")
async def reject_job(slug: str, job_id: str, body: RejectBody, org: OrgDep) -> dict:
    updated = await reject_job_from_notification(
        org, job_id=job_id, reason=body.reason,
    )
    return updated.model_dump()


_VALID_STATUSES = {"pending", "rejected", "running", "completed", "failed"}


def _parse_bool_filter(name: str, value: str | None) -> bool | None:
    """Parse a "true"/"false" query filter; raise 422 on anything else."""
    if value is None:
        return None
    if value not in ("true", "false"):
        raise HTTPException(
            status_code=422,
            detail={"code": f"invalid_{name}", "got": value},
        )
    return value == "true"


@router.get("/jobs/")
async def list_jobs(
    slug: str,
    org: OrgDep,
    status: str | None = "pending",
    agent: str | None = None,
    task_id: str | None = None,
    review_required: str | None = None,
    persistent: str | None = None,
    limit: int = 50,
) -> dict:
    if limit <= 0 or limit > 200:
        raise HTTPException(status_code=422, detail={"code": "invalid_limit"})
    if status == "all" or status is None:
        status_filter: list[str] | None = None
    else:
        status_filter = [s.strip() for s in status.split(",") if s.strip()]
        for s in status_filter:
            if s not in _VALID_STATUSES:
                raise HTTPException(status_code=422, detail={"code": "invalid_status", "got": s})
    review_required_b = _parse_bool_filter("review_required", review_required)
    persistent_b = _parse_bool_filter("persistent", persistent)
    rows = org.db.list_jobs_db(
        status=status_filter,
        agent=agent,
        task_id=task_id,
        review_required=review_required_b,
        persistent=persistent_b,
        limit=limit,
    )
    return {"jobs": [r.model_dump() for r in rows]}


@dual_router.get("/jobs/{job_id}")
async def get_job_route(
    slug: str, job_id: str, org: OrgDep,
    task_id: str | None = None,
    session_id: str | None = None,
    has_bearer: bool = optional_bearer(),
) -> dict:
    try:
        with org.db._memory_collection_read_budget():
            record = org.db.get_job(job_id)
    except CensusReadUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_job", "job_id": job_id})
    _enforce_session_or_bearer(
        record, has_bearer=has_bearer,
        task_id=task_id, session_id=session_id, org=org, allow_recovery_read=True,
    )
    from runtime.daemon.job_fence_observation import observe_job_fences
    from runtime.runtime import daemon_home
    from runtime.daemon.jobs_runner import _RUNNER_TASKS
    value = record.model_dump()
    if record.status == JobStatus.RUNNING and (org.db, job_id) not in _RUNNER_TASKS:
        value['liveness'] = 'job_liveness_unknown'
        observation = await asyncio.to_thread(observe_job_fences, daemon_home(), org.root, [job_id])
        value['fence_observation'] = observation.model_dump()
    return value


def _structured_job_identity(record: JobRecord) -> dict:
    """Closed, non-secret job identity required by an execution receipt."""
    return {
        "id": record.id,
        "task_id": record.task_id,
        "agent_name": record.agent_name,
        "title": record.title,
        "rationale": record.rationale,
        "script_text": record.script_text,
        "interpreter": record.interpreter.value,
        "cwd_hint": record.cwd_hint,
        "cwd_resolved": record.cwd_resolved,
        "status": record.status.value,
        "exit_code": record.exit_code,
        "reason": record.reason,
        "duration_ms": record.duration_ms,
        "created_at": record.created_at,
        "started_at": record.started_at,
        "finished_at": record.finished_at,
    }


def _read_job_output_payload(
    record: JobRecord, *, stream: str, max_bytes: int,
) -> dict:
    if max_bytes <= 0 or max_bytes > 10 * 1_048_576:
        raise HTTPException(status_code=422, detail={"code": "invalid_max_bytes"})
    if record.status not in _TERMINAL_SR_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={"code": "not_terminal", "status": record.status.value},
        )
    if stream not in ("stdout", "stderr", "both"):
        raise HTTPException(status_code=422, detail={"code": "invalid_stream"})

    def _read(path: str | None) -> tuple[str, bool, int]:
        if path is None:
            return ("", False, 0)
        output_path = Path(path)
        try:
            with output_path.open("rb") as handle:
                # Size and bytes belong to the same opened stream; never read
                # an entire potentially large output before applying the cap.
                total = os.fstat(handle.fileno()).st_size
                data = handle.read(max_bytes)
        except FileNotFoundError:
            return ("", False, 0)
        return (data.decode("utf-8", errors="replace"), total > max_bytes, total)

    out, out_trunc, out_total = (
        _read(record.stdout_path)
        if stream in ("stdout", "both")
        else ("", False, 0)
    )
    err, err_trunc, err_total = (
        _read(record.stderr_path)
        if stream in ("stderr", "both")
        else ("", False, 0)
    )
    return {
        "stdout": out,
        "stderr": err,
        "truncated_stdout": out_trunc,
        "truncated_stderr": err_trunc,
        "total_stdout_bytes": out_total,
        "total_stderr_bytes": err_total,
    }


@dual_router.get("/jobs/{job_id}/receipt")
async def get_job_receipt(
    slug: str,
    job_id: str,
    org: OrgDep,
    task_id: str | None = None,
    session_id: str | None = None,
    stream: str = "both",
    max_bytes: int = 1_048_576,
) -> dict:
    """Return a closed structured receipt bound to one exact live session."""
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_job", "job_id": job_id},
        )
    _enforce_exact_receipt_session(
        record, task_id=task_id, session_id=session_id, org=org,
    )
    output = _read_job_output_payload(
        record, stream=stream, max_bytes=max_bytes,
    )
    return {
        "authentication": {"task_id": task_id, "session_id": session_id},
        "job": _structured_job_identity(record),
        "output": output,
    }


@dual_router.get("/jobs/{job_id}/tail")
async def tail_job(
    slug: str, job_id: str, org: OrgDep,
    stream: str = "stdout",
    lines: int = 50,
    task_id: str | None = None,
    session_id: str | None = None,
    has_bearer: bool = optional_bearer(),
) -> dict:
    """Return the last N lines of stdout or stderr from the on-disk file.

    Dual-auth (bearer OR session-binding). Works for running jobs and for
    terminal ones — readers can tail a completed job's final output the
    same way they peek at a still-running one.
    """
    if stream not in ("stdout", "stderr"):
        raise HTTPException(status_code=422, detail={"code": "invalid_stream"})
    if lines <= 0 or lines > 10_000:
        raise HTTPException(status_code=422, detail={"code": "invalid_lines"})
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_job", "job_id": job_id},
        )
    _enforce_session_or_bearer(
        record, has_bearer=has_bearer,
        task_id=task_id, session_id=session_id, org=org, allow_recovery_read=True,
    )
    path = record.stdout_path if stream == "stdout" else record.stderr_path
    if not path or not Path(path).exists():
        return {"stream": stream, "lines": []}
    # deque(iter, maxlen=N) is O(file_size) but constant memory — fine for
    # the 10k-line cap. For multi-GB log files the right move would be a
    # backwards block-read; out of scope for v1.
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        tail_lines = deque(f, maxlen=lines)
    return {
        "stream": stream,
        "lines": [line.rstrip("\n") for line in tail_lines],
    }


class JobStopResponse(BaseModel):
    ok: Literal[True]
    id: str


class _JobStopNotRunning(BaseModel):
    code: Literal['not_running']
    status: JobStatus


class _JobStopSessionMismatch(BaseModel):
    code: Literal['session_mismatch']


class _JobStopRunnerState(BaseModel):
    code: Literal['job_runner_pending', 'job_runner_finalizing', 'job_liveness_unknown']
    job_id: str
    status: Literal['running']


class _JobStopHeld(BaseModel):
    code: Literal['team_move_native_held']
    job_id: str
    status: JobStatus | None
    operation_id: str


class _JobStopOwnerUnavailable(BaseModel):
    code: Literal['job_owner_unavailable']
    job_id: str
    status: JobStatus | None
    unavailable_code: str


class _JobStopUnknownJob(BaseModel):
    code: Literal['unknown_job']
    job_id: str


class _JobStopUnknownResponse(BaseModel):
    detail: _JobStopUnknownJob


class JobStopUnavailable(BaseModel):
    code: Literal['job_stop_unavailable']
    job_id: str
    request_issued: bool | None
    unavailable_code: Literal['signal_failed', 'request_audit_failed']


class JobStopConflictResponse(BaseModel):
    detail: _JobStopNotRunning | _JobStopSessionMismatch | _JobStopRunnerState | _JobStopHeld | _JobStopOwnerUnavailable


class JobStopUnavailableResponse(BaseModel):
    detail: JobStopUnavailable


def _stop_disposition(org, job_id, *, signal_missed=False):
    try:
        return _classify_job_stop(org, job_id, signal_missed=signal_missed)
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger(__name__).exception('Job Stop ownership read unavailable')
        raise HTTPException(409, detail=dict(code='job_owner_unavailable', job_id=job_id,
            status=None, unavailable_code='job_registration_unavailable')) from exc


def _classify_job_stop(org, job_id, *, signal_missed=False):
    from runtime.daemon.jobs_runner import _RUNNER_TASKS, _validate_registration
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(404, detail={'code': 'unknown_job', 'job_id': job_id})
    if record.status != JobStatus.RUNNING:
        raise HTTPException(409, detail={'code': 'not_running', 'status': record.status.value})
    try:
        admission = owner_for(org.db)
        pause = getattr(org.db, '_task_pause_store', None)
        if admission is not None and pause is None:
            raise PauseControlError('pause_control_unavailable')
        with org.db._lock:
            if pause is not None:
                root = pause.root_uncommitted(record.task_id)
                pause.row_uncommitted(root['id'])  # strict history; active Pause permits owned Stop
            if admission is not None:
                admission.history_uncommitted()
        r = _RUNNER_TASKS.get((org.db, job_id))
        if r is not None:
            if r.org_slug != org.slug:
                raise DeferredTeamMove('job_registration_unavailable')
            _validate_registration(r)
            if r.task.done():
                raise DeferredTeamMove('job_registration_unavailable')
            if r.process is not None and r.process.returncode is None and not signal_missed:
                return r
            code = ('job_liveness_unknown' if signal_missed and r.process is not None and r.process.returncode is None
                    else 'job_runner_finalizing' if r.process is not None else 'job_runner_pending')
        else:
            code = 'job_liveness_unknown'
            if admission is not None:
                with org.db._lock:
                    admission.check_job_uncommitted(record)
                    if ('job', job_id) in admission.live:
                        raise DeferredTeamMove('job_registration_unavailable')
                    retained = admission.deferred_jobs.get(job_id)
                    if retained is not None:
                        original = retained.owner
                        state = original.state
                        if (original.admission is not admission or original.admission.db is not org.db
                                or state.org_slug != org.slug or state.kind != 'job' or state.source_id != job_id
                                or (state.task_id, state.agent_id) != (record.task_id, record.agent_name)
                                or not state.deferred or not state.producer_settled or state.unknown
                                or admission.history_uncommitted().get(('job', job_id, state.occurrence_id)) != state):
                            raise DeferredTeamMove('job_registration_unavailable')
                        code = 'job_runner_pending'
    except (DeferredTeamMove, PauseControlError) as exc:
        winner = org.db.get_job(job_id)
        if winner is not None and winner.status != JobStatus.RUNNING:
            raise HTTPException(409, detail={'code': 'not_running', 'status': winner.status.value}) from exc
        detail = dict(code='job_owner_unavailable', job_id=job_id,
                      status=winner.status.value if winner else None, unavailable_code=exc.code)
        if isinstance(exc, DeferredTeamMove) and exc.code in {'team_move_native_held', 'team_move_task_held'}:
            detail = dict(code='team_move_native_held', job_id=job_id, status=detail['status'], operation_id=exc.operation_id)
        raise HTTPException(409, detail=detail) from exc
    # A final fresh row read fences the classification too.
    winner = org.db.get_job(job_id)
    if winner is not None and winner.status != JobStatus.RUNNING:
        raise HTTPException(409, detail={'code': 'not_running', 'status': winner.status.value})
    raise HTTPException(409, detail={'code': code, 'job_id': job_id, 'status': 'running'})


@dual_router.post('/jobs/{job_id}/stop', response_model=JobStopResponse, responses={
    404: {'description': 'Unknown job', 'model': _JobStopUnknownResponse},
    409: {'description': 'Nonrunning, pending, finalizing, held or unknown owner', 'model': JobStopConflictResponse},
    503: {'description': 'Signal or request audit unavailable; inspect request_issued', 'model': JobStopUnavailableResponse},
})
async def stop_job(
    slug: str, job_id: str, org: OrgDep,
    task_id: str | None = None, session_id: str | None = None,
    has_bearer: bool = optional_bearer(),
) -> dict:
    """Request owned Stop, or terminalize a positively proven dead retained job."""
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(404, detail={'code': 'unknown_job', 'job_id': job_id})
    if record.status != JobStatus.RUNNING:
        raise HTTPException(409, detail={'code': 'not_running', 'status': record.status.value})
    _enforce_session_or_bearer(record, has_bearer=has_bearer,
        task_id=task_id, session_id=session_id, org=org)
    stopped_by = 'founder' if has_bearer else 'agent'
    try:
        r = _stop_disposition(org, job_id)
    except HTTPException as exc:
        if not isinstance(exc.detail, dict) or exc.detail.get('code') != 'job_liveness_unknown':
            raise
        return await _stop_dead_retained_job(org, record, refusal=exc)
    from runtime.daemon.jobs_runner import _signal_registered_job
    try:
        issued = _signal_registered_job(r, f'{stopped_by}_stop')
    except DeferredTeamMove:
        _stop_disposition(org, job_id, signal_missed=True)
        raise  # unavailable ownership never signals
    except OSError as exc:
        logging.getLogger(__name__).exception('Job Stop signal unavailable')
        raise HTTPException(503, detail=dict(code='job_stop_unavailable', job_id=job_id,
            request_issued=False, unavailable_code='signal_failed')) from exc
    except Exception as exc:
        logging.getLogger(__name__).exception('Job Stop signal outcome unknown')
        raise HTTPException(503, detail=dict(code='job_stop_unavailable', job_id=job_id,
            request_issued=None, unavailable_code='signal_failed')) from exc
    if not issued:
        _stop_disposition(org, job_id, signal_missed=True)
    try:
        AuditLogger(org.db).log_job_stopped(job_id=job_id, task_id=record.task_id, stopped_by=stopped_by)
    except Exception as exc:
        logging.getLogger(__name__).exception('Job Stop request audit unavailable after signal')
        raise HTTPException(503, detail=dict(code='job_stop_unavailable', job_id=job_id,
            request_issued=True, unavailable_code='request_audit_failed')) from exc
    return {'ok': True, 'id': job_id}


def _retained_job_run_actor(db, record: JobRecord) -> tuple[int, str] | None:
    """Authenticate the fixed run initiator and its unique original start id."""
    actor = record.reviewed_by
    if actor not in (record.agent_name, 'founder'):
        return None
    try:
        stamps = [datetime.fromisoformat(value) for value in
                  (record.created_at, record.reviewed_at, record.started_at)]
        if any(stamp.utcoffset() is None for stamp in stamps) or not stamps[0] <= stamps[1] <= stamps[2]:
            return None
        # Task-scoped indexed history; a malformed start or multiple matching
        # starts is uncertainty, never authority to choose an actor.
        starts = db.fetch_all_readonly("""SELECT id,agent,action,payload FROM audit_log WHERE task_id=?
            AND action IN ('job_auto_started','job_run_started')
            AND CASE WHEN json_valid(payload) AND json_type(payload)='object'
                AND json_type(payload,'$.script_request_id')='text'
                THEN json_extract(payload,'$.script_request_id')=? ELSE 1 END
            LIMIT 2""", (record.task_id, record.id))
        if len(starts) != 1:
            return None
        start = starts[0]
        expected = dict(script_request_id=record.id, cwd_resolved=record.cwd_resolved,
                        timeout_seconds=record.max_runtime_seconds, interpreter=record.interpreter.value)
        if start['action'] == 'job_auto_started':
            if actor != record.agent_name:
                return None
            expected.update(agent=actor, persistent=record.persistent)
        else:
            if actor != 'founder':
                return None
            expected.update(reviewer=actor)
        payload = _json.loads(start['payload'])
        if (start['agent'] == actor and payload == expected
                and isinstance(payload['cwd_resolved'], str) and payload['cwd_resolved']
                and (payload['timeout_seconds'] is None or type(payload['timeout_seconds']) is int)
                and (start['action'] != 'job_auto_started' or type(payload['persistent']) is bool)):
            return start['id'], actor
    except (ValueError, TypeError, sqlite3.Error, RecursionError):
        pass
    return None


def _retained_job_death_proof(db: Any, home: Path, root: Path, record: JobRecord) -> dict | None:
    from runtime.daemon.job_death import prove_job_dead, prove_prior_boot_job_dead

    deadline = time.monotonic() + 2
    try:
        (root / 'jobs' / f'{record.id}.err.process.json').lstat()
    except FileNotFoundError:
        start = _retained_job_run_actor(db, record)
        if time.monotonic() >= deadline:
            return None  # Include the start lookup's lock wait and full fetch.
        return (prove_prior_boot_job_dead(db, root, record.id, start, deadline=deadline)
                if start is not None else None)
    except OSError:
        return None
    # Present, dangling, unreadable or malformed records never fall through.
    identity = prove_job_dead(home, root, record.id)
    return dict(source='process_record', identity=identity) if identity is not None else None


async def _stop_dead_retained_job(org: OrgDep, record: JobRecord, *, refusal: HTTPException) -> dict:
    from runtime.daemon.jobs_runner import _RUNNER_TASKS, _require_job_attachment
    from runtime.runtime import daemon_home

    db, slug, root, home = org.db, org.slug, org.root, daemon_home()
    store = getattr(db, '_task_pause_store', None)
    if store is None or (db, record.id) in _RUNNER_TASKS:
        raise refusal
    identity = await asyncio.to_thread(_retained_job_death_proof, db, home, root, record)
    if identity is None:
        raise refusal
    reason = 'prior_boot_process_dead' if identity['source'] == 'audit_prior_boot' else 'orphaned_process_dead'
    # The existing root/DB terminal writer serializes against finalizers and
    # Pause. Unknown producer/journal/hold evidence is deliberately untouched.
    with store.writer(record.task_id):
        _require_job_attachment(db, slug)
        if org.db is not db or org.slug != slug or org.root != root:
            raise refusal
        try:
            _stop_disposition(org, record.id)
        except HTTPException as current:
            if not isinstance(current.detail, dict) or current.detail.get('code') != 'job_liveness_unknown':
                raise
        else:
            raise refusal  # A newly registered owner keeps its existing path.
        if (db, record.id) in _RUNNER_TASKS or db.get_job(record.id) != record:
            raise refusal
        start = _retained_job_run_actor(db, record)
        if start is None:
            raise refusal
        # Final bounded synchronous proof is immediately adjacent to the CAS;
        # no await or saved success can cross the write boundary.
        if _retained_job_death_proof(db, home, root, record) != identity:
            raise refusal
        if not db._transition_job_to_terminal_uncommitted(record.id, status=JobStatus.FAILED,
                exit_code=None, finished_at=_now_iso(), duration_ms=None,
                stdout_head=record.stdout_head, stderr_head=record.stderr_head,
                reason=reason):
            raise refusal  # A racing winner owns all terminal side effects.
        db.insert_audit_log_uncommitted(record.task_id, start[1], 'job_run_failed',
            dict(script_request_id=record.id, exit_code=None, duration_ms=None,
                 reason=reason))
    logging.getLogger(__name__).warning(
        'Job %s failed: %s; exit_code unknown; no signal issued', record.id, reason)
    try:
        await org.event_bus.publish(job_topic(record.id), dict(kind='terminal', status='failed',
            exit_code=None, duration_ms=None, reason=reason))
    except Exception:
        logging.getLogger(__name__).exception('Committed job terminal hint unavailable')
    try:
        _require_job_attachment(db, slug)
        if org.db is db:
            fire_resume_check_for_job(org, record.id)
    except Exception:
        logging.getLogger(__name__).exception('Committed job waiter notification unavailable')
    return {'ok': True, 'id': record.id}


@dual_router.post("/jobs/{job_id}/wait")
async def wait_job(
    slug: str, job_id: str, org: OrgDep,
    timeout_seconds: int = 30,
    task_id: str | None = None,
    session_id: str | None = None,
    has_bearer: bool = optional_bearer(),
) -> dict:
    """Long-poll until the job reaches a terminal state or the timeout fires.

    Returns ``record.model_dump() | {"timed_out": bool}``. ``timed_out=True``
    means the row was still ``running`` when the timeout fired; callers
    typically loop with another /wait.
    """
    if timeout_seconds <= 0 or timeout_seconds > 300:
        raise HTTPException(status_code=422, detail={"code": "invalid_timeout"})
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_job", "job_id": job_id},
        )
    _enforce_session_or_bearer(
        record, has_bearer=has_bearer,
        task_id=task_id, session_id=session_id, org=org, allow_recovery_read=True,
    )
    if record.status in _TERMINAL_SR_STATUSES:
        return record.model_dump() | {"timed_out": False}

    # Subscribe to the runner's terminal publish; race against the timeout.
    # Mirrors the SSE handler's race-window mitigation: the runner can
    # publish a terminal event between our DB check and our subscribe
    # registration, so we ALSO re-poll the DB on each loop iteration.
    sub_iter = org.event_bus.subscribe(job_topic(job_id)).__aiter__()
    next_task: asyncio.Task | None = asyncio.create_task(sub_iter.__anext__())
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    try:
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            # Wake every ~1s to re-poll the DB even if no event arrives.
            wait_for = min(remaining, 1.0)
            done, _pending = await asyncio.wait({next_task}, timeout=wait_for)
            if not done:
                rec_now = org.db.get_job(job_id)
                if rec_now is None:
                    break
                if rec_now.status in _TERMINAL_SR_STATUSES:
                    return rec_now.model_dump() | {"timed_out": False}
                continue
            try:
                evt = next_task.result()
            except StopAsyncIteration:
                break
            next_task = None
            if evt.get("kind") == "terminal":
                rec_now = org.db.get_job(job_id)
                if rec_now is not None and rec_now.status in _TERMINAL_SR_STATUSES:
                    return rec_now.model_dump() | {"timed_out": False}
            next_task = asyncio.create_task(sub_iter.__anext__())
    finally:
        if next_task is not None and not next_task.done():
            next_task.cancel()
            try:
                await next_task
            except (asyncio.CancelledError, StopAsyncIteration, Exception):
                pass

    rec_final = org.db.get_job(job_id)
    if rec_final is None:
        # Shouldn't happen — the row existed at the top of the handler.
        raise HTTPException(
            status_code=404, detail={"code": "unknown_job", "job_id": job_id},
        )
    timed_out = rec_final.status not in _TERMINAL_SR_STATUSES
    return rec_final.model_dump() | {"timed_out": timed_out}


class RunBody(BaseModel):
    cwd_override: str | None = None
    timeout_seconds: int | None = None


def _resolve_cwd(
    *, cwd_override: str | None, cwd_hint: str | None, workspace_root: Path,
) -> Path:
    if cwd_override is not None:
        if cwd_override.startswith("/"):
            return Path(cwd_override)
        return (workspace_root / cwd_override).resolve()
    if cwd_hint is not None:
        return (workspace_root / cwd_hint).resolve()
    return workspace_root


def _preflight_launch(
    *, interpreter: str, cwd_hint: str | None, workspace_root: Path,
    cwd_override: str | None = None,
) -> Path:
    """Resolve existing prerequisites without allocating output or launching."""
    try:
        cwd = _resolve_cwd(cwd_override=cwd_override, cwd_hint=cwd_hint,
                           workspace_root=workspace_root)
    except (ValueError, OSError):
        raise HTTPException(status_code=422, detail={"code": "invalid_cwd_override"})
    if not cwd.exists() or not cwd.is_dir():
        raise HTTPException(status_code=409, detail={"code": "cwd_missing", "resolved": str(cwd)})
    if _interpreter_binary(interpreter) is None:
        raise HTTPException(status_code=422, detail={
            "code": "interpreter_unavailable", "interpreter": interpreter,
        })
    return cwd


def _job_submission_digest(record: JobRecord) -> str:
    fields = ("id", "task_id", "agent_name", "title", "rationale", "script_text", "interpreter",
              "cwd_hint", "review_required", "persistent", "max_runtime_seconds", "created_at")
    value = record.model_dump(mode="json")
    return hashlib.sha256(_json.dumps({key: value[key] for key in fields},
        sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _authenticated_pending_submission(org, record: JobRecord, entry: dict | None) -> bool:
    """Server submission provenance permits unheld delivery after its SID ends.

    This proves only the original pending auto-job; it gives no live-session
    exception, founder approval, new submission or replacement entitlement.
    """
    if (entry is None or entry["phase"] != "pending_job" or record.review_required
            or entry["org"] != org.slug or entry["task_id"] != record.task_id
            or entry["agent"] != record.agent_name or entry["owner_identity"].get("job_id") != record.id):
        return False
    proof = entry["context"].get("job_submission")
    if proof is None or proof["digest"] != _job_submission_digest(record):
        return False
    audit = org.db._conn.execute("SELECT task_id,agent,action,payload FROM audit_log WHERE id=?",
                                (proof["audit_id"],)).fetchone()
    if audit is None or tuple(audit[:3]) != (record.task_id, record.agent_name, "job_submitted"):
        return False
    try:
        payload = _json.loads(audit["payload"])
    except (ValueError, TypeError):
        return False
    return (isinstance(payload, dict) and payload.get("script_request_id") == record.id
            and payload.get("submit_session_id") == entry["session_id"]
            and payload.get("submission_digest") == proof["digest"])


def _settle_pause_job(db, task_id: str, job_id: str, *, control, processes_empty: bool):
    """Stage only in the caller's existing job terminal writer."""
    store = getattr(db, '_task_pause_store', None)
    if store is None:
        return
    if control is None:
        raise PauseControlError('pause_control_unavailable')
    matches = [e for e in control['journal']['entries']
               if e['owner'] == 'job' and e['owner_identity'].get('job_id') == job_id]
    if len(matches) != 1 or matches[0]['task_id'] != task_id:
        raise PauseControlError('pause_control_unavailable')
    entry = matches[0]
    if (processes_empty and entry['phase'] != 'unknown'
            and not entry['context'].get('execution_unknown')):
        control['journal']['entries'].remove(entry)
    else:
        entry['phase'] = 'unknown'
        entry['started_at'] = entry['captured_generation'] = None
    store.save_journal_uncommitted(control)


@contextmanager
def _job_terminal_writer(org, task_id, registration):
    db = registration.db
    if org.db is not db or org.slug != registration.org_slug:
        raise DeferredTeamMove('job_registration_unavailable')
    store = getattr(db, '_task_pause_store', None)
    if store is None and registration.owner is not None:
        raise PauseControlError('pause_control_unavailable')
    if store is not None:
        with store.writer(task_id) as (_, control):
            yield control
    else:
        with db._lock:
            if db._conn.in_transaction:
                raise RuntimeError('job_terminal_sql_owner_unavailable')
            try:
                db._conn.execute('BEGIN IMMEDIATE')
                yield None
                db._conn.commit()
            except BaseException:
                db._conn.rollback()
                raise


def _prepare_job_run(
    org, *, job_id: str,
    cwd_override: str | None, timeout_override: int | None,
    trigger: str = "founder",
    trigger_actor: str | None = None,
    submit_session_id: str | None = None,
    _move_owner=None,
    _move_disposition=None,
) -> tuple | dict:
    """Automatic admission core used by submit and authenticated Pause rediscovery.

    ``trigger`` picks the audit action and the ``reviewed_by`` value:

    - ``"founder"`` (default) — legacy internal initiator (no HTTP caller). Logs job_run_started
      and stamps ``reviewed_by="founder"`` on the row.
    - ``"agent"`` — the auto-run-at-submit path. Logs job_auto_started with
      the agent's name, stamps ``reviewed_by=<agent>`` so audit traces stay
      coherent. ``trigger_actor`` is required when trigger="agent".
    """
    job_db, job_slug = org.db, org.slug
    from runtime.daemon.jobs_runner import _require_job_attachment

    def require_attachment():
        try:
            if org.db is not job_db or org.slug != job_slug:
                raise DeferredTeamMove('job_registration_unavailable')
            _require_job_attachment(job_db, job_slug)
        except BaseException:
            if _move_owner is not None:
                _move_owner.detached = True  # retain original uncertain owner
            raise

    require_attachment()
    record = job_db.get_job(job_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_job", "job_id": job_id},
        )

    if trigger != "agent":
        assert_origin_unheld(org, record.task_id)
    if record.status != JobStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail={"code": "not_pending", "status": record.status.value},
        )

    timeout = (
        timeout_override if timeout_override is not None
        else record.max_runtime_seconds
    )
    # `timeout=None` means unbounded — skip the positive-range validation.
    if timeout is not None and (timeout <= 0 or timeout > 86400):
        raise HTTPException(status_code=422, detail={"code": "invalid_timeout"})

    if trigger == "agent":
        if trigger_actor is None:
            raise ValueError("trigger_actor required when trigger='agent'")
        reviewer = trigger_actor
    else:
        reviewer = "founder"

    workspace_root = org.root / "workspaces" / record.agent_name
    preflight_error: HTTPException | None = None
    try:
        cwd_resolved = _preflight_launch(
            interpreter=record.interpreter.value, cwd_hint=record.cwd_hint,
            workspace_root=workspace_root, cwd_override=cwd_override,
        )
    except HTTPException as exc:
        preflight_error = exc

    # Reserve the launch before any output or runner side effect. A committed
    # winner drains even if Pause lands before asynchronous process creation.
    jobs_dir = org.root / "jobs"
    stdout_path, stderr_path = jobs_dir / f"{job_id}.out", jobs_dir / f"{job_id}.err"
    now = _now_iso()
    store = getattr(job_db, "_task_pause_store", None)
    audit = AuditLogger(job_db)
    if store is not None:
        lease = org.sessions.binding_lease(record.task_id, record.agent_name) if trigger == "agent" else nullcontext()
        with lease:
            with store.writer(record.task_id) as (root, control):
                require_attachment()
                current = job_db.get_job(job_id)
                if current is None or current.status != JobStatus.PENDING:
                    raise HTTPException(status_code=409, detail={"code": "not_pending"})
                if trigger != "agent":
                    try:
                        store.held_uncommitted(record.task_id)
                    except PauseControlError as exc:
                        raise HTTPException(status_code=409, detail=exc.detail) from exc
                entries = [] if control is None else control["journal"]["entries"]
                job_entry = next((e for e in entries if e["owner"] == "job"
                                  and e["owner_identity"].get("job_id") == job_id), None)
                task = job_db.get_task(record.task_id)
                effective = bool(control and control["held"] and root["status"] not in {"completed", "failed", "cancelled", "superseded"})
                if trigger == "agent":
                    sid = submit_session_id if submit_session_id is not None else (job_entry["session_id"] if job_entry else None)
                    exact = bool(_authenticated_pending_submission(org, current, job_entry)
                                 and sid == job_entry["session_id"] and trigger_actor == record.agent_name
                                 and task is not None and task.cancelled_at is None
                                 and task.status.value in {"pending", "in_progress"}
                                 and task.assigned_agent == record.agent_name)
                    exception = exact and effective and task.current_session_id == sid and any(
                        e["phase"] == "running" and normal_session_entry(job_db._conn, e)
                        and e["task_id"] == record.task_id and e["agent"] == record.agent_name and e["session_id"] == sid
                        and e["captured_generation"] == control["generation"]
                        for e in entries) and org.sessions.get_active(record.task_id, record.agent_name) == sid \
                        and not org.sessions.is_recovery_session(record.task_id, record.agent_name, sid)
                    if not exact or (effective and not exception):
                        return {"id": job_id, "status": "pending", "deferred": True, "code": "root_paused" if effective else "job_owner_unavailable"}
                if preflight_error is not None:
                    # Only authenticated, never-launched automatic work may fail here.
                    # Retain unknown/possible launch evidence and every race winner.
                    owned_entries = [e for e in entries if e["owner"] == "job"
                                     and e["owner_identity"].get("job_id") == job_id]
                    if (trigger != "agent" or len(owned_entries) != 1
                            or preflight_error.detail.get("code") not in {"cwd_missing", "interpreter_unavailable"}
                            or job_entry["started_at"] is not None
                            or job_entry["captured_generation"] is not None):
                        raise preflight_error
                    diagnostic = _json.dumps(preflight_error.detail, ensure_ascii=False)[:4096]
                    if not job_db._fail_unlaunched_job_uncommitted(
                            job_id, task_id=current.task_id, agent=current.agent_name,
                            finished_at=_now_iso(), diagnostic=diagnostic):
                        winner = job_db.get_job(job_id)
                        raise HTTPException(status_code=409, detail={
                            "code": "not_pending", "job_id": job_id,
                            "status": winner.status.value if winner else None,
                        })
                    control["journal"]["entries"].remove(job_entry)
                    store.save_journal_uncommitted(control)
                    job_db.insert_audit_log_uncommitted(current.task_id, current.agent_name,
                        "job_run_failed", {"script_request_id": job_id, "exit_code": None,
                            "duration_ms": 0, "reason": "spawn_failed"})
                else:
                    if job_entry is None:
                        if task is None:
                            raise HTTPException(status_code=409, detail={"code": "pause_control_unavailable"})
                        control = control or store.ensure_uncommitted(root["id"])
                        job_entry = {"id": f"job:{job_id}", "org": org.slug, "root_task_id": root["id"],
                            "task_id": record.task_id, "agent": record.agent_name,
                            "session_id": None, "owner": "job", "owner_identity": {"job_id": job_id},
                            "fingerprint": fingerprint(task), "generation": control["generation"],
                            "phase": "pending_job", "retry": {}, "context": {},
                            "started_at": None, "captured_generation": None}
                        control["journal"]["entries"].append(job_entry)
                    if current is None or current.status != JobStatus.PENDING:
                        raise HTTPException(status_code=409, detail={"code": "not_pending"})
                    if not job_db._transition_job_to_running_uncommitted(
                            job_id, reviewer=reviewer, reviewed_at=now, started_at=now,
                            cwd_resolved=str(cwd_resolved), max_runtime_seconds=timeout,
                            stdout_path=str(stdout_path), stderr_path=str(stderr_path)):
                        raise HTTPException(status_code=409, detail={"code": "not_pending"})
                    if job_entry is not None:
                        job_entry["phase"] = "possible_launch"
                        job_entry["captured_generation"] = control["generation"] if effective else None
                        store.save_journal_uncommitted(control)
                    payload = dict(script_request_id=job_id, cwd_resolved=str(cwd_resolved),
                                   timeout_seconds=timeout, interpreter=record.interpreter.value)
                    if trigger == "agent":
                        payload.update(agent=reviewer, persistent=record.persistent)
                    else:
                        payload.update(reviewer=reviewer)
                    job_db.insert_audit_log_uncommitted(record.task_id, reviewer,
                        "job_auto_started" if trigger == "agent" else "job_run_started", payload)
        if preflight_error is not None:
            # Writer committed the failed row, audit and proven-no-launch settlement.
            fire_resume_check_for_job(org, job_id)
            refusal = HTTPException(status_code=preflight_error.status_code, detail={
                **preflight_error.detail, "job_id": job_id, "status": "failed",
            })
            if _move_disposition is not None:
                # Exact native COMMIT and postcommit bridge completed; this
                # certifies this refusal only, never an HTTP error category.
                _move_disposition.no_effect_error = refusal
            raise refusal
    else:
        if preflight_error is not None:
            # Without the authenticated journal there is no settlement authority.
            raise preflight_error
        now = _now_iso()
        require_attachment()
        try:
            job_db.transition_job_to_running(
                job_id,
                reviewer=reviewer,
                reviewed_at=now,
                started_at=now,
                cwd_resolved=str(cwd_resolved),
                max_runtime_seconds=timeout,
                stdout_path=str(stdout_path),
                stderr_path=str(stderr_path),
            )
        except ValueError:
            raise HTTPException(status_code=409, detail={"code": "not_pending"})

        audit = AuditLogger(job_db)
        if trigger == "agent":
            audit.log_job_auto_started(
                task_id=record.task_id, job_id=job_id, agent=reviewer,
                cwd_resolved=str(cwd_resolved),
                timeout_seconds=timeout,
                interpreter=record.interpreter.value,
                persistent=record.persistent,
            )
        else:
            audit.log_job_run_started(
                task_id=record.task_id, job_id=job_id, reviewer=reviewer,
                cwd_resolved=str(cwd_resolved),
                timeout_seconds=timeout,
                interpreter=record.interpreter.value,
            )


    return (record, timeout, reviewer, cwd_resolved, jobs_dir, stdout_path,
            stderr_path, now, job_db, job_slug, workspace_root, require_attachment)


async def _run_job_core_impl(
    org, *, job_id: str, cwd_override: str | None, timeout_override: int | None,
    trigger: str = "founder", trigger_actor: str | None = None,
    submit_session_id: str | None = None, _move_owner=None, _move_disposition=None,
) -> dict:
    from runtime.infrastructure.async_work import joined_thread
    # Coroutine gates remain on the daemon loop. Every synchronous ownership
    # scope (including the session lease and writer) finishes on one worker.
    async with org.db_lock:
        prepared = await joined_thread(_prepare_job_run, org, job_id=job_id,
            cwd_override=cwd_override, timeout_override=timeout_override,
            trigger=trigger, trigger_actor=trigger_actor, submit_session_id=submit_session_id,
            _move_owner=_move_owner, _move_disposition=_move_disposition)
    if isinstance(prepared, dict):
        return prepared
    (record, timeout, reviewer, cwd_resolved, jobs_dir, stdout_path,
        stderr_path, now, job_db, job_slug, workspace_root, require_attachment) = prepared

    # Registration spans preparation, launch and the committed ownership tail.
    from runtime.daemon.jobs_runner import (start_registered_job, _capture_registration,
        _validate_registration, _validate_output_registration, _release_registration, JobRunResult)
    from runtime.orchestrator.producer_move import _stage_job_terminal_uncommitted, _release_job_terminal, _DeferredJob

    def defer_owned_job(registration):
        owner = registration.owner
        with _job_terminal_writer(org, record.task_id, registration):
            _validate_registration(registration, running_task=True)
            candidate = _stage_job_terminal_uncommitted(owner, observed=False, deferred=True)
        if candidate is not None:
            owner.state = candidate
            if candidate.deferred and candidate.producer_settled:
                owner.admission.deferred_jobs[job_id] = _DeferredJob(owner, owned_run)
                _release_registration(registration)
            _release_job_terminal(owner, candidate)

    async def _run_and_persist(registration):
        async def publish_output(evt):
            # Yield BEFORE fresh identity checks, including for tiny lines in
            # an already-buffered chunk. Two pumps own at most two awaited
            # publications. No historical replay, queue or per-line Task.
            await asyncio.sleep(0)
            if registration.output_error is not None:
                return  # failed channel already recorded; disk capture continues
            try:
                require_attachment()
                _validate_output_registration(registration)
                # Current EventBus acquires/releases its lock without awaiting
                # inside it, then puts into unbounded subscriber queues. Thus
                # it cannot suspend after this fence under that contract.
                await org.event_bus.publish(job_topic(job_id), evt)
            except Exception as exc:
                registration.tail_failed = True
                registration.output_error = exc
                logging.getLogger(__name__).exception(
                    'Job output publication failed; retaining unknown tail for %s; '
                    'remaining output is captured to the original files', job_id)
                # Keep draining files and preserve the actual execution result
                # and first cause. Publication failure is not spawn/process failure.

        failed_tail = False
        require_attachment()
        with org._runner_lifetime() as admitted:
            if not admitted:
                raise DeferredTeamMove('job_registration_unavailable')
            await joined_thread(_validate_registration, registration,
                running_task=True, current_task=asyncio.current_task())
        try:
            jobs_dir.mkdir(parents=True, exist_ok=True)
            stdout_path.write_bytes(b'')
            stderr_path.write_bytes(b'')
            result = await _spawn_job(job_id=job_id, registration=registration,
                script_text=record.script_text, interpreter=record.interpreter.value,
                cwd=str(cwd_resolved), stdout_path=str(stdout_path), stderr_path=str(stderr_path),
                max_runtime_seconds=timeout, max_output_bytes=record.max_output_bytes,
                publish=publish_output, task_id=record.task_id,
                workspace_root=str(workspace_root), move_owner=registration.owner, attachment=org)
        except DeferredTeamMove:
            defer_owned_job(registration)
            return None
        except Exception as exc:
            failed_tail = True
            diagnostic = await asyncio.to_thread(mask_text, org.root, str(exc))
            result = JobRunResult(status='failed', exit_code=None, duration_ms=None,
                stdout_head=None, stderr_head=diagnostic[:4096], stdout_bytes=0, stderr_bytes=0,
                truncated_stdout=False, truncated_stderr=False,
                reason='spawn_failed' if isinstance(exc, (FileNotFoundError, OSError)) else 'internal_error')

        # Execution handling ends here: publication failures cannot rewrite its result.
        # OS I/O must precede root/DB writer acquisition. Only the boolean
        # crosses into the existing CAS + audit + journal transaction. Failed
        # output/execution tails and pre-existing unknowns retain uncertainty.
        processes_empty = False
        if not failed_tail and not registration.tail_failed:
            try:
                processes_empty = await asyncio.to_thread(confirm_job_processes_empty, registration)
            except Exception:
                pass  # Probe/executor failure cannot manufacture closure.
        candidate = None
        with _job_terminal_writer(org, record.task_id, registration) as control:
            _validate_registration(registration, running_task=True)
            changed = job_db._transition_job_to_terminal_uncommitted(job_id,
                status=JobStatus(result.status), exit_code=result.exit_code,
                finished_at=_now_iso(), duration_ms=result.duration_ms,
                stdout_head=result.stdout_head, stderr_head=result.stderr_head, reason=result.reason)
            if not changed:
                return job_db.get_job(job_id)  # winner owns every terminal side effect
            payload = dict(script_request_id=job_id, exit_code=result.exit_code, duration_ms=result.duration_ms)
            if result.status == 'completed':
                payload.update(stdout_bytes=result.stdout_bytes, stderr_bytes=result.stderr_bytes,
                    truncated_stdout=result.truncated_stdout, truncated_stderr=result.truncated_stderr)
            else:
                payload['reason'] = result.reason or 'unknown'
            job_db.insert_audit_log_uncommitted(record.task_id, reviewer,
                'job_run_completed' if result.status == 'completed' else 'job_run_failed', payload)
            candidate = _stage_job_terminal_uncommitted(registration.owner,
                observed=registration.observed, failed=failed_tail or registration.tail_failed)
            _settle_pause_job(job_db, record.task_id, job_id, control=control, processes_empty=processes_empty)
        # COMMIT succeeded. Any exception/ambiguous COMMIT above retains unknown
        # ownership, without blind append/retry, terminal hint or wake.
        if candidate is not None:
            registration.owner.state = candidate
        if (candidate is None and not failed_tail and not registration.tail_failed
                or candidate is not None and candidate.producer_settled):
            _release_registration(registration)
        _release_job_terminal(registration.owner, candidate, callback=owned_run)
        require_attachment()
        current = job_db.get_job(job_id)
        if current is not None and current.status in _TERMINAL_SR_STATUSES:
            try:
                await org.event_bus.publish(job_topic(job_id), dict(kind='terminal',
                    status=current.status.value, exit_code=current.exit_code,
                    duration_ms=current.duration_ms, reason=current.reason))
            except Exception:
                logging.getLogger(__name__).exception('Committed job terminal hint unavailable')
            try:
                require_attachment()
                fire_resume_check_for_job(org, job_id)
            except Exception:
                logging.getLogger(__name__).exception('Committed job waiter notification unavailable')
        return current

    async def owned_run(owner):
        # Capture loop identity here; native validation checks that exact task.
        with org._runner_lifetime() as admitted:
            if not admitted:
                raise DeferredTeamMove('job_registration_unavailable')
            registration = await joined_thread(_capture_registration, job_db, job_id, owner,
                current_task=asyncio.current_task())
        # Only the execution boundary above classifies a real deferral. A
        # finalization/release failure stays unknown, never a second append.
        return await _run_and_persist(registration)

    await start_registered_job(job_id, owned_run, db=job_db, org_slug=job_slug,
        move_owner=_move_owner)

    return {
        "id": job_id,
        "status": "running",
        "started_at": now,
        "cwd_resolved": str(cwd_resolved),
        "timeout_seconds": timeout,
        "events_url": f"/api/v1/orgs/{org.slug}/jobs/{job_id}/events",
    }


@router.post("/jobs/{job_id}/run", status_code=410, deprecated=True, responses={
    404: {"description": "Unknown job"}, 409: {"description": "Held root or nonpending job"},
    410: {"description": "job_manual_run_removed: manual execution is retired; no job was run"},
})
async def run_job_route(
    slug: str, job_id: str, body: RunBody, org: OrgDep,
) -> dict:
    """Nonexecuting compatibility tombstone; reject legacy pending IDs explicitly."""
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_job", "job_id": job_id})
    assert_origin_unheld(org, record.task_id)
    if record.status != JobStatus.PENDING:
        raise HTTPException(status_code=409, detail={"code": "not_pending", "status": record.status.value})
    raise HTTPException(status_code=410, detail={
        "code": "job_manual_run_removed",
        "message": "Manual job execution is retired. This job was not run. Inspect its history; reject a legacy pending job with a reason if it should be closed.",
    })


@router.get("/jobs/{job_id}/output")
async def get_job_output(
    slug: str, job_id: str, org: OrgDep,
    stream: str = "both",
    max_bytes: int = 1_048_576,
) -> dict:
    try:
        with org.db._memory_collection_read_budget():
            record = org.db.get_job(job_id)
    except CensusReadUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_job"})
    return _read_job_output_payload(record, stream=stream, max_bytes=max_bytes)


def _terminal_frame_from_record(record) -> str:
    payload = {
        "status": record.status.value,
        "exit_code": record.exit_code,
        "duration_ms": record.duration_ms,
        "reason": record.reason,
    }
    return f"event: terminal\ndata: {_json.dumps(payload)}\n\n"


@router.get("/jobs/{job_id}/events")
async def job_events_stream(slug: str, job_id: str, org: OrgStreamDep, request: Request) -> StreamingResponse:
    record = org.db.get_job(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_job"})

    async def gen():
        # If already terminal at request time, emit one terminal event and close.
        if record.status in _TERMINAL_SR_STATUSES:
            yield _terminal_frame_from_record(record)
            return

        # Race window: between this check and the moment the subscription is
        # actually registered inside event_bus.subscribe (which only happens
        # on the first __anext__), the runner can publish a terminal event and
        # we'd miss it — hanging until disconnect. Mitigate by waking up
        # periodically to re-poll the DB; the row is the authoritative source.
        sub_iter = _stream_org_events(request, org, job_topic(job_id)).__aiter__()
        next_task: asyncio.Task | None = asyncio.create_task(sub_iter.__anext__())
        try:
            while True:
                done, _pending = await asyncio.wait({next_task}, timeout=1.0)
                if not done:
                    # Timeout: re-check DB in case we raced past a terminal publish.
                    with _stream_org_reader(request, org):
                        rec_now = org.db.get_job(job_id)
                    if rec_now is None:
                        return
                    if rec_now.status in _TERMINAL_SR_STATUSES:
                        yield _terminal_frame_from_record(rec_now)
                        return
                    continue
                try:
                    evt = next_task.result()
                except StopAsyncIteration:
                    return
                next_task = None
                kind = evt.get("kind", "line")
                if kind == "line":
                    stream_name = evt.get("stream", "stdout")
                    yield f"event: {stream_name}\ndata: {_json.dumps({'line': evt.get('line', ''), 'ts': evt.get('ts')})}\n\n"
                elif kind == "terminal":
                    with _stream_org_reader(request, org):
                        rec_now = org.db.get_job(job_id)
                    if rec_now is not None and rec_now.status in _TERMINAL_SR_STATUSES:
                        yield _terminal_frame_from_record(rec_now)
                        return
                next_task = asyncio.create_task(sub_iter.__anext__())
        finally:
            if next_task is not None and not next_task.done():
                next_task.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream")


async def _run_job_core(org, *, job_id: str, cwd_override: str | None,
    timeout_override: int | None, trigger: str = 'founder',
    trigger_actor: str | None = None, submit_session_id: str | None = None) -> dict:
    with org._runner_lifetime() as admitted:
        if not admitted:
            raise DeferredTeamMove('job_registration_unavailable')
        queue = org.orchestrator._queue
        if queue is not None and hasattr(queue, 'bind_loop'):
            queue.bind_loop(asyncio.get_running_loop())
        return await _run_job_core_owned(org, job_id=job_id, cwd_override=cwd_override,
            timeout_override=timeout_override, trigger=trigger, trigger_actor=trigger_actor,
            submit_session_id=submit_session_id)


async def _run_job_core_owned(org, *, job_id: str, cwd_override: str | None,
    timeout_override: int | None, trigger: str = 'founder',
    trigger_actor: str | None = None, submit_session_id: str | None = None) -> dict:
    from runtime.infrastructure.async_work import joined_thread
    admission = await joined_thread(owner_for, org.db)
    owner = None
    from runtime.orchestrator.producer_move import NativeWriterDisposition
    disposition = NativeWriterDisposition()
    deferred = failed = False
    primary = None
    def reserve() -> None:
        nonlocal owner
        # Retain the actual native result even if joined_thread re-raises
        # cancellation after reserve commits but before its await returns.
        owner = admission.reserve('job', job_id)
    try:
        if admission is not None:
            await joined_thread(reserve)
        result = await _run_job_core_impl(org, job_id=job_id, cwd_override=cwd_override,
            timeout_override=timeout_override, trigger=trigger, trigger_actor=trigger_actor,
            submit_session_id=submit_session_id, _move_owner=owner,
            _move_disposition=disposition)
        deferred = bool(result.get('deferred'))
        return result
    except DeferredTeamMove as exc:
        deferred = True
        return {'id': job_id, 'status': 'pending', 'deferred': True, 'code': exc.code}
    except BaseException as exc:
        primary = exc
        failed = exc is not disposition.no_effect_error
        raise
    finally:
        if owner is not None and not getattr(owner, 'detached', False):
            try:
                await joined_thread(owner.finish, deferred=deferred, failed=failed)
            except BaseException as settlement:
                if primary is None:
                    raise
                primary.add_note(f'job native ownership settlement failed: {settlement}')
