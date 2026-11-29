"""Runtime endpoints: info, registration, switching and operator disk sweep."""
from __future__ import annotations

from runtime.org_secrets.content import admit_attached

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from runtime.daemon import runtimes as reg
from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.org_state import _OrgBusyError
from runtime.daemon.state import DaemonState
from runtime.runtime import RuntimeDir

router = APIRouter(dependencies=[require_token()])


class RuntimePath(BaseModel):
    path: str


def _assert_can_swap(state: DaemonState) -> None:
    """Preflight ALL old orgs without fencing or closing any of them."""
    if state._runner_shutdown:
        raise HTTPException(status_code=409, detail={"code": "daemon_shutting_down"})
    if state._attachment_swap_failed or state._startup_held_orgs:
        raise HTTPException(status_code=409, detail={"code": "attachment_retiring"})
    try:
        state._assert_attachment_loads_idle()
        state._assert_attachment_readers_idle(tuple(state._all_orgs_snapshot().values()))
    except _OrgBusyError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc
    for org in state._all_orgs_snapshot().values():
        try:
            org._assert_runners_idle()
        except _OrgBusyError as exc:
            raise HTTPException(status_code=409, detail={"code": exc.code, "org": org.slug}) from exc
    for org in state._all_orgs_snapshot().values():
        try:
            in_flight = org.db.get_nonterminal_task_ids()
            if in_flight:
                raise _OrgBusyError("active_tasks_in_flight", task_ids=in_flight)
        except _OrgBusyError as exc:
            detail = {"code": exc.code, "org": org.slug}
            if exc.task_ids is not None:
                detail["task_ids"] = exc.task_ids
            raise HTTPException(status_code=409, detail=detail) from exc


def _swap(state: DaemonState, runtime: RuntimeDir) -> None:
    """Replace the runtime synchronously; route callers hold orgs_lock."""
    # Same-root registration also reconstructs OrgStates. Consult the OLD
    # instances before construction, then fence stale references via close.
    # No await separates the all-org admission decision from map replacement.
    _assert_can_swap(state)
    state._revoke_thread_releases()
    for org in state._all_orgs_snapshot().values():
        org._assert_thread_releases_idle()
    state._revoke_cleanup_diagnostics()
    # Synchronous callers cannot bypass the asynchronous drain barrier.
    for org in state._all_orgs_snapshot().values():
        try:
            org._assert_cleanup_diagnostics_idle()
        except _OrgBusyError as exc:
            raise HTTPException(status_code=409, detail={"code": exc.code, "org": org.slug}) from exc
    old_orgs = tuple(state._all_orgs_snapshot().values())
    owner = {"runtime": runtime, "old_orgs": old_orgs, "candidate": None}
    token = object()
    state._attachment_owners[token] = owner
    # From this first close onward an incomplete replacement has no runnable
    # old map and the route's finally must not reopen its read barrier.
    state._attachment_swap_failed = True
    try:
        state._begin_attachment_close(old_orgs)
        with state._org_map_lock:
            # Direct existing map readers must also lose retired originals;
            # their exact handles remain on the original close/swap owners.
            state.orgs.clear()
            state._startup_held_orgs.clear()
        state._close_attachments(old_orgs)
        new_state = DaemonState.from_runtime(runtime, state.settings,
                                             construction_owner=owner)
    except BaseException as primary:
        owner.setdefault("primary", primary)
        owner["old_closes"] = state._attachment_closes
        raise
    # Move the worker queue and lock instances into the new state so an
    # in-flight worker pool keeps consuming. Old orgs have no nonterminal tasks
    # or active native runners (checked above).
    new_state.queue = state.queue
    new_state.orgs_lock = state.orgs_lock
    state.runtime = new_state.runtime
    with state._org_map_lock:
        state.orgs = new_state.orgs
        state._startup_held_orgs = new_state._startup_held_orgs
        state._retiring_orgs.difference_update(id(org) for org in old_orgs)
    for org in state._all_orgs_snapshot().values():
        org._cleanup_diagnostic_unavailable = "runtime_attachment_unsupported"
    state.broken_orgs = new_state.broken_orgs
    state.profile_coordinator = new_state.profile_coordinator
    if state.profile_coordinator is not None:
        state.profile_coordinator._attachment_capture = state._capture_profile_orgs
        state.profile_coordinator._hold_startup = state._hold_startup_orgs
    # Close the old metrics store and adopt the new runtime's store so
    # persisted snapshots always target the ACTIVE runtime's metrics.db.
    if state.metrics_store is not None:
        try:
            state.metrics_store.close()
        except Exception:
            pass  # best-effort close (TestClient cross-thread access can
                  # raise sqlite3.ProgrammingError; connection is discarded)
    state.metrics_store = new_state.metrics_store
    # Reset the snapshot throttle so the freshly-active runtime snapshots
    # promptly on the next scheduler tick.
    state._last_metrics_snapshot_at = 0.0
    with state._org_map_lock:
        state._attachment_owners.pop(token)
        state._attachment_closes = new_state._attachment_closes
        state._attachment_swap_failed = False


async def _drain_before_swap(daemon: DaemonState) -> tuple:
    try:
        async with daemon.orgs_lock:
            captured = daemon._capture_attachments()
            daemon._revoke_thread_releases()
        # C can be active at the initial capture. Join outside org/native locks,
        # then run ALL ordinary busy/hold checks before any switch effects.
        await daemon._drain_thread_releases()
        async with daemon.orgs_lock:
            daemon._assert_attachments_unchanged(captured)
            _assert_can_swap(daemon)
            daemon._revoke_cleanup_diagnostics()
        await daemon._drain_cleanup_diagnostics()
    except _OrgBusyError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc
    return captured


def _renew_swap_preflight(daemon: DaemonState, captured: tuple) -> None:
    try:
        daemon._assert_attachments_unchanged(captured)
        for org in daemon._all_orgs_snapshot().values():
            org._assert_thread_releases_idle()
    except _OrgBusyError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc
    _assert_can_swap(daemon)
    try:
        daemon._begin_attachment_swap()
    except _OrgBusyError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc


@router.get("/runtime")
async def get_runtime(request: Request) -> dict:
    state: DaemonState = request.app.state.daemon
    return {"runtime": str(state.runtime.root) if state.runtime else None}


@router.post("/runtime")
async def register_runtime(body: RuntimePath, request: Request) -> dict:
    from runtime.daemon.app import ensure_workers_started

    daemon: DaemonState = request.app.state.daemon
    path = Path(body.path).expanduser()
    admit_attached(daemon, body.path, str(path))
    captured = await _drain_before_swap(daemon)
    async with daemon.orgs_lock:
        # Registration writes the active registry even for the same root.
        # Refuse before those effects, not just before publishing the new map.
        _renew_swap_preflight(daemon, captured)
        try:
            if not path.exists():
                path.mkdir(parents=True, exist_ok=True)
            runtime = RuntimeDir.init(path)
            reg.register(path)
            _swap(daemon, runtime)
        finally:
            daemon._finish_attachment_swap()
    ensure_workers_started(daemon)
    return {"runtime": str(path.resolve())}


@router.post("/runtime/use")
async def use_runtime(body: RuntimePath, request: Request) -> dict:
    from runtime.daemon.app import ensure_workers_started

    daemon: DaemonState = request.app.state.daemon
    path = Path(body.path).expanduser().resolve()
    admit_attached(daemon, body.path, str(path))
    captured = await _drain_before_swap(daemon)
    async with daemon.orgs_lock:
        _renew_swap_preflight(daemon, captured)
        try:
            runtime = RuntimeDir.load(path)
            reg.activate(path)
            _swap(daemon, runtime)
        finally:
            daemon._finish_attachment_swap()
    ensure_workers_started(daemon)
    return {"runtime": str(path)}


@router.post("/runtime/disk-sweep/manual-backlog", dependencies=[Depends(_require_human)],
             responses={409: {"description": "Run refused or suspended"},
                        503: {"description": "Run incomplete"}})
async def manual_backlog(request: Request) -> dict:
    """One operator run; await owned worker closure inside the serving daemon."""
    from runtime.daemon.disk_sweeper import run_manual_backlog
    result = await run_manual_backlog(request.app.state.daemon)
    outcome = result['report'].get('outcome')
    if outcome != 'complete':
        raise HTTPException(status_code=409 if outcome == 'suspended' else 503, detail=result)
    return result
