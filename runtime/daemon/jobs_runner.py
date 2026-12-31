"""Subprocess execution for script_requests (spec §6).

Owns one short-lived asyncio coroutine per run: spawn → pump stdout/stderr →
fan out events to in-memory subscribers via the `publish` callback → terminate.

Module-level state: a registry of in-flight `asyncio.subprocess.Process` objects
keyed by actual DB attachment and job ID, with original runner/producer/Process
attribution for Stop, task termination and daemon shutdown.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import shutil
import signal
import sys
import threading
from collections import OrderedDict
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Iterator

from runtime.org_secrets.matching import BLOCK_BYTES, StreamingMasker
from runtime.org_secrets.output import current_snapshot

from runtime.daemon.job_guardian import (
    GRACE_SECONDS, helper_argv, launch_observed, process_identity, timeout_observed, write_record,
)
from runtime.orchestrator.executors import _sanitize_child_env
from runtime.orchestrator.task_scratch import (
    activate_task_scratch,
    apply_task_scratch_environment,
    prepare_task_scratch,
    reset_task_scratch,
)

if TYPE_CHECKING:
    from runtime.orchestrator.orchestrator import Orchestrator


def migrate_filesystem_layout(org_root: Path | str) -> None:
    """Rename ``<org_root>/scripts/`` → ``<org_root>/jobs/`` and each ``SR-*``
    file to ``JOB-*``.

    Idempotent: a no-op if ``jobs/`` already exists OR if ``scripts/`` doesn't
    exist. Called once per org at daemon startup, before any runner uses the
    directory. Companion to the DB-side ``script_requests`` → ``jobs`` rename
    in ``Database._migrate_jobs_table_if_needed``: without this, every historic
    row's ``stdout_path``/``stderr_path`` (now pointing under ``jobs/``) would
    404.
    """
    org_root = Path(org_root)
    scripts_dir = org_root / "scripts"
    jobs_dir = org_root / "jobs"

    if jobs_dir.exists():
        return  # already migrated (or fresh install with the new layout)
    if not scripts_dir.exists():
        return  # nothing to migrate

    scripts_dir.rename(jobs_dir)
    for entry in jobs_dir.iterdir():
        if entry.name.startswith("SR-"):
            entry.rename(jobs_dir / ("JOB-" + entry.name[len("SR-"):]))


def migrate_artifacts_layout(org_root: Path | str) -> None:
    """Idempotent on-disk migration for the 2026-06-02 assets→artifacts +
    per-agent artifacts→output rename. Safe to re-run.

    - ``<org_root>/assets/`` → ``<org_root>/artifacts/``
    - ``<org_root>/workspaces/*/artifacts/`` → ``<org_root>/workspaces/*/output/``

    Skips when source absent or destination exists. Logs each action. Without
    this, an upgraded daemon starting against an un-migrated runtime would
    create an empty ``artifacts/`` dir beside the populated ``assets/``,
    stranding the old store from ``happyranch artifacts list/get``.
    """
    org_root = Path(org_root)
    logger = logging.getLogger("happyranch.daemon")
    old_shared = org_root / "assets"
    new_shared = org_root / "artifacts"
    if old_shared.is_dir() and not new_shared.exists():
        shutil.move(str(old_shared), str(new_shared))
        logger.info("migrated org-shared store: %s → %s", old_shared, new_shared)
    elif old_shared.is_dir() and new_shared.exists():
        logger.warning(
            "migrate_artifacts_layout: both %s and %s exist — skipping move. "
            "Resolve manually (merge contents or remove one) before restarting the daemon.",
            old_shared, new_shared,
        )
    workspaces = org_root / "workspaces"
    if workspaces.is_dir():
        for ws in workspaces.iterdir():
            if not ws.is_dir():
                continue
            old_per_agent = ws / "artifacts"
            new_per_agent = ws / "output"
            if old_per_agent.is_dir() and not new_per_agent.exists():
                shutil.move(str(old_per_agent), str(new_per_agent))
                logger.info("migrated per-agent dir: %s → %s", old_per_agent, new_per_agent)
            elif old_per_agent.is_dir() and new_per_agent.exists():
                logger.warning(
                    "migrate_artifacts_layout: both %s and %s exist — skipping move. "
                    "Resolve manually before restarting the daemon.",
                    old_per_agent, new_per_agent,
                )


@dataclass(eq=False)
class _JobRegistration:
    # Strong references: neither a slug nor a recycled integer id owns a child.
    db: object
    org_slug: str
    job_id: str
    task_id: str
    agent_id: str
    task: asyncio.Task
    owner: object
    owner_identity: tuple | None
    attempt: tuple | None = None
    process: asyncio.subprocess.Process | None = None
    original_group_session: tuple[int, int] | None = None
    cause: object | None = None
    observed: bool = False
    tail_failed: bool = False
    cap_event: asyncio.Event | None = None
    released: bool = False
    output_tasks: tuple[asyncio.Task, ...] = ()
    output_process: asyncio.subprocess.Process | None = None
    output_error: Exception | None = None
    org_fence_fd: int | None = None
    process_stderr_path: str = ''
    shutdown_term_at: float | None = None
    scope_unit: str | None = None
    cancel_owner: Any = None

    @property
    def key(self):
        return self.db, self.job_id


def _linux_session_empty(sid: int) -> bool:
    # Exhaust enumeration: an unrelated unreadable/malformed stat also refuses.
    for pid in Path("/proc").iterdir():
        if not pid.name.isdecimal():
            continue
        try:
            stat = (pid / "stat").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue  # This enumerated process vanished during the observation.
        identity, separator, tail = stat.rpartition(")")
        fields = tail.split()
        if (not separator or identity.split(" (", 1)[0] != pid.name
                or len(fields) < 50 or len(fields[0]) != 1):
            return False
        # /proc/pid/stat fields 3..6: state, ppid, pgrp, session.
        numbers = [int(value) for value in fields[1:]]
        parent, group, session = numbers[:3]
        if parent < 0 or group < 0 or session < 0:
            return False
        if session == sid:
            return False
    return True


def _darwin_session_empty(sid: int) -> bool:
    import ctypes

    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    listpids = libproc.proc_listpids
    listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
    listpids.restype = ctypes.c_int
    # libproc has no PROC_SESSION_ONLY selector. Enumerate ALL PIDs (1),
    # then use the native getsid query. Full buffer or any failure refuses;
    # no size/retry loop and no truncated enumeration can prove emptiness.
    pids = (ctypes.c_int * 65536)()
    ctypes.set_errno(0)
    size = listpids(1, 0, pids, ctypes.sizeof(pids))
    if (ctypes.get_errno() or size <= 0 or size >= ctypes.sizeof(pids)
            or size % ctypes.sizeof(ctypes.c_int)):
        return False
    observed = pids[:size // ctypes.sizeof(ctypes.c_int)]
    if (os.getpid() not in observed or any(pid < 0 for pid in observed)
            or observed.count(0) > 1):
        return False
    for pid in observed:
        # PROC_ALL_PIDS includes kernel_task (0); getsid(0) queries the caller.
        # Accept one kernel entry; duplicate zeros above are malformed.
        if pid == 0:
            continue
        try:
            if os.getsid(pid) == sid:
                return False
        except ProcessLookupError:
            continue
    return True


def confirm_job_processes_empty(registration: _JobRegistration) -> bool:
    """Single post-reap observation, outside root/DB ownership; errors refuse.

    Linux scopes require fresh, generation-bound whole-cgroup emptiness,
    including setsid/daemonize descendants. macOS and Linux without a healthy
    scope backend retain THR-359 OPTION A. start_new_session makes the launch
    PID the original PGID and SID. Never
    re-derive them from a possibly reused PID. Reuse can only add a matching
    group/session member and refuse fallback closure.
    """
    try:
        if (not registration.observed or registration.process is None
                or registration.process.returncode is None
                or registration.original_group_session is None):
            return False
        pgid, sid = registration.original_group_session
        if pgid <= 0 or sid != pgid:
            return False
        if registration.scope_unit is not None:
            from runtime.daemon.job_guardian import read_process_record
            from runtime.daemon.job_scope import job_scope_empty
            identity = read_process_record(Path(registration.process_stderr_path + '.process.json'), registration.job_id)
            if (sys.platform != 'linux' or identity['pid'] != pgid
                    or identity.get('scope', {}).get('unit') != registration.scope_unit):
                return False
            empty = job_scope_empty(identity)
        else:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                pass  # ESRCH is the ONLY affirmative group-empty outcome.
            else:
                return False
            empty = (_linux_session_empty(sid) if sys.platform == "linux" else
                     _darwin_session_empty(sid) if sys.platform == "darwin" else False)
        if empty and registration.org_fence_fd is not None:
            # Only this POSITIVE scope (or fallback original-session) closure releases the
            # parent's inherited-description holder. Process return alone cannot.
            os.close(registration.org_fence_fd)
            registration.org_fence_fd = None
        return empty
    except Exception:
        return False
    return False


@dataclass(eq=False)
class _JobCause:
    registration: _JobRegistration
    process: asyncio.subprocess.Process
    reason: str
    attempt: tuple | None = None
    external: bool = False


_INFLIGHT: dict[tuple, _JobRegistration] = {}
_RUNNER_TASKS: dict[tuple, _JobRegistration] = {}
# Only short registry mutations hold this mutex. A per-job reservation fences
# installation without making the loop wait for native proof/history/SQLite.
_REGISTRATION_LOCK = threading.RLock()
_RETAINED_SETTLEMENTS: set[tuple] = set()
_KILL_REASON_OVERRIDE: dict[tuple, _JobCause] = {}


@contextmanager
def _retained_job_registration_slot(db: Any, job_id: str) -> Iterator[bool]:
    key = db, job_id
    with _REGISTRATION_LOCK:
        admitted = key not in _RUNNER_TASKS and key not in _RETAINED_SETTLEMENTS
        if admitted:
            _RETAINED_SETTLEMENTS.add(key)
    try:
        yield admitted
    finally:
        if admitted:
            with _REGISTRATION_LOCK:
                _RETAINED_SETTLEMENTS.remove(key)


def _owner_identity(owner):
    s = owner.state
    return (s.org_slug, s.kind, s.source_id, s.occurrence_id, s.agent_id,
            s.task_id, s.session_id, s.preparation_id)


def _attempt_identity(owner):
    if not owner.state.attempts:
        return None
    a = owner.state.attempts[-1]
    return a.attempt_id, a.ordinal, a.boundary


def _require_job_attachment(db, org_slug):
    # Reuse the daemon's actual resolver, never a same-slug/path row join.
    # Standalone absent-layout callers have no resolver; production installs it.
    if _ORCH_RESOLVER is not None:
        current = _ORCH_RESOLVER(org_slug)
        if current is None or current._db is not db:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove('job_registration_unavailable')


def _validate_registration_identity(registration, *, running_task=False, current_task=None):
    from runtime.orchestrator.producer_move import owner_for
    from runtime.orchestrator.team_move import DeferredTeamMove
    r = registration
    _require_job_attachment(r.db, r.org_slug)
    if (_RUNNER_TASKS.get(r.key) is not r or r.released or r.task.done()
            or running_task and (current_task if current_task is not None else asyncio.current_task()) is not r.task):
        raise DeferredTeamMove('job_registration_unavailable')
    admission = owner_for(r.db)
    if r.owner is None:
        if admission is not None:
            raise DeferredTeamMove('job_registration_unavailable')
    else:
        o = r.owner
        if (admission is not o.admission or admission.db is not r.db
                or admission.move.store.org_slug != r.org_slug
                or _owner_identity(o) != r.owner_identity
                or admission.live.get(('job', r.job_id)) is not o or not o.owner_live
                or _attempt_identity(o) != r.attempt):
            raise DeferredTeamMove('job_registration_unavailable')
    record = r.db.get_job(r.job_id)
    if record is None or (record.task_id, record.agent_name) != (r.task_id, r.agent_id):
        raise DeferredTeamMove('job_registration_unavailable')
    return r


def _validate_registration(registration, *, running_task=False, current_task=None):
    """Exhaustive durable validation at ownership/lifecycle boundaries."""
    from runtime.orchestrator.team_move import DeferredTeamMove
    r = _validate_registration_identity(registration, running_task=running_task, current_task=current_task)
    if r.owner is not None:
        with r.db._lock:
            states = r.owner.admission.history_uncommitted()
            if states.get(('job', r.job_id, r.owner.state.occurrence_id)) != r.owner.state:
                raise DeferredTeamMove('team_move_producer_evidence_changed')
    return r


def _validate_output_registration(registration):
    """Fresh native identity, not cached history clearance or process liveness.

    Only the two actual owned pumps may publish. A reaped Process may still
    have buffered output; its registration remains in-flight until pumps join.
    """
    from runtime.orchestrator.team_move import DeferredTeamMove
    r = _validate_registration_identity(registration)
    if (r.output_process is None or r.process is not r.output_process
            or _INFLIGHT.get(r.key) is not r
            or asyncio.current_task() not in r.output_tasks):
        raise DeferredTeamMove('job_registration_unavailable')
    return r


def _capture_registration(db, job_id, owner, *, current_task=None):
    from runtime.orchestrator.team_move import DeferredTeamMove
    r = _RUNNER_TASKS.get((db, job_id))
    if r is None or r.owner is not owner:
        raise DeferredTeamMove('job_registration_unavailable')
    return _validate_registration(r, running_task=True, current_task=current_task)


def _signal_registered_job(r, reason, sig=signal.SIGTERM):
    """No await between exact ownership/cause comparison and signal issuance."""
    if r.released or _RUNNER_TASKS.get(r.key) is not r:
        return False
    _validate_registration(r)
    proc = r.process
    if proc is None or _INFLIGHT.get(r.key) is not r or proc.returncode is not None:
        return False
    # A guardian can exhaust before this daemon's next event-loop turn.
    if r.cause is None and timeout_observed(str(r.process_stderr_path)):
        r.cause = _JobCause(r, proc, 'timeout', r.attempt)
    # The pump may already have detected its cap before its watcher runs.
    if r.cause is None and r.cap_event is not None and r.cap_event.is_set():
        r.cause = _JobCause(r, proc, 'output_cap', r.attempt)
    provisional = None
    if r.cause is None:
        provisional = _JobCause(r, proc, reason, r.attempt, external=True)
        r.cause = provisional
        _KILL_REASON_OVERRIDE[r.key] = provisional
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        if provisional is not None and r.cause is provisional:
            r.cause = None
            if _KILL_REASON_OVERRIDE.get(r.key) is provisional:
                del _KILL_REASON_OVERRIDE[r.key]
        return False
    except BaseException:
        if provisional is not None and r.cause is provisional:
            r.cause = None
            if _KILL_REASON_OVERRIDE.get(r.key) is provisional:
                del _KILL_REASON_OVERRIDE[r.key]
        raise
    return True


def _release_registration(r):
    from runtime.orchestrator.team_move import DeferredTeamMove
    _validate_registration(r, running_task=True)
    if r.tail_failed or any(not pump.done() for pump in r.output_tasks):
        raise DeferredTeamMove('job_output_tail_unfinished')
    r.released = True
    if _INFLIGHT.get(r.key) is r:
        del _INFLIGHT[r.key]
    cause = _KILL_REASON_OVERRIDE.get(r.key)
    if (cause is not None and cause is r.cause and cause.registration is r
            and cause.process is r.process and cause.attempt == r.attempt):
        del _KILL_REASON_OVERRIDE[r.key]


_HEAD_CAP_BYTES = 65536  # spec §3.1, §6.2

# ---------------------------------------------------------------------------
# Job-terminal → resume-blocked-task bridge
# ---------------------------------------------------------------------------
# ``fire_resume_check_for_job`` is called from ``_run_and_persist`` (and from
# ``reject_job_from_notification``) after the terminal status has been
# committed to the DB.  Both call sites run on the daemon's main asyncio event
# loop, so the call is direct (no ``run_coroutine_threadsafe`` needed).
#
# The module-level ``attach_jobs_resume_main_loop`` wiring function is kept
# symmetric with ``Orchestrator.attach_thread_queue`` — a future caller that
# runs on a worker thread would use ``_RESUME_MAIN_LOOP`` to bridge across.
# The resolver also checks that job registrations still own the actual current
# DB attachment. It grants no ownership from matching slugs or rows.
# ---------------------------------------------------------------------------

_RESUME_MAIN_LOOP: asyncio.AbstractEventLoop | None = None
_ORCH_RESOLVER: "Callable[[str], Orchestrator | None] | None" = None
_JOBS_SHUTTING_DOWN = False


def attach_jobs_resume_main_loop(
    loop: asyncio.AbstractEventLoop,
    orch_resolver: "Callable[[str], Orchestrator | None]",
) -> None:
    """Bind the daemon's main loop + an org-slug → Orchestrator resolver.

    Called once from ``app.py``'s lifespan startup after orchestrators are
    wired up.  Mirrors ``_attach_thread_queue_wiring`` / ``attach_thread_queue``
    in decoupling the runner from the daemon state.
    """
    global _RESUME_MAIN_LOOP, _ORCH_RESOLVER, _JOBS_SHUTTING_DOWN
    _JOBS_SHUTTING_DOWN = False
    _RESUME_MAIN_LOOP = loop
    _ORCH_RESOLVER = orch_resolver


def fire_resume_check_for_job(org: "object", job_id: str) -> None:
    """Check whether any task blocked on *job_id* can now be resumed.

    Calls ``_maybe_resume_blocked_task`` for every BLOCKED_ON_JOB task whose
    ``blocked_on_job_ids`` list contains *job_id*.

    Called synchronously from ``_run_and_persist`` and
    ``reject_job_from_notification`` after the terminal DB commit, both of
    which run on the daemon's main asyncio event loop.

    Safe to call even when no orchestrator is attached (e.g., in tests that
    don't wire a full daemon); silently no-ops in that case.
    """
    if _JOBS_SHUTTING_DOWN:
        return  # Startup recovery owns these waiters after this daemon stops.
    orch = getattr(org, "orchestrator", None)
    if orch is None:
        return
    db = getattr(orch, "_db", None)
    if db is None:
        return
    from runtime.orchestrator.run_step import _maybe_resume_blocked_task
    from runtime.workflows.sequential_jobs import job_terminal
    job_terminal(org, job_id)

    # Quotes around job_id are intentional: suffix-anchored so JOB-1 doesn't match JOB-12.
    # Phase 3: only in_progress(blocked_on_job) tasks are parked on jobs.
    # The boot-time migration flips any legacy blocked(blocked_on_job) rows
    # before request handling, so this scanner never sees them at runtime.
    with db._lock:
        rows = db._conn.execute(
            "SELECT id FROM tasks "
            "WHERE status = 'in_progress' "
            "AND block_kind = 'blocked_on_job' "
            "AND blocked_on_job_ids LIKE ?",
            (f'%"{job_id}"%',),
        ).fetchall()
    for row in rows:
        from runtime.orchestrator.team_move import DeferredTeamMove
        try:
            _maybe_resume_blocked_task(orch, row['id'], trigger='job_terminal', triggering_job_id=job_id)
        except DeferredTeamMove:
            # C1 revalidates and redelivers the actual task; do not manufacture
            # another terminal callback or turn a committed job into failure.
            orch._team_moves.defer_task(row['id'], {'trigger': 'job_terminal', 'triggering_job_id': job_id})


def retry_terminal_job_waiter(org: Any, task_id: str, raw: str | None) -> None:
    """Quiet native rediscovery, sharing the ordinary resume predicate/wake.

    This producer alone coalesces its retries. Existing terminal notifications
    and the ordinary predicate retain their original publication semantics.
    """
    from runtime.daemon.job_recovery import waiter_job_ids
    from runtime.orchestrator.run_step import _maybe_resume_blocked_task
    from runtime.orchestrator.producer_move import owner_for

    if _JOBS_SHUTTING_DOWN:
        return
    db, orch = org.db, org.orchestrator
    _require_job_attachment(db, org.slug)
    ids = waiter_job_ids(raw)
    if ids is None or any(db.get_job_status(jid) not in {'completed', 'failed', 'rejected'} for jid in ids):
        return
    store = getattr(db, '_task_pause_store', None)
    if store is None or orch is None or orch._db is not db:
        return
    with db._lock:
        task = db.get_task(task_id)
        if (task is None or task.status.value != 'in_progress' or task.cancelled_at is not None
                or task.block_kind is None or task.block_kind.value != 'blocked_on_job' or task.blocked_on_job_ids != raw):
            return
        root = store.root_uncommitted(task_id)
        control = store.row_uncommitted(root['id'])
        if control and control['held'] and root['status'] not in {'completed', 'failed', 'cancelled', 'superseded'}:
            return
        if control and any(e['task_id'] == task_id and e['owner'] != 'job'
                           and e['phase'] in {'retry_deferred', 'recovery_deferred'}
                           for e in control['journal']['entries']):
            return  # Existing deferred owners remain owned by Pause/retry.
        admission = owner_for(db)
        if admission is not None:
            admission.check_uncommitted(agents=(task.assigned_agent,), teams=(task.team,))
    from runtime.workflows.recovery import classify_task
    ownership = classify_task(db, task_id, org_slug=org.slug)
    if ownership.kind in ('seq_visit', 'seq_source_wait_set'):
        # Both owners reserve their own publication. Never nest reservations.
        _maybe_resume_blocked_task(orch, task_id, trigger='startup_recovery', triggering_job_id=None)
        return
    if ownership.kind != 'legacy':
        return
    queue = orch._queue
    if queue is not None and not _JOBS_SHUTTING_DOWN:
        # No DB/root/queue lock while the native publisher waits for loop put.
        queue.enqueue_if_absent(org.slug, task_id, publisher=lambda: _maybe_resume_blocked_task(
            orch, task_id, trigger='startup_recovery', triggering_job_id=None))


def _registration_record(job_id: str, db: Any, org_slug: str, move_owner: Any) -> Any:
    from runtime.orchestrator.producer_move import owner_for
    from runtime.orchestrator.team_move import DeferredTeamMove
    record = db.get_job(job_id)
    admission = owner_for(db)
    if record is None or (admission is None) != (move_owner is None):
        raise DeferredTeamMove('job_registration_unavailable')
    identity = None if move_owner is None else _owner_identity(move_owner)
    if identity is not None and identity[:6] != (
            org_slug, 'job', job_id, job_id, record.agent_name, record.task_id):
        raise DeferredTeamMove('job_registration_unavailable')
    return record


def _install_runner_task(job_id: str, task: asyncio.Task, *, db: Any, org_slug: str,
                         move_owner: Any, record: Any) -> _JobRegistration:
    """Loop-owned registry/callback installation; never reads the database."""
    from runtime.orchestrator.team_move import DeferredTeamMove
    if not _REGISTRATION_LOCK.acquire(blocking=False):
        raise DeferredTeamMove('job_registration_unavailable')
    try:
        key = db, job_id
        if key in _RUNNER_TASKS or key in _RETAINED_SETTLEMENTS:
            raise DeferredTeamMove('job_registration_unavailable')
        r = _JobRegistration(db, org_slug, job_id, record.task_id, record.agent_name,
            task, move_owner, None if move_owner is None else _owner_identity(move_owner),
            attempt=None if move_owner is None else _attempt_identity(move_owner))
        _RUNNER_TASKS[key] = r
        def finished(done):
            error = None if done.cancelled() else done.exception()
            # Failed/ambiguous persistence keeps the actual uncertain registration.
            if r.released and done is r.task and _RUNNER_TASKS.get(key) is r:
                with _REGISTRATION_LOCK:
                    if _RUNNER_TASKS.get(key) is not r:
                        return
                    owner = r.cancel_owner
                    if owner is None:
                        del _RUNNER_TASKS[key]
                    else:
                        # The callback itself witnesses completion. Preserve that
                        # exact handoff if the off-loop wake is lost.
                        pending = getattr(db, '_cancelled_job_retirements', None)
                        if pending is None:
                            pending = db._cancelled_job_retirements = OrderedDict()
                        pending[r] = owner
                if owner is not None:
                    # A captured job can supply the final cancellation proof.
                    # Keep it registered until the off-loop observer owns the DB.
                    from runtime.workflows.sequential_jobs import retire_cancelled_job
                    retire_cancelled_job(owner, r)
                if error is not None:
                    logging.getLogger(__name__).error('Released job postcommit tail failed: %r', error)
            elif _RUNNER_TASKS.get(key) is r:
                logging.getLogger(__name__).error(
                    'job_liveness_unknown: retaining original job owner %s/%s after unfinished tail: %r',
                    r.org_slug, r.job_id, error)
        task.add_done_callback(finished)
        return r
    finally:
        _REGISTRATION_LOCK.release()


def register_runner_task(job_id: str, task: asyncio.Task, *, db, org_slug, move_owner=None):
    """Synchronous callers install before their next yield."""
    r = None
    try:
        record = _registration_record(job_id, db, org_slug, move_owner)
        r = _install_runner_task(job_id, task, db=db, org_slug=org_slug,
            move_owner=move_owner, record=record)
        _validate_registration(r)
        return r
    except BaseException:
        task.cancel()
        if r is not None and _RUNNER_TASKS.get(r.key) is r:
            del _RUNNER_TASKS[r.key]
        raise


async def start_registered_job(job_id: str, operation: Callable[[Any], Awaitable[Any]], *,
                               db: Any, org_slug: str, move_owner: Any = None) -> _JobRegistration:
    """Native validation completes before the loop-owned job may launch."""
    from runtime.infrastructure.async_work import joined_thread
    record = await joined_thread(_registration_record, job_id, db, org_slug, move_owner)
    ready = asyncio.Event()
    async def gated_run() -> Any:
        await ready.wait()
        return await operation(move_owner)
    task = asyncio.create_task(gated_run())
    r = None
    try:
        r = _install_runner_task(job_id, task, db=db, org_slug=org_slug,
            move_owner=move_owner, record=record)
        if move_owner is not None:
            move_owner.detached = True  # refusal retains the original uncertain owner
        await joined_thread(_validate_registration, r)
        ready.set()
        return r
    except BaseException:
        # The gate was never opened. No unregistered launch can escape even
        # when cancellation lands while native registration validation retires.
        task.cancel()
        if r is not None and _RUNNER_TASKS.get(r.key) is r:
            del _RUNNER_TASKS[r.key]
        await asyncio.gather(task, return_exceptions=True)
        raise


def _interpreter_binary(interpreter: str) -> str | None:
    return shutil.which(interpreter)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class JobRunResult:
    status: str           # "completed" | "failed"
    exit_code: int | None
    duration_ms: int | None
    stdout_head: str | None
    stderr_head: str | None
    stdout_bytes: int
    stderr_bytes: int
    truncated_stdout: bool
    truncated_stderr: bool
    reason: str | None = None   # populated only when status == "failed"


_READ_CHUNK_BYTES = 8192


async def _pump_stream(
    stream: asyncio.StreamReader,
    label: str,
    out_path: str,
    publish: Callable[[dict], Awaitable[None] | None],
    head_buf: list[bytes],
    head_capped: list[bool],
    byte_counter: list[int],
    max_bytes: int | None = None,
    cap_event: asyncio.Event | None = None,
) -> None:
    """Mask before append/head/events; source bytes retain their cap semantics.

    Reads in chunks (not by line) so the byte counter advances regardless of
    whether the source process emits newlines — a server writing a 200 KB
    progress bar without flushing newlines must still trip the output cap.
    Line events split on `\\n` or bounded UTF-8 fragments; EOF/cap/cancel flushes
    a sanitized trailing partial line and the masker's raw boundary carry.

    Each original chunk is counted before the cap check. When
    ``max_bytes`` and ``cap_event`` are supplied, this stream's counter is
    ``>= max_bytes``, and the shared event is not already set, set the event
    and stop reading after saving that masked window and flushing carry.
    The ``run_job`` cap watcher closes the read transports and
    SIGKILLs the process group. This detecting branch does not establish a
    strict file-size or total overshoot bound for both streams sharing the event.
    """
    line_buf = bytearray()
    root = Path(out_path).parent.parent
    masker = StreamingMasker(await asyncio.to_thread(current_snapshot, root))
    cancelled: asyncio.CancelledError | None = None
    with open(out_path, "ab", buffering=0) as f:
        async def emit(line: bytes) -> None:
            nonlocal cancelled
            try:
                await _emit_line(line, label, publish)
            except asyncio.CancelledError as exc:
                # File/head already own these bytes. Do not retry a possibly
                # delivered event; finish this iterator and EOF before exit.
                cancelled = exc

        async def save(chunk: bytes, *, projections: bool = True) -> None:
            f.write(chunk)
            if not projections:
                return
            if not head_capped[0]:
                head_so_far = sum(len(b) for b in head_buf)
                room = _HEAD_CAP_BYTES - head_so_far
                if len(chunk) <= room:
                    head_buf.append(chunk)
                else:
                    if room > 0:
                        head_buf.append(chunk[:room])
                    head_capped[0] = True
            # Split chunk on newlines to keep emitting line events for normal
            # well-behaved streams. Carry any partial trailing line forward.
            line_buf.extend(chunk)
            while True:
                nl = line_buf.find(b"\n")
                if 0 <= nl < BLOCK_BYTES:
                    end = nl + 1
                elif len(line_buf) >= BLOCK_BYTES:
                    end = BLOCK_BYTES
                    # Complete UTF-8 source characters remain intact across
                    # bounded newline-free event fragments (binary still uses
                    # the existing replacement decoding at publication).
                    while (end > BLOCK_BYTES - 3 and end < len(line_buf)
                           and line_buf[end] & 0xc0 == 0x80):
                        end -= 1
                else:
                    break
                line = bytes(line_buf[:end])
                del line_buf[:end]
                await emit(line)

        pending_output = iter(())
        try:
            while True:
                chunk = await stream.read(_READ_CHUNK_BYTES)
                if not chunk:
                    return
                # Source-byte accounting/cause precedes redacted expansion.
                byte_counter[0] += len(chunk)
                capped = (max_bytes is not None and cap_event is not None
                          and byte_counter[0] >= max_bytes and not cap_event.is_set())
                if capped:
                    cap_event.set()
                # Keep this one read chunk and its exact refresh in custody.
                # Cancelling the shield must not discard the worker's result
                # (including unavailable closure) or start a second refresh.
                refresh = asyncio.create_task(asyncio.to_thread(current_snapshot, root))
                while True:
                    try:
                        snapshot = await asyncio.shield(refresh)
                        break
                    except asyncio.CancelledError as exc:
                        cancelled = exc
                        if refresh.done():
                            snapshot = refresh.result()
                            break
                pending_output = masker.feed(chunk, snapshot)
                for safe in pending_output:
                    await save(safe, projections=not capped)
                if capped or cancelled is not None:
                    return
        finally:
            # EOF, cap and cancellation never spill unmasked carry. Publication
            # remains awaited in this owned pump, with no detached write queue.
            # A sink await may suspend feed before it commits its raw carry.
            # Drain that same iterator before starting EOF reconciliation.
            for safe in pending_output:
                await save(safe)
            for safe in masker.feed(b'', eof=True):
                await save(safe)
            if line_buf:
                await emit(bytes(line_buf))
                line_buf.clear()
            if cancelled is not None:
                raise cancelled


async def _emit_line(line: bytes, label: str, publish: Callable[[dict], Awaitable[None] | None]) -> None:
    try:
        text = line.decode("utf-8", errors="replace").rstrip("\n")
    except Exception:
        text = "<binary>"
    # Existing standalone callbacks may be synchronous. Production awaits its
    # owned publication directly: no per-line Task or intermediate queue.
    pending = publish({"kind": "line", "stream": label, "line": text, "ts": _now_iso()})
    if inspect.isawaitable(pending):
        await pending


async def run_job(
    *,
    job_id: str | None = None,
    script_text: str,
    interpreter: str,
    cwd: str,
    stdout_path: str,
    stderr_path: str,
    max_runtime_seconds: int | None,
    publish: Callable[[dict], Awaitable[None] | None],
    max_output_bytes: int | None = None,
    task_id: str | None = None,
    workspace_root: str | None = None,
    move_owner=None,
    registration=None,
    attachment=None,
) -> JobRunResult:
    """Spawn the script, pump streams, return JobRunResult.

    `publish` carries output only. The original route owner commits terminal
    composition before publishing its durable terminal hint.
    Every named production job requires its actual registration.

    `max_runtime_seconds=None` remains unbounded. Healthy Linux launches use
    an independent scope guardian even without a deadline; other launches keep
    the direct unbounded path. Positive budgets use an independent guardian,
    including after daemon loss, with
    SIGTERM then whole-group SIGKILL after five seconds. Its durable timeout
    marker and the daemon's fallback wait report the same ``"timeout"`` reason.
    External Stop/shutdown retains the daemon's escalation grace. Missing
    guardian launch record or post-publication pipe acknowledgement is
    ``spawn_failed``, never script completion.

    `max_output_bytes=None` means unbounded per stream. Positive int means
    either stream exceeding the threshold triggers an immediate SIGKILL of
    the process group; result is ``status="failed", reason="output_cap"``.
    The first established real local or successfully signalled external cause
    wins for this execution. A later Stop cannot rewrite timeout/output_cap.
    """
    from runtime.infrastructure.async_work import joined_thread
    current_task = asyncio.current_task()
    async def admission_work(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        with (attachment._runner_lifetime() if attachment is not None else nullcontext(True)) as admitted:
            if not admitted:
                from runtime.orchestrator.team_move import DeferredTeamMove
                raise DeferredTeamMove('job_registration_unavailable')
            return await joined_thread(operation, *args, **kwargs)
    if job_id is not None:
        if registration is None or (registration.job_id, registration.task_id, registration.owner) != (job_id, task_id, move_owner):
            raise ValueError('job_registration_unavailable')
        await admission_work(_validate_registration, registration,
            running_task=True, current_task=current_task)
    binary = _interpreter_binary(interpreter)
    if binary is None:
        raise FileNotFoundError(f"interpreter unavailable: {interpreter}")

    started = datetime.now(timezone.utc)
    scratch_token = None
    admission_read = None
    admission_write = None
    scope_unit = None
    from runtime.orchestrator.producer_move import producer_preparation_effects
    if task_id is not None and workspace_root is not None:
        with producer_preparation_effects(move_owner):
            scratch = prepare_task_scratch(
                workspace=Path(workspace_root), task_id=task_id,
                producer_kind="job", producer_id=job_id or "anonymous",
            )
            scratch_token = activate_task_scratch(scratch)
    try:
        with producer_preparation_effects(move_owner):
            child_env = _sanitize_child_env(dict(os.environ))
            if scratch_token is not None:
                # A daemon launched by an agent inherits that parent session's
                # containment markers. This job owns a new, task-bound contract;
                # discard only superseded markers before shared validation.
                # TMPDIR/TMP/TEMP retain unexpected-steering refusal.
                child_env.pop("HAPPYRANCH_TASK_TMP_ROOT", None)
                child_env.pop("HAPPYRANCH_TASK_SCRATCH_MANIFEST", None)
            child_env = apply_task_scratch_environment(child_env)
        if move_owner is not None:
            def admit_launch() -> None:
                move_owner.executor = interpreter
                move_owner.before_fifo()
                move_owner.commit()
                if registration is not None:
                    registration.attempt = _attempt_identity(move_owner)
                    _validate_registration(registration, running_task=True, current_task=current_task)
            await admission_work(admit_launch)
        inherited = ()
        if registration is not None:
            from runtime.infrastructure.org_access_fence import OrgAccessHeld
            fence = getattr(registration.db, '_org_access_fence', None)
            if fence is None:
                raise OrgAccessHeld('org_access_original_owner_unknown')
            fence.assert_held()
            registration.org_fence_fd = os.dup(fence.fd)
            inherited = (registration.org_fence_fd,)
        if sys.platform == 'linux':
            from runtime.daemon.job_scope import prepare_job_scope
            scope_unit = await joined_thread(prepare_job_scope, stderr_path, job_id or 'anonymous')
        if registration is not None:
            registration.scope_unit = scope_unit
        command = [binary, '-']
        guarded = max_runtime_seconds is not None or scope_unit is not None
        if guarded:
            admission_fd, admission_write = os.pipe()
            admission_read = os.fdopen(admission_fd, 'rb', buffering=0)
            os.set_blocking(admission_fd, False)
            command = [*helper_argv(),
                       *(['--seconds', str(max_runtime_seconds)] if max_runtime_seconds is not None else []),
                       *(['--scope-unit', scope_unit] if scope_unit is not None else []),
                       '--stderr-path', stderr_path, '--job-id', job_id or 'anonymous',
                       '--admission-fd', str(admission_write),
                       *(['--fence-fd', str(inherited[0])] if inherited else []),
                       *command]
        if scope_unit is not None:
            from runtime.platform.linux_systemd import LinuxSystemdBackend
            command = LinuxSystemdBackend().scope_argv(scope_unit, 'happyranch.slice', tuple(command), quiet=True)
        if registration is not None:
            registration.process_stderr_path = stderr_path
        proc = await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            env=child_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            pass_fds=(*inherited, admission_write) if admission_write is not None else inherited,
        )
    except BaseException:
        if admission_read is not None:
            admission_read.close()
        raise
    finally:
        if admission_write is not None:
            os.close(admission_write)
        if scratch_token is not None:
            reset_task_scratch(scratch_token)
    if registration is not None:
        # Capture the exact Process before any further fallible native accounting.
        registration.process = proc
        registration.original_group_session = (proc.pid, proc.pid)
        _validate_registration(registration, running_task=True)
        _INFLIGHT[registration.key] = registration
    if not guarded:
        # Keep the direct/unbounded launch; only add read-only identity evidence.
        try:
            write_record(Path(stderr_path + '.process.json'),
                         process_identity(proc.pid) | {'job_id': job_id or 'anonymous'})
        except (OSError, ValueError):
            logging.getLogger(__name__).warning('job process identity unavailable: %s', job_id)
    if move_owner is not None:
        move_owner.on_started()

    proc.stdin.write(script_text.encode("utf-8"))
    proc.stdin.close()
    if registration is not None and _JOBS_SHUTTING_DOWN:
        # A spawn already awaiting its Process at the early fence still owns
        # its original registration; signal it as soon as it binds.
        _term_for_shutdown(registration)

    stdout_head: list[bytes] = []
    stderr_head: list[bytes] = []
    stdout_capped: list[bool] = [False]
    stderr_capped: list[bool] = [False]
    stdout_bytes = [0]
    stderr_bytes = [0]

    # Shared cap event — set by EITHER pump when its per-stream byte counter
    # crosses max_output_bytes. The watcher coroutine awaits it and SIGKILLs.
    cap_event = asyncio.Event()
    if registration is not None:
        registration.cap_event = cap_event

    def signal_child(sig):
        if registration is None:
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        else:
            _signal_registered_job(registration, 'timeout' if sig == signal.SIGTERM else 'output_cap', sig)

    pump_out = asyncio.create_task(_pump_stream(
        proc.stdout, "stdout", stdout_path, publish, stdout_head, stdout_capped, stdout_bytes,
        max_bytes=max_output_bytes, cap_event=cap_event,
    ))
    pump_err = asyncio.create_task(_pump_stream(
        proc.stderr, "stderr", stderr_path, publish, stderr_head, stderr_capped, stderr_bytes,
        max_bytes=max_output_bytes, cap_event=cap_event,
    ))

    pumps = (pump_out, pump_err)
    if registration is not None:
        registration.output_tasks = pumps
        registration.output_process = proc

    async def _watch_cap() -> None:
        await cap_event.wait()
        if registration is not None and registration.cause is None:
            cause = 'timeout' if timeout_observed(stderr_path) else 'output_cap'
            registration.cause = _JobCause(registration, proc, cause, registration.attempt)
        # Close the stdout/stderr read transports BEFORE SIGKILL. Two reasons:
        # 1. The writer gets SIGPIPE on its next write — stops pumping data
        #    into the pipe between our cap-detection and SIGKILL. Without
        #    this, on macOS the writer can flush its full payload (e.g. a
        #    200 KB single `write()`) through us during the kill race.
        # 2. asyncio's `proc.wait()` only resolves once the SubprocessTransport
        #    has torn down — which requires the pipe transports to close. If
        #    we leave bytes unread in stdout, the pipe stays open and
        #    `proc.wait()` hangs forever, even after the child is reaped.
        for fd in (1, 2):  # stdout, stderr
            try:
                # touches asyncio internal: proc._transport is BaseSubprocessTransport;
                # get_pipe_transport(fd) is documented but Process._transport isn't.
                t = proc._transport.get_pipe_transport(fd)
                if t is not None:
                    t.close()
            except Exception:
                pass
        try:
            signal_child(signal.SIGKILL)
        except ProcessLookupError:
            pass

    watcher = asyncio.create_task(_watch_cap())

    reason: str | None = None
    async def wait_and_cleanup() -> None:
        if scope_unit is not None:
            from runtime.daemon.job_scope import cleanup_job_scope
            # asyncio Process.wait can wait for pipe EOF after leader reap.
            # Escapes can retain those pipes, so close the scope on native exit
            # before joining pumps, including Stop/timeout/output-cap paths.
            while proc.returncode is None:
                await asyncio.sleep(.05)
            await joined_thread(cleanup_job_scope, stderr_path, job_id or 'anonymous', scope_unit, proc.pid)
        await proc.wait()

    try:
        if max_runtime_seconds is None:
            await wait_and_cleanup()
        else:
            # Guardian owns the original budget independently. This fallback
            # only bounds failed supervision and uses the SAME timeout reason.
            await asyncio.wait_for(wait_and_cleanup(), timeout=max_runtime_seconds + GRACE_SECONDS + 2)
        # Child exit does not end owned buffered output. Await the actual
        # pumps/publications; a fixed drain deadline would cut off a verbose
        # but legitimate tail. Shutdown/cancellation still reconciles below.
        pump_results = await asyncio.gather(pump_out, pump_err, return_exceptions=True)
        if registration is not None:
            registration.tail_failed |= any(isinstance(x, BaseException) for x in pump_results)
        if timeout_observed(stderr_path):
            status, reason = 'failed', 'timeout'
        elif cap_event.is_set():
            status = "failed"
            reason = "output_cap"
        elif guarded and (
                admission_read.read(1) != b'1' or not launch_observed(stderr_path)):
            status, reason = 'failed', 'spawn_failed'
        else:
            status = "completed"
        exit_code = proc.returncode
        if scope_unit is not None and exit_code == -signal.SIGKILL:
            from runtime.daemon.job_scope import scope_script_exit
            script_exit = scope_script_exit(stderr_path, job_id or 'anonymous', proc.pid)
            if script_exit is not None:
                exit_code = script_exit
    except asyncio.TimeoutError:
        reason = "timeout"
        if registration is not None and registration.cause is None:
            registration.cause = _JobCause(registration, proc, "timeout", registration.attempt)
        try:
            signal_child(signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(wait_and_cleanup(), timeout=5)
        except asyncio.TimeoutError:
            try:
                signal_child(signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(wait_and_cleanup(), timeout=2)
            except asyncio.TimeoutError:
                pass
        # Drain pumps briefly; ignore errors.
        try:
            pump_results = await asyncio.wait_for(asyncio.gather(pump_out, pump_err, return_exceptions=True), timeout=2)
            if registration is not None:
                registration.tail_failed |= any(isinstance(x, BaseException) for x in pump_results)
        except asyncio.TimeoutError:
            if registration is not None:
                registration.tail_failed = True
        status = "failed"
        exit_code = proc.returncode
    finally:
        if admission_read is not None:
            admission_read.close()
        # A pump owns its awaited publication, including buffered output after
        # child exit. Error/cancel/timeout must not leave that work detached.
        # Cancellation during reconciliation propagates without retirement;
        # the registration and its actual output_tasks remain attributable.
        for pump in pumps:
            if not pump.done():
                if registration is not None:
                    registration.tail_failed = True
                pump.cancel()
        watcher.cancel()
        try:
            pump_results = await asyncio.gather(*pumps, return_exceptions=True)
            if registration is not None:
                registration.tail_failed |= any(isinstance(x, BaseException) for x in pump_results)
            await watcher
        except asyncio.CancelledError:
            # Ignore only the watcher's own cancellation, not cancellation of
            # the runner while joining output work.
            if asyncio.current_task().cancelling():
                if registration is not None:
                    registration.tail_failed = True
                raise
        if (registration is not None and _INFLIGHT.get(registration.key) is registration
                and registration.process is proc):
            del _INFLIGHT[registration.key]

    finished = datetime.now(timezone.utc)
    duration_ms = int((finished - started).total_seconds() * 1000)

    head_marker_stdout = b"\n[truncated; see file]" if stdout_capped[0] else b""
    head_marker_stderr = b"\n[truncated; see file]" if stderr_capped[0] else b""
    stdout_head_str = b"".join(stdout_head).decode("utf-8", errors="replace") + head_marker_stdout.decode()
    stderr_head_str = b"".join(stderr_head).decode("utf-8", errors="replace") + head_marker_stderr.decode()

    if registration is not None:
        _validate_registration(registration, running_task=True)
        cause = registration.cause
        if cause is not None:
            if (cause.registration is not registration or cause.process is not proc
                    or cause.attempt != registration.attempt
                    or cause.external and _KILL_REASON_OVERRIDE.get(registration.key) is not cause):
                from runtime.orchestrator.team_move import DeferredTeamMove
                raise DeferredTeamMove('job_registration_unavailable')
            status, reason = "failed", cause.reason
        registration.observed = proc.returncode is not None

    result = JobRunResult(
        status=status,
        exit_code=exit_code,
        duration_ms=duration_ms,
        stdout_head=stdout_head_str,
        stderr_head=stderr_head_str,
        stdout_bytes=stdout_bytes[0],
        stderr_bytes=stderr_bytes[0],
        truncated_stdout=stdout_capped[0],
        truncated_stderr=stderr_capped[0],
        reason=reason,
    )

    return result


def in_flight_job_ids(*, db) -> list[str]:
    return [_validate_registration(r).job_id for r in tuple(_INFLIGHT.values()) if r.db is db]


async def terminate_jobs_for_task(
    task_id: str, *, db, org_slug: str,
    inflight_to_task: dict[str, str] | None = None,
    grace_seconds: float = 5.0,
) -> list[str]:
    # DB rows select candidates; only the original actual registration owns signals.
    candidates = inflight_to_task or {}
    targets = [r for r in tuple(_INFLIGHT.values())
               if r.db is db and r.org_slug == org_slug and r.task_id == task_id
               and candidates.get(r.job_id) == task_id]
    signalled = []
    for r in targets:
        if _signal_registered_job(r, 'task_ended'):
            signalled.append(r)
    if signalled:
        await asyncio.sleep(grace_seconds)
    for r in signalled:
        _signal_registered_job(r, 'task_ended', signal.SIGKILL)
    return [r.job_id for r in signalled]


def _term_for_shutdown(registration: _JobRegistration) -> None:
    if registration.shutdown_term_at is not None:
        return
    try:
        if _signal_registered_job(registration, 'daemon_shutdown'):
            registration.shutdown_term_at = asyncio.get_running_loop().time()
    except Exception:
        logging.getLogger(__name__).exception('Retaining unattributable job shutdown ownership')


def begin_job_shutdown() -> None:
    """Fence terminal-job resumes and send TERM without delaying runner drain.

    Called after DaemonState's admission fence, before its first shutdown await.
    Repeated calls retain the original TERM time and first actual signal cause.
    """
    global _JOBS_SHUTTING_DOWN
    _JOBS_SHUTTING_DOWN = True
    for registration in tuple(_INFLIGHT.values()):
        _term_for_shutdown(registration)


async def terminate_all_inflight(
    *, grace_seconds: int = 30, persist_timeout_seconds: float = 5.0,
) -> None:
    # Also covers callers without the early phase and any Process that bound
    # during the runner drain. Grace is measured from each actual TERM, so a
    # slow drain spends that grace rather than adding another 30 seconds.
    begin_job_shutdown()
    signalled = [r for r in tuple(_INFLIGHT.values()) if r.shutdown_term_at is not None]
    now = asyncio.get_running_loop().time()
    remaining = max((r.shutdown_term_at + grace_seconds - now for r in signalled
                     if r.process is not None and r.process.returncode is None), default=0)
    if remaining > 0:
        await asyncio.sleep(remaining)
    for r in signalled:
        try:
            _signal_registered_job(r, 'daemon_shutdown', signal.SIGKILL)
        except Exception:
            logging.getLogger(__name__).exception('Retaining changed job shutdown ownership')
    runners = [r.task for r in tuple(_RUNNER_TASKS.values()) if not r.task.done()]
    if runners:
        # Timeout does not cancel finalization or certify cleanup.
        await asyncio.wait(runners, timeout=persist_timeout_seconds)
