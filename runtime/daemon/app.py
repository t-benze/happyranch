"""FastAPI app factory."""
from __future__ import annotations

import logging
import time as _time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from runtime.config import settings
from runtime.daemon.dispatcher import Dispatcher
from runtime.daemon.routes import (
    adapters,
    agents,
    artifacts,
    audit,
    authority_policy,
    auth,
    custom_skills,
    dashboard,
    direct_connect,
    direct_connect_commit,
    dreams,
    executor_binaries,
    executors,
    health,
    identities,
    jobs,
    kb,
    knowledge,
    metrics,
    orgs,
    portability,
    runtime,
    schedules,
    skills,
    tasks,
    task_attributes,
    teams,
    threads,
    thread_files,
    tokens,
    usage,
    workflow_cutover,
    work_hours,
    schedules,
)
from runtime.daemon.routes import settings as settings_routes
from runtime.daemon.metrics import error_label, route_template_label
from runtime.daemon.state import DaemonState
from runtime.orchestrator._paths import OrgPaths

logger = logging.getLogger(__name__)


def _attach_org_runtime_wiring(state: DaemonState) -> None:
    """Wire each loaded org's Orchestrator to the global queue + per-org
    sessions + the daemon-wide host supervisor.

    The Orchestrator is built inside ``OrgState.load`` so it knows its slug,
    but its ``_queue``/``_sessions``/``_host_supervisor`` references are
    populated separately so unit tests that build an OrgState without a
    daemon can still inspect the orchestrator before the queue exists.
    """
    for org in state.orgs_snapshot().values():
        org.orchestrator.attach_queue(state.queue)
        org.orchestrator.attach_sessions(org.sessions)
        org.orchestrator.attach_host_supervisor(state.host_supervisor)


def ensure_workers_started(state: DaemonState) -> None:
    """Start the worker pool if a runtime is active and workers aren't running.

    Idempotent. Each org's Orchestrator is built once when the org is loaded
    (see OrgState.load); the Dispatcher routes (slug, task_id) tuples to the
    right one.
    """
    if state.is_idle:
        return
    _attach_org_runtime_wiring(state)
    state.start_thread_file_lifecycles()
    if state.queue.is_running():
        return
    dispatcher = Dispatcher(state)
    state.queue.start_workers(
        dispatcher, n=state.settings.queue_workers,
        admission=state.host_supervisor._admission if state.host_supervisor is not None else None,
    )


async def _attach_thread_queue_wiring(state: DaemonState, loop) -> None:
    """Wire each org's ThreadQueue + the daemon main loop into its Orchestrator.

    Called after the event loop is running (inside the lifespan) so that
    ``run_step`` workers can cross the thread boundary via
    ``asyncio.run_coroutine_threadsafe`` when enqueuing task-followup
    invocations. Mirrors ``_attach_org_runtime_wiring``'s decoupled pattern.
    """
    from runtime.infrastructure.async_work import joined_thread
    from runtime.daemon.queue import _AttachmentNotificationQueue

    state.queue.bind_loop(loop)
    for org in state.orgs_snapshot().values():
        org.orchestrator.attach_thread_queue(org.thread_queue, loop, rediscover=False)
        # Same original publisher as dynamic attachment. Only raw queue puts
        # run on the loop; its history reads and lock waits run natively.
        queue = _AttachmentNotificationQueue(state.queue, loop, org.thread_queue)
        with org._runner_lifetime() as admitted:
            if admitted:
                async with org._boot_rediscovery:
                    if org._uncertain_publications:
                        raise RuntimeError('publication_return_unknown')
                    with queue.track(org):
                        try:
                            await joined_thread(queue.run, org.orchestrator._rediscover_returned, queue=queue)
                        finally:
                            await queue.join_puts()


async def _wire_then_start_workers(state: DaemonState, loop) -> None:
    """Wire ThreadQueue + main loop into each Orchestrator, then start workers.

    Ordering is critical: the thread queue and main loop MUST be wired before
    task workers start.  Workers that execute before wiring will find
    ``orch._thread_queue`` and ``orch._main_loop`` as ``None``, producing
    ``enqueue_unavailable`` and stranding any TASK_FOLLOWUP invocation as
    permanently pending.

    This helper is the single awaited pre-worker owner used by ``_lifespan`` (the
    production startup path) and the THR-109 regression test, so the same
    ordering is exercised and verified in both contexts.
    """
    await _attach_thread_queue_wiring(state, loop)
    ensure_workers_started(state)


async def _recover_startup_sources(state: DaemonState) -> None:
    """Finish stale source recovery before starting source workers or serving."""
    from runtime.daemon.dream_scheduler import recover_running_dreams
    from runtime.daemon.scheduled_transcripts import recover_transcripts
    from runtime.infrastructure.async_work import joined_thread

    orgs = tuple(state.orgs_snapshot().values())

    def recover() -> None:
        for org in orgs:
            recover_running_dreams(org)
        for org in orgs:
            org.db.work_hours.recover_running()
        for org in orgs:
            for schedule_id, agent_name in org.db.schedules.recover_firing():
                org.db.insert_audit_log(task_id=schedule_id, agent=agent_name,
                    action="schedule_failed", payload={"reason": "daemon_restart"})
            recover_transcripts(org.root, org.db)

    # Cancellation joins this same worker before startup can retire its DBs.
    await joined_thread(recover)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    from runtime.daemon.__main__ import _startup_span
    with _startup_span("lifespan_pre_yield"):
        import asyncio
        import logging
        from datetime import datetime, timezone

        from runtime.daemon.thread_queue import thread_worker_loop

        state: DaemonState = app.state.daemon
        if state.runtime_health is not None:
            state.runtime_health.watch_loop(asyncio.get_running_loop())
        if state.host_cleanup_recovery is not None:
            state.host_cleanup_recovery.start()
        from runtime.daemon.cleanup_diagnostics import _CleanupDiagnostics
        # Dormant: construction captures references only; it performs no DB reads.
        # Only the actual Server's successful startup adapter may signal this app.
        if state._cleanup_diagnostics is None:
            try:
                state._cleanup_diagnostics = _CleanupDiagnostics(state, app)
            except Exception:
                # Diagnostics must not replace the mandatory startup outcome.
                pass

        from runtime.daemon.thread_delivery_release_service import _ThreadDeliveryReleaseService
        if state._thread_release_service is None:
            # Binding only. No database read, operation, task or release at startup.
            state._thread_release_service = _ThreadDeliveryReleaseService(state, app)

        # THR-109: wire the ThreadQueue + main loop BEFORE task workers start.
        # Uses _wire_then_start_workers to enforce ordering: wiring must precede
        # ensure_workers_started so a rapid terminal thread-dispatched task can
        # enqueue its TASK_FOLLOWUP via asyncio.run_coroutine_threadsafe.
        _main_loop = asyncio.get_running_loop()
        coding_validation_tasks = set()
        for org in state.orgs_snapshot().values():
            validation = getattr(org.db, '_coding_startup_validation', None)
            if validation is not None:
                validation.start(state, org)
                coding_validation_tasks.add(validation.task)
        from runtime.daemon.__main__ import discover_completed_workflow_handoffs
        with _startup_span('startup_workflow_handoffs'):
            await discover_completed_workflow_handoffs(state)
        with _startup_span('startup_wiring_and_workers'):
            await _wire_then_start_workers(state, _main_loop)

        # Recover any jobs left in 'running' state from a previous daemon process.
        _now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        _logger = logging.getLogger("happyranch.daemon")
        from runtime.daemon.jobs_runner import migrate_artifacts_layout, migrate_filesystem_layout
        for org in state.orgs_snapshot().values():
            # Rename <org_root>/scripts/ → jobs/ (and SR-* → JOB-*) BEFORE the
            # recovery scan reads any stdout_path/stderr_path. The DB-side
            # rename already happened in Database init; this realigns disk.
            migrate_filesystem_layout(org.root)
            # 2026-06-02 rename: rehome on-disk assets/ → artifacts/ and
            # per-workspace artifacts/ → output/ before any mkdir.
            migrate_artifacts_layout(org.root)
            OrgPaths(org.root).artifacts_dir.mkdir(exist_ok=True)
            # THR-095: one-shot reconcile agent.yaml executor/repos/model → .md
            org.naming_readiness = "unavailable"
            try:
                from runtime.daemon.agent_config import migrate_agent_yaml_to_frontmatter
                migration_results = migrate_agent_yaml_to_frontmatter(
                    OrgPaths(root=org.root),
                    workflow_authority=org.workflow_authority,
                )
                if migration_results:
                    changed = {k: v for k, v in migration_results.items() if v != "unchanged"}
                    if changed:
                        _logger.info(
                            "THR-095 agent.yaml->frontmatter migration for org %s: %s",
                            org.slug, changed,
                        )
            except Exception as exc:
                _logger.warning("THR-095 migration error for org %s: %s", org.slug, exc)
            finally:
                from runtime.identities.registry import refresh_names
                # The compatibility batch/profile reconciliation has released its
                # leases; startup has not exposed any route writers yet.
                with org.workflow_authority.writer_interval(publisher="identity_names_compatibility") as interval:
                    refresh_names(org, writer=interval.native_disposition)
            # THR-106: one-shot skill-id rename hr:review -> hr:reflection in the
            # persisted org/config.yaml skills eligibility section (allow + deny,
            # org/team/agent scope). Sentinel-gated (.hr_review_renamed).
            try:
                from runtime.orchestrator.org_config import migrate_hr_review_skill_id
                rename_outcome = migrate_hr_review_skill_id(OrgPaths(root=org.root))
                if rename_outcome != "skipped (already migrated)":
                    _logger.info(
                        "THR-106 hr:review->hr:reflection migration for org %s: %s",
                        org.slug, rename_outcome,
                    )
            except Exception as exc:
                _logger.warning(
                    "THR-106 skill-id rename migration error for org %s: %s",
                    org.slug, exc,
                )
            unknown_jobs = org.db.recover_orphaned_running_jobs(now_iso=_now_iso)
            if unknown_jobs:
                from runtime.daemon.job_fence_observation import observe_job_fences
                from runtime.runtime import daemon_home
                observation = observe_job_fences(daemon_home(), org.root, unknown_jobs)
                _logger.warning(
                    "job_liveness_unknown: retained %d running jobs in org %s: %s; "
                    "restart is not attributable orphan/cleanup proof; %s",
                    len(unknown_jobs), org.slug, unknown_jobs, observation.model_dump(),
                )

        # THR-195: observation (read-only) of stale never-started pending jobs.
        # Registry-wide: scans EVERY org root discovered via
        # ``RuntimeDir.iter_org_roots`` — including a current DB-bearing org root
        # whose OrgState.load failed (``broken_orgs``), which ``state.orgs`` omits.
        # Read-only connections only: never creates/migrates/writes a store (the
        # founder contract protects the durable source ``.db``/``-wal`` bytes;
        # the WAL-index ``-shm`` may be created/modified/removed by read-side WAL
        # access — permitted). Startup-safe seam (founder ruling TASK-5544): a
        # per-org observation failure is logged with org/root/error context and
        # isolated, so it cannot abort daemon startup or suppress other org roots.
        # Surfaces a recurrence of the historical submission-to-dispatch
        # orphan; deliberately NOT a reaper — no automatic mutation.
        with _startup_span('startup_stale_pending_jobs'):
            if state.runtime is not None:
                from runtime.daemon.stale_pending_jobs import scan_all_org_stale_pending
                for slug, stale_pending in scan_all_org_stale_pending(state.runtime).items():
                    if stale_pending:
                        _logger.warning(
                            "stale never-started pending jobs in org %s: %s",
                            slug,
                            [
                                f"{r['id']} (task {r['task_id']}, created {r['created_at']})"
                                for r in stale_pending
                            ],
                        )

        # _attach_thread_queue_wiring was called above (before workers).
        # The second call at the original location is now a no-op for
        # the wiring; the subsequent jobs_resume_main_loop + blocked-on-job
        # recovery still follow the same order relative to wiring.
        with _startup_span('startup_blocked_job_resume'):
            from runtime.daemon.jobs_runner import attach_jobs_resume_main_loop as _wire_jobs
            _wire_jobs(
                _main_loop,
                lambda slug: state.orgs[slug].orchestrator if slug in state.orgs else None,
            )

            # Spec §5.7: re-evaluate predicate for blocked-on-job tasks. Catches the
            # case where a job's terminal happened during a crash window — the job is
            # now terminal but caller A (jobs_runner hook) never fired because the
            # daemon was down. Runs AFTER _attach_thread_queue_wiring so resumed
            # tasks that complete fast (sub-second) still have a wired thread queue
            # when their _maybe_post_thread_followup fires — otherwise the followup
            # audits enqueue_unavailable and the thread loses its task-completed
            # message.
            from runtime.orchestrator.run_step import _maybe_resume_blocked_task
            for org in state.orgs_snapshot().values():
                for _task_id in org.db.list_tasks_blocked_on_jobs():
                    _maybe_resume_blocked_task(
                        org.orchestrator, _task_id,
                        trigger="startup_recovery", triggering_job_id=None,
                    )

        with _startup_span('startup_pause_discovery'):
            from runtime.orchestrator.task_pause import discover_pause_work
            for org in state.orgs_snapshot().values():
                await discover_pause_work(org, state.queue)

        with _startup_span('startup_thread_catchup'):
            # GitHub #688 Slice B: enqueue startup-recovered reply-delivery tokens
            # BEFORE the thread workers start draining each org's queue, so retained
            # queued wakes and daemon_restart replacements are picked up exactly once
            # (duplicate notifications remain harmless through the claim CAS).
            from runtime.daemon.thread_queue import ThreadJob
            for org in state.orgs_snapshot().values():
                for token in getattr(org, "_startup_recovered_thread_tokens", []):
                    await org.thread_queue.put(
                        ThreadJob(org_slug=org.slug, invocation_token=token),
                    )

            from runtime.infrastructure.thread_archive import sweep_resolved_threads
            for org in state.orgs_snapshot().values():
                await sweep_resolved_threads(org)

        with _startup_span('startup_source_recovery'):
            await _recover_startup_sources(state)

        from runtime.daemon.__main__ import _startup_clock, _startup_log
        _scheduler_started = _startup_clock()
        thread_worker_tasks = [
            asyncio.create_task(thread_worker_loop(state, state.settings))
            for _ in range(4)
        ]
        from runtime.daemon.thread_breaker_scheduler import thread_breaker_scheduler_loop
        thread_breaker_scheduler_task = asyncio.create_task(
            thread_breaker_scheduler_loop(state)
        )

        from runtime.daemon.dream_scheduler import dream_scheduler_loop
        from runtime.daemon.dream_queue import dream_worker_loop

        dream_worker_tasks = [
            asyncio.create_task(dream_worker_loop(state, state.settings))
            for _ in range(1)
        ]
        dream_scheduler_task = asyncio.create_task(dream_scheduler_loop(state))

        from runtime.daemon.work_hours_scheduler import work_hours_scheduler_loop
        from runtime.daemon.wake_queue import wake_worker_loop

        wake_worker_tasks = [
            asyncio.create_task(wake_worker_loop(state, state.settings))
            for _ in range(1)
        ]
        work_hours_scheduler_task = asyncio.create_task(work_hours_scheduler_loop(state))

        # ── Schedule fire wiring (THR-105 Phase 3) ──
        from runtime.daemon.schedule_scheduler import schedule_scheduler_loop
        from runtime.daemon.schedule_queue import schedule_worker_loop

        schedule_worker_tasks = [
            asyncio.create_task(schedule_worker_loop(state, state.settings))
            for _ in range(1)
        ]
        schedule_scheduler_task = asyncio.create_task(schedule_scheduler_loop(state))

        from runtime.daemon.job_recovery import job_recovery_loop
        job_recovery_task = asyncio.create_task(job_recovery_loop(state))

        from runtime.daemon.zombie_reaper import zombie_reaper_loop
        zombie_reaper_task = asyncio.create_task(zombie_reaper_loop(state))
        from runtime.daemon.disk_sweeper import disk_sweeper_loop
        from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
        integrity_monitor = OrgIntegrityMonitor(state)
        state._workflow_integrity_monitor = integrity_monitor
        for org in state.orgs_snapshot().values():
            integrity_monitor.launch_light_attach(org)
        disk_sweeper_task = asyncio.create_task(disk_sweeper_loop(state, integrity_monitor))
        from runtime.daemon.exchange_reaper import exchange_reaper_loop
        exchange_reaper_task = asyncio.create_task(exchange_reaper_loop(state))
        from runtime.daemon.direct_connect_projection_sweep import direct_connect_projection_sweep_loop
        direct_connect_projection_sweep_task = asyncio.create_task(
            direct_connect_projection_sweep_loop(state)
        )

        # ── Daemon-managed workspace cleanup scheduler (THR-195 seq 129) ──
        # System-default capability independent of user Schedules: the daemon
        # periodically measures workspace aggregates and triggers a report-only
        # cleanup task for the responsible agent with fresh advisory context.
        # Measurement is bounded + fail-open, so this loop can never block
        # daemon operation or task/session spawning.
        from runtime.daemon.workspace_cleanup_scheduler import (
            workspace_cleanup_scheduler_loop,
        )
        workspace_cleanup_scheduler_task = asyncio.create_task(
            workspace_cleanup_scheduler_loop(state)
        )

        from runtime.daemon.shared_artifacts_scheduler import shared_artifacts_scheduler_loop
        from runtime.infrastructure.shared_artifact_references import install_reference_seams
        for org in state.orgs_snapshot().values():
            artifacts.artifact_service(org)
            install_reference_seams(org, origin=f'http://{org.settings.daemon_bind_host}:{org.settings.daemon_port}')
        shared_artifacts_scheduler_task = asyncio.create_task(shared_artifacts_scheduler_loop(state))

        _startup_log('startup_scheduler_setup', 'complete', _scheduler_started)

        # ── Dashboard projection cold-start + periodic refresh ────────────
        # THR-129: per-org durable last-known-good cache, refreshed every 10s.
        # Load persisted snapshot synchronously (never block the event loop),
        # then start an async bootstrap-and-schedule task. The lifespan must
        # NOT await a DB compose before yielding — the initial warm runs in
        # the background. Cache-only GET /dashboard/summary returns 503 until
        # the first warm completes.
        _dashboard_tasks: list[asyncio.Task] = []
        for org in state.orgs_snapshot().values():
            _dashboard_tasks.append(org.start_dashboard_projection(_main_loop))

    try:
        yield
    finally:
        if state.runtime_health is not None:
            state.runtime_health.stop()
        # Fence synchronously before even scheduling the joined shutdown child.
        state._stop_runner_admission()
        state._metrics_serving = False
        from runtime.daemon.jobs_runner import begin_job_shutdown
        begin_job_shutdown()

        async def shutdown() -> None:
            await state._drain_attachments()
            await state.stop_thread_file_lifecycles()
            # C native work/outer retirement must be positively idle before host
            # shutdown. Revoke or drain failure forbids every close fallthrough.
            await state._drain_thread_releases()
            state._revoke_cleanup_diagnostics()
            # ── Host-session drain (THR-207 Slice A real-caller wiring) ──
            # Stop admission, cancel queued, and finish every owned attempt with a
            # durable SHUTDOWN winner BEFORE the producer workers are cancelled, so
            # a schedule fire already past admission observes the frozen reason at
            # its next gate and never launches uncontained; its run loop releases
            # the lease exactly once.
            if state.host_supervisor is not None:
                state.host_supervisor.shutdown()
            # ── Dashboard projection cleanup ──────────────────────────────
            # Cancel FIRST (before any await) so a refresh stuck in its
            # to_thread/warm path doesn't make daemon shutdown wait for
            # cooperative stop observation. Then reap to collect outcomes
            # with return_exceptions — never leave unowned task exceptions.
            for org in state.orgs_snapshot().values():
                org.dashboard_projection.cancel_scheduler()
            if _dashboard_tasks:
                await asyncio.gather(*_dashboard_tasks, return_exceptions=True)
            for org in state.orgs_snapshot().values():
                await org.dashboard_projection.reap_scheduler()
            runner_tasks = set(
                thread_worker_tasks + dream_worker_tasks + wake_worker_tasks + schedule_worker_tasks
                + [thread_breaker_scheduler_task, dream_scheduler_task,
                   work_hours_scheduler_task, schedule_scheduler_task, zombie_reaper_task, job_recovery_task]
            )
            runner_tasks.update(coding_validation_tasks)
            if state._metrics_startup_task is not None:
                runner_tasks.add(state._metrics_startup_task)
            for org in state.orgs_snapshot().values():
                runner_tasks.update(org._runner_tasks)
            for task in runner_tasks:
                task.cancel()
            # Shield the join itself against repeated shutdown cancellation. The
            # refresh helper joins its private executor Future; these callers also
            # have to finish their native finally blocks before any DB can close.
            runners_done = asyncio.gather(*runner_tasks, return_exceptions=True)
            shutdown_cancellation = None
            while True:
                try:
                    await asyncio.shield(runners_done)
                    break
                except asyncio.CancelledError as exc:
                    shutdown_cancellation = shutdown_cancellation or exc
            for outcome in runners_done.result():
                if isinstance(outcome, BaseException) and not isinstance(outcome, asyncio.CancelledError):
                    logger.error("Native runner shutdown failed: %r", outcome)
            disk_sweeper_task.cancel()
            state._workflow_integrity_monitor = None
            await integrity_monitor.close()
            logger.info('workflow_integrity_monitor_closed cleared=%s', state._workflow_integrity_monitor is None)
            await asyncio.gather(disk_sweeper_task, return_exceptions=True)
            direct_connect_projection_sweep_task.cancel()
            workspace_cleanup_scheduler_task.cancel()
            shared_artifacts_scheduler_task.cancel()
            await asyncio.gather(shared_artifacts_scheduler_task, return_exceptions=True)
            # Finish the existing task-consumer/native drain before the final job
            # KILL and finalizer wait. Early job TERM already fenced resume hooks.
            try:
                await state.queue.stop()
            except asyncio.CancelledError as exc:
                # stop delays caller cancellation until its owned join completed.
                # Renew the predicate before proceeding; canceled native futures
                # or failed retirement must never reach close_all.
                state.queue.assert_native_idle()
                shutdown_cancellation = shutdown_cancellation or exc
            except Exception:
                logger.exception("Task drain incomplete; org databases remain open")
                raise
            from runtime.daemon.jobs_runner import terminate_all_inflight
            await terminate_all_inflight(grace_seconds=30)
            await state._drain_cleanup_diagnostics()
            await state.close_all()
            if shutdown_cancellation is not None:
                raise shutdown_cancellation

        shutdown_task = asyncio.create_task(shutdown(), name="daemon-lifespan-shutdown")
        cancellation = None
        while not shutdown_task.done():
            try:
                await asyncio.shield(shutdown_task)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
        shutdown_task.result()
        if cancellation is not None:
            raise cancellation



async def metrics_timing_middleware(request: Request, call_next):
    """HTTP timing middleware (THR-066 remediation, Slice 1).

    Measures elapsed time around ``call_next``, then labels the latency by
    the matched FastAPI route template (resolved AFTER routing, prefixed with
    the request method) — never the literal ``request.url.path``.  A request
    with no matched template records ``METHOD __unmatched__``; a request
    whose handler raises records ``METHOD __error__`` (elapsed time is still
    recorded and the original exception is re-raised).
    """
    t0 = _time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        elapsed = _time.monotonic() - t0
        request.app.state.daemon.metrics_registry.record_http_latency(
            error_label(request.method), elapsed
        )
        raise
    elapsed = _time.monotonic() - t0
    route_path = getattr(request.scope.get("route"), "path", None)
    request.app.state.daemon.metrics_registry.record_http_latency(
        route_template_label(request.method, route_path), elapsed
    )
    return response


def create_app(state: DaemonState) -> FastAPI:
    app = FastAPI(title="HappyRanch Daemon", version="0.2.0", lifespan=_lifespan)
    from runtime.org_secrets.output import SecretAccessScope, set_logging_orgs
    def output_org_roots() -> tuple:
        # Formatting must never acquire the native org-map lock while holding
        # a handler lock. These immutable membership copies are diagnostic-only;
        # missing/unusable snapshots close the formatter, never grant authority.
        if state._attachment_swap_failed:
            raise ValueError('org_secret_diagnostic_unavailable')
        members, retiring = state.orgs.copy(), state._retiring_orgs.copy()
        return tuple(org.root for org in members.values() if id(org) not in retiring)
    set_logging_orgs(output_org_roots)
    app.state.daemon = state
    from runtime.orchestrator.team_move import DeferredTeamMove
    from runtime.infrastructure.team_move_store import TeamMoveError
    from fastapi.responses import JSONResponse

    @app.exception_handler(TeamMoveError)
    @app.exception_handler(DeferredTeamMove)
    async def team_move_task_conflict(request: Request, exc: DeferredTeamMove | TeamMoveError) -> JSONResponse:
        from runtime.daemon.roots_diagnostics import log_roots_refusal
        log_roots_refusal(request, 409, exc.code, exc)
        return JSONResponse(status_code=409, content={"detail": {
            "code": exc.code, "operation_id": getattr(exc, "operation_id", None),
            "required_action": "Resolve the owning team-move hold or named admission owner before retrying",
        }})
    # Wire metrics registry into the run_step worker queue for loop-tick recording.
    state.queue._metrics_registry = state.metrics_registry

    app.middleware("http")(metrics_timing_middleware)

    app.include_router(health.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(metrics.router, prefix="/api/v1")
    app.include_router(runtime.router, prefix="/api/v1")
    app.include_router(orgs.router, prefix="/api/v1")
    from runtime.daemon.routes import secrets
    app.include_router(secrets.router, prefix="/api/v1/orgs/{slug}", tags=["org-secrets"])
    from runtime.daemon.routes import secret_reads
    app.include_router(secret_reads.router, prefix="/api/v1", tags=["agent-secrets"])
    app.include_router(tasks.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(task_attributes.router, prefix="/api/v1/orgs/{slug}", tags=["task-attributes"])
    app.include_router(agents.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(agents.founder_router, prefix="/api/v1/orgs/{slug}")
    app.include_router(identities.router, prefix="/api/v1/orgs/{slug}", tags=["identities"])
    app.include_router(authority_policy.router, prefix="/api/v1/orgs/{slug}", tags=["authority-policy"])
    app.include_router(teams.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(audit.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(tokens.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(usage.router, prefix="/api/v1/orgs/{slug}", tags=["usage"])
    app.include_router(workflow_cutover.router, prefix="/api/v1/orgs/{slug}", tags=["workflow-cutover"])
    from runtime.daemon.routes import workflow_sequential
    app.include_router(workflow_sequential.router, prefix="/api/v1/orgs/{slug}", tags=["workflow-sequential"])
    app.include_router(workflow_sequential.agent_author, prefix="/api/v1/orgs/{slug}")
    from runtime.daemon.routes import workflow_setup
    app.include_router(workflow_setup.router, prefix="/api/v1", tags=["workflow-setup"])
    from runtime.daemon.routes import workflow_sequential_tasks
    app.include_router(workflow_sequential_tasks.router, prefix="/api/v1/orgs/{slug}", tags=["workflow-sequential-tasks"])
    from runtime.daemon.routes import workflow_sequential_start
    app.include_router(workflow_sequential_start.router, prefix="/api/v1/orgs/{slug}", tags=["workflow-sequential-start"])
    app.include_router(kb.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(knowledge.router, prefix="/api/v1/orgs/{slug}", tags=["knowledge"])
    app.include_router(skills.router, prefix="/api/v1/orgs/{slug}", tags=["skills"])
    app.include_router(skills.agent_skills_router, prefix="/api/v1/orgs/{slug}", tags=["skills"])
    app.include_router(custom_skills.router, prefix="/api/v1/orgs/{slug}", tags=["custom-skills"])
    app.include_router(custom_skills.agent_custom_skills_router, prefix="/api/v1/orgs/{slug}", tags=["custom-skills"])

    from runtime.daemon.routes import guests
    app.include_router(guests.router, prefix="/api/v1/orgs/{slug}", tags=["guests"])
    app.include_router(threads.router, prefix="/api/v1/orgs/{slug}", tags=["threads"])
    app.include_router(thread_files.router, prefix="/api/v1/orgs/{slug}", tags=["thread-files"])
    app.include_router(dreams.router, prefix="/api/v1/orgs/{slug}", tags=["dreams"])
    app.include_router(work_hours.router, prefix="/api/v1/orgs/{slug}", tags=["work-hours"])
    app.include_router(schedules.router, prefix="/api/v1/orgs/{slug}", tags=["schedules"])
    app.include_router(portability.router, prefix="/api/v1/orgs/{slug}", tags=["portability"])
    app.include_router(jobs.router, prefix="/api/v1/orgs/{slug}", tags=["jobs"])
    app.include_router(jobs.dual_router, prefix="/api/v1/orgs/{slug}", tags=["jobs"])
    app.include_router(artifacts.router, prefix="/api/v1/orgs/{slug}", tags=["artifacts"])
    app.include_router(dashboard.router, prefix="/api/v1/orgs/{slug}", tags=["dashboard"])
    app.include_router(settings_routes.router, prefix="/api/v1/orgs/{slug}", tags=["settings"])
    app.include_router(executors.router, prefix="/api/v1/orgs/{slug}", tags=["executors"])
    app.include_router(executors.runtime_router, prefix="/api/v1", tags=["executors-runtime"])
    app.include_router(executor_binaries.router, prefix="/api/v1", tags=["executor-binaries"])
    # Slice A direct ingress is registration-token-only and must precede
    # master-bearer adapter catch-alls.
    app.include_router(direct_connect.router, prefix="/api/v1", tags=["direct-connect"])
    app.include_router(direct_connect_commit.router, prefix="/api/v1", tags=["direct-connect"])
    # seq184 contract-reference endpoint — isolated from master-bearer auth;
    # accepts ONLY registration-token auth (loopback + hrreg_ token, adapter-purpose).
    # Read-only; does not consume the token.
    # IMPORTANT: registered BEFORE adapters.router to ensure the specific
    # /runtime/adapters/contract-reference path takes priority over the
    # master-bearer GET /runtime/adapters/{adapter_id} catch-all on adapters.router.
    app.include_router(adapters.contract_reference_router, prefix="/api/v1", tags=["adapters"])
    app.include_router(adapters.router, prefix="/api/v1", tags=["adapters"])
    # seq141 submission endpoint — isolated from master-bearer auth;
    # accepts ONLY registration-token auth (loopback + hrreg_ token).
    app.include_router(adapters.submit_router, prefix="/api/v1", tags=["adapters"])
    from runtime.daemon.content_boundary import install_content_boundaries
    install_content_boundaries(app)
    from runtime.daemon.routes import web_static
    web_static.register(app, settings=state.settings)
    # Outermost user middleware: Uvicorn's response-start logging must retain
    # this scope even when inner BaseHTTPMiddleware runs the route in a task.
    app.add_middleware(SecretAccessScope)
    return app
