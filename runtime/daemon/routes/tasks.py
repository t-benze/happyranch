"""Task submission and inspection endpoints."""
from __future__ import annotations

from runtime.org_secrets.content import admit, admit_async, completion_content, decision_attachments

from runtime.infrastructure.memory_collection import CensusReadUnavailable
from runtime.infrastructure.db.authority_v2_admission import omitted_completion_replay_matches

import asyncio
from runtime.infrastructure.async_work import joined_thread
import json as _json
import logging
import os
import signal
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import Depends, APIRouter, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sse_starlette.sse import EventSourceResponse
from fastapi.responses import JSONResponse, Response

from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.content_disposition import attachment_content_disposition
from runtime.daemon.org_state import OrgState
from runtime.daemon.routes._org_dep import OrgDep, OrgStreamDep, _stream_org_events
from runtime.daemon.routes.task_attribute_models import AttributeErrorResponse
from runtime.daemon.routes.task_roots_export import (
    LIST_RESPONSES, EXPORT_RESPONSES, ExportLimit, root_attribute_filters, prepare_root_filters,
    encode_roots_export, export_controls, export_headers,
)
from runtime.task_attribute_filters import AttributeFilter, AttributeFilterError
from runtime.daemon.runner import enqueue_task
from runtime.daemon.state import DaemonState
from runtime.daemon.task_discussions import DiscussionCommit, DiscussionDraft, discuss, founder_only
from runtime.daemon.task_discussion_reads import task_associations
from runtime.daemon.work_status import derive_work_status
from runtime.daemon.task_workflow_presentation import (
    TaskDetailPresentationResponse, task_workflow_presentation,
)
from runtime.workflows.sequential_start import sequential_start_decision_schema
from runtime.workflows.sequential_refusals import RefusalCause
from runtime.infrastructure.db.tasks import InvalidLineage, TaskThreadOriginUnavailable, _RetryEvidenceRefusal
from runtime.infrastructure.db.task_reconciliation import (
    selected_scope, gated_roots, HistoricalReceiptResponse, PreflightResponse, ReconcileFailedContinuationBody,
    ReconciliationError, ReconciliationRefusal, ReconciliationResponse,
    RetryVerificationResponse, TaskReconciliation, canonical, digest, exact_scope,
    identifier, request_body, require,
)
from runtime.infrastructure.task_pause_controls import PauseControlError, TaskPauseListReader
from runtime.infrastructure.db.task_attributes import AttributeStoreError
from runtime.task_attributes import AttributeValidationError
from runtime.task_attribute_admission import validate_initial_attributes, write_initial_attributes_uncommitted
from runtime.infrastructure.task_attachment_store import (
    MAX_TASK_ATTACHMENTS_PER_TASK,
    MAX_TASK_ATTACHMENT_BYTES,
    TaskAttachmentInvalidName,
    TaskAttachmentNotFound,
    TaskAttachmentStore,
    TaskAttachmentTooLarge,
    TaskAttachmentTooMany,
    TaskAttachmentUnsupportedType,
    resolve_content_type,
    sanitize_display_name,
)
from runtime.models import Escalation, InvalidEscalation, NextStep
from runtime.models import BlockKind, TaskAttachmentRecord, TaskAttachmentRef, TaskRecord, TaskStatus, TaskPauseControlRequest, TaskPauseControlResponse, TaskPauseOverview
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.escalation_reason import derive_current_escalation_reason
from runtime.orchestrator.task_pause import assert_origin_unheld, origin_guard
from runtime.orchestrator.task_wait_readers import ChildWaitBudget, derive_child_wait

if TYPE_CHECKING:
    from runtime.orchestrator.agent_def import AgentDef, AgentParseError

logger = logging.getLogger(__name__)

from runtime.orchestrator.run_step import (
    _await_worktree_cleanup,
    _defer_root_worktree_batches,
    _capture_root_worktree_transition, _RootWorktreeTransitions, _root_worktree_batch, _await_root_worktree_batch,
)

router = APIRouter(dependencies=[require_token()])


@contextmanager
def _reconciliation_boundary(org: OrgState, *, live: bool = False, version: int = 1):
    """org.db_lock is held by the async caller; never await under these gates."""
    db, sessions = org.db, org.sessions
    store = getattr(db, "_task_pause_store", None)
    scope = selected_scope(version)
    with ExitStack() as stack:
        if live:
            require(sessions is not None, "control_unavailable", 503)
            stack.enter_context(sessions.binding_lease(scope["owner"], scope["manager"]))
            require(store is not None and store.org_slug == org.slug, "control_unavailable", 503)
            roots = gated_roots(version)
            # Release root-resolution RLock before acquiring either gate.
            with db._lock:
                require(not db._conn.in_transaction, "control_unavailable", 503)
                require(all(store.root_uncommitted(r)["id"] == r for r in roots), "stale_state")
            for root_id in roots:
                stack.enter_context(store.gate(root_id))
        stack.enter_context(db._lock)
        require(not db._conn.in_transaction, "control_unavailable", 503)
        require(org.db is db and org.sessions is sessions and getattr(db, "_task_pause_store", None) is store,
                "control_unavailable", 503)
        yield TaskReconciliation(db, version)


def _reconciliation_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ReconciliationError):
        return HTTPException(exc.status, detail={"code": exc.code})
    if isinstance(exc, _RetryEvidenceRefusal):
        return HTTPException(409, detail={"code": str(exc)})
    if isinstance(exc, PauseControlError):
        code = "root_paused" if exc.detail["code"] == "root_paused" else "control_unavailable"
        return HTTPException(409 if code == "root_paused" else 503, detail={"code": code})
    if isinstance(exc, sqlite3.Error):
        code = "database_busy" if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "storage_unavailable"
        return HTTPException(503, detail={"code": code})
    return HTTPException(409, detail={"code": "malformed_evidence"})


_RECONCILIATION_RESPONSES = {code: {"model": ReconciliationRefusal} for code in (403, 404, 409, 422, 503)}
_RECONCILIATION_RESPONSES[401] = {"description": "Existing bearer refusal"}


class PreparationRecoveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    task_id: str
    invocation_id: str | None
    attempt_id: str | None
    owner: dict | None
    state_digest: str
    eligible: bool
    missing_predicates: list[str]
    first_cause: dict | None
    committed: bool
    code: str | None = None


class ReconcilePreparationBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=1)
    operation_key: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")
    expected_state_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    invocation_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    attempt_id: str = Field(pattern=r"^[a-f0-9]{32}$")


def _preparation_error(exc):
    from runtime.infrastructure.db.tasks import RepositoryPreparationError
    if isinstance(exc, RepositoryPreparationError):
        return HTTPException(exc.status, detail={"code": exc.code, "committed": False})
    if isinstance(exc, sqlite3.Error):
        return HTTPException(503, detail={"code": "storage_unavailable", "committed": None, "readback_required": True})
    if isinstance(exc, PauseControlError):
        code = "held" if exc.detail.get("code") == "root_paused" else "control_unavailable"
        return HTTPException(409 if code == "held" else 503, detail={"code": code, "committed": False})
    return HTTPException(503, detail={"code": "evidence_unavailable", "committed": False})


def _preparation_registry_gate(mutex, registry, key, factory, acquire):
    """Immediate SAME-map lookup; never retain a registry mutex for gate work."""
    acquire(mutex)
    try:
        gate = registry.get(key)
        if gate is None:
            gate = factory()
            registry[key] = gate
        return gate
    finally:
        mutex.release()


@contextmanager
def _preparation_owned_transaction(db, store, task_id, root_id, before_commit, committed):
    """Preparation only: caller owns binding/root/move/DB, with no lookup reentry."""
    from runtime.infrastructure.db.tasks import _repository_require
    _repository_require(not db._conn.in_transaction, "control_unavailable", 503)
    db._conn.execute("BEGIN IMMEDIATE")
    try:
        # Equivalent native writer root/row validation under the already-owned
        # stable gate. Ordinary store.writer and registry semantics stay intact.
        _repository_require(store.root_uncommitted(task_id)["id"] == root_id, "stale_state")
        store.row_uncommitted(root_id)
        yield
        before_commit()
        db._conn.commit()
    except BaseException:
        db._conn.rollback()
        raise
    # Publish successful COMMIT before any budget/context restoration can fail.
    committed()


@router.get("/tasks/{task_id}/preparation-recovery", response_model=PreparationRecoveryResponse,
    responses={code: {"description": "Bounded preparation refusal"} for code in (401, 404, 409, 422, 503)})
async def preparation_recovery(task_id: str, request: Request, org: OrgDep,
        operation_key: str | None = Query(default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$")) -> dict:
    from runtime.infrastructure.db.tasks import RepositoryPreparationError, _repository_require
    try:
        _repository_require(0 < len(task_id) <= 256 and task_id.isprintable(), "invalid_request", 422)
        async for chunk in request.stream():
            _repository_require(not chunk, "invalid_request", 422)
        _repository_require(len(request.query_params.multi_items()) <= 1, "invalid_request", 422)
        _repository_require(not set(request.query_params)-{"operation_key"}, "invalid_request", 422)
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            view = org.db.repository_preparation_snapshot_uncommitted(task_id)
            if operation_key is not None:
                # Exact-key readback after a lost POST response/COMMIT. No
                # control action, second apply or replacement operation key.
                rows = org.db._conn.execute("SELECT payload FROM audit_log WHERE task_id=? "
                    "AND action='repository_preparation_reconciliation' ORDER BY id LIMIT 129", (task_id,)).fetchall()
                _repository_require(len(rows) <= 128, "evidence_unavailable", 503)
                found = []
                for row in rows:
                    _repository_require(type(row[0]) is str and len(row[0].encode()) <= 16384,
                        "evidence_unavailable", 503)
                    saved = _json.loads(row[0])
                    if saved["command"]["operation_key"] == operation_key:
                        found.append(org.db.repository_preparation_operation_uncommitted(task_id, saved["command"]))
                _repository_require(len(found) == 1, "operation_unavailable", 404)
                return found[0]
            return view
    except (RepositoryPreparationError, PauseControlError, sqlite3.Error, CensusReadUnavailable,
            ValueError, KeyError, TypeError) as exc:
        raise _preparation_error(exc) from None


@router.post("/tasks/{task_id}/reconcile-preparation", response_model=PreparationRecoveryResponse,
    dependencies=[Depends(_require_human)],
    responses={code: {"description": "Bounded preparation refusal; no settlement"} for code in (401, 403, 404, 409, 422, 503)},
    openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
        "schema": ReconcilePreparationBody.model_json_schema()}}}})
async def reconcile_preparation(task_id: str, request: Request, org: OrgDep):
    from runtime.infrastructure.db.tasks import (
        RepositoryPreparationError, _repository_require, repository_preparation_command,
    )
    from runtime.orchestrator.workspace_adapters import _repo_refresh_lease
    import time
    durable_response = None
    commit_attempted = False
    try:
        _repository_require(0 < len(task_id) <= 256 and task_id.isprintable(), "invalid_request", 422)
        raw = bytearray()
        async for chunk in request.stream():
            _repository_require(len(raw)+len(chunk) <= 16384, "invalid_request", 422)
            raw.extend(chunk)
        _repository_require(not request.query_params and not request.headers.getlist("X-HappyRanch-Task-Session"),
            "invalid_request", 422)
        body = repository_preparation_command(bytes(raw))
        def reconcile() -> dict | JSONResponse:
            nonlocal durable_response
            def committed() -> None:
                nonlocal durable_response
                durable_response = response
            deadline = time.monotonic()+30.0
            def acquire(lock):
                # Serving routes refuse immediately; no application-lock wait may
                # occupy this event loop or create a binding -> repository cycle.
                _repository_require(time.monotonic() < deadline and lock.acquire(blocking=False),
                    "control_unavailable", 503)
            def before_commit():
                nonlocal commit_attempted
                _repository_require(time.monotonic() < deadline, "control_unavailable", 503)
                if time.monotonic() > org.db._collection_read_deadline:
                    raise CensusReadUnavailable("census_database_deadline")
                commit_attempted = True
            with ExitStack() as reading:
                acquire(org.db._lock)
                reading.callback(org.db._lock.release)
                reading.enter_context(org.db._memory_collection_read_budget())
                reading.enter_context(org.db.coherent_read_view())
                replay = org.db.repository_preparation_operation_uncommitted(task_id, body)
                if replay is not None:
                    durable_response = replay
                    return replay if replay["committed"] else JSONResponse(status_code=409, content=replay)
                view = org.db.repository_preparation_snapshot_uncommitted(task_id, body["invocation_id"], body["attempt_id"])
                store = getattr(org.db, "_task_pause_store", None)
                live = None if store is None else store._live.get(body["invocation_id"])
                root_id = None if store is None else store.root_uncommitted(task_id)["id"]
                selected = () if live is None else tuple(live._repository_preparations.items())
                resources = [(key, e, dict(e.repository), e.repo_dir) for key, e in selected]
                reservation = None if live is None else live.move_reservation
                _repository_require(not {"active_worker", "active_preparation"}.intersection(view["missing_predicates"]),
                    "active_owner")
                _repository_require(live is None or not (getattr(live, "_repository_worker_active", False)
                    or getattr(live, "_repository_completion_active", False)), "active_owner")
            # An absent old owner cannot be recreated. Persist that refusal under
            # the original task, preserving every journal/result/reservation byte.
            _repository_require(org.sessions is not None and store is not None
                and store.db is org.db and store.org_slug == org.slug, "control_unavailable", 503)
            sessions = org.sessions
            native_binding = None if live is None else live.repository_preparation_binding()[0]
            with ExitStack() as stack:
                validations = []
                if live is not None:
                    _repository_require(live.refusal_attempt_id == body["attempt_id"], "conflicting_history")
                    ordered = sorted((pin["device"], pin["inode"], key, e, pin, path)
                        for key, e, pin, path in resources)
                    _repository_require(len({(dev, ino) for dev, ino, *_ in ordered}) == len(ordered),
                        "conflicting_history")
                    # SAME physical order as the worker, BEFORE binding/root/move/DB.
                    # Busy resource admission is an immediate refusal on this loop.
                    for _, _, _, evidence, pin, path in ordered:
                        try:
                            lease = stack.enter_context(_repo_refresh_lease(path,
                                deadline=deadline, cancel_requested=None,
                                expected_repository=pin, blocking=False))
                        except TimeoutError:
                            raise RepositoryPreparationError("active_owner") from None
                        lease[1]()
                        validations.append(lease[1])
                    # The native tracker mutex can be held by the off-loop thread
                    # release worker through COMMIT. Its lookup must also refuse
                    # immediately, before taking the persistent binding gate.
                    binding = _preparation_registry_gate(sessions._lock, sessions._binding_leases,
                        (task_id, live.agent), threading.Lock, acquire)
                    acquire(binding)
                    stack.callback(binding.release)
                    # Loaded/source and filesystem observations stay outside the
                    # short root/move/DB writer, after resource/binding admission.
                    current_binding, current_db = live.repository_preparation_binding()
                    _repository_require(current_binding == native_binding and current_db is org.db, "stale_state")
                    for validate in validations:
                        validate()
                root_gate = _preparation_registry_gate(store._gates_lock, store._gates,
                    root_id, threading.RLock, acquire)
                for lock in (root_gate, org.orchestrator._team_moves.gate, org.db._lock):
                    acquire(lock)
                    stack.callback(lock.release)
                _repository_require(time.monotonic() < deadline, "control_unavailable", 503)
                with org.db._memory_collection_read_budget(publication=True):
                    with _preparation_owned_transaction(org.db, store, task_id, root_id, before_commit, committed):
                        replay = org.db.repository_preparation_operation_uncommitted(task_id, body)
                        if replay is not None:
                            response = replay
                            return replay if replay["committed"] else JSONResponse(status_code=409, content=replay)
                        _repository_require(store.root_uncommitted(task_id)["id"] == root_id, "stale_state")
                        _repository_require(org.sessions is sessions and org.db._task_pause_store is store, "stale_state")
                        _repository_require(store._live.get(body["invocation_id"]) is live, "stale_state")
                        if live is not None:
                            _repository_require(live.refusal_attempt_id == body["attempt_id"]
                                and tuple(live._repository_preparations.items()) == selected
                                and live.identity == body["invocation_id"] and live.task.id == task_id
                                and live.orch is org.orchestrator and live.orch._db is org.db
                                and live.orch._sessions is sessions
                                and live.move_reservation is reservation
                                and live.agent == native_binding["agent"] and live.session_id == native_binding["session_id"]
                                and all(e.owner is live and e.obligation == key and e.binding == native_binding
                                    and e.repository == pin and e.repo_dir == path for key, e, pin, path in resources), "stale_state")
                            _repository_require(not live._repository_worker_active
                                and not getattr(live, "_repository_completion_active", False), "active_owner")
                        current = org.db.repository_preparation_snapshot_uncommitted(task_id,
                            body["invocation_id"], body["attempt_id"])
                        _repository_require(current["state_digest"] == body["expected_state_digest"], "stale_state")
                        from runtime.daemon.preparation_recovery import settle_preparation
                        code = settle_preparation(current, live, native_binding)
                        response = dict(current, committed=code is None, code=code)
                        org.db.insert_audit_log_uncommitted(task_id, "founder", "repository_preparation_reconciliation",
                            {"command": body, "response": response})
                if code is not None:
                    # Refusal audit committed, settlement did not. Keep first cause.
                    return JSONResponse(status_code=409, content=response)
                return response
        return await joined_thread(reconcile)
    except (RepositoryPreparationError, PauseControlError, sqlite3.Error, CensusReadUnavailable,
            OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        if durable_response is not None:
            raise HTTPException(503, detail={"code": "evidence_unavailable",
                "committed": durable_response["committed"], "readback_required": True}) from None
        if commit_attempted:
            raise HTTPException(503, detail={"code": "storage_unavailable",
                "committed": None, "readback_required": True}) from None
        raise _preparation_error(exc) from None


@router.post("/tasks/{task_id}/reconcile-failed-continuation", response_model=ReconciliationResponse,
             responses=_RECONCILIATION_RESPONSES,
             openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
                 "schema": ReconcileFailedContinuationBody.model_json_schema()}}}})
async def reconcile_failed_continuation(task_id: str, request: Request, org: OrgDep) -> dict:
    """Closed THR299 v1 / THR291 v2: one receipt, no task or queue mutation."""
    try:
        identifier(task_id)
        raw = await request.body()
        require(len(raw) <= 16384 and not request.query_params, "invalid_request", 422)
        require(not request.headers.getlist("X-HappyRanch-Task-Session"), "invalid_request", 422)
        body = request_body(raw)
        async with org.db_lock:
            def reconcile() -> dict:
                with _reconciliation_boundary(org) as reader:
                    with org.db.coherent_read_view():
                        reader.task(task_id)
                exact_scope(org.slug, task_id, body)
                with _reconciliation_boundary(org, live=True, version=body["version"]) as reader:
                    # Schema/data validation and root re-resolution belong to the
                    # same writer snapshot, before any uncommitted audit insert.
                    return reader.db.reconcile_failed_continuation(org, task_id, body)
            return await joined_thread(reconcile)
    except (ReconciliationError, _RetryEvidenceRefusal, PauseControlError, sqlite3.Error,
            ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise _reconciliation_error(exc) from exc


@router.get("/tasks/{task_id}/retry-verification",
            response_model=RetryVerificationResponse | PreflightResponse | HistoricalReceiptResponse,
            responses=_RECONCILIATION_RESPONSES,
            openapi_extra={"parameters": [
                {"name": "X-HappyRanch-Task-Session", "in": "header", "required": False,
                 "description": "Required once in preflight only; never a principal assertion",
                 "schema": {"type": "string", "minLength": 1, "maxLength": 256}},
                *[{"name": name, "in": "query", "required": name == "mode", "schema": schema}
                  for name, schema in [
                    ("mode", {"type": "string", "enum": ["retry", "preflight", "receipt"]}),
                    ("version", {"type": "string", "enum": ["1", "2"]}),
                    ("operation_key", {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$"}),
                    *[(name, {"type": "string", "minLength": 1, "maxLength": 256}) for name in
                      ("existing_successor_id", "current_descendant_id", "thread_id", "operator_task_id",
                       "target_agent", "failed_child_id")]]]]})
async def retry_verification(task_id: str, request: Request, org: OrgDep) -> dict:
    """Closed nonmutating advisory retry, authenticated preflight, or history."""
    try:
        identifier(task_id)
        require(not await request.body(), "invalid_request", 422)
        pairs = request.query_params.multi_items()
        query = dict(pairs)
        require(len(pairs) == len(query), "invalid_request", 422)
        mode = query.get("mode")
        sid_headers = request.headers.getlist("X-HappyRanch-Task-Session")
        required = {
            "retry": {"mode", "target_agent"}, "receipt": {"mode", "operation_key"},
            "preflight": {"mode", "version", "operation_key", "existing_successor_id",
                          "current_descendant_id", "thread_id", "operator_task_id"},
        }
        require(mode in required, "invalid_request", 422)
        optional = {"failed_child_id"} if mode == "retry" else set()
        require(required[mode] <= set(query) <= required[mode] | optional, "invalid_request", 422)
        for value in query.values():
            identifier(value)
        require(len(sid_headers) == (1 if mode == "preflight" else 0), "invalid_request", 422)
        if mode in ("preflight", "receipt"):
            import re
            require(re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", query["operation_key"]) is not None, "invalid_request", 422)
        body = None
        if mode == "preflight":
            require(query["version"] in ("1", "2"), "invalid_request", 422)
            body = request_body(canonical({k: v for k, v in query.items() if k not in ("mode", "version")} |
                                         {"version": int(query["version"]), "session_id": sid_headers[0], "expected_state_digest": "0" * 64}))
        async with org.db_lock:
            def reconcile() -> dict:
                with _reconciliation_boundary(org) as reader:
                    with org.db.coherent_read_view():
                        reader.task(task_id)
                if mode == "preflight":
                    exact_scope(org.slug, task_id, body)
                elif mode == "receipt":
                    require(org.slug == "happyranch" and task_id in ("TASK-10343", "TASK-13112"), "operation_scope", 403)
                with _reconciliation_boundary(org, live=mode == "preflight", version=body["version"] if body else 1) as reader:
                    with org.db.coherent_read_view():
                        if mode == "retry":
                            reader.task(task_id)
                            outcome = org.db.verify_retry_link(task_id, query["target_agent"], query.get("failed_child_id"))
                            invalid = isinstance(outcome, InvalidLineage)
                            return {"version": 1, "mode": "retry", "org": org.slug, "parent_id": task_id,
                                    "target_agent": query["target_agent"], "failed_child_id": query.get("failed_child_id"),
                                    "valid": not invalid, "path": [] if invalid else list(outcome.path),
                                    "reason": outcome.reason if invalid else None, "advisory": True}
                        if mode == "preflight":
                            return reader.preflight(org, task_id, body)
                        receipt = reader.receipt(query["operation_key"])
                        require(receipt["task_id"] == task_id, "operation_scope", 403)
                        return {"version": 1, "mode": "receipt", "org": org.slug, "historical": True,
                                "receipt": receipt, "receipt_sha256": digest(receipt)}
            return await joined_thread(reconcile)
    except (ReconciliationError, _RetryEvidenceRefusal, PauseControlError, sqlite3.Error,
            ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise _reconciliation_error(exc) from exc

# Terminal statuses for task-active gating. Referenced by both the cancel
# route (l.~700) and the agent-callback routes (submit_completion, submit_progress)
# so it lives at module scope rather than next to its first use.
_TERMINAL_TASK_STATUSES = frozenset({
    TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.SUPERSEDED,
    TaskStatus.CANCELLED,  # Path B: founder-initiated terminal stop.
})


def _require_task_active(task_id: str, task: TaskRecord | None) -> None:
    """Guard A: reject agent callbacks whose task is gone, terminal, or cancelled.

    Mirrors src/daemon/routes/scripts.py:64-90 validation order — existence
    before active, both before session ownership. A cancelled task reporting
    `session_mismatch` would mislead the agent into thinking its session was
    bumped when its whole task was terminated.

    Closes the cancel-race documented in
    docs/specs/2026-05-26-cancel-race-design.md §5.1.
    """
    if task is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_task", "task_id": task_id},
        )
    if task.cancelled_at is not None or task.status in _TERMINAL_TASK_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "task_not_active",
                "task_id": task_id,
                "status": task.status.value,
                "cancelled": task.cancelled_at is not None,
            },
        )


def _task_to_dict(t: TaskRecord, org: OrgState, budget: ChildWaitBudget, origins: dict[str, dict]) -> dict:
    """Serialize DB-derived fields; add the selection view after DB ownership."""
    # Wire convention: every other task-shaped response (submit POST, recall)
    # exposes the primary key as `task_id`; thread routes do the same via
    # their own helpers. Rename here so list + detail responses match.
    d = t.model_dump(exclude={"executor_pid"})
    d["task_id"] = d.pop("id")
    d.update(origins[t.id])
    d["child_wait"] = derive_child_wait(org.db, t, budget)
    return d


# Outputs are fully inlined into the recall response when an agent asks for
# them, so cap the total to keep one recall under a comfortable prompt budget.
MAX_OUTPUT_BYTES = 200 * 1024


def _task_selection_view(
    task: TaskRecord, org: OrgState, definitions: dict[str, AgentDef | None] | None = None,
) -> dict:
    """Use cached definitions, or load current defaults without DB ownership."""
    from runtime.orchestrator.task_selection import selection_view
    assigned = task.assigned_agent
    # Retained tasks may outlive their team in the current roster.
    if not assigned and org.teams is not None and task.team in org.teams.teams():
        assigned = org.teams.executable_manager_for_team(task.team)
    if definitions is None:
        definitions = {}
    definition = None
    if assigned:
        if assigned not in definitions:
            definitions[assigned] = prompt_loader.load_agent(OrgPaths(root=org.root), assigned)
        definition = definitions[assigned]
    return selection_view(task, definition)


def _validated_task_overrides(
    org: OrgState, assigned: str | None, model: str | None, effort: str | None, source: str | None,
    *, definitions: dict[str, AgentDef | None] | None = None,
) -> dict:
    from runtime.orchestrator.task_selection import TaskSelectionError, resolve_task_selection
    if definitions is not None and assigned in definitions:
        definition = definitions[assigned]
    else:
        definition = prompt_loader.load_agent(OrgPaths(root=org.root), assigned) if assigned else None
    if definition is None:
        raise HTTPException(status_code=422, detail={"code": "unknown_owner", "owner": assigned})
    try:
        resolve_task_selection(definition, model, effort)
    except TaskSelectionError as exc:
        raise HTTPException(status_code=422, detail=exc.detail) from exc
    return {"model_override": model, "reasoning_effort_override": effort,
            "override_source": source if model is not None or effort is not None else None}


class SubmitTask(BaseModel):
    model: str | None = None
    reasoning_effort: str | None = None
    team: str | None = None
    brief: str
    owner: str | None = None  # assign a specific agent (default: team manager)
    attachments: list[TaskAttachmentRef] | None = None
    attributes: dict[str, Any] = Field(
        default_factory=dict,
        description="This task's explicit initial values by current attribute key; omitted means empty admission",
    )

    @field_validator("attributes", mode="before")
    @classmethod
    def attribute_object(cls, value: Any) -> dict:
        if not isinstance(value, dict):
            raise HTTPException(422, detail={"code": "attribute_validation_failed",
                                             "errors": {"attributes": ["expected_object"]}})
        return value


def resolve_task_owner(
    body: SubmitTask, org: OrgState,
    *, active_agents: dict[str, AgentDef] | AgentParseError | None = None,
) -> tuple[str, str]:
    registry = org.teams
    if registry is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "unknown_team", "valid": []},
        )

    def _require_known_team(t: str) -> None:
        if t not in registry.teams():
            raise HTTPException(
                status_code=400,
                detail={"code": "unknown_team", "valid": registry.teams()},
            )

    from runtime.orchestrator.agent_def import AgentParseError
    try:
        if isinstance(active_agents, AgentParseError):
            raise active_agents
        active = (active_agents if active_agents is not None else
                  {agent.name: agent for agent in prompt_loader.list_agents(OrgPaths(root=org.root))})
    except AgentParseError:
        # Canonical drift after attachment is still an admission refusal;
        # do not allocate a task or claim an otherwise valid attachment.
        raise HTTPException(status_code=400, detail={"code": "unknown_owner", "owner": body.owner}) from None
    if body.owner is not None:
        if body.owner not in registry.all_agents() or body.owner not in active:
            raise HTTPException(
                status_code=400,
                detail={"code": "unknown_owner", "owner": body.owner,
                        "valid": registry.all_agents()},
            )
        # The owner's own team is authoritative for routing/audit. Derive it
        # when no team is requested; otherwise the requested team must match,
        # so the task.team that children inherit can't diverge from the owner.
        owner_team = (registry.team_for_agent(body.owner)
                      or registry.team_for_manager(body.owner))
        definition = active[body.owner]
        expected_role = "manager" if registry.is_team_manager(body.owner) else "worker"
        if definition.team != owner_team or definition.role != expected_role:
            raise HTTPException(status_code=400, detail={"code": "unknown_owner", "owner": body.owner})
        if body.team is None:
            team = owner_team
        else:
            team = body.team
            _require_known_team(team)
            if owner_team != team:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "owner_team_mismatch", "owner": body.owner,
                            "owner_team": owner_team, "requested_team": team},
                )
        assigned = body.owner
    else:
        team = body.team or registry.task_default_team
        _require_known_team(team)
        assigned = registry.executable_manager_for_team(team)
        if assigned is None:
            raise HTTPException(status_code=422, detail={"code": "owner_required_for_human_team", "team": team})
        if (assigned not in active or active[assigned].team != team
                or active[assigned].role != "manager"):
            raise HTTPException(status_code=400, detail={"code": "unknown_owner", "owner": assigned})
    return team, assigned


def persist_root_task(
    org: OrgState, body: SubmitTask, *, bind: Callable[[TaskRecord], None] | None = None,
    admit_attributes: bool = False,
) -> TaskRecord:
    """Ordinary root allocation with an optional atomic feature binding.

    Caller holds org.db_lock. Keep the ordinary move-gate/DB lock order and
    admission, task row and ownership insertion; never await before commit.
    A failed binding rolls back the task too. Queue delivery follows commit.
    Plain HTTP records its supplied map; internal distillation records empty
    system admission in the same transaction as its existing atomic binding.
    """
    db = org.db
    # Preserve the own-transaction refusal before any canonical roster read,
    # then recheck at the unchanged writer boundary below.
    with db._lock:
        if db._conn.in_transaction:
            raise RuntimeError('root submission requires its own transaction')
    from runtime.orchestrator.agent_def import AgentParseError
    active_agents = None
    if org.teams is not None:
        try:
            active_agents = {agent.name: agent for agent in prompt_loader.list_agents(OrgPaths(root=org.root))}
        except AgentParseError as exc:
            active_agents = exc  # Raise the native refusal only at owner validation.
    candidate_owner = body.owner
    if candidate_owner is None and org.teams is not None:
        candidate_team = body.team or org.teams.task_default_team
        if candidate_team in org.teams.teams():
            candidate_owner = org.teams.executable_manager_for_team(candidate_team)
    definitions = {}
    if candidate_owner is not None and isinstance(active_agents, dict):
        # list_agents already parsed this definition; reuse the same snapshot.
        definitions[candidate_owner] = active_agents.get(candidate_owner)
    move = getattr(db, '_team_move_coordinator', None)
    with move.gate if move is not None else nullcontext():
        with db._lock:
            if db._conn.in_transaction:
                raise RuntimeError('root submission requires its own transaction')
            team, assigned = resolve_task_owner(body, org, active_agents=active_agents)
            selection = _validated_task_overrides(
                org, assigned, body.model, body.reasoning_effort, 'founder',
                definitions=definitions if assigned == candidate_owner else None,
            )
            admit(org.root, body.brief, body.attributes, body.model)
            db._conn.execute('BEGIN IMMEDIATE')
            try:
                if admit_attributes:
                    validate_initial_attributes(db, body.attributes)
                task = TaskRecord(id=db.next_task_id(), brief=body.brief, team=team, assigned_agent=assigned, **selection)
                db._insert_task_uncommitted(task)
                if admit_attributes:
                    write_initial_attributes_uncommitted(db, task.id, body.attributes, actor_id="founder", actor_kind="founder")
                else:
                    write_initial_attributes_uncommitted(db, task.id, {}, actor_id="daemon", actor_kind="system")
                if bind is not None:
                    bind(task)
                db._conn.commit()
            except BaseException:
                db._conn.rollback()
                raise
    return task


@router.post("/tasks", responses={
    422: {"model": AttributeErrorResponse | dict[str, Any],
          "description": "Field-keyed attribute refusals or existing task validation errors"},
    503: {"model": AttributeErrorResponse, "description": "Attribute storage unavailable"},
})
async def submit_task(body: SubmitTask, org: OrgDep, request: Request) -> dict:
    state: DaemonState = request.app.state.daemon
    team, assigned = resolve_task_owner(body, org)
    # Validate attachment refs if provided.
    # Every attachment reference is fully resolved/validated/normalized
    # BEFORE task persistence so no invalid reference creates an orphan task.
    uploaded_by = request.headers.get("X-HappyRanch-Caller", "founder")
    prevalidated_attachments: list[dict] = []
    if body.attachments:
        if len(body.attachments) > MAX_TASK_ATTACHMENTS_PER_TASK:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "too_many_attachments",
                    "max": MAX_TASK_ATTACHMENTS_PER_TASK,
                },
            )
        seen_keys: set[str] = set()
        store = _task_attachment_store(org)
        for ref in body.attachments:
            if ref.storage_key in seen_keys:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "duplicate_attachment",
                        "storage_key": ref.storage_key,
                    },
                )
            seen_keys.add(ref.storage_key)
            # Verify the storage_key exists in the file store.
            path = store.path_for(ref.storage_key)
            if not path.exists() or path.is_dir():
                raise HTTPException(
                    status_code=404,
                    detail={
                        "code": "task_attachment_not_found",
                        "storage_key": ref.storage_key,
                    },
                )
            # Reject if already claimed by another task.
            existing = org.db.get_task_attachment_by_storage_key(ref.storage_key)
            if existing is not None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "attachment_already_claimed",
                        "storage_key": ref.storage_key,
                        "task_id": existing.task_id,
                    },
                )
            # Validate display name before durable task creation.
            display_name = ref.display_name or "attachment"
            try:
                sanitize_display_name(display_name)
            except TaskAttachmentInvalidName:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "invalid_attachment_display_name"},
                )
            # Resolve content type BEFORE durable task creation — an
            # unsupported extension must not create an orphan task.
            try:
                content_type = resolve_content_type(display_name, None)
            except TaskAttachmentUnsupportedType:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "unsupported_attachment_type"},
                )
            # Collect pre-validated attachment for atomic insertion.
            prevalidated_attachments.append({
                "ref": ref,
                "display_name": display_name,
                "content_type": content_type,
            })

    await admit_async(org.root, body.brief, body.attributes, body.model)
    for item in prevalidated_attachments:
        content = await asyncio.to_thread(
            _task_attachment_store(org).path_for(item["ref"].storage_key).read_bytes)
        await admit_async(org.root, item["display_name"], item["content_type"], content)
    try:
        async with org.db_lock:
            # The lock acquisition may yield to a roster writer. Validate the
            # current executable identity again before allocation or attachment claims.
            team, assigned = resolve_task_owner(body, org)
            selection = _validated_task_overrides(org, assigned, body.model, body.reasoning_effort, "founder")

            # Re-check claimability INSIDE the lock — the pre-validation outside
            # is a fast-path hint; the authoritative claim gate is the
            # UNIQUE(storage_key) constraint enforced during the single
            # transaction below.
            if prevalidated_attachments:
                store = _task_attachment_store(org)
                attachment_params: list[dict] = []
                for idx, pva in enumerate(prevalidated_attachments):
                    ref = pva["ref"]
                    path = store.path_for(ref.storage_key)
                    if not path.exists():
                        # File disappeared between upload and link — reject.
                        raise HTTPException(
                            status_code=404,
                            detail={
                                "code": "task_attachment_not_found",
                                "storage_key": ref.storage_key,
                            },
                        )
                    size_bytes = path.stat().st_size
                    attachment_params.append({
                        "ordinal": idx,
                        "storage_key": ref.storage_key,
                        "display_name": pva["display_name"],
                        "size_bytes": size_bytes,
                        "content_type": pva["content_type"],
                    })

                try:
                    task = org.db.insert_task_with_attachments(
                        lambda: TaskRecord(
                            id=org.db.next_task_id(),
                            brief=body.brief,
                            team=team,
                            assigned_agent=assigned, **selection,
                        ),
                        attachments=attachment_params,
                        uploaded_by=uploaded_by,
                        attributes=body.attributes,
                    )
                    task_id = task.id
                except sqlite3.IntegrityError as exc:
                    if "task_attachments.storage_key" not in str(exc):
                        raise
                    # UNIQUE(storage_key) violation — another concurrent request
                    # claimed this key within the serialized boundary.
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "attachment_already_claimed",
                            "message": (
                                "One or more attachments were claimed by another "
                                "task after validation. Retry with a fresh upload."
                            ),
                        },
                    )
            else:
                task = await joined_thread(persist_root_task, org, body, admit_attributes=True)
                task_id = task.id
    except AttributeValidationError as exc:
        raise HTTPException(422, detail={"code": "attribute_validation_failed", "errors": exc.errors}) from exc
    except (AttributeStoreError, sqlite3.Error) as exc:
        raise HTTPException(503, detail={"code": "attribute_storage_unavailable"}) from exc

    await joined_thread(enqueue_task, state, org.slug, task_id)
    return {"task_id": task_id, "team": team, "assigned_agent": assigned}


@router.get("/tasks")
def list_tasks(
    org: OrgDep,
    limit: int = 20,
    assigned_agent: str | None = None,
    before: str | None = None,
    status: str | None = None,
    block_kind: str | None = None,
    blocked_on_job_id: str | None = None,
    cleanup_census: bool = False,
) -> dict:
    # Cursor pagination: `before` is the task_id of the last item on the
    # previous page. `next_cursor` is the last id of this page when the page
    # is full (heuristic — caller stops when next_cursor is null OR the next
    # page comes back empty). When `before` references a missing task, the
    # database returns [] and we surface that as the end of the list.
    # `status` / `block_kind` are read-only equality filters for backlog
    # queries (e.g. `tasks --status in_progress --block-kind delegated`).
    # `blocked_on_job_id` is a DERIVE filter for the Jobs "if-approved"
    # cascade — finds tasks blocked on a specific job id.
    if cleanup_census:
        if not assigned_agent or status is not None or block_kind is not None or blocked_on_job_id is not None:
            raise HTTPException(422, detail="cleanup_census_requires_agent_without_other_filters")
        try:
            with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
                rows = org.db.list_cleanup_task_census(
                    assigned_agent=assigned_agent, limit=limit, before_task_id=before,
                )
                return {"tasks": rows, "next_cursor": rows[-1]["task_id"] if len(rows) == limit else None}
        except ValueError as exc:
            raise HTTPException(409, detail=str(exc)) from exc
        except (CensusReadUnavailable, sqlite3.Error) as exc:
            raise HTTPException(503, detail="cleanup_census_unavailable") from exc
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            tasks = org.db.list_tasks(
                limit=limit, assigned_agent=assigned_agent, before_task_id=before,
                status=status, block_kind=block_kind,
                blocked_on_job_id=blocked_on_job_id,
            )
            budget = ChildWaitBudget()
            origins = task_associations(org.db, [t.id for t in tasks])
            next_cursor = tasks[-1].id if len(tasks) == limit else None
            pause_reader = TaskPauseListReader(org.db._task_pause_store, tasks)
            result_tasks = [{**_task_to_dict(t, org, budget, origins),
                             "pause": _pause_projection(org, t.id, pause_reader)} for t in tasks]
        definitions: dict[str, AgentDef | None] = {}
        for task, data in zip(tasks, result_tasks):
            data.update(_task_selection_view(task, org, definitions))
        return {"tasks": result_tasks, "next_cursor": next_cursor}
    except (CensusReadUnavailable, TaskThreadOriginUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/jobs/owner-idle/receipt")
def cleanup_owner_idle(org: OrgDep, task_id: str, agent: str, session_id: str) -> dict:
    """Check the calling task owner's other sessions and jobs for cleanup."""
    from runtime.daemon.cleanup_owner import owner_idle
    from runtime.infrastructure.session_deadline import SessionDeadlineUnavailable

    try:
        return owner_idle(org, task_id, agent, session_id)
    except SessionDeadlineUnavailable as exc:
        raise HTTPException(409, detail={"code": str(exc)}) from exc


@router.get("/tasks/{task_id}/session-deadline")
def session_deadline(org: OrgDep, task_id: str, agent: str, session_id: str) -> dict:
    """Read timing evidence for the exact currently running ordinary attempt."""
    from runtime.infrastructure.session_deadline import read_session_deadline, SessionDeadlineUnavailable
    try:
        return read_session_deadline(
            org.db, org.sessions, org_slug=org.slug, task_id=task_id, agent=agent, session_id=session_id,
        )
    except SessionDeadlineUnavailable as exc:
        raise HTTPException(409, detail={"code": str(exc)}) from exc
    except (CensusReadUnavailable, sqlite3.Error) as exc:
        raise HTTPException(503, detail={"code": "session_deadline_read_unavailable"}) from exc


@router.get("/tasks/roots", responses=LIST_RESPONSES)
def list_roots(
    org: OrgDep,
    limit: int = 20,
    assigned_agent: str | None = None,
    before: str | None = None,
    status: str | None = None,
    block_kind: str | None = None,
    attribute_filters: tuple[AttributeFilter, ...] = Depends(root_attribute_filters),
) -> dict:
    """Return root tasks only (parent_task_id IS NULL) with a per-root
    severity rollup reflecting the worst CURRENT status of each root's subtree.

    The rollup is a DERIVE over existing child statuses — no schema change.
    Each task dict includes a ``severity_rollup`` field (the worst current
    status among the root and its parent_task_id subtree; a historical FAILED
    descendant whose same-parent revisit lineage leaves no unresolved FAILED
    leaf does not dominate). The field name and response shape are unchanged.
    """
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            resolved, filtered_definitions = prepare_root_filters(org.db, attribute_filters)
            tasks = org.db.list_roots(
                limit=limit, assigned_agent=assigned_agent, before_task_id=before,
                status=status, block_kind=block_kind, attribute_filters=resolved,
            )
            budget = ChildWaitBudget()
            origins = task_associations(org.db, [t.id for t in tasks])
            next_cursor = tasks[-1].id if tasks and len(tasks) == limit else None
            # Batch-fetch direct revisits for all returned roots (avoid N+1).
            root_ids = [t.id for t in tasks]
            attribute_values = org.db.root_attribute_values(root_ids, filtered_definitions)
            revisits_map = org.db.batch_get_direct_revisits(root_ids)
            result_tasks: list[dict] = []
            for t in tasks:
                d = _task_to_dict(t, org, budget, origins)
                d["pause"] = _pause_projection(org, t.id)
                d["severity_rollup"] = getattr(t, '_severity_rollup', t.status.value)
                d["direct_revisits"] = revisits_map.get(t.id, [])
                d["attribute_values"] = attribute_values[t.id]
                result_tasks.append(d)
        definitions: dict[str, AgentDef | None] = {}
        for task, data in zip(tasks, result_tasks):
            data.update(_task_selection_view(task, org, definitions))
        return {"tasks": result_tasks, "next_cursor": next_cursor}
    except (CensusReadUnavailable, TaskThreadOriginUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AttributeFilterError as exc:
        raise HTTPException(422, detail=exc.detail) from exc
    except (sqlite3.Error, AttributeStoreError) as exc:
        raise HTTPException(503, detail={"code": "attribute_storage_unavailable"}) from exc


@router.get("/tasks/roots/export", responses=EXPORT_RESPONSES)
def export_roots(
    request: Request,
    org: OrgDep,
    limit: ExportLimit = 20,
    format: str = Query("json", description="One page; JSON preserves native scalars, CSV neutralizes formulas.",
                        json_schema_extra={"enum": ["json", "csv"]}),
    assigned_agent: str | None = None,
    before: str | None = None,
    status: str | None = None,
    block_kind: str | None = None,
    attribute_filters: tuple[AttributeFilter, ...] = Depends(root_attribute_filters),
) -> Response:
    """Read-only bounded export of the identical roots query in one snapshot."""
    started = datetime.now(timezone.utc)
    page_limit, format = export_controls(request.query_params, limit, format)
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            resolved, _ = prepare_root_filters(org.db, attribute_filters)
            body, cursor, page_full = encode_roots_export(
                org.db, filters=resolved, limit=page_limit, format=format,
                selection={"assigned_agent": assigned_agent, "before_task_id": before,
                           "status": status, "block_kind": block_kind},
            )
        return Response(body, media_type="text/csv" if format == "csv" else "application/json",
                        headers=export_headers(org.slug, format, page_limit, cursor, page_full, started))
    except (CensusReadUnavailable, TaskThreadOriginUnavailable) as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except AttributeFilterError as exc:
        raise HTTPException(422, detail=exc.detail) from exc
    except (sqlite3.Error, AttributeStoreError) as exc:
        raise HTTPException(503, detail={"code": "attribute_storage_unavailable"}) from exc


def _pause_projection(org: OrgState, task_id: str, reader: TaskPauseListReader | None = None) -> dict:
    from runtime.infrastructure.task_pause_controls import PauseControlError
    try:
        return (reader if reader is not None else org.db._task_pause_store).projection(task_id)
    except PauseControlError as exc:
        raise HTTPException(status_code=404 if exc.detail["code"] == "unknown_task" else 409,
                            detail=exc.detail) from exc


@router.get("/tasks/pause-overview", response_model=TaskPauseOverview)
def get_pause_overview(org: OrgDep, limit: int = Query(20, ge=1, le=100),
                       before: str | None = Query(None, max_length=256)) -> dict:
    from runtime.infrastructure.task_pause_controls import PauseControlError
    from runtime.orchestrator.task_pause import pause_overview
    try:
        return pause_overview(org, limit=limit, before=before)
    except PauseControlError as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc


async def _control_pause(task_id: str, body: TaskPauseControlRequest,
                         org: OrgState, *, held: bool) -> dict:
    from runtime.infrastructure.task_pause_controls import PauseControlError
    try:
        async with org.db_lock:
            changed = org.db._task_pause_store.control(task_id, held=held,
                expected_generation=body.expected_generation, actor="founder", sessions=org.sessions)
    except PauseControlError as exc:
        raise HTTPException(status_code=404 if exc.detail["code"] == "unknown_task" else 409,
                            detail=exc.detail) from exc
    # Durable release intent is the recovery backstop. No publication occurs
    # for duplicates; queueing never grants authority to launch.
    if changed and not held:
        from runtime.orchestrator.task_pause import discover_root_pause_work
        try:
            await discover_root_pause_work(org, org.orchestrator._queue, task_id, body.expected_generation + 1)
        except Exception:
            logger.exception("direct pause release remains pending: %s", task_id)
    return {"changed": changed, "pause": _pause_projection(org, task_id)}


@router.post("/tasks/{task_id}/pause", response_model=TaskPauseControlResponse)
async def pause_task(task_id: str, body: TaskPauseControlRequest, org: OrgDep) -> dict:
    return await _control_pause(task_id, body, org, held=True)


@router.post("/tasks/{task_id}/resume", response_model=TaskPauseControlResponse)
async def resume_task(task_id: str, body: TaskPauseControlRequest, org: OrgDep) -> dict:
    return await _control_pause(task_id, body, org, held=False)


_discussion_dependencies = [Depends(_require_human), Depends(founder_only)]
_discussion_responses = {
    403: {"description": "Founder authority and an authorized destination required"},
    409: {"description": "Changed preview, existing discussion or conflicting request key"},
    503: {"description": "Discussion evidence unavailable"},
}


@router.post("/tasks/{task_id}/discussion/preview", dependencies=_discussion_dependencies,
             responses=_discussion_responses)
async def preview_task_discussion(task_id: str, body: DiscussionDraft, org: OrgDep) -> dict:
    return await discuss(org, task_id, body)


@router.post("/tasks/{task_id}/discussion", dependencies=_discussion_dependencies,
             responses=_discussion_responses)
async def commit_task_discussion(task_id: str, body: DiscussionCommit, org: OrgDep) -> dict:
    return await discuss(org, task_id, body)


@router.get("/tasks/{task_id}/discussion/receipts/{key}", dependencies=_discussion_dependencies,
             responses=_discussion_responses)
async def task_discussion_receipt(task_id: str, key: str, org: OrgDep) -> dict:
    return await discuss(org, task_id, key)


# Task details retain the audit timeline. The clock, host identity and
# custody proofs belong to native replay, not the task presentation.
_SHUTDOWN_EVIDENCE = frozenset({
    "sequential_cancel_clock", "sequential_cancel_observed", "sequential_cancel_elapsed",
    "sequential_cancel_intent", "sequential_cancel_stop_taken", "sequential_cancel_stop_returned",
    "sequential_cancel_confirmed", "sequential_cancel_expired", "sequential_cancel_failure_observed",
    "sequential_cancel_prepared_registered", "sequential_cancel_prepared_closed",
    "sequential_cancel_prepared_released", "sequential_cancel_prepared_retired",
    "sequential_cancel_cleanup", "sequential_cancel_drained",
    "sequential_host_bound", "sequential_host_finish", "sequential_host_expected",
})


@router.get("/tasks/{task_id}", response_model=TaskDetailPresentationResponse)
def get_task(task_id: str, org: OrgDep) -> dict:
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            task = org.db.get_task(task_id)
            if task is None:
                raise HTTPException(status_code=404, detail=f"task {task_id} not found")

            # Revisit context: chain (this task back to original), direct revisits
            # (tasks that revisit THIS task), and the predecessor's normalized
            # prior_status (pulled from the revisit_of audit entry).
            # truncate=True: revisit history grows naturally over a task's lifetime,
            # so the read path must not 500 once the chain exceeds the defensive bound.
            chain = [t.id for t in org.db.walk_revisit_chain(task_id, truncate=True)]
            direct_revisits = org.db.get_direct_revisits(task_id)
            # When a task is blocked waiting for jobs, include the id+status of each
            # blocking job so `happyranch details` can show the founder what to act on.
            blocked_on_jobs: list[dict] | None = None
            if task.block_kind == BlockKind.BLOCKED_ON_JOB and task.status == TaskStatus.IN_PROGRESS:
                job_ids = _json.loads(task.blocked_on_job_ids or "[]")
                blocked_on_jobs = [
                    {"job_id": jid, "status": org.db.get_job_status(jid) or "unknown"}
                    for jid in job_ids
                ]

            active_chain = None
            if task.active_chain is not None:
                try:
                    active_chain = _json.loads(task.active_chain)
                except _json.JSONDecodeError:
                    active_chain = None  # defensive — never 500 on malformed on-disk state

            origins = task_associations(org.db, [task.id])
            try:
                presentation = task_workflow_presentation(org.db, task_id, org.slug)
            except (sqlite3.Error, ValueError, TypeError, AttributeError):
                presentation = None
            task_data = _task_to_dict(task, org, ChildWaitBudget(), origins)
            pause = _pause_projection(org, task_id)
            # Reserve the current escalation first. Never present partial
            # history as complete to clients that require all result IDs.
            escalation = None
            if task.status == TaskStatus.ESCALATED:
                escalation = derive_current_escalation_reason(
                    task_status=task.status.value, db=org.db,
                    audit_rows=org.db.get_escalation_episode_audit_tail(task_id),
                )
            # Resolution changes status but retains both histories.
            truncated = not org.db.escalation_read_fits(task_id)
            audit_log = [] if truncated else org.db.get_audit_logs(task_id)
            prior_status = None
            if task.revisit_of_task_id is not None:
                for entry in audit_log:
                    if entry["action"] == "revisit_of":
                        payload = entry.get("payload") or {}
                        prior_status = payload.get("prior_status")
                        break

            # DERIVE: a superseded predecessor is cited by the
            # escalation_superseded audit row whose structured successor_root
            # payload names the continuation task that superseded it.
            superseded_by_task_id: str | None = None
            for entry in reversed(audit_log):
                if entry["action"] == "escalation_superseded":
                    payload = entry.get("payload") or {}
                    succ = payload.get("successor_root")
                    if isinstance(succ, str) and succ:
                        superseded_by_task_id = succ
                    break

            result = {
                "workflow_presentation": presentation,
                "task": task_data,
                "results": None if truncated else org.db.get_task_results(task_id, for_display=True),
                **({"history_truncated": True} if truncated else {}),
                "audit_log": [
                    dict(entry, payload={}) if entry["action"] in _SHUTDOWN_EVIDENCE else entry
                    for entry in audit_log
                ],
                "revisit_chain": chain,
                "direct_revisits": direct_revisits,
                "predecessor_prior_status": prior_status,
                "blocked_on_jobs": blocked_on_jobs,
                "active_chain": active_chain,
                "superseded_by_task_id": superseded_by_task_id,
                "escalation_reason": escalation,
                # TASK-5522: read-only derived work-status summary. Built from the
                # task record (last_heartbeat) plus the existing audit rows
                # (session_start / progress) — no schema, no synthetic audits, no
                # background monitor. See runtime/daemon/work_status.py.
                "work_status": derive_work_status(task, audit_log, history_truncated=truncated),
                "pause": pause,
            }
        result["task"].update(_task_selection_view(task, org))
        return result
    except (CensusReadUnavailable, TaskThreadOriginUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _read_output(
    workspaces_dir: Path, assigned_agent: str | None, output_dir: str | None,
) -> dict | None:
    """Return {files, truncated} for the output folder, or None if unresolvable.

    Files are read as text; anything that fails decoding (binaries) is skipped.
    If the total inlined payload would exceed MAX_OUTPUT_BYTES we flip to a
    path-only listing with truncated=True so the agent still sees the inventory.
    """
    if not assigned_agent or not output_dir:
        return None
    # output_dir is agent-supplied via the completion callback. Absolute paths
    # and `..` segments would let a buggy/malicious agent disclose arbitrary
    # readable files on the host, so confine the result to the assigned agent's
    # workspace by resolving both paths and checking containment.
    agent_root = (workspaces_dir / assigned_agent).resolve()
    base = (agent_root / output_dir).resolve()
    if not base.is_relative_to(agent_root):
        return None
    if not base.exists():
        return {"files": [], "truncated": False}
    all_files = sorted(f for f in base.rglob("*") if f.is_file())
    files: list[dict] = []
    total = 0
    for f in all_files:
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        total += len(text.encode("utf-8"))
        if total > MAX_OUTPUT_BYTES:
            return {
                "files": [{"path": str(f.relative_to(base))} for f in all_files],
                "truncated": True,
            }
        files.append({"path": str(f.relative_to(base)), "content": text})
    return {"files": files, "truncated": False}


def _recall_node(
    org: OrgState, task_id: str, tree: bool, include_output: bool,
) -> dict | None:
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            payload = org.db.get_recall_payload(task_id)
            if payload and payload.get("status") == "escalated":
                payload["escalation_reason"] = derive_current_escalation_reason(
                    task_status="escalated", db=org.db,
                    audit_rows=org.db.get_escalation_episode_audit_tail(task_id))
    except CensusReadUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if payload is None:
        return None
    if include_output:
        payload["output"] = _read_output(
            org.root / "workspaces",
            payload.get("assigned_agent"),
            payload.get("output_dir"),
        )
    if tree:
        child_ids = payload["children"]
        payload["children"] = [
            _recall_node(org, cid, tree=True, include_output=include_output)
            for cid in child_ids
        ]
    return payload


@router.get("/tasks/{task_id}/recall")
def recall_task(
    task_id: str,
    org: OrgDep,
    tree: bool = False,
    include_output: bool = False,
) -> dict:
    node = _recall_node(org, task_id, tree=tree, include_output=include_output)
    if node is None:
        raise HTTPException(status_code=404, detail=f"task {task_id} not found")
    return node


from runtime.orchestrator.workflow_continuation import decision_schemas as continuation_decision_schemas


class CancelConflictDetail(BaseModel):
    code: str
    cause: RefusalCause | Literal['unclassified'] | None = None
    journal_bytes: int | None = Field(default=None, ge=0)
    current_status: str | None = None


class CancelConflictResponse(BaseModel):
    detail: CancelConflictDetail


def _prepare_escalation(decision: dict | None, summary: str, status: str) -> tuple[str, ...] | None:
    """Compose for replay too. Only a fresh, authorized writer acts on errors."""
    raw = decision or {}
    raw.pop("_escalation_format", None)
    if raw.get("action") != "escalate":
        # Match both fallbacks in completion_report_from_result_row and
        # _parse_next_step. An explicit reconstructable decision always wins.
        try:
            NextStep.model_validate({k: v for k, v in raw.items() if k != "_manager_self_evaluation"})
            return None
        except (TypeError, ValueError):
            pass
        try:
            legacy = _json.loads(summary.strip())
        except (TypeError, ValueError, RecursionError):
            return None
        if isinstance(legacy, dict) and legacy.get("action") == "escalate":
            return ("decision.escalation",)
        return None

    errors = set()
    if status != "completed":
        errors.add("status")
    try:
        parts = Escalation.model_validate(raw.get("escalation"))
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            loc = error["loc"]
            field = loc[0] if loc else None
            errors.add("decision.escalation." + field if field in Escalation.model_fields
                       else "decision.escalation")
    else:
        seen = {}
        for key, value in parts.model_dump().items():
            normalized = " ".join(value.split())
            if normalized in seen:
                errors.update(("decision.escalation." + key, "decision.escalation." + seen[normalized]))
            seen[normalized] = key
        if summary != parts.prefix and not summary.startswith(parts.prefix + "\n\n"):
            errors.add("output_summary")
        if "reason" in raw and raw["reason"] != parts.reason:
            errors.add("decision.reason")
        if "summary" in raw and raw["summary"] != summary:
            errors.add("decision.summary")
        if not errors:
            raw.update(reason=parts.reason, escalation=parts.model_dump(), _escalation_format=1)
    try:
        NextStep.model_validate(raw)
    except ValidationError as exc:
        for error in exc.errors(include_input=False):
            loc = error["loc"]
            errors.add("decision." + loc[0] if loc and loc[0] in NextStep.model_fields else "decision")
    return tuple(sorted(errors))


class CompletionBody(BaseModel):
    session_id: str
    agent: str
    status: str
    confidence: int
    output_summary: str
    # Task owners include eligible workers. Fresh root escalations require five parts.
    decision: dict | None = Field(default=None, json_schema_extra={
        'description': 'Fresh agent-authored founder escalation on a structural root requires completed status, '
                       'five distinct escalation fields and a matching output_summary prefix.',
        'properties': {'escalation': Escalation.model_json_schema()},
        'if': {'type': 'object', 'properties': {'action': {'enum': ['workflow_start', 'workflow_control', 'workflow_wait']}}, 'required': ['action']},
        'then': {'anyOf': [sequential_start_decision_schema(), *continuation_decision_schemas()]},
    })
    # Manager-only S6a semantic evidence. Kept raw at the HTTP boundary so a
    # malformed attempt can be reduced to a digest-only durable diagnostic;
    # raw invalid content is never persisted.
    manager_self_evaluation: object | None = None
    # Worker-reported outcome label for inline delegation chains. Free string;
    # per-team vocabulary (APPROVE, PASS, REQUEST_CHANGES, etc.) defined in
    # each team's workflow KB entry. Omit when the task is not part of a chain
    # or when the worker has no verdict to report.
    verdict: str | None = None
    risks_flagged: list[str] = []
    dependencies: list[str] = []
    suggested_reviewer_focus: list[str] = []
    output_dir: str | None = None
    waiting_on_job_ids: list[str] = []
    # Push-PR local CI evidence. Optional; only contractually required for
    # pushed-PR reports. Must be a dict with exactly {"command": "scripts/local_ci.sh all",
    # "exit_code": 0} if present — validated server-side before durable persistence.
    local_ci: object | None = None


def _completion_v2_evidence(
    *, org, body: "CompletionBody", binding: dict, task_id: str,
) -> tuple[dict, dict]:
    """Validate and authenticate one v2 self-evaluation against its launch binding.

    Returns ``(carrier, admission)``.  ``carrier`` is the sanitized value
    persisted through the existing result decision carrier: either the exact
    validated assessment or a bounded digest-only fail-closed diagnostic.
    ``admission`` carries the authenticated binding/family references and the
    sanitized-assessment digest consumed by the atomic admission transaction.
    No raw unknown prose or secret-shaped content is ever carried.
    """
    import hashlib as _hashlib

    from runtime.models import (
        AuthorityPolicyV2ManagerSelfEvaluation,
        authority_policy_v2_canonical_json_bytes,
    )

    present = "manager_self_evaluation" in body.model_fields_set
    raw = body.manager_self_evaluation
    if not present:
        carrier: dict = {"_error_code": "missing_assessment"}
    elif raw is None:
        carrier = {"_error_code": "null_assessment"}
    else:
        try:
            validated = AuthorityPolicyV2ManagerSelfEvaluation.model_validate(raw)
        except ValidationError:
            literal = _json.dumps(raw, sort_keys=True, default=str)
            carrier = {
                "_error_code": "malformed_output",
                "payload_digest": _hashlib.sha256(literal.encode()).hexdigest(),
            }
        else:
            snapshot = validated.model_dump(mode="json")
            if (
                snapshot["root_task_id"] != task_id
                or snapshot["manager_session_id"] != body.session_id
                or snapshot["release_id"] != binding.get("release_id")
                or snapshot["policy_digest"] != binding.get("policy_digest")
                or snapshot["policy_version"] != binding.get("policy_version")
                or snapshot["activation_id"] != binding.get("activation_id")
                or snapshot["activation_epoch"] != binding.get("selector_epoch")
                or snapshot["contract_id"] != binding.get("contract_id")
                or snapshot["contract_version"] != binding.get("contract_version")
                or snapshot["contract_digest"] != binding.get("contract_digest")
                or snapshot["provider_id"] != binding.get("provider_id")
                or snapshot["executor_kind"] != binding.get("executor_kind")
                or snapshot["model_id"] != binding.get("model_id")
            ):
                literal = authority_policy_v2_canonical_json_bytes(snapshot)
                carrier = {
                    "_error_code": "binding_mismatch",
                    "payload_digest": _hashlib.sha256(literal).hexdigest(),
                }
            else:
                carrier = snapshot
    canonical = authority_policy_v2_canonical_json_bytes(carrier)
    admission = {
        "team": binding["team"],
        "binding_id": binding["binding_id"],
        "contract_id": binding["contract_id"],
        "contract_version": binding["contract_version"],
        "contract_digest": binding["contract_digest"],
        "release_id": binding["release_id"],
        "activation_id": binding["activation_id"],
        "activation_epoch": binding["selector_epoch"],
        "selector_id": binding["selector_id"],
        "assessment_digest": _hashlib.sha256(canonical).hexdigest(),
        "assessment_canonical_json": canonical.decode("utf-8"),
        "origin_boot_id": (
            getattr(org, "authority_v2_origin_boot_id", None) or str(uuid.uuid4())
        ),
    }
    return carrier, admission


@router.get("/tasks/{task_id}/events")
async def task_events(task_id: str, org: OrgStreamDep, request: Request):
    # Reject unknown task IDs up front — otherwise EventBus.subscribe() replays
    # no history for a fabricated id and then blocks forever, which makes
    # `happyranch tail <bad-id>` hang instead of surfacing a 404.
    if org.db.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"task {task_id} not found")

    async def gen():
        async for event in _stream_org_events(request, org, task_id):
            yield {"data": _json.dumps(event)}

    return EventSourceResponse(gen())


@router.post("/tasks/{task_id}/completion", responses={409: {"model": CancelConflictResponse,
    "description": "Existing conflict; result-owned workflow controls include safe refusal fields."}})
async def submit_completion(task_id: str, body: CompletionBody, org: OrgDep, request: Request = None) -> dict:
    if org.db.get_task(task_id) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_task", "task_id": task_id},
        )
    from runtime.workflows.recovery import SEQUENTIAL_HELD_KINDS, classify_task
    ownership = classify_task(org.db, task_id, org_slug=getattr(org, "slug", None))
    workflow_draft = ownership.kind == "seq_visit"
    if workflow_draft and 'waiting_on_job_ids' in body.model_fields_set:
        forbidden = {'decision', 'verdict', 'local_ci', 'manager_self_evaluation'} & body.model_fields_set
        if forbidden:
            raise HTTPException(status_code=400, detail={'code': 'workflow_job_wait_has_node_result',
                'fields': sorted(forbidden)})
        from runtime.workflows.sequential_jobs import job_ids
        try:
            job_ids(body.waiting_on_job_ids)
        except ValueError:
            raise HTTPException(status_code=400, detail={'code': 'workflow_job_wait_ids_invalid'}) from None

    workflow_owner = org.workflow_sequential_dispatch if workflow_draft else None
    if (ownership.kind in SEQUENTIAL_HELD_KINDS - {"seq_visit", "seq_source_waiting"}
            or ownership.kind not in {"legacy", "seq_visit", "seq_source_waiting", "seq_source_wait_set"}):
        raise HTTPException(status_code=409, detail={"code": "workflow_reconciliation_required"})
    draft_prior = org.db.get_latest_task_result(task_id, body.agent, body.session_id) if workflow_draft or ownership.kind == 'seq_source_waiting' else None
    # Task-active gate runs BEFORE session ownership (see _require_task_active).
    if draft_prior is None:
        _require_task_active(task_id, org.db.get_task(task_id))
    # Versioned evidence is validated and authenticated against the immutable
    # launch binding BEFORE the session/idempotency branches, so an exact v2
    # transport retry can authenticate its stored attempt instead of returning
    # an unconditional success, and a changed payload cannot bypass validation.
    decision_payload = dict(body.decision) if body.decision is not None else None
    if decision_payload is not None:
        # Server-reserved carrier key: a client-injected value is never
        # authority and is discarded here.
        decision_payload.pop("_manager_self_evaluation", None)
        decision_payload.pop("_authority_v2_admission", None)
    sequential_start = False
    plural_start = bool(decision_payload is not None and decision_payload.get('action') == 'workflow_start'
        and 'workflows' in decision_payload)

    def completion_receipt() -> dict:
        if not plural_start:
            return {'ok': True}
        from runtime.workflows.sequential_display import start_receipt
        with org.db.coherent_read_view() as conn:
            return start_receipt(conn, org_slug=org.slug, task_id=task_id, principal=body.agent,
                session_id=body.session_id, operation_keys=tuple(item['operation_key'] for item in decision_payload['workflows']))

    if (decision_payload is not None and decision_payload.get('action') == 'workflow_start'
            and 'workflows' in decision_payload):
        from runtime.workflows.sequential_history import _ReadBudget, _bytes
        from runtime.workflows.sequential_start import _batch_decision
        try:
            _batch_decision(_bytes(decision_payload), _ReadBudget())
        except ValueError:
            raise HTTPException(status_code=422, detail={'code': 'workflow_invalid_decision'}) from None
        if (request is None or 'origin' in request.headers
                or request.headers.get('x-happyranch-surface') != 'cli'
                or org.sessions.is_recovery_session(task_id, body.agent, body.session_id)):
            raise HTTPException(status_code=403, detail={'code': 'sequential_start_source_required'})
        if body.status != 'completed' or body.waiting_on_job_ids:
            raise HTTPException(status_code=409, detail={'code': 'workflow_start_completed_required'})
        # Exact persisted replay remains read-only after tracker cleanup. A new
        # callback must have the same org/task/principal context as discovery,
        # before preparation can acquire any publication ownership.
        if (ownership.kind not in ('legacy', 'seq_source_wait_set')
                or (org.sessions.get_context_by_session(body.session_id) != (org.slug, task_id, body.agent)
                    and org.db.get_latest_task_result(task_id, body.agent, body.session_id) is None)):
            raise HTTPException(status_code=409, detail={'code': 'sequential_task_session_required'})
    if decision_payload is not None and decision_payload.get('action') in ('workflow_control', 'workflow_wait'):
        try:
            NextStep.model_validate(decision_payload)
        except ValueError:
            raise HTTPException(status_code=422, detail={'code': 'workflow_invalid_decision'}) from None
    if decision_payload is not None and decision_payload.get('action') == 'workflow_start' and not plural_start:
        workflow = decision_payload.get('workflow')
        sequential_start = isinstance(workflow, dict) and workflow.get('format') == 'workflow-sequential-start@1'
        if not sequential_start:
            raise HTTPException(status_code=422, detail={'code': 'workflow_invalid_decision'})
        # A source label grants no authority. The original tracker binding,
        # native callback and committed INTEGER result remain mandatory.
        if (request is None or 'origin' in request.headers
                or request.headers.get('x-happyranch-surface') != 'cli'):
            raise HTTPException(status_code=403, detail={'code': 'sequential_start_source_required'})
        from runtime.workflows.sequential_start import SequentialStartDecision
        try:
            SequentialStartDecision.model_validate(decision_payload)
        except ValueError:
            raise HTTPException(status_code=422, detail={'code': 'sequential_start_invalid_decision'}) from None
        owner = org.db.get_task(task_id)
        if (owner is None or owner.task_type != 'task' or owner.assigned_agent != body.agent
                or org.teams.executable_manager_for_team(owner.team) != body.agent):
            raise HTTPException(status_code=409, detail={'code': 'sequential_start_manager_result_required'})
    v2_admission: dict | None = None
    mse_present = "manager_self_evaluation" in body.model_fields_set
    _teams = getattr(org, "teams", None)
    _is_manager = bool(_teams is not None and _teams.is_team_manager(body.agent))
    if ownership.kind == 'seq_visit' and mse_present:
        raise HTTPException(status_code=400, detail={"code": "manager_self_evaluation_not_available"})
    if ownership.kind != 'seq_visit' and (mse_present or _is_manager):
        task = org.db.get_task(task_id)
        from runtime.orchestrator.active_authority_policy import (
            ActiveAuthorityPolicyError,
            load_session_policy_binding,
        )
        binding = None
        try:
            if task is not None and _is_manager:
                binding = load_session_policy_binding(
                    db=org.db, task_id=task_id, session_id=body.session_id,
                    agent_name=body.agent,
                )
        except ActiveAuthorityPolicyError:
            if mse_present:
                raise HTTPException(status_code=400, detail={"code": "manager_self_evaluation_not_available"})
            binding = None
        mode = binding.get("mode") if binding else None
        if mode == "v2":
            carrier, v2_admission = _completion_v2_evidence(
                org=org, body=body, binding=binding, task_id=task_id,
            )
            if decision_payload is None:
                decision_payload = {}
            decision_payload["_manager_self_evaluation"] = carrier
        elif body.manager_self_evaluation is not None:
            # Unchanged legacy v1 path: non-null evidence with no v2 launch
            # binding still requires the authenticated db_release binding.
            if task is None or not _is_manager:
                raise HTTPException(status_code=400, detail={"code": "manager_self_evaluation_not_available"})
            if not binding or mode != "db_release":
                raise HTTPException(status_code=400, detail={"code": "manager_self_evaluation_not_available"})
            from runtime.models import ManagerSelfEvaluation
            import hashlib as _hashlib
            raw_canonical = _json.dumps(
                body.manager_self_evaluation, sort_keys=True, default=str,
            )
            try:
                sanitized = ManagerSelfEvaluation.model_validate(
                    body.manager_self_evaluation
                ).model_dump(mode="json")
            except ValidationError:
                sanitized = {
                    "_error_code": "malformed_output",
                    "payload_digest": _hashlib.sha256(raw_canonical.encode()).hexdigest(),
                }
            if decision_payload is None:
                decision_payload = {}
            decision_payload["_manager_self_evaluation"] = sanitized
    owner = org.db.get_task(task_id)
    escalation_errors = None
    oversized_note = False
    if (not workflow_draft and owner is not None and owner.task_type == "task"
            and owner.parent_task_id is None):
        # Preserve an exact old replay even when an ignored extra happened to
        # use the new field name. Fresh submissions always use server composition.
        prior = (org.db.get_callback_result_row(task_id, body.agent, body.session_id)
                 if decision_payload and decision_payload.get("action") == "escalate" else None)
        if not prior or prior.get("decision_json") != _json.dumps(decision_payload):
            escalation_errors = _prepare_escalation(decision_payload, body.output_summary, body.status)
            if escalation_errors == ():
                # The ordinary writer also persists the composed reason as
                # tasks.note. Unlike optional history, that row must fit both
                # metered task reads. Keep composition intact for exact replay.
                from runtime.infrastructure.memory_collection import MAX_CENSUS_ROW_BYTES
                retained = sum(len(value.encode()) for value in owner.model_dump(exclude={"note"}).values()
                               if isinstance(value, str))
                oversized_note = len(decision_payload["reason"].encode()) + retained + 1024 > MAX_CENSUS_ROW_BYTES
                if oversized_note:
                    escalation_errors = ("decision.escalation.trigger", "decision.escalation.blocked_work",
                                         "decision.escalation.authority_gap")
            if escalation_errors is not None and not 0 <= body.confidence <= 100:
                escalation_errors += ("confidence",)
    expected = org.sessions.get_active(task_id, body.agent)
    # Reject callbacks the daemon never spawned. Both branches are 409 — the
    # tracker is the source of truth for "is this a real session". Unknown
    # comes first so an empty tracker can't silently accept a fabricated id.
    if expected is None:
        # Idempotency short-circuit (TASK-3127): clearing the tracker after a
        # successful POST makes a duplicate of an exact persisted session reach
        # this read-only idempotency branch, while an unpersisted (genuinely
        # unknown / fabricated) session remains unknown_session.
        prior = org.db.get_callback_result_row(task_id, body.agent, body.session_id)
        if prior is not None:
            if ownership.kind == 'seq_source_wait_set':
                from runtime.infrastructure.database import completion_result_payload_matches
                if not completion_result_payload_matches(prior, output_summary=body.output_summary,
                        confidence_score=body.confidence, status=body.status, risks_flagged=body.risks_flagged,
                        output_dir=body.output_dir, decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                        waiting_on_job_ids=body.waiting_on_job_ids or None, verdict=body.verdict,
                        local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None):
                    raise HTTPException(status_code=409, detail={'code': 'workflow_callback_payload_mismatch'})
            if ownership.kind == 'legacy':
                from runtime.workflows.sequential_start import is_start_result
                try:
                    saved_sequential_start = is_start_result(prior)
                except (ValueError, TypeError, RecursionError):
                    raise HTTPException(status_code=409, detail={'code': 'sequential_start_operation_conflict'}) from None
                if sequential_start or saved_sequential_start:
                    if (request is None or 'origin' in request.headers
                            or request.headers.get('x-happyranch-surface') != 'cli'):
                        raise HTTPException(status_code=403, detail={'code': 'sequential_start_source_required'})
                    from runtime.infrastructure.database import completion_result_payload_matches
                    if (not saved_sequential_start or not completion_result_payload_matches(prior,
                            output_summary=body.output_summary, confidence_score=body.confidence,
                            status=body.status, risks_flagged=body.risks_flagged, output_dir=body.output_dir,
                            decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                            waiting_on_job_ids=body.waiting_on_job_ids or None, verdict=body.verdict,
                            local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None)):
                        raise HTTPException(status_code=409, detail={'code': 'sequential_start_operation_conflict'})
            if workflow_draft:
                retry_wait_ids = (sorted(set(body.waiting_on_job_ids)) or None
                                  if "waiting_on_job_ids" in body.model_fields_set else body.waiting_on_job_ids or None)
                try:
                    valid = workflow_owner.callback_replay(
                        task_id=task_id, agent=body.agent, session_id=body.session_id,
                        payload=dict(output_summary=body.output_summary, confidence_score=body.confidence,
                                     status=body.status, risks_flagged=body.risks_flagged, output_dir=body.output_dir,
                                     decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                                     waiting_on_job_ids=retry_wait_ids, verdict=body.verdict,
                                     local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None),
                    )
                except ValueError:
                    valid = False
                if not valid:
                    raise HTTPException(status_code=409, detail={"code": "workflow_callback_payload_mismatch"})
            if ownership.kind == 'seq_source_waiting':
                from runtime.infrastructure.database import completion_result_payload_matches
                from runtime.workflows.sequential_start import source_callback_replay
                try:
                    valid = source_callback_replay(org, ownership.intent_id, prior)
                except (ValueError, sqlite3.Error):
                    valid = False
                if (not valid or not completion_result_payload_matches(prior,
                        output_summary=body.output_summary, confidence_score=body.confidence,
                        status=body.status, risks_flagged=body.risks_flagged, output_dir=body.output_dir,
                        decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                        waiting_on_job_ids=body.waiting_on_job_ids or None, verdict=body.verdict,
                        local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None)):
                    raise HTTPException(status_code=409, detail={'code': 'sequential_start_operation_conflict'})
            if v2_admission is None:
                return completion_receipt()
            # Narrowed v2 retry seam: an exact transport retry is read-only
            # success only when the stored admitted attempt matches the
            # supplied contract/family references and assessment digest.
            # A changed payload refuses here instead of bypassing validation
            # after the tracker cleared.
            try:
                admitted = org.db.get_authority_policy_v2_attempt_for_result(prior["id"])
            except (ValueError, TypeError, sqlite3.DatabaseError):
                admitted = None
            if admitted is None:
                if not workflow_draft and omitted_completion_replay_matches(
                    org.db, prior, admission=v2_admission,
                    output_summary=body.output_summary, confidence_score=body.confidence, status=body.status,
                    risks_flagged=body.risks_flagged, output_dir=body.output_dir,
                    decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                    waiting_on_job_ids=(sorted(set(body.waiting_on_job_ids)) or None
                                        if "waiting_on_job_ids" in body.model_fields_set else body.waiting_on_job_ids or None),
                    verdict=body.verdict,
                    local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None,
                ):
                    return completion_receipt()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "v2_attempt_missing", "task_id": task_id},
                )
            if (
                admitted.assessment_digest != v2_admission["assessment_digest"]
                or admitted.binding_id != v2_admission["binding_id"]
                or admitted.release_id != v2_admission["release_id"]
                or admitted.activation_id != v2_admission["activation_id"]
                or admitted.activation_epoch != v2_admission["activation_epoch"]
                or admitted.selector_id != v2_admission["selector_id"]
                or admitted.contract_digest != v2_admission["contract_digest"]
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "v2_attempt_payload_mismatch", "task_id": task_id},
                )
            # The admitted attempt identity is only half of the exactness
            # contract: the complete normalized persisted completion result must
            # also match the retried client payload.  Derive the comparison from
            # the same route-to-insert projection the first call used, so a
            # changed summary/status/confidence/verdict/output path/decision/
            # risks/wait-ID/local-CI field refuses after the tracker cleared
            # exactly as it does while the tracker is still active.
            from runtime.infrastructure.database import completion_result_payload_matches

            if "waiting_on_job_ids" in body.model_fields_set:
                retry_wait_ids = sorted(set(body.waiting_on_job_ids)) or None
            else:
                retry_wait_ids = body.waiting_on_job_ids or None
            if not completion_result_payload_matches(
                prior,
                output_summary=body.output_summary,
                confidence_score=body.confidence,
                status=body.status,
                risks_flagged=body.risks_flagged,
                output_dir=body.output_dir,
                decision_json=(
                    _json.dumps(decision_payload) if decision_payload is not None else None
                ),
                waiting_on_job_ids=retry_wait_ids,
                verdict=body.verdict,
                local_ci_json=(
                    _json.dumps(body.local_ci) if body.local_ci is not None else None
                ),
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "v2_attempt_payload_mismatch", "task_id": task_id},
                )
            return completion_receipt()
        # No persisted row for this session -> genuinely-unknown / fabricated
        # session. Preserve the security gate: STILL 409.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "unknown_session", "task_id": task_id, "agent": body.agent},
        )
    if ownership.kind == 'seq_source_waiting':
        raise HTTPException(status_code=409, detail={'code': 'sequential_start_operation_conflict'})
    if expected != body.session_id:
        if workflow_draft:
            try:
                valid = org.workflow_sequential_dispatch.callback_replay(task_id=task_id, agent=body.agent,
                    session_id=body.session_id, payload=dict(output_summary=body.output_summary,
                        confidence_score=body.confidence, status=body.status, risks_flagged=body.risks_flagged,
                        output_dir=body.output_dir, decision_json=_json.dumps(decision_payload) if decision_payload is not None else None,
                        waiting_on_job_ids=sorted(set(body.waiting_on_job_ids)) if body.waiting_on_job_ids else None,
                        verdict=body.verdict, local_ci_json=_json.dumps(body.local_ci) if body.local_ci is not None else None))
            except (ValueError, sqlite3.Error):
                valid = False
            if valid:
                return {'ok': True}
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_mismatch", "active": expected, "got": body.session_id},
        )
    # Recovery may report the work already performed, but cannot create or
    # redirect work through a manager decision before its own completion is
    # consumed. Validate before any result insertion or downstream dispatch.
    if (
        org.sessions.is_recovery_session(task_id, body.agent, body.session_id)
        and body.decision is not None
        and body.decision.get("action") in {"delegate", "fanout", "parallel", "supersede"}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "recovery_purpose_forbidden"},
        )
    # Spec §6.2: validate waiting_on_job_ids if EXPLICITLY present. We check
    # model_fields_set rather than truthiness so we can distinguish "client
    # omitted the field" (legacy escalate path, no validation) from "client
    # explicitly sent []" (malformed payload — reject with 400). The truthy
    # guard collapses both cases, silently bypassing the contract.
    if "waiting_on_job_ids" in body.model_fields_set:
        if not body.waiting_on_job_ids:
            raise HTTPException(
                status_code=400,
                detail={"code": "empty_waiting_on_job_ids"},
            )
        if body.status != "blocked":
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "waiting_on_job_ids_requires_blocked",
                    "got_status": body.status,
                },
            )
        deduped = sorted(set(body.waiting_on_job_ids))
        for jid in deduped:
            owner = org.db.get_job_owner_task_id(jid)
            if owner is None:
                raise HTTPException(
                    status_code=404,
                    detail={"code": "job_not_found", "job_id": jid},
                )
            if owner != task_id:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "job_not_owned_by_task",
                        "job_id": jid,
                        "owner_task_id": owner,
                    },
                )
        # Persist the deduped list so run_step_impl sees the cleaned-up payload.
        body.waiting_on_job_ids = deduped
    # Validate and normalise local_ci if explicitly present. Strict wire-type
    # check: command must be "scripts/local_ci.sh all", exit_code must be
    # integer 0. Boolean, missing fields, and wrong types reject with 400
    # before any durable mutation.
    from runtime.models import LocalCiEvidence

    local_ci: LocalCiEvidence | None = None
    if body.local_ci is not None:
        if not isinstance(body.local_ci, dict):
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "local_ci_not_object",
                    "got_type": type(body.local_ci).__name__,
                },
            )
        try:
            local_ci = LocalCiEvidence(**body.local_ci)
        except ValidationError as exc:
            # exc.errors() contains ValueError objects in ctx which are
            # not JSON-serializable — stringify for the HTTP response.
            raise HTTPException(status_code=400, detail={'code': 'local_ci_invalid'}) from None
    await asyncio.to_thread(completion_content, org.root, body, workflow=workflow_draft)
    await asyncio.to_thread(decision_attachments, org.root, org.db, body.decision)
    local_ci_json = _json.dumps(local_ci.model_dump()) if local_ci is not None else None
    decision_json = _json.dumps(decision_payload) if decision_payload is not None else None
    from runtime.workflows.sequential_engine import SequentialRefusal
    from runtime.workflows.sequential_definition import SequentialContractError
    sequential_owner = org.workflow_sequential_dispatch if ownership.kind == 'seq_visit' else None
    coding_owner = sequential_owner
    continuation = getattr(org.db, '_workflow_continuation', None) if ownership.kind == 'seq_source_wait_set' or plural_start else None

    @contextmanager
    def plural_start_lease() -> Iterator[None]:
        # Revalidate before even a transient publication lease write, keeping
        # this same binding lease through the synchronous native COMMIT.
        with org.sessions.binding_lease(task_id, body.agent):
            if (org.sessions.get_context_by_session(body.session_id) != (org.slug, task_id, body.agent)
                    or org.sessions.is_recovery_session(task_id, body.agent, body.session_id)):
                raise HTTPException(status_code=409, detail={'code': 'sequential_task_session_required'})
            yield

    try:
        admission_context = (coding_owner.callback_admission(task_id) if coding_owner is not None else
            continuation.callback_admission(task_id, body.decision, status=body.status)
            if continuation is not None else nullcontext(None))
        async with admission_context as coding_capture:
            async with org.db_lock if coding_owner is None else nullcontext():
                current_ownership = classify_task(org.db, task_id, org_slug=getattr(org, "slug", None))
                if current_ownership.kind != ownership.kind:
                    raise HTTPException(status_code=409, detail={"code": "workflow_reconciliation_required"})
                # The pre-await guards above give callers stable error ordering.  They
                # are not admission authority: cancellation or a newer generation can
                # land while this callback waits for the shared DB lock.
                if not workflow_draft or org.db.get_latest_task_result(task_id, body.agent, body.session_id) is None:
                    _require_task_active(task_id, org.db.get_task(task_id))
                # Do not await under this lease.  It bridges get_active() and the
                # synchronized SQLite transaction, closing the old post-get_active
                # generation-replacement gap without inverting the DB RLock.
                with (plural_start_lease() if plural_start else nullcontext()), \
                        (continuation.writer_ownership(task_id) if continuation is not None else nullcontext()), \
                        (nullcontext() if plural_start else org.sessions.binding_lease(task_id, body.agent)):
                    current = org.sessions.get_active(task_id, body.agent)
                    if current != body.session_id:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"code": "unknown_session" if current is None else "session_mismatch",
                                    "task_id": task_id, "agent": body.agent},
                        )
                    recovery_deadline_monotonic = org.sessions.recovery_deadline_monotonic(
                        task_id, body.agent, body.session_id,
                    )
                    # The recovery ledger is the durable authority for a callback after a
                    # clean provider omission.  In particular, a late callback from the
                    # origin invocation must not overwrite a recovery claim.
                    if (ownership.kind == 'legacy' and decision_payload is not None
                            and decision_payload.get('action') == 'workflow_start' and not plural_start):
                        workflow = decision_payload['workflow']
                        if workflow.get('format') == 'workflow-sequential-start@1':
                            from runtime.workflows.sequential_start import precheck_completion
                            try:
                                precheck_completion(org, workflow, task_id=task_id,
                                    principal=body.agent, session_id=current, status=body.status,
                                    waiting_on_job_ids=body.waiting_on_job_ids)
                            except (ValueError, OSError, sqlite3.Error):
                                raise HTTPException(status_code=409, detail={'code': 'sequential_start_unavailable'}) from None
                    if not org.db.admit_task_completion_callback(
                        task_id=task_id,
                        agent=body.agent,
                        session_id=body.session_id,
                        status=body.status,
                        output_summary=body.output_summary,
                        decision_json=decision_json,
                        confidence_score=body.confidence,
                        risks_flagged=body.risks_flagged,
                        output_dir=body.output_dir,
                        waiting_on_job_ids=body.waiting_on_job_ids or None,
                        verdict=body.verdict,
                        local_ci_json=local_ci_json,
                        recovery_deadline_monotonic=recovery_deadline_monotonic,
                        v2_admission=v2_admission,
                        coding_admission=coding_capture,
                        escalation_errors=escalation_errors,
                    ):
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"code": "recovery_callback_not_admissible"},
                        )
    except InvalidEscalation as exc:
        instruction = ("Recovery is final. Do not resubmit." if exc.recovery else
                       "Correct only in this same active uncommitted session. Do not retry an uncertain submission.")
        if oversized_note:
            instruction = "Shorten the trigger, blocked work and authority gap to fit the 4 MiB task row. " + instruction
        raise HTTPException(status_code=400, detail={
            "code": "invalid_escalation", "fields": exc.fields,
            "message": "Fix " + ", ".join(exc.fields) + ". Use confidence 0–100 and status=completed without wait IDs. "
            "Supply decision.action=escalate and only trigger, blocked_work, authority_gap, "
            "decision_requested and recommendation as distinct nonblank decision.escalation strings. "
            "Start summary with decision_requested, newline, recommendation, then optional blank line and context. "
            "Omit decision.reason and decision.summary. Remove invalid siblings. " + instruction,
        }) from None
    except SequentialContractError as exc:
        if (continuation is not None and decision_payload is not None
                and decision_payload.get('action') == 'workflow_control'
                and str(exc) in {'control_cas_conflict', 'exhausted'}):
            raise HTTPException(status_code=409, detail={'code': str(exc), **_control_refusal_fields(decision_payload, exc)}) from None
        if sequential_owner is None:
            raise
        if str(exc) == 'custom_findings_too_large':
            raise HTTPException(status_code=422, detail={'code': 'custom_findings_too_large'}) from None
        raise HTTPException(status_code=422, detail={'code': 'workflow_sequential_callback_invalid'}) from None
    except SequentialRefusal as exc:
        if sequential_owner is None and continuation is None:
            raise
        raise HTTPException(status_code=409, detail={'code': exc.code, **_control_refusal_fields(decision_payload, exc)}) from None
    except (ValueError, sqlite3.Error) as exc:
        if continuation is None:
            raise
        from runtime.workflows.sequential_assignments import AssignmentRefusal
        from runtime.workflows.sequential_refusals import HistoryRefusal
        code = ('sequential_assignment_' + exc.cause if isinstance(exc, AssignmentRefusal)
            else 'workflow_seq_' + exc.code if isinstance(exc, HistoryRefusal)
            else getattr(exc, 'code', str(exc)))
        # Preserve categorical causes; arbitrary exception text is not a wire code.
        if not code.startswith(('workflow_', 'sequential_', 'coding_')) or not all(
                char in 'abcdefghijklmnopqrstuvwxyz0123456789_' for char in code):
            code = 'sequential_history_unverified' if isinstance(exc, sqlite3.Error) else 'workflow_callback_unavailable'
        refusal = _control_refusal_fields(decision_payload, exc)
        if isinstance(exc, HistoryRefusal) and exc.code == 'workflow_shutdown_pending':
            refusal['guidance'] = ('Shutdown unconfirmed. Use workflow_wait in this SID to handle delivered notices. '
                'Only for an empty page, send run_ids=[] and consume_notifications=[] to await delivery.')
        if refusal.get('cause') == 'unclassified' and not isinstance(exc, sqlite3.Error):
            code = 'workflow_callback_unavailable'
        raise HTTPException(status_code=409, detail={'code': code, **refusal}) from None
    # Generation-owned cleanup preserves a newer invocation that may have
    # replaced this callback while the route was awaiting its DB lock.
    if not workflow_draft:
        org.sessions.clear_if_active_session(task_id, body.agent, body.session_id)
    # TODO(events): subscribers that connect after this point won't replay
    # `completion_reported`. The terminal task_* event is still synthesized
    # from the DB status, but per-agent completion beats are lost. Acceptable
    # today because the orchestrator consumes completions via DB (not SSE) and
    # SSE is for human observers.
    await org.event_bus.publish(task_id, {
        "type": "completion_reported",
        "agent": body.agent,
        "session_id": body.session_id,
        "status": body.status,
    })
    return completion_receipt()


class ProgressBody(BaseModel):
    session_id: str
    agent: str
    message: str


@router.post("/tasks/{task_id}/progress")
async def submit_progress(task_id: str, body: ProgressBody, org: OrgDep) -> dict:
    """Agent-controlled mid-task progress note.

    Same auth shape as /completion (active session must match), but does NOT
    clear the tracker — the agent keeps working after a progress beat. Audit-
    logged as `action=progress` and broadcast on SSE so `happyranch tail` shows live
    movement on long-running tasks.
    """
    from runtime.infrastructure.audit_logger import AuditLogger

    # Task-active gate runs BEFORE session ownership (see _require_task_active).
    _require_task_active(task_id, org.db.get_task(task_id))
    expected = org.sessions.get_active(task_id, body.agent)
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "unknown_session", "task_id": task_id, "agent": body.agent},
        )
    if expected != body.session_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_mismatch", "active": expected, "got": body.session_id},
        )
    message = body.message.strip()
    if not message:
        raise HTTPException(
            status_code=400,
            detail={"code": "message_required"},
        )
    if org.sessions.is_recovery_session(task_id, body.agent, body.session_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "recovery_purpose_forbidden"},
        )
    await admit_async(org.root, body.message)
    async with org.db_lock:
        AuditLogger(org.db).log_progress(
            task_id=task_id, agent=body.agent, message=message,
        )
    await org.event_bus.publish(task_id, {
        "type": "progress",
        "agent": body.agent,
        "session_id": body.session_id,
        "message": message,
    })
    return {"ok": True}


class ResolveEscalationBody(BaseModel):
    # Preserve retired-envelope keys long enough to reject them by presence.
    # The prior default extra-ignore behavior could silently turn an old agent
    # continuation request into a founder-style human continuation.
    model_config = ConfigDict(extra="allow")

    decision: str  # "supersede" | "continue"
    rationale: str = ""
    # For supersede: the brief for the successor task.
    brief: str = ""
    # Caller-declared actor for attribution. Advisory only — founder and agents
    # share one bearer token. Omitted/blank → "founder".
    actor: str | None = None


_RETIRED_THR166_INGRESS_FIELDS = frozenset({
    "policy_id", "policy_version", "policy_provenance", "continuation_class",
    "attestation_checks", "evidence", "invocation_token", "dispatcher",
})


def _reject_retired_th166_task_envelope(body: ResolveEscalationBody) -> None:
    """Reject a former autonomous envelope before human fallback.

    This is deliberately a presence check, so null, empty, malformed, and
    valid legacy values have identical non-reflective retirement behavior.
    """
    if _RETIRED_THR166_INGRESS_FIELDS.intersection(body.model_extra or {}):
        raise HTTPException(status_code=410, detail={"code": "retired_autonomous_continuation"})


def _enqueue_pending_thread_successor(org, state, task_id: str | None) -> None:
    """Recover the successor and its committed supersession tail independently."""
    try:
        task = org.db.get_task(task_id) if task_id else None
        if task is not None and task.status == TaskStatus.PENDING and state.queue is not None:
            state.queue.enqueue_if_absent(
                org.slug, task_id, publisher=lambda: enqueue_task(state, org.slug, task_id),
            )
    finally:
        if task_id:
            _run_superseded_task_tail(org, org.db.superseded_tasks_for_successor(task_id))


async def resolve_escalation_in_process(
    org,
    state,
    *,
    task_id: str,
    decision: str,
    rationale: str,
    brief: str = "",
    actor: str = "founder",
    thread_id: str | None = None,
    resolution_path: str = "manual_break_glass",
    thread_invocation_token: str | None = None,
) -> str | dict:
    """Same DB transition / audit / queue re-enqueue as the HTTP handler at
    POST /tasks/{task_id}/resolve-escalation.

    Returns the new task status value (e.g. "pending" or "superseded").
    Thread invocation callers receive {new_status, replayed} instead.
    Raises HTTPException for the same validation failures the route raises so
    the HTTP wrapper can re-raise as-is.

    THR-080: unified resolution verb — decisions are "supersede" and
    "continue" only. Cancel is removed from the resolution vocabulary;
    cancelling an escalated task now uses the normal POST /cancel route.
    """
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    try:
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.models import BlockKind, TaskStatus
        from runtime.orchestrator.run_step import (
            _enqueue_parent_if_waiting,
            _kill_jobs_for_terminating_task,
        )

        if decision not in ("supersede", "continue"):
            raise HTTPException(status_code=400, detail={"code": "invalid_decision"})
        if decision == "continue":
            task, episode = org.db.get_continue_snapshot(task_id)
        else:
            task = org.db.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        assert_origin_unheld(org, task_id)
        thread_invocation = None
        if thread_invocation_token is not None:
            async with org.db_lock:
                thread_invocation = org.db.get_pending_invocation(thread_invocation_token)
                if thread_invocation is None:
                    raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
                if org.db.thread_invocation_resolved_task(thread_invocation.id, task_id):
                    successor_id = org.db.thread_resolution_successor(thread_invocation.id, task_id)
                    try:
                        _enqueue_pending_thread_successor(org, state, successor_id)
                    finally:
                        _kill_jobs_for_terminating_task(org.orchestrator, task_id)
                    return {"new_status": TaskStatus.SUPERSEDED.value, "replayed": True}
        # Path B: an escalated task is status=ESCALATED.
        is_escalated = task.status == TaskStatus.ESCALATED
        if not is_escalated:
            raise HTTPException(
                status_code=409,
                detail={"code": "task_not_escalated", "current_status": task.status.value},
            )
        await admit_async(org.root, rationale, brief)
        trimmed = rationale.strip()

        if decision == "supersede":
            # Mint a successor task from the provided brief and close the
            # predecessor as SUPERSEDED. Reuses the proven _eligible_supersede_block_kind
            # + _supersede_predecessor_locked path (THR-018 tier #3).
            successor_brief = brief.strip()
            if not successor_brief:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "supersede_requires_brief"},
                )
            pred_block_kind = _eligible_supersede_block_kind(org, task)
            if pred_block_kind is None:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "task_not_supersedable",
                        "task_id": task_id,
                        "status": task.status.value,
                    },
                )
            replayed = False
            async with org.db_lock:
                with origin_guard(org, task_id), org.db.thread_continuation_transaction():
                    if thread_invocation is not None:
                        if org.db.get_pending_invocation(thread_invocation_token) is None:
                            raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
                        if org.db.thread_invocation_resolved_task(thread_invocation.id, task_id):
                            successor_id = org.db.thread_resolution_successor(thread_invocation.id, task_id)
                            replayed = True
                    if not replayed:
                        task = org.db.get_task(task_id)
                        if task is None or task.status != TaskStatus.ESCALATED:
                            raise HTTPException(status_code=409, detail={"code": "task_not_escalated"})
                        pred_block_kind = _eligible_supersede_block_kind(org, task)
                        if pred_block_kind is None:
                            raise HTTPException(status_code=409, detail={"code": "task_not_supersedable"})
                        audit = AuditLogger(org.db)
                        successor_id = org.db.next_task_id()
                        successor = TaskRecord(
                            id=successor_id,
                            brief=successor_brief,
                            team=task.team,
                            assigned_agent=task.assigned_agent,
                            parent_task_id=task.parent_task_id,
                            dispatched_from_thread_id=thread_id or task.dispatched_from_thread_id,
                        )
                        org.db._insert_task_uncommitted(successor)
                        write_initial_attributes_uncommitted(org.db, successor.id, {}, actor_id="daemon", actor_kind="system")
                        if successor.dispatched_from_thread_id:
                            # Resolution is not an invocation dispatch, but the
                            # new root needs its own followup dispatcher provenance.
                            dispatcher = thread_invocation.agent_name if thread_invocation is not None else actor
                            if dispatcher == "founder":
                                # Match escalation posting: ancestor root, then
                                # revisit origin, then its thread-scoped audit row.
                                from runtime.infrastructure.database import LineageTooDeep
                                dispatcher = None
                                try:
                                    ancestors = org.db.walk_ancestors(task.id, max_hops=200)
                                except LineageTooDeep:
                                    ancestors = []
                                if ancestors:
                                    chain = org.db.walk_revisit_chain(ancestors[-1].id, max_hops=200, truncate=True)
                                    original = chain[-1] if chain else ancestors[-1]
                                    if original.dispatched_from_thread_id == successor.dispatched_from_thread_id:
                                        rows = [r for r in org.db.get_audit_logs(successor.dispatched_from_thread_id)
                                                if r["action"] == "thread_dispatch"
                                                and r["payload"].get("task_id") == original.id]
                                        if rows:
                                            dispatcher = rows[0]["payload"].get("dispatcher")
                            if dispatcher and dispatcher != "founder":
                                org.db.insert_audit_log_uncommitted(
                                    task_id=successor.dispatched_from_thread_id,
                                    agent=dispatcher, action="thread_dispatch",
                                    payload={"task_id": successor_id, "dispatcher": dispatcher,
                                             "target_agent": successor.assigned_agent, "team": successor.team,
                                             "superseded_task_id": task.id},
                                )
                        note_suffix = f"resolved by {actor}" + (f" via thread {thread_id}" if thread_id else "")
                        if trimmed:
                            note_suffix += f" — {trimmed}"
                        # Canonical supersede tail: closes predecessor + revisit family,
                        # wakes parents, emits thread followups (THR-080 #4).
                        # Replaces the old manual _supersede_predecessor_locked + tail.
                        _close_predecessor_family_and_run_tail(
                            org, audit,
                            predecessor=task,
                            successor_root=successor_id,
                            pred_block_kind=pred_block_kind,
                            actor=actor,
                            note_suffix=note_suffix,
                            thread_id=thread_id,
                            close_revisit_family=True,
                            root_transitions=root_transitions, uncommitted=True,
                        )
                        # Also log escalation_resolved for the audit trail.
                        audit.log_escalation_resolved(
                            task_id=task_id,
                            decision=decision,
                            rationale=rationale,
                            actor=actor,
                            thread_id=thread_id, resolution_path=resolution_path,
                            thread_invocation_id=thread_invocation.id if thread_invocation is not None else None,
                            uncommitted=True,
                        )
            try:
                _enqueue_pending_thread_successor(org, state, successor_id)
            finally:
                _kill_jobs_for_terminating_task(org.orchestrator, task_id)
            if replayed:
                return {"new_status": TaskStatus.SUPERSEDED.value, "replayed": True}
            if thread_invocation is not None:
                return {"new_status": TaskStatus.SUPERSEDED.value, "replayed": False}
            return TaskStatus.SUPERSEDED.value

        # --- continue ---
        resolved_note = f"{actor} continued: {trimmed}" if trimmed else f"{actor} continued"
        async with org.db_lock:
            with origin_guard(org, task_id), org.db.thread_continuation_transaction():
                # The origin gate precedes BEGIN IMMEDIATE. Recheck inherited
                # holds and every mutable prerequisite in the writer snapshot.
                assert_origin_unheld(org, task_id)
                current, current_episode = org.db.get_continue_snapshot(task_id)
                if (current != task or current_episode != episode
                        or current.status != TaskStatus.ESCALATED or current.cancelled_at is not None):
                    raise HTTPException(status_code=409, detail={"code": "task_not_escalated"})
                if _has_live_children(org, task_id):
                    raise HTTPException(status_code=409, detail={
                        "code": "cannot_continue_live_children",
                        "remedy": "Use supersede to mint a successor task instead.",
                    })
                # A prior admitted generation can retire only through its
                # authenticated spend while still in progress. Never turn an
                # unresolved fence into an undispatchable pending root.
                from runtime.orchestrator.authority import _classify_generation_enqueue, ENQUEUE_DISPATCH_ORDINARY
                if (_classify_generation_enqueue(org.orchestrator, task_id) != ENQUEUE_DISPATCH_ORDINARY
                        or org.db.get_active_authority_continue_envelope(task_id) is not None
                        or org.db.get_accepted_task_completion_recovery_result(
                            task_id=task_id, agent=task.assigned_agent) is not None):
                    raise HTTPException(status_code=409, detail={
                        "code": "cannot_continue_generation_fenced",
                        "remedy": "A prior turn remains unresolved. Inspect its record, then supersede or cancel this task.",
                    })
                new_status = TaskStatus.PENDING
                # The next session needs its own first observation and TTL.
                org.db.update_task_uncommitted(
                    task_id, status=new_status, block_kind=None, note=resolved_note, zombie_flagged_at=None,
                )
                AuditLogger(org.db).log_escalation_resolved(
                    task_id=task_id, decision=decision, rationale=rationale,
                    actor=actor, thread_id=thread_id, resolution_path=resolution_path, uncommitted=True,
                )
        # Re-enqueue self. The manager's next step sees the rationale via the
        # escalation-resolved prompt header.
        if state.queue is not None:
            await joined_thread(enqueue_task, state, org.slug, task_id)
        return new_status.value
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        if root_transitions:
            await _await_root_worktree_batch(org.orchestrator, root_transitions, teardown_incomplete=root_tail_failed)


def _has_live_children(org, task_id: str) -> bool:
    """True if the task has at least one child that is NOT terminal."""
    from runtime.models import TaskStatus
    from runtime.orchestrator.run_step import TERMINAL_STATES
    children = org.db.get_children(task_id)
    for cid in children:
        child = org.db.get_task(cid)
        if child is not None and child.status not in TERMINAL_STATES:
            return True
    return False


@router.post(
    "/tasks/{task_id}/resolve-escalation",
    responses={410: {"description": (
        "Retired autonomous continuation (`retired_autonomous_continuation`): "
        "any presence of policy_id, policy_version, policy_provenance, "
        "continuation_class, attestation_checks, evidence, invocation_token, "
        "or dispatcher is rejected before human actor fallback or resolution."
    )}},
)
async def resolve_escalation(
    task_id: str, body: ResolveEscalationBody, org: OrgDep, request: Request,
) -> dict:
    state: DaemonState = request.app.state.daemon
    _reject_retired_th166_task_envelope(body)
    actor = (body.actor or "").strip() or "founder"
    new_status = await resolve_escalation_in_process(
        org, state,
        task_id=task_id, decision=body.decision, rationale=body.rationale,
        brief=body.brief, actor=actor,
    )
    return {"ok": True, "task_id": task_id, "new_status": new_status}


class CancelBody(BaseModel):
    rationale: str = ""
    # Default cascades down the delegated subtree. The caller can ask for a
    # point-cancel with cascade=False but it's dangerous: a parent waiting on
    # a live child is cancelled while the child keeps running, leaving the
    # child with no observer for its eventual completion. Surfaced as a flag
    # rather than removed entirely because there are narrow cases (rogue-agent
    # isolation) where targeting a single node is right.
    cascade: bool = True
    # Caller-declared actor for attribution. Advisory only — founder and agents
    # share one bearer token, so this is not validated. Omitted/blank → "founder",
    # preserving the original founder-only behavior byte-for-byte.
    actor: str | None = None


class RevisitBody(BaseModel):
    # Omitted carries the predecessor; explicit null clears this field.
    model: str | None = None
    reasoning_effort: str | None = None
    founder_note: str | None = None
    # Founder-supplied per-task subprocess timeout (seconds). Persisted on the
    # new root and inherited by every delegated child. No daemon auto-successor
    # exists — recovery is explicit manager/founder action. NULL falls through
    # to the predecessor's value (so a manual revisit of an already-bumped
    # task keeps the bump) and then to org/Settings.
    session_timeout_seconds: int | None = None

    @field_validator("session_timeout_seconds")
    @classmethod
    def _positive_int(cls, v: int | None) -> int | None:
        if v is None:
            return None
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ValueError("session_timeout_seconds must be a positive integer")
        return v


# Predecessor-root states that revisit accepts. Everything else is 409.
# `failed-cancelled` is not a DB value — it's the normalized label for
# (status=failed, cancelled_at!=NULL) that the response body returns and
# the team-manager prompt header surfaces.
_REVISIT_ELIGIBLE_STATUSES = frozenset({
    TaskStatus.FAILED, TaskStatus.COMPLETED,
})


@dataclass(frozen=True)
class RevisitResult:
    """Structured return value from revisit_from_notification.

    Carries all fields needed to build the HTTP response body, so the
    route does not need a second walk_ancestors call after the helper
    returns (eliminates the LineageTooDeep race and the double DB round-trip).
    """
    new_root_id: str
    predecessor_root_id: str
    flagged_task_id: str
    cascade: list[str]
    prior_status: str


def _classify_predecessor_status(task: TaskRecord) -> str | None:
    """Return the normalized prior_status label, or None if ineligible.

    Maps DB shape → the 4-valued spec vocabulary (preserved for revisit/
    supersede audit-citation compat):
      cancelled_at != NULL           → 'failed-cancelled'
      failed (no cancelled_at)       → 'failed'
      escalated                      → 'blocked-escalated'
      completed                      → 'completed'

    Path B: read ``cancelled_at`` FIRST (before the status label) so this
    classifies BOTH the new CANCELLED status and the historical
    failed+cancelled_at rows left as-is by the migration. The escalated case
    reads the new top-level ESCALATED status. Phase 3: the boot migration
    has already flipped any legacy blocked(escalated) rows.
    """
    from runtime.models import BlockKind
    if task.cancelled_at is not None:
        return "failed-cancelled"
    if task.status == TaskStatus.FAILED:
        return "failed"
    if task.status == TaskStatus.COMPLETED:
        return "completed"
    if task.status == TaskStatus.ESCALATED:
        return "blocked-escalated"
    return None


def _delegated_children_all_terminal(org, predecessor_id: str) -> bool:
    """True iff an in_progress(delegated) predecessor has at least one child and ALL
    its children are terminal.

    The non-cascading safety gate (Gap-B): a delegated parent may be superseded
    only when no live sibling would be abandoned — and never via cancel's
    SIGTERM cascade. THR-018 tier #3.
    """
    from runtime.orchestrator.run_step import TERMINAL_STATES
    children = [org.db.get_task(c) for c in org.db.get_children(predecessor_id)]
    return bool(children) and all(
        c is not None and c.status in TERMINAL_STATES for c in children
    )


def _eligible_supersede_block_kind(org, predecessor: TaskRecord) -> str | None:
    """Return 'escalated'/'delegated' if `predecessor` is a blocked task that a
    human-authorized continuation may auto-resolve to SUPERSEDED, else
    None.

    Delegated requires all children terminal (Gap-B safety gate). Used by the
    thread-dispatch supersede path, which names its predecessor explicitly via
    `resolves`; the revisit path derives the same eligibility from its lineage
    walk + `_classify_predecessor_status`. THR-018 tier #3 §3a.

    Path B: an escalated predecessor is status=ESCALATED; a delegating
    predecessor is in_progress(delegated). Phase 3: no legacy blocked shapes;
    the boot-time migration flips them before request handling.
    """
    if predecessor.status == TaskStatus.ESCALATED:
        return "escalated"
    if (
        predecessor.status == TaskStatus.IN_PROGRESS
        and predecessor.block_kind == BlockKind.DELEGATED
        and _delegated_children_all_terminal(org, predecessor.id)
    ):
        return "delegated"
    return None


def _supersede_predecessor_locked(
    org,
    audit,
    *,
    predecessor_id: str,
    successor_root: str,
    prior_block_kind: str,
    actor: str,
    note_suffix: str | None = None,
    thread_id: str | None = None,
    root_transitions: list | None = None,
    uncommitted: bool = False,
) -> None:
    """Transition an escalated or in_progress(delegated) predecessor to the terminal
    SUPERSEDED status — block_kind cleared, audit citing the concrete
    successor root (the maker-checker evidence) and, on the thread path, the
    dispatching thread ruling.

    Caller MUST hold ``org.db_lock``. Gap-A: this NEVER re-enqueues the
    predecessor (no ``queue.put_nowait``) — a terminal close must not spawn a
    wasted manager session. The caller runs ``_enqueue_parent_if_waiting`` AFTER
    releasing the lock so a delegated parent still learns its branch reached
    terminal. Shared by the founder-`revisit` and founder/manager thread-dispatch
    continuation paths so the two surfaces cannot drift. THR-018 tier #3 §3a.
    """
    note = f"Resolved: superseded by continuation {successor_root}"
    if note_suffix:
        note += f" — {note_suffix}"
    with _capture_root_worktree_transition(org.orchestrator, predecessor_id, '_supersede_predecessor_locked', root_transitions if root_transitions is not None else []):
        update = org.db.update_task_uncommitted if uncommitted else org.db.update_task
        update(
            predecessor_id,
            status=TaskStatus.SUPERSEDED,
            block_kind=None,
            note=note,
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
    audit.log_escalation_superseded(
        predecessor_id,
        successor_root=successor_root,
        prior_block_kind=prior_block_kind,
        actor=actor,
        founder_note=note_suffix,
        thread_id=thread_id, uncommitted=uncommitted,
    )


def _close_predecessor_family_and_run_tail(
    org,
    audit,
    *,
    predecessor: TaskRecord,
    successor_root: str,
    pred_block_kind: str,
    actor: str,
    note_suffix: str | None = None,
    thread_id: str | None = None,
    close_revisit_family: bool = True,
    root_transitions: list | None = None,
    uncommitted: bool = False,
) -> list[str]:
    """Close predecessor (+ optionally revisit family), wake parents, emit
    thread followups.

    Canonical supersede tail shared by resolve_escalation_in_process and the
    thread-dispatch {resolves:} path so the two surfaces cannot drift
    (THR-080 #4).  Caller MUST hold ``org.db_lock`` for the
    ``_supersede_predecessor_locked`` calls.  The tail operations
    (``_enqueue_parent_if_waiting``, ``_maybe_post_thread_followup``) are
    safe under or outside the lock.

    With ``uncommitted=True``, only join the caller-owned transaction; the
    caller runs ``_run_superseded_task_tail`` after commit. Returns the closed
    revisit-family task ids.
    """
    # Close predecessor.
    _supersede_predecessor_locked(
        org, audit,
        predecessor_id=predecessor.id,
        successor_root=successor_root,
        prior_block_kind=pred_block_kind,
        actor=actor,
        note_suffix=note_suffix,
        thread_id=thread_id,
        root_transitions=root_transitions, uncommitted=uncommitted,
    )

    # Optionally close the revisit family.
    family_closed: list[str] = []
    if close_revisit_family:
        for family_task in _collect_eligible_revisit_family(
            org,
            explicit_predecessor_id=predecessor.id,
            successor_root=successor_root,
        ):
            family_block_kind = _eligible_supersede_block_kind(org, family_task)
            _supersede_predecessor_locked(
                org, audit,
                predecessor_id=family_task.id,
                successor_root=successor_root,
                prior_block_kind=family_block_kind,
                actor=actor,
                note_suffix=note_suffix,
                thread_id=thread_id,
                root_transitions=root_transitions, uncommitted=uncommitted,
            )
            family_closed.append(family_task.id)

    if uncommitted:
        return family_closed

    _run_superseded_task_tail(org, [predecessor.id, *family_closed])
    return family_closed


def _run_superseded_task_tail(org, task_ids: list[str]) -> None:
    """Publish parent wakes and followups only after the mutation commits."""
    from runtime.orchestrator.run_step import (
        _enqueue_parent_if_waiting, _maybe_post_thread_followup,
    )

    # Tail: wake parents and emit thread followups for thread-originated
    # predecessors (the missing followup in THR-080 #3).
    for task_id in task_ids:
        _enqueue_parent_if_waiting(org.orchestrator, task_id)
        _maybe_post_thread_followup(
            org.orchestrator, task_id,
            status=TaskStatus.SUPERSEDED, auto_revisit_spawned=False,
        )


def _collect_eligible_revisit_family(
    org,
    *,
    explicit_predecessor_id: str,
    successor_root: str,
) -> list[TaskRecord]:
    """Find eligible revisit-family siblings that should be superseded alongside
    the explicit predecessor on a human-authorized continuation.

    Walks the revisit_of_task_id chain from the explicit predecessor to the
    family root, then collects all tasks reachable through revisit_of_task_id
    in the same family tree. Each collected task is filtered through
    ``_eligible_supersede_block_kind`` — escalated and in_progress(delegated)
    with all-terminal children are eligible; completed, failed, cancelled,
    pending, in_progress(non-delegated), and already superseded tasks
    are skipped. The explicit predecessor and the new successor root are also
    excluded.

    THR-046 msg127 option 3: broader sibling revisit-family closure.
    Caller MUST hold ``org.db_lock`` so eligibility checks are consistent.
    """
    # Find the family root by walking the revisit_of_task_id chain up.
    family_root_id = explicit_predecessor_id
    while True:
        task = org.db.get_task(family_root_id)
        if task is None or task.revisit_of_task_id is None:
            break
        family_root_id = task.revisit_of_task_id

    # Collect all tasks in the revisit-family tree via BFS.
    eligible: list[TaskRecord] = []
    to_process = [family_root_id]
    visited: set[str] = {family_root_id, successor_root, explicit_predecessor_id}

    # Evaluate the family root through the eligibility gate (unless it IS the
    # explicit predecessor, which the caller handles separately). When the
    # explicit predecessor is itself a revisit, the original ancestor root
    # must be checked for supersedability here — it is never reached by the
    # BFS below because it is pre-seeded in `visited`.
    if family_root_id != explicit_predecessor_id:
        root_task = org.db.get_task(family_root_id)
        if root_task is not None and _eligible_supersede_block_kind(org, root_task) is not None:
            eligible.append(root_task)

    while to_process:
        current_id = to_process.pop()
        for r_id in org.db.get_direct_revisits(current_id):
            if r_id in visited:
                continue
            visited.add(r_id)
            to_process.append(r_id)

            task = org.db.get_task(r_id)
            if task is None:
                continue

            # Skip the explicit predecessor and successor — already handled / new.
            if r_id == explicit_predecessor_id or r_id == successor_root:
                continue

            # Eligibility gate: only escalated or in_progress(delegated) with
            # all-terminal children may be superseded.
            if _eligible_supersede_block_kind(org, task) is not None:
                eligible.append(task)

    return eligible


async def revisit_from_notification(
    org,
    state,
    *,
    task_id: str,
    founder_note: str | None,
    actor: str,
    session_timeout_seconds: int | None = None,
    selection_changes: dict | None = None,
) -> RevisitResult:
    """Spawn a new root task linked to the predecessor.

    Mirrors the POST /tasks/{id}/revisit HTTP handler.

    Args:
        actor: "cli" (HTTP route) or another surface name. Recorded
            on the revisit_of audit row.
        session_timeout_seconds: Override; if None, inherit from predecessor.

    Returns a RevisitResult with all fields needed by the caller.
    Raises HTTPException for 404 / 409.
    """
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    try:
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.infrastructure.database import LineageTooDeep
        from runtime.infrastructure.db.tasks import RevisitSuccessorLive

        flagged = org.db.get_task(task_id)
        if flagged is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")

        assert_origin_unheld(org, task_id)
        # Walk to the predecessor root. Defensive bound guards against corrupt cycles.
        try:
            chain = org.db.walk_ancestors(task_id, max_hops=20)
        except LineageTooDeep as exc:
            raise HTTPException(
                status_code=500,
                detail={"code": "lineage_too_deep", "reason": str(exc)},
            )
        if not chain:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        predecessor = chain[-1]  # root is last; chain is [flagged, ..., root]

        prior_status = _classify_predecessor_status(predecessor)
        # Gap-B (THR-018 §3): an in_progress(delegated) predecessor is revisit-eligible
        # only when ALL its children are terminal. Superseding it must never
        # abandon — or cascade-SIGTERM — a live sibling, so a delegated parent with
        # any in-flight child stays ineligible (falls into the 409 below). The
        # all-terminal gate is the safety boundary for the non-cascading close.
        if (
            prior_status is None
            and predecessor.status == TaskStatus.IN_PROGRESS
            and predecessor.block_kind == BlockKind.DELEGATED
            and _delegated_children_all_terminal(org, predecessor.id)
        ):
            prior_status = "blocked-delegated"
        if prior_status is None:
            from runtime.models import BlockKind as _BK
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "cannot_revisit",
                    "reason": f"predecessor {predecessor.id} is {predecessor.status.value}",
                    "predecessor_root_task_id": predecessor.id,
                    "predecessor_status": predecessor.status.value,
                    "block_kind": (
                        predecessor.block_kind.value
                        if isinstance(predecessor.block_kind, _BK) else None
                    ),
                },
            )

        # cascade: [predecessor_root, ..., flagged]. chain is [flagged, ..., root],
        # so reverse it. When flagged == root, this is a single-element list.
        cascade = [t.id for t in reversed(chain)]

        new_timeout = (
            session_timeout_seconds
            if session_timeout_seconds is not None
            else predecessor.session_timeout_seconds
        )
        async with org.db_lock:
            with origin_guard(org, task_id):
                changes = selection_changes or {}
                selection = _validated_task_overrides(
                    org, predecessor.assigned_agent or org.teams.executable_manager_for_team(predecessor.team),
                    changes.get("model", predecessor.model_override),
                    changes.get("reasoning_effort", predecessor.reasoning_effort_override),
                    "founder" if selection_changes is not None else predecessor.override_source,
                )
                await admit_async(org.root, founder_note, predecessor.brief, selection.get('model_override'))
                # Track family tasks closed during the db lock so tail handling
                # (parent-wake, thread-followup) can be applied after release.
                family_closed: list[str] = []
                try:
                    new_task = org.db.insert_revisit_task(lambda: TaskRecord(
                        id=org.db.next_task_id(),
                        brief=predecessor.brief,
                        team=predecessor.team,
                        assigned_agent=predecessor.assigned_agent,
                        status=TaskStatus.PENDING,
                        parent_task_id=None,
                        revisit_of_task_id=predecessor.id,
                        session_timeout_seconds=new_timeout, **selection,
                    ))
                except RevisitSuccessorLive as exc:
                    raise HTTPException(status_code=409, detail={
                        "code": "revisit_successor_live",
                        "reason": f"Successor {exc.task_id} of predecessor {predecessor.id} is still {exc.status}.",
                        "predecessor_root_task_id": predecessor.id,
                        "existing_successor_task_id": exc.task_id,
                        "existing_successor_status": exc.status,
                    }) from exc
                new_id = new_task.id
                audit = AuditLogger(org.db)
                audit.log_revisit_of(
                    task_id=new_id,
                    predecessor_root=predecessor.id,
                    flagged=task_id,
                    cascade=cascade,
                    prior_status=prior_status,
                    founder_note=founder_note,
                    actor=actor,
                    overrides=selection,
                )
                audit.log_revisit_spawned(
                    predecessor_task_id=predecessor.id, new_root=new_id,
                )
                # §3(a) forcing function: an escalated or in_progress(delegated) predecessor is
                # auto-resolved to the terminal SUPERSEDED — block_kind
                # cleared, audit citing the new continuation root (the maker-checker
                # evidence). It is NOT re-enqueued (that would spawn a wasted manager
                # session); parent-wake is preserved below. Distinct from the founder's
                # manual `resolve-escalation continue`, which intentionally re-runs work.
                if prior_status in ("blocked-escalated", "blocked-delegated"):
                    prior_block_kind = (
                        "escalated" if prior_status == "blocked-escalated" else "delegated"
                    )
                    _supersede_predecessor_locked(
                        org, audit,
                        predecessor_id=predecessor.id,
                        successor_root=new_id,
                        prior_block_kind=prior_block_kind,
                        actor=actor,
                        note_suffix=founder_note,
                        root_transitions=root_transitions,
                    )
                    # THR-046 msg127: broader revisit-family closure — also supersede
                    # eligible sibling/ancestor revisits in the same revisit family.
                    for family_task in _collect_eligible_revisit_family(
                        org,
                        explicit_predecessor_id=predecessor.id,
                        successor_root=new_id,
                    ):
                        family_block_kind = _eligible_supersede_block_kind(org, family_task)
                        _supersede_predecessor_locked(
                            org, audit,
                            predecessor_id=family_task.id,
                            successor_root=new_id,
                            prior_block_kind=family_block_kind,
                            actor=actor,
                            note_suffix=founder_note,
                            root_transitions=root_transitions,
                        )
                        family_closed.append(family_task.id)

        await joined_thread(enqueue_task, state, org.slug, new_id)

        # Preserve parent-wake: the superseded predecessor just reached a terminal,
        # so a delegated parent (if any) must learn its branch is done. Mirrors the
        # cancel path in resolve_escalation_in_process; runs outside the db_lock.
        # The superseded task itself is NEVER re-enqueued (no queue.put_nowait).
        if prior_status in ("blocked-escalated", "blocked-delegated"):
            from runtime.orchestrator.run_step import (
                _enqueue_parent_if_waiting,
                _maybe_post_thread_followup,
            )
            _enqueue_parent_if_waiting(org.orchestrator, predecessor.id)
            _maybe_post_thread_followup(
                org.orchestrator, predecessor.id,
                status=TaskStatus.SUPERSEDED, auto_revisit_spawned=False,
            )
            # Same tail for each family sibling closed — parent-wake and
            # thread-followup where applicable (thread-dispatch path pattern).
            for family_task_id in family_closed:
                _enqueue_parent_if_waiting(org.orchestrator, family_task_id)
                _maybe_post_thread_followup(
                    org.orchestrator, family_task_id,
                    status=TaskStatus.SUPERSEDED, auto_revisit_spawned=False,
                )

        return RevisitResult(
            new_root_id=new_id,
            predecessor_root_id=predecessor.id,
            flagged_task_id=task_id,
            cascade=cascade,
            prior_status=prior_status,
        )
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        if root_transitions:
            await _await_root_worktree_batch(org.orchestrator, root_transitions, teardown_incomplete=root_tail_failed)


@router.post("/tasks/{task_id}/revisit")
async def revisit_task(
    task_id: str, body: RevisitBody, org: OrgDep, request: Request,
) -> dict:
    """Founder-initiated: spawn a fresh root that inherits the predecessor's
    brief and references it via audit-log entries.

    The predecessor root (the ancestor we walk up to) MUST be in a terminal-ish
    state — see `_classify_predecessor_status`. The flagged task (the id the
    founder gave us) can be in any state; only the root's status is validated.
    """
    state: DaemonState = request.app.state.daemon
    result = await revisit_from_notification(
        org, state,
        task_id=task_id,
        founder_note=body.founder_note,
        actor="cli",
        session_timeout_seconds=body.session_timeout_seconds,
        selection_changes=body.model_dump(include={"model", "reasoning_effort"}, exclude_unset=True),
    )
    return {
        "new_root_task_id": result.new_root_id,
        "predecessor_root_task_id": result.predecessor_root_id,
        "flagged_task_id": result.flagged_task_id,
        "cascade": result.cascade,
        "predecessor_status": result.prior_status,
    }


def _control_refusal_fields(decision: dict | None, error: BaseException) -> dict:
    from runtime.workflows.sequential_refusals import fields
    return fields(error) if decision and decision.get('action') == 'workflow_control' else {}


def _log_cancellation_refusal(task_id: str, code: str, exc: BaseException, *, db: Any = None) -> dict:
    """Keep diagnostics categorical: validation chains can contain stored input."""
    from runtime.workflows.sequential_refusals import diagnostic

    if db is not None:
        from runtime.workflows.sequential_refusals import remember_task
        remember_task(db, exc, task_id)
    observed = diagnostic(exc)
    detail = dict(code=code, cause='unclassified' if observed is None else observed.cause.value,
        journal_bytes=0 if observed is None else observed.journal_bytes)
    logger.warning('%s task_id=%s cause=%s journal_bytes=%d',
                   code, task_id, detail['cause'], detail['journal_bytes'])
    return detail


@router.post("/tasks/{task_id}/cancel", responses={409: {'model': CancelConflictResponse,
    'description': 'Cancellation conflict; sequential refusals include a closed cause and journal byte charge.'}})
async def cancel_task(
    task_id: str, body: CancelBody, org: OrgDep,
) -> dict:
    """Founder-initiated cancel of a task and (by default) its descendants.

    Order of operations matters. We stamp the DB row *before* sending SIGTERM
    so that run_step's post-Popen classifier — which re-enters with a
    subprocess rc=-15 looking like a normal failure — observes
    ``status=FAILED`` and ``cancelled_at != NULL`` and short-circuits instead
    of overwriting the founder's note with "agent session failed (rc=-15)".

    The corresponding idempotence guards in ``_complete`` / ``_fail`` are the
    other half of the race lock.
    """
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    mixed_owners = None
    workflow_stops = []
    try:
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task

        root = org.db.get_task(task_id)
        if root is not None:
            await admit_async(org.root, body.rationale)
        if root is None:
            raise HTTPException(status_code=404, detail=f"task {task_id} not found")
        from runtime.workflows.recovery import SEQUENTIAL_HELD_KINDS, classify_task
        ownership = classify_task(org.db, task_id, org_slug=getattr(org, "slug", None))
        sequential = ownership.kind in SEQUENTIAL_HELD_KINDS or ownership.kind == 'seq_source_wait_set'
        if not sequential and ownership.kind != "legacy":
            raise HTTPException(status_code=409, detail={"code": "workflow_reconciliation_required"})
        if root.status in _TERMINAL_TASK_STATUSES and not (
                root.status == TaskStatus.CANCELLED and sequential):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "task_already_terminal", "current_status": root.status.value},
            )

        to_cancel: list[str] = []
        prior_statuses: dict[str, TaskStatus] = {}
        prior_block_kinds: dict[str, BlockKind | None] = {}

        now = datetime.now(timezone.utc).isoformat()
        rationale = body.rationale.strip()
        actor = (body.actor or "").strip() or "founder"
        note = f"cancelled by {actor}: {rationale}" if rationale else f"cancelled by {actor}"

        # Phase 1: DB writes + audit under the lock, to serialise with run_step
        # transitions. Collect opaque cancel controls AND (defensively) pids
        # without a registered control while we hold the lock — we invoke them
        # outside.
        controls_to_invoke: list[tuple[str, str, Callable[[], None]]] = []
        pids_without_control: list[tuple[str, str, int]] = []
        audit = AuditLogger(org.db)
        mixed = sequential and (root.status != TaskStatus.CANCELLED or ownership.kind == 'seq_source_wait_set')
        if not sequential:
            async with org.db_lock:
                from runtime.workflows.sequential_mixed_cancel import has_sequential_descendant
                try:
                    mixed = has_sequential_descendant(org, task_id)
                except (ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                    detail = _log_cancellation_refusal(task_id, 'sequential_cancellation_reconciliation_required', exc, db=org.db)
                    raise HTTPException(status_code=409, detail=detail) from None
        if mixed:
            from runtime.workflows.authority import WorkflowAuthorityError
            from runtime.workflows.sequential_mixed_cancel import cancel_mixed
            try:
                cancellation = await cancel_mixed(org, task_id, cascade=body.cascade,
                    rationale=rationale, actor=actor, transitions=root_transitions)
            except (ValueError, TypeError, KeyError, sqlite3.Error, WorkflowAuthorityError) as exc:
                detail = _log_cancellation_refusal(task_id, 'sequential_cancellation_reconciliation_required', exc, db=org.db)
                raise HTTPException(status_code=409, detail=detail) from None
            to_cancel = cancellation['tasks']
            prior_statuses = cancellation['prior']
            prior_block_kinds = cancellation['block_kinds']
            controls_to_invoke = cancellation['controls']
            mixed_owners = cancellation['owners']
            if cancellation['engine_two'] and controls_to_invoke:
                # Transfer every original before the first postcommit await.
                # A disconnected request cannot cancel a queued sibling.
                futures = mixed_owners.dispatch_stops(controls_to_invoke)
                workflow_stops = list(zip(controls_to_invoke, futures, strict=True))
                controls_to_invoke = []
        elif sequential:
            from runtime.workflows.authority import WorkflowAuthorityError
            from runtime.workflows.sequential_cancel import cancel_selected
            try:
                cancellation = await cancel_selected(org, task_id, cascade=body.cascade,
                    rationale=rationale, actor=actor, transitions=root_transitions)
            except (ValueError, TypeError, KeyError, sqlite3.Error, WorkflowAuthorityError) as exc:
                detail = _log_cancellation_refusal(task_id, 'sequential_cancellation_reconciliation_required', exc, db=org.db)
                raise HTTPException(status_code=409, detail=detail) from None
            to_cancel = cancellation['tasks']
            prior_statuses = cancellation['prior']
            prior_block_kinds = cancellation['block_kinds']
            controls_to_invoke = cancellation['controls']
            root_tail_failed |= cancellation['teardown_incomplete']
        else:
            async with org.db_lock:
                from runtime.workflows.sequential_cancel import guard_ordinary_ancestor
                try:
                    guard_ordinary_ancestor(org, task_id)
                except (ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                    detail = _log_cancellation_refusal(task_id, 'sequential_cancellation_reconciliation_required', exc, db=org.db)
                    raise HTTPException(status_code=409, detail=detail) from None
                cancellation = None
                # Rediscover ordinary membership after the actual lock wait too.
                to_cancel, prior_statuses, prior_block_kinds = [], {}, {}
                stack, visited = [task_id], set()
                while stack:
                    tid = stack.pop()
                    if tid in visited:
                        continue
                    visited.add(tid)
                    t = org.db.get_task(tid)
                    if t is None or t.status in _TERMINAL_TASK_STATUSES:
                        if tid == task_id:
                            raise HTTPException(status_code=409, detail={'code': 'task_already_terminal'})
                        continue
                    to_cancel.append(tid)
                    prior_statuses[tid], prior_block_kinds[tid] = t.status, t.block_kind
                    if body.cascade:
                        stack.extend(org.db.get_children(tid))
                for tid in to_cancel:
                    with _capture_root_worktree_transition(org.orchestrator, tid, 'cancel_task', root_transitions):
                        org.db.update_task(tid, status=TaskStatus.CANCELLED, block_kind=None,
                            note=note, cancelled_at=now, completed_at=now)
                    audit.log_task_cancelled(task_id=tid, rationale=rationale, cascade=body.cascade, actor=actor)
                    from runtime.orchestrator.task_pause import prepared_cancel_controls
                    controls_by_agent = dict(org.sessions.iter_task_cancel_controls(tid))
                    controls_by_agent.update(prepared_cancel_controls(org.db, tid))
                    for agent, control in controls_by_agent.items():
                        controls_to_invoke.append((tid, agent, control))
                    # THR-207: a wired session's PID is diagnostic/restart evidence
                    # only — cancellation goes through the opaque control above, never
                    # a bare PID signal. A defensive SIGTERM remains ONLY for a
                    # (task, agent) that has a pid but NO registered control
                    # (non-wired/legacy sessions — impossible in production because
                    # the control is registered before launch).
                    for agent, pid in org.sessions.iter_task_pids(tid):
                        if agent not in controls_by_agent:
                            pids_without_control.append((tid, agent, pid))

        # Notify only the parent above the committed cancellation batch, outside
        # DB locks. Workflow owners can include ancestors of the requested node
        # and return tasks in a different order from the ordinary subtree walk.
        if to_cancel and org.orchestrator is not None:
            from runtime.orchestrator.run_step import _enqueue_parent_if_waiting
            cancelled_ids = set(to_cancel)
            for tid in to_cancel:
                cancelled = org.db.get_task(tid)
                if cancelled is not None and cancelled.parent_task_id not in cancelled_ids:
                    if cancelled.parent_task_id is not None:
                        _enqueue_parent_if_waiting(org.orchestrator, tid)
                    break

        # Phase 1b: fire thread followup for every cancelled task that had NO live
        # subprocess at cancel time.
        #
        # Two-site coverage (disjoint conditions, no double-fire risk):
        #   • No live subprocess → cancel route owns the followup here, because
        #     SIGTERM is never sent so run_step never runs and the cancel-race guard
        #     in run_step never triggers. Under Path B that set is: PENDING,
        #     ESCALATED, the parked carriers in_progress(delegated|blocked_on_job),
        #     and the parked carriers in_progress(delegated|blocked_on_job).
        #   • Live subprocess (in_progress + block_kind IS NULL) → cancel route sends
        #     SIGTERM (Phase 2 below); the subprocess exits with rc=-15; run_step's
        #     cancel-race guard (``refetch.cancelled_at is not None → return``) fires
        #     the helper there instead.
        #
        # The discriminant `block_kind IS NULL` is exactly what tells a running task
        # from a parked one under Path B, so this stays disjoint and never
        # double-fires.
        from runtime.orchestrator.run_step import _maybe_post_thread_followup
        for tid in to_cancel:
            prior_status = prior_statuses.get(tid)
            had_live_subprocess = (
                prior_status == TaskStatus.IN_PROGRESS
                and prior_block_kinds.get(tid) is None
            )
            if not had_live_subprocess:
                _maybe_post_thread_followup(
                    org.orchestrator, tid,
                    status=TaskStatus.FAILED, auto_revisit_spawned=False,
                )

        # Phase 2: deliver cancellation. Wired sessions go through the opaque
        # containment control, invoked OFF the event loop (backend finish is
        # blocking: bounded TERM grace + KILL escalation + quiescence verify); the
        # control freezes CANCELLED on the durable ownership record and drives
        # containment teardown, and the run-step cancel-race guard drops the late
        # result. os.kill runs outside the db_lock so a slow signal delivery can't
        # stall concurrent DB writers. ProcessLookupError means the subprocess
        # already exited — fine, the DB row is already in its terminal shape.
        killed: list[dict] = []
        for tid, agent, control in controls_to_invoke:
            try:
                await asyncio.to_thread(control)
                killed.append({"task_id": tid, "agent": agent})
            except Exception as exc:
                root_tail_failed |= cancellation is not None
                logger.warning(
                    "cancel %s: opaque cancel control invocation failed: %s",
                    tid, exc,
                )
            # Sequential batches retain workflow and ordinary outer owners.
            # A control return cannot substitute for their owned settlement.
            # Preserve the ordinary-only route's existing tracker semantics.
            if cancellation is None:
                org.sessions.clear(tid, agent)
        for tid, agent, pid in pids_without_control:
            try:
                os.kill(pid, signal.SIGTERM)
                killed.append({"task_id": tid, "agent": agent, "pid": pid})
            except ProcessLookupError:
                pass
            except OSError as exc:
                root_tail_failed |= cancellation is not None
                logger.warning(
                    "cancel %s: os.kill(%s, SIGTERM) failed: %s", tid, pid, exc,
                )
            if cancellation is None:
                org.sessions.clear(tid, agent)

        # Phase 3: publish terminal events for any live SSE tails. EventBus
        # recognises `task_failed` as terminal (see _TERMINAL_TYPES in
        # event_bus.py) and closes the stream on the observer side.
        for tid in to_cancel:
            await org.event_bus.publish(tid, {
                "type": "task_failed",
                "outcome": "cancelled",
                "task_id": tid,
            })

        # Phase 4: kill persistent jobs owned by any cancelled task. Fire-and-
        # forget so the route response isn't blocked on the 5s SIGTERM grace.
        for tid in to_cancel:
            # Sequential original owners drain their captured registrations and
            # pending admissions; the ordinary row-only backstop is inapplicable.
            if mixed_owners is None or tid not in set(cancellation.get('sequential_tasks', ())):
                _kill_jobs_for_terminating_task(org.orchestrator, tid)

        if org.orchestrator is not None:
            from runtime.orchestrator.run_step import (
                _await_terminal_task_worktree,
            )
            for tid in to_cancel:
                task = org.db.get_task(tid)
                if mixed_owners is None and not root_transitions and task is not None and task.parent_task_id is not None:
                    await _await_terminal_task_worktree(org.orchestrator, tid)

        # Preserve the response's ordered list of successful deliveries.
        for (tid, agent, _), future in workflow_stops:
            if await asyncio.shield(asyncio.wrap_future(future)):
                killed.append({"task_id": tid, "agent": agent})

        return {
            "ok": True,
            "task_id": task_id,
            "cancelled": to_cancel,
            "killed": killed,
        }
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        if mixed_owners is not None:
            await _await_worktree_cleanup(mixed_owners.seal, failed=root_tail_failed)
        elif root_transitions:
            await _await_root_worktree_batch(org.orchestrator, root_transitions, teardown_incomplete=root_tail_failed)


# ── Task attachment routes (THR-109) ─────────────────────────────────────────


def _task_attachment_store(org: object) -> TaskAttachmentStore:
    from runtime.orchestrator._paths import OrgPaths
    return TaskAttachmentStore(OrgPaths(org.root).task_attachments_dir)


class TaskAttachmentUploadResponse(BaseModel):
    storage_key: str
    display_name: str
    size_bytes: int
    content_type: str | None = None
    uploaded_by: str


@router.post("/tasks/attachments")
async def upload_task_attachment(
    slug: str,
    org: OrgDep,
    request: Request,
    file: UploadFile = File(...),
    agent: str = Query("founder"),
) -> dict:
    """Upload a file to the task-attachment private store.

    Returns a storage_key for reference on POST /tasks.
    Does NOT create a task_attachments DB row — that happens on task create.
    """
    from fastapi import UploadFile
    import mimetypes

    content = await file.read(MAX_TASK_ATTACHMENT_BYTES + 1)
    if len(content) > MAX_TASK_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "attachment_too_large",
                "max_bytes": MAX_TASK_ATTACHMENT_BYTES,
                "size_bytes": len(content),
            },
        )

    display_name = file.filename or "attachment"
    await admit_async(org.root, display_name, file.content_type, content)
    try:
        sanitize_display_name(display_name)
    except TaskAttachmentInvalidName:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_attachment_display_name"},
        )

    # Resolve content type from declared mime-type or file extension.
    content_type = file.content_type or mimetypes.guess_type(display_name)[0]
    if content_type and content_type not in _allowed_content_types_set():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "unsupported_attachment_type",
                "content_type": content_type,
            },
        )

    # Validate and resolve content type.
    resolved_type = resolve_content_type(display_name, content_type)

    import uuid
    storage_key = _sanitize_storage_key(display_name) + "-" + uuid.uuid4().hex[:12]

    store = _task_attachment_store(org)
    try:
        size_bytes = store.put(storage_key, content)
    except TaskAttachmentTooLarge as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "attachment_too_large", "detail": str(exc)},
        )

    # Audit: private-store upload.
    from runtime.infrastructure.audit_logger import AuditLogger
    AuditLogger(org.db).log_task_attachment_uploaded(
        storage_key=storage_key,
        display_name=display_name,
        size_bytes=size_bytes,
        content_type=resolved_type,
        agent=agent,
    )

    return {
        "storage_key": storage_key,
        "display_name": display_name,
        "size_bytes": size_bytes,
        "content_type": resolved_type,
        "uploaded_by": agent,
    }


@router.get("/tasks/{task_id}/attachments")
def list_task_attachments(
    slug: str, task_id: str, org: OrgDep,
) -> dict:
    """List attachments for a task (THR-109 seq25 org-scoped bearer read).

    Any authenticated caller in the same org may list attachments for an
    extant task. Returns the task's own attachments plus inherited
    ancestor attachments resolved via the parent_task_id chain (own +
    ancestors union, deterministic order).

    Cross-org access is denied by the existing org-scoped context.
    """
    task = org.db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_task"})

    attachments = org.db.resolve_ancestor_attachments(task_id)
    return {
        "task_id": task_id,
        "attachments": [
            {
                "storage_key": a.storage_key,
                "task_id": a.task_id,
                "ordinal": a.ordinal,
                "display_name": a.display_name,
                "size_bytes": a.size_bytes,
                "content_type": a.content_type,
                "uploaded_by": a.uploaded_by,
                "created_at": a.created_at,
            }
            for a in attachments
        ],
    }


@router.get("/tasks/{task_id}/attachments/{storage_key}")
def get_task_attachment(
    slug: str,
    task_id: str,
    storage_key: str,
    org: OrgStreamDep,
    request: Request,
):
    """Download a task attachment's bytes (THR-109 seq25 org-scoped bearer read).

    Any authenticated caller in the same org may download attachment bytes
    for an extant task. The attachment is resolved from the task's own
    attachments or inherited from ancestors via the parent_task_id chain.

    Cross-org access is denied by the existing org-scoped context.
    No requester task/session identity is accepted or required.
    """
    from fastapi.responses import StreamingResponse

    task = org.db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_task"})

    # Check own attachments first, then inherited.
    record = org.db.get_task_attachment(task_id, storage_key)
    if record is None:
        # Try inherited: resolve ancestor attachments and match by storage_key.
        inherited = org.db.resolve_ancestor_attachments(task_id)
        for att in inherited:
            if att.storage_key == storage_key and att.task_id != task_id:
                record = att
                break
    if record is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "task_attachment_not_found"},
        )

    store = _task_attachment_store(org)
    try:
        content = store.read(record.storage_key)
    except TaskAttachmentNotFound:
        raise HTTPException(
            status_code=404,
            detail={"code": "task_attachment_bytes_missing"},
        )

    media_type = record.content_type or "application/octet-stream"
    return StreamingResponse(
        iter([content]),
        media_type=media_type,
        headers={
            "Content-Disposition": attachment_content_disposition(record.display_name),
        },
    )


# ── Content-type allowlist (lazy init to avoid circular imports) ─────────────

_ALLOWED_CTS: frozenset[str] | None = None


def _allowed_content_types_set() -> frozenset[str]:
    global _ALLOWED_CTS
    if _ALLOWED_CTS is None:
        from runtime.infrastructure.task_attachment_store import \
            _ALLOWED_CONTENT_TYPES
        _ALLOWED_CTS = _ALLOWED_CONTENT_TYPES
    return _ALLOWED_CTS


def _sanitize_storage_key(display_name: str) -> str:
    """Generate a safe prefix for the storage_key from the display_name."""
    import re
    base = Path(display_name).stem[:50]
    base = re.sub(r'[^A-Za-z0-9._-]', '_', base)
    return base or "file"
