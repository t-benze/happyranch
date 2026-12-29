"""HappyRanch daemon entry point.

Bootstraps from ~/.happyranch/runtimes.yaml, binds an ephemeral local port,
writes pid/port files, and runs the FastAPI app under uvicorn.

Offline maintenance mode (TASK-5443 replacement, TASK-5505):
``python -m runtime.daemon --maintenance`` is an explicit STARTUP-ONLY
one-shot that runs the MetricsStore maintenance sequence and exits — it
never binds an HTTP listener, never runs the FastAPI lifespan, and never
starts a scheduler/worker.  Run it while the daemon is stopped; the SQLite
layer fail-closes (checkpoint busy / VACUUM locked) if a live daemon holds
the store.  Every failure path (including daemon-home initialization and
stale/malformed runtime state) returns 1 with a stable bounded classification
and fixed recovery guidance — never raw exception text, tracebacks, paths, or
injected content.
"""
from __future__ import annotations

import argparse
import faulthandler
import logging
import math
import os
import signal
import socket
import stat
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from types import FrameType
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from runtime.daemon.lifetime_lock import LockProof
    from runtime.daemon.source_home import Launch
    from runtime.daemon.thread_delivery_release_service import _StartupThreadReleases
    from runtime.daemon.preparation_recovery import StartupPreparations

if __name__ == '__main__' and sys.argv[1:2] == ['--job-guardian']:
    from runtime.daemon.job_guardian import main as job_guardian_main
    raise SystemExit(job_guardian_main(sys.argv[2:]))

# Frozen repository children must reach their resource limits/Git exec before
# importing the daemon. This is the existing fixed helper dispatch, not serve.
if __name__ == '__main__' and sys.argv[1:2] == ['--workflow-integrity-helper']:
    from runtime.daemon.org_integrity_monitor import helper_main as integrity_helper_main
    raise SystemExit(integrity_helper_main(sys.argv[2:]))

if __name__ == '__main__' and sys.argv[1:2] == ['--cleanup-helper']:
    from runtime.daemon.cleanup_helpers import main as helper_main
    raise SystemExit(helper_main(sys.argv[2:]))

# The bundled connector is a separate foreground process, not daemon startup.
if __name__ == '__main__' and sys.argv[1:2] == ['--remote-access']:
    from runtime.remote_access.frozen_entry import main as connector_main
    raise SystemExit(connector_main(sys.argv[2:]))

# runtime.config constructs Settings at import. The flagged interpreter
# must pin the checked file first, including before transitive imports.
_source_launch = None
if __name__ == "__main__" and "--source-home-v1" in sys.argv[1:]:
    if sys.argv[1:] != ["--reader-guarded-start=online-team-move@3", "--source-home-v1"]:
        raise SystemExit(2)
    from runtime.daemon.source_home import Launch
    try:
        _source_launch = Launch()
    except Exception:
        raise SystemExit("Source launch refused before startup.") from None

import uvicorn

from runtime.config import Settings
from runtime.daemon import _PROCESS_START_EPOCH, _PROCESS_START_MONOTONIC, paths, runtimes
from runtime.daemon.app import create_app
from runtime.daemon.queue import TaskQueue
from runtime.daemon.state import DaemonState, _startup_failure_reason
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.database import Database
from runtime.models import BlockKind, TaskStatus
from runtime.orchestrator.active_authority_policy import (
    is_eligible_policy_manager,
)
from runtime.orchestrator.orchestrator import (
    Orchestrator,
)
from runtime.runtime import RuntimeDir

logger = logging.getLogger("happyranch.daemon")


# Invocation-local observation only. None outside the normal main startup.
_STARTUP_PARTITION: ContextVar[dict | None] = ContextVar("startup_partition", default=None)
_STARTUP_PHASES = ("org_load", "authority_discovery", "authority_exact", "thread_recovery")


def _startup_clock() -> float | None:
    try:
        return time.monotonic()
    except BaseException:
        return None


def _startup_log(phase: str, outcome: str, started: float | None, *, org: str | None = None) -> float | None:
    """Fixed-label observations must never replace startup/cleanup outcomes."""
    try:
        ended = _startup_clock()
        elapsed = None if started is None or ended is None else max(0.0, ended - started)
        if org is None:
            logger.info("startup_timing phase=%s outcome=%s seconds=%s", phase, outcome, elapsed)
        else:
            logger.info("startup_timing phase=%s outcome=%s seconds=%s org=%s", phase, outcome, elapsed, org)
        return elapsed
    except BaseException:
        return None


def _startup_pre_backend(started: float | None) -> dict[str, float | None]:
    """Observe bootstrap spans without changing the normal-startup origin."""
    spans: dict[str, float | None] = {"launcher": None, "imports": None}
    try:
        if started is not None and _PROCESS_START_MONOTONIC is not None:
            spans["imports"] = max(0.0, started - _PROCESS_START_MONOTONIC)
        raw = os.environ.get("HAPPYRANCH_LAUNCHER_START_EPOCH", "")
        try:
            launcher_epoch = float(raw)
        except (ValueError, OverflowError):
            launcher_epoch = None
        if (launcher_epoch is not None and math.isfinite(launcher_epoch)
                and _PROCESS_START_EPOCH is not None
                and 0 < launcher_epoch <= _PROCESS_START_EPOCH):
            spans["launcher"] = _PROCESS_START_EPOCH - launcher_epoch
        for phase, elapsed in spans.items():
            logger.info("startup_timing phase=%s outcome=%s seconds=%s", phase,
                        "unavailable" if elapsed is None else "complete", elapsed)
    except BaseException:
        pass  # Clock/environment/logging observations never gate startup.
    return spans


@contextmanager
def _startup_span(phase: str, *, org: str | None = None) -> Iterator[None]:
    started = _startup_clock()
    outcome = "incomplete"
    try:
        yield
        outcome = "complete"
    finally:
        elapsed = _startup_log(phase, outcome, started, org=org)
        try:
            from runtime.daemon.__main__ import _STARTUP_PARTITION
            totals = _STARTUP_PARTITION.get()
            if totals is not None and totals["active"] and phase in _STARTUP_PHASES:
                if elapsed is None:
                    totals["available"] = False
                else:
                    totals[phase] += elapsed
        except BaseException:
            pass


def _sweep_enqueue(
    queue: TaskQueue, slug: str, task_id: str,
    orchestrator: Orchestrator | None,
    *, pending_once: bool = False,
) -> None:
    """Startup-sweep enqueue through the common DB-aware boundary (C3d4a).

    When the orchestrator/DB is available the target root's durable v2
    generation is resolved at production time, so a ``pending(G)`` dispatch is
    published rather than emitted as an untagged fallback.  No orchestrator means
    there is no durable classifier to consult and the unchanged ordinary enqueue
    is preserved.
    """
    def publish() -> None:
        if orchestrator is None:
            queue.enqueue(slug, task_id)
            return
        from runtime.orchestrator.authority import enqueue_task_generation_aware
        enqueue_task_generation_aware(orchestrator, queue, slug, task_id)

    if pending_once:
        queue.enqueue_if_absent(slug, task_id, publisher=publish)
    else:
        publish()


async def discover_completed_workflow_handoffs(state: DaemonState) -> None:
    """Current sequential settlement on the lifespan loop before workers."""
    import logging
    for org in state.orgs_snapshot().values():
        # Terminal visits are absent from the ordinary nonterminal-task sweep.
        # Run on the startup event loop before workers, without native recovery.
        from runtime.workflows.sequential_settlement import sweep_sequential
        # Publication follows once, after thread/main-loop wiring. Settlement
        # and alarm observation retain their mandatory pre-worker position.
        with _startup_span('org_startup_sequential_settlement', org=org.slug):
            await sweep_sequential(org, state.queue, publish=False)


@_startup_span("sweep")
def _sweep_on_startup(
    db: Database, queue: TaskQueue, slug: str,
    orchestrator: Orchestrator | None = None,
    *, startup_releases: _StartupThreadReleases | None = None,
    startup_preparations: StartupPreparations | None = None,
) -> list[str]:
    """Post-restart recovery for a single org (Path B — THR-037 Change B).

    Under Path B ``in_progress`` is two-valued, discriminated by ``block_kind``:
    a NULL discriminant means a subprocess was running (killed by the restart);
    a non-NULL discriminant (delegated/blocked_on_job) means the task was
    *parked* with no subprocess. Branching on ``status`` alone — as the pre-Path-B
    sweep did — would force-fail every parked parent and every blocked-on-job
    task on each restart (silent cascade corruption). The discriminant is what
    saves it:

      - Branch 1 — in_progress + block_kind IS NULL → pid-liveness probe
        (THR-079). Instead of assuming the subprocess died, the sweep reads
        the persisted ``executor_pid`` and probes with ``os.kill(pid, 0)``:
        * pid ALIVE → leave alone (session survived the daemon restart).
        * pid DEAD (ProcessLookupError) → ``FAILED`` with reason
          "session died on daemon restart — executor pid not alive".
        * pid NULL/undeterminable (PermissionError, etc.) → ``FAILED``
          with reason "session liveness undeterminable on daemon restart".
        No auto-revisit is spawned — the founder receives a
        ``daemon_restart_failure`` audit row and decides whether to
        re-dispatch. NOTE: a recycled pid could read as falsely-alive;
        the probe is the ratified THR-079 approach. THR-350's narrow unheld
        ordinary unknown-session class additionally accepts exact persisted
        current-session-start/host-boot proof; absent/indeterminate PID alone
        leaves that class deferred. Other Pause deferrals remain excluded.
      - Branch 2 — in_progress + block_kind=DELEGATED with all children terminal
        → re-enqueue parent (orphaned wake-up: the daemon died after a child
        terminated but before the parent saw the signal). Else leave (children
        still live).
      - Branch 3 — in_progress + block_kind=BLOCKED_ON_JOB with all jobs terminal
        → re-enqueue (orphaned wake-up: jobs finished while the daemon was down).
        Else leave alone. This branch MUST exist: without it a parked-on-job
        task falls into Branch 1 and is wrongly failed on every restart.
      - Branch 4 — pending rows → re-enqueue (lost the original POST enqueue).
      - Branch 5 — escalated → leave alone (founder owns these); mirrors the
        pre-Path-B blocked(ESCALATED) fall-through.

    Phase 3: only in_progress(...) shapes are accepted; the boot migration
    flips any legacy blocked(...) rows before the sweep runs.

    When ``orchestrator`` is None (test harnesses that don't construct one),
    Branch 1 degrades to liveness-probe-and-mark-failed only; no cascade
    notification to parent. Production always passes an orchestrator.

    Returns the list of new follow-up and recovered reply invocation tokens that must be
    re-enqueued onto the thread queue after commit (retained valid queued
    wakes and daemon_restart replacements from interrupted running replies);
    the caller enqueues them once the event loop is live.
    """
    # Imported lazily to avoid a startup-time cycle (run_step → daemon types).
    from runtime.orchestrator.run_step import _capture_root_worktree_transition, _root_worktree_batch, _RootWorktreeTransitions, _ROOT_WORKTREE_OWNER_EVENTS
    from runtime.infrastructure.db.authority_v2_attempts import _V2StartupConnectionUnsafe
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    startup_unsafe = None
    root_delivery = dict(orch=orchestrator, events=root_transitions, active=True, teardown_incomplete=False)
    root_token = _ROOT_WORKTREE_OWNER_EVENTS.set(root_delivery)
    try:
        # A full sweep may commit in Pause/workflow/thread/batch consumers.
        # Reject caller-owned or unknown connections before reaching any of
        # them; this entry observation never settles or repairs caller work.
        startup_connection = db._authority_policy_v2_startup_reads()
        startup_connection.require_sweep_entry()
        # Only pre-boot invocations are stale. Keep the same boundary on a
        # repeated sweep of this attachment, even after queue publication.
        before = db.fetch_one_readonly("SELECT COALESCE(MAX(id),0) FROM thread_invocations")[0]
        if orchestrator is not None:
            if not hasattr(orchestrator, "_boot_invocation_cutoff"):
                orchestrator._boot_invocation_cutoff = before
            orchestrator._sweeping_followups = True
        from runtime.orchestrator.run_step import (
            TERMINAL_STATES,
            _read_accepted_result,
            _enqueue_parent_if_waiting,
        )

        if orchestrator is not None:
            from runtime.orchestrator.task_pause import restore_pause_preparations
            restore_pause_preparations(orchestrator)
            if startup_preparations is not None:
                startup_preparations.run()
        startup_connection.require_sweep_entry()
        audit = AuditLogger(db)

        import json as _json
        # Path B: parked carriers are in_progress(...) with block_kind set.
        # A live subprocess is in_progress + block_kind IS NULL (Branch 1).
        _PARKED = {TaskStatus.IN_PROGRESS}
        _TERMINAL_JOB_STATES = {"completed", "failed", "rejected"}

        # THR-229: pre-final v2 attempt ownership precedes EVERY task-specific
        # startup branch.  Interrupted old-boot/failed-stage attempts receive only
        # exact refusal housekeeping; a live same-boot owner and any failed
        # refusal transaction retain their prior residue and are fenced from
        # accepted-recovery, pid failure and Pending enqueue effects in this pass.
        from runtime.orchestrator.authority import (
            refuse_authority_policy_v2_pre_final_on_startup,
        )
        v2_pre_final_roots = refuse_authority_policy_v2_pre_final_on_startup(
            db, orchestrator=orchestrator,
        )
        v2_discovery_unavailable = v2_pre_final_roots is None

        # Accepted recovery callbacks whose effects committed just before a crash
        # may now be terminal.  Include only the ledger's exact current-owner
        # bindings: a cancelled or newer generation must remain outside this
        # reconciliation and follow its own lifecycle.
        selected_recovery_owners = {
            owner["task_id"]: owner
            for owner in db.get_consumed_task_completion_recovery_owners()
        }
        consumed_parent_cleanup_ids = {
            task_id for task_id, owner in selected_recovery_owners.items()
            if owner["parent_task_id"] is not None
        }
        task_ids = dict.fromkeys([
            *db.get_accepted_task_completion_recovery_task_ids(),
            *selected_recovery_owners,
            *consumed_parent_cleanup_ids,
            *db.get_nonterminal_task_ids(),
        ])
        for task_id in task_ids:
            t = db.get_task(task_id)
            if t is None:
                continue
            from runtime.orchestrator.task_pause import ordinary_unknown_owner, pause_deferred_owner
            unknown_owner = ordinary_unknown_owner(db, t)
            if pause_deferred_owner(db, task_id) and unknown_owner is None:
                if not v2_discovery_unavailable and task_id not in v2_pre_final_roots:
                    from runtime.orchestrator.task_pause import close_unknown_refusal
                    close_unknown_refusal(orchestrator, ordinary_unknown_owner(db, t, refusal_only=True))
                continue
            from runtime.workflows.recovery import recover_owned_task
            if recover_owned_task(db, queue, slug, task_id, orchestrator=orchestrator):
                continue
            if v2_discovery_unavailable or task_id in v2_pre_final_roots:
                continue

            # A completed leaf receipt can commit immediately before its ordinary
            # post-commit job cleanup.  Restart has no inherited live PID/control,
            # so reuse the existing ownership-aware cleanup rather than signalling
            # a persisted PID; terminal-child handling below reconstructs its wake.
            selected_owner = selected_recovery_owners.get(task_id)
            if selected_owner is not None and orchestrator is not None:
                if t.task_type == "subtask" and selected_owner["status"] == TaskStatus.FAILED.value:
                    from runtime.orchestrator.run_step import _submit_human_failed_recovery
                    _submit_human_failed_recovery(orchestrator, task_id, selected_owner["agent"],
                        selected_owner["recovery_session_id"], selected_owner["accepted_result_id"])
                    continue
                # The task/ledger ownership is already durable, but the ordinary
                # cleanup helper below is deliberately asynchronous.  Record its
                # owned-job backstop before returning to the lifespan, whose
                # generic orphan scan otherwise can win the gap and permanently
                # label this exact recovery-owned job ``daemon_crash``.  This
                # transaction neither waits for nor signals a persisted PID; the
                # later helper retains live-control termination when one exists.
                # Restrict the eager settlement to the exact recovery-owned
                # terminal rows selected above, so unrelated terminal/generic
                # orphan behavior is unchanged.
                # Revalidate the selector's full durable fingerprint at each
                # effect boundary.  A replacement/cancellation after selection
                # must perform no stale backstop, live cleanup, or parent wake.
                # The guarded update itself rechecks the same fingerprint; its
                # rowcount may be zero when no owned job remains running.
                recovery_owner = (
                    selected_owner["agent"], selected_owner["recovery_session_id"],
                    selected_owner["accepted_result_id"], selected_owner["status"],
                )
                recovery_job_ids = db.settle_consumed_task_completion_recovery_jobs(
                    task_id=task_id, agent=recovery_owner[0],
                    recovery_session_id=recovery_owner[1], result_row_id=recovery_owner[2],
                    terminal_status=recovery_owner[3],
                    finished_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                )
                if recovery_job_ids is None:
                    continue
                from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task, _RecoveredChildWake
                after_cleanup = None
                if task_id in consumed_parent_cleanup_ids:
                    if selected_owner['task_type'] == 'subtask':
                        after_cleanup = _RecoveredChildWake(orchestrator, task_id, selected_owner['parent_task_id'],
                            tuple(selected_owner[k] for k in ('parent_sid', 'parent_step', 'parent_chain', 'parent_fanout')),
                            tuple(selected_owner[k] for k in ('origin_session_id', 'provider_session_id', 'settled_at')),
                            getattr(db, '_coding_startup_validation', None))
                    else:
                        after_cleanup = lambda task_id=task_id: _enqueue_parent_if_waiting(
                            orchestrator, task_id, root_auto_revisit_spawned=False)
                _kill_jobs_for_terminating_task(
                    orchestrator, task_id, recovery_owner=recovery_owner,
                    recovery_job_ids=recovery_job_ids, after_recovery_cleanup=after_cleanup,
                )

            # THR-247 recovery is not an ordinary THR-079 subprocess.  Its claim
            # is durably spent before launch/PID publication, so a restart must
            # settle it before the ordinary pid-alive leave-alone path.  Never use
            # a persisted PID here: without a live generation-owned control it may
            # be absent or recycled.  The transaction protects accepted callbacks,
            # cancellation, and a newer durable owner; those winners are left
            # wholly untouched for their own normal lifecycle path.
            if t.assigned_agent is not None:
                accepted_result = db.get_accepted_task_completion_recovery_result(
                    task_id=task_id, agent=t.assigned_agent,
                )
                if accepted_result is not None:
                    # An accepted recovery callback is authoritative even if a
                    # stale PID happens to look alive after restart.  The ledger
                    # selects this immutable row; never substitute a latest row.
                    if orchestrator is not None:
                        accepted_report = _read_accepted_result(orchestrator, task_id, accepted_result)
                        if accepted_report is None:
                            continue
                        from runtime.orchestrator.run_step import _consume_accepted_completion_recovery
                        _consume_accepted_completion_recovery(
                            orchestrator, task_id, accepted_report,
                            agent=t.assigned_agent, session_id=t.current_session_id or "",
                            result_row_id=accepted_result["id"],
                        )
                    continue
                recovery = db.get_claimed_task_completion_recovery(
                    task_id=task_id, agent=t.assigned_agent,
                )
                if recovery is not None:
                    from runtime.orchestrator.run_step import _close_invalid_escalation
                    if (orchestrator is not None and recovery["recovery_session_id"] == t.current_session_id
                            and _close_invalid_escalation(orchestrator, t, restart=True)):
                        from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task
                        _kill_jobs_for_terminating_task(orchestrator, task_id)
                        continue
                    settled_at = datetime.now(timezone.utc).isoformat()
                    with _capture_root_worktree_transition(orchestrator, task_id, '_sweep_on_startup.recovery', root_transitions):
                        settled = db.settle_interrupted_task_completion_recovery(
                            task_id=task_id, agent=t.assigned_agent,
                            settled_at=settled_at,
                            note=(
                                "unaccepted completion recovery interrupted by daemon restart; "
                                "recovery claim spent and settled fail-closed"
                            ),
                        )
                    if settled:
                        audit.log_daemon_restart_failure(task_id, t.assigned_agent)
                        if orchestrator is not None:
                            from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task
                            _kill_jobs_for_terminating_task(orchestrator, task_id)
                            _enqueue_parent_if_waiting(
                                orchestrator, task_id,
                                root_auto_revisit_spawned=False,
                            )
                    # A claimed recovery must never fall through to PID liveness:
                    # if settlement lost, an accepted/cancelled/newer owner won.
                    continue

            # Branch 1 — genuinely running, killed by the restart.
            if t.status == TaskStatus.IN_PROGRESS and t.block_kind is None:
                # THR-079: use the persisted executor OS pid as the liveness
                # signal instead of assuming the subprocess is dead. A running
                # session survives a daemon restart; only genuinely dead pids
                # (or undeterminable ones, per fail-closed default) are failed.
                # NOTE: os.kill(pid, 0) carries a pid-recycle caveat — a recycled
                # pid could read as falsely-alive. The probe is the ratified
                # THR-079 approach; a falsely-alive false-positive is acceptable
                # relative to the risk of duplicate runs from false-negative.
                pid = t.executor_pid
                alive = False
                if unknown_owner is not None:
                    # THR-350: unknown is not immunity from dead-session
                    # recovery. Preserve result consumption even when the
                    # missing/indeterminate PID cannot establish death.
                    unknown_dead = unknown_owner.process_dead()
                if pid is not None and (unknown_owner is None or not unknown_dead):
                    try:
                        os.kill(pid, 0)  # signal 0 = existence check, no signal sent
                    except ProcessLookupError:
                        alive = False
                    except Exception:
                        # PermissionError, recycled-pid uncertainty, any
                        # non-clean answer → founder fail-closed default.
                        # Do NOT leave-alone and do NOT auto-resume on ambiguity.
                        pid = None  # treat as undeterminable
                    else:
                        alive = True

                if alive:
                    # Session still running — leave alone. No reconcile, no
                    # re-enqueue, no auto-revisit. The live session will complete
                    # its work and report back normally.
                    continue

                # THR-090 Track A: before failing a dead-pid task, check for an
                # unconsumed task_result row from the CURRENT session (the
                # definitive TASK-2625 fingerprint: a completion callback that
                # landed after the daemon died). Session-scoping is mandatory:
                # a prior-step result row carries a different session uuid and
                # must never match — the task falls through to the dead-pid FAIL
                # path instead. Governing invariant: err toward a MISS
                # (fail-closed), NEVER replay an already-consumed decision.
                # Only act if current_session_id is not None AND the row is found;
                # otherwise fall through unchanged to the dead-pid FAIL path.
                orphaned_result_row = None
                if t.current_session_id is not None and t.assigned_agent is not None:
                    orphaned_result_row = db.get_callback_result_row(
                        task_id, t.assigned_agent, t.current_session_id,
                    )
                if orphaned_result_row is not None and orchestrator is not None:
                    orphaned_report = _read_accepted_result(orchestrator, task_id, orphaned_result_row)
                    if orphaned_report is None:
                        continue
                    # Audit: log the completion report so the consumed result is
                    # visible — the original session's log_completion_report call
                    # never ran (the daemon died before that point).
                    if orphaned_report.decision and orphaned_report.decision.escalation:
                        db.log_escalation_completion_once(orphaned_report, orphaned_result_row["id"])
                    else:
                        orchestrator._audit.log_completion_report(report=orphaned_report)
                    from runtime.orchestrator.run_step import _consume_completion_report
                    _consume_completion_report(
                        orchestrator, task_id, orphaned_report,
                        result_row_id=orphaned_result_row.get("id"),
                        reclaim_terminal_worktree=False,
                    )
                    if unknown_owner is not None:
                        unknown_owner.settle()
                    continue

                if unknown_owner is not None and not unknown_dead:
                    continue  # No result and no positive death proof: defer.

                # Dead or undeterminable (no orphaned result to consume):
                # fail-closed. No auto-revisit spawn — the THR-079 ruling
                # supersedes the earlier heartbeat/revisit approach. The founder
                # receives a daemon_restart_failure audit row and decides whether
                # to re-dispatch.
                if pid is None:
                    reason = (
                        "session liveness undeterminable on daemon restart -- "
                        "executor pid null or probe inconclusive"
                    )
                else:
                    reason = (
                        "session died on daemon restart -- executor pid not alive"
                    )
                from runtime.daemon.task_cleanup_recovery import fail_dead_session
                fail_dead_session(db, orchestrator, t, reason, unknown_owner, root_transitions)

            # Branch 2 — parked on children (delegated). Re-enqueue only when all
            # children are terminal (orphaned wake-up); else leave it parked.
            elif t.status in _PARKED and t.block_kind == BlockKind.DELEGATED:
                children = [db.get_task(cid) for cid in db.get_children(task_id)]
                if all(c is not None and c.status in TERMINAL_STATES
                       for c in children):
                    # A recovery settlement can commit before its parent wake is
                    # delivered.  On a second startup the terminal child is still
                    # visible, but do not duplicate that already-pending bounded
                    # wake.  This is intentionally limited to the delegated
                    # parent path; ordinary pending-task startup enqueue behavior
                    # remains unchanged.
                    _sweep_enqueue(
                        queue, slug, task_id, orchestrator, pending_once=True,
                    )

            # Branch 3 — parked on jobs (blocked_on_job). Re-enqueue only when all
            # blocking jobs are terminal (jobs finished while the daemon was down);
            # else leave alone. MUST exist or these fall into Branch 1 and get
            # wrongly failed on every restart (the #1 reviewer-focus item).
            elif t.status in _PARKED and t.block_kind == BlockKind.BLOCKED_ON_JOB:
                try:
                    job_ids = _json.loads(t.blocked_on_job_ids or "[]")
                except _json.JSONDecodeError:
                    job_ids = []
                if job_ids and all(
                    db.get_job_status(j) in _TERMINAL_JOB_STATES for j in job_ids
                ):
                    # A second startup sweep can observe the same parked carrier
                    # before a worker claims the first wake.  Keep the ordinary
                    # resume wake one-shot in the in-memory queue, as for the
                    # delegated parked carrier above.
                    _sweep_enqueue(
                        queue, slug, task_id, orchestrator, pending_once=True,
                    )

            # Branch 4 — pending: re-enqueue (lost the original POST enqueue).
            elif t.status == TaskStatus.PENDING:
                _sweep_enqueue(queue, slug, task_id, orchestrator)

            # Branch 5 — escalated: leave alone (founder owns the transition).
            # Reached only because get_nonterminal_task_ids now yields escalated.
            elif t.status == TaskStatus.ESCALATED:
                pass
            # The boot-time migration flips any legacy blocked(escalated) row
            # before startup; this branch is reached only via new escalated rows.

        with _startup_span("thread_recovery"):
            # Branch 6 — thread reply delivery recovery (GitHub #688 Slice B).
            # Replace ONLY the conversational REPLY portion of the generic reaper with
            # the durable store-owned recovery primitives. BOOTSTRAP and TASK_FOLLOWUP
            # keep the generic daemon_restart reaping below.
            _now = datetime.now(timezone.utc).isoformat()

            # C1a: orphan/raw reaper paths below may never visit a participant
            # pair. Validate the complete human companion family here. Automatic
            # evidence is validated per thread below; exhaustion retains that
            # thread rather than making unrelated recovery/startup unavailable.
            from runtime.infrastructure.thread_delivery_release import delivery_view
            with db._lock:
                delivery_view(db)

            # THR-357 Fix 1: one captured pre-admission population, only with
            # proven lifetime-lock exclusion and recorded late-failure proof.
            if startup_releases is not None:
                move = getattr(db, "_team_move_coordinator", None)
                if move is not None:
                    move.threads.recover_no_launch_drains(startup_releases.proof,
                        getattr(startup_releases, "no_launch_drains", ()))
                startup_releases.run()

            # 6a. Activate per-pair reply delivery state for every OPEN thread
            # (idempotent cutover: seeds/coalesces legacy pending REPLYs).
            move = getattr(db, "_team_move_coordinator", None)
            recovered_tokens: list[str] = []
            for thread_id in db.list_open_thread_ids():
                db.cutover_thread_reply_delivery_state(thread_id)

            # 6b. Durable reply-delivery recovery: retain valid queued wakes, replace
            # interrupted running attempts with exactly one daemon_restart replacement.
            for entry in db.recover_reply_delivery_state():
                recovered_tokens.append(entry.invocation_token)

            # 6e. TASK-5966 exchange reconcile: corruption sweep (fail-closed) then
            # idempotent closure evaluation for every open exchange. daemon_restart is
            # an INTERRUPTION, never terminal, while a recovery replacement covering
            # the exchange is queued/running (6b) — the quiescence predicate keeps the
            # cohort non-quiescent until that replacement settles. Catch-up tokens
            # minted by a stale-close are enqueued after commit like every other
            # startup token.
            for entry in db.reconcile_reply_exchanges():
                recovered_tokens.append(entry.invocation_token)

            # 6c. Reap the remaining conversational REPLY rows not governed by any
            # delivery-state ownership slot (orphan legacy receipts — e.g. archived
            # threads cutover does not reach). Never touch the governed queued wakes
            # retained above.
            # Cleanup backstops run asynchronously but use this same connection.
            # Own the whole raw UPDATE-to-commit transaction; never carry the lock
            # into process termination/waits above.
            with db._lock:
                protected_ids = move.threads.recovery_protected_ids() if move is not None else ()
                exclusions = " AND id NOT IN (" + ",".join("?" for _ in protected_ids) + ")" if protected_ids else ""
                db._conn.execute(
                    "UPDATE thread_invocations SET status = 'failed', "
                    "decline_reason = ?, consumed_at = ? "
                    "WHERE status = 'pending' AND purpose = 'reply' "
                    "AND invocation_token NOT IN "
                    "(SELECT queued_invocation_token FROM thread_reply_delivery_state "
                    " WHERE queued_invocation_token IS NOT NULL) "
                    "AND invocation_token NOT IN "
                    "(SELECT running_invocation_token FROM thread_reply_delivery_state "
                    " WHERE running_invocation_token IS NOT NULL)" + exclusions,
                    ("daemon_restart", _now, *protected_ids),
                )

                # 6d. Original reaper applies only outside held/C2-owned obligations.
                cutoff = getattr(orchestrator, "_boot_invocation_cutoff", before)
                cursor = db._conn.execute(
                    "UPDATE thread_invocations SET status = 'failed', "
                    "decline_reason = ?, consumed_at = ? "
                    "WHERE status = 'pending' AND (purpose = 'bootstrap' OR "
                    "(purpose = 'task_followup' AND id <= ?))" + exclusions,
                    ("daemon_restart", _now, cutoff, *protected_ids),
                )
                # The move-aware runnable census below owns held, deferred
                # and active entries. Only a store without that owner needs
                # direct publication of this sweep's newly minted work.
                if move is None:
                    recovered_tokens.extend(row[0] for row in db.fetch_all_readonly(
                        "SELECT invocation_token FROM thread_invocations WHERE id > ? "
                        "AND purpose='task_followup' AND status='pending' AND started_at IS NULL"
                        + exclusions + " ORDER BY id", (before, *protected_ids),
                    ))
                db._conn.commit()
            logger.debug(
                "startup sweep: reaped %d orphaned pending BOOTSTRAP/TASK_FOLLOWUP "
                "invocations; recovered %d reply-delivery tokens",
                cursor.rowcount, len(recovered_tokens),
            )
            if move is not None:
                recovered_tokens.extend(move.threads.runnable_tokens())
            return list(dict.fromkeys(recovered_tokens))
    except _V2StartupConnectionUnsafe as exc:
        startup_unsafe = exc
        root_tail_failed = True
        # Keep an original interrupt/SystemExit as a BaseException, with the
        # unsafe disposition chained and the finally suppression already set.
        for cause in exc.causes:
            if not isinstance(cause, Exception):
                raise cause from exc
        raise
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        if orchestrator is not None:
            orchestrator._sweeping_followups = False
        root_delivery['active'] = False
        if startup_unsafe is not None:
            # In-memory reset only. teardown_incomplete still permits DB work
            # in the normal batch, so skip that ENTIRE batch on this path.
            # A secondary reset/logging failure cannot hide the unsafe cause.
            try:
                _ROOT_WORKTREE_OWNER_EVENTS.reset(root_token)
            except BaseException as exc:
                startup_unsafe.causes = (*startup_unsafe.causes, exc)
            try:
                logger.error("startup aborted: connection unsafe; worktree cleanup incomplete")
            except BaseException as exc:
                startup_unsafe.causes = (*startup_unsafe.causes, exc)
        else:
            _ROOT_WORKTREE_OWNER_EVENTS.reset(root_token)
            _root_worktree_batch(orchestrator, root_transitions,
                teardown_incomplete=root_tail_failed or root_delivery['teardown_incomplete'])


def _publish_v2_generations_on_startup(org, queue: TaskQueue) -> None:
    """THR-229 checkpoint C3d4b startup publication discovery (every root).

    After the startup sweep and the real owner bindings, independently discover
    and publish every pending v2 continuation generation for this org through
    the EXISTING authenticated publisher (real claim -> raw tagged queue put ->
    exact acknowledgement).  ``limit=None`` guarantees coverage for every
    eligible root rather than the first 32 targets.

    This admits and launches NOTHING: only the tagged generation claim at
    dequeue can admit, and a same-boot unexpired lease is never stolen, so a
    generation already published by the sweep's accepted-recovery path is not
    duplicated.  Publishing is liveness bookkeeping; a failure to publish leaves
    the durable pending pointer intact and is retried on the next startup.
    """
    orchestrator = getattr(org, "orchestrator", None)
    if orchestrator is None or queue is None:
        return
    from runtime.orchestrator.authority import publish_authority_policy_v2_notifications
    try:
        publish_authority_policy_v2_notifications(orchestrator, queue, limit=None)
    except Exception:
        logger.exception(
            "startup v2 generation publication failed for org %s", org.slug,
        )


def _ordinary_runtime() -> RuntimeDir | None:
    reg = runtimes.load()
    if reg.active is None:
        # Auto-provision a default runtime on first launch so the daemon
        # never starts idle unless the provisioning itself fails.
        # Precedence:
        #   1. Registered runtimes exist but none active → activate the first.
        #   2. Registry empty → create a default runtime at daemon_home/runtime.
        if reg.registered:
            target = reg.registered[0]
            logger.info("no active runtime — activating existing registered runtime: %s", target)
            runtimes.activate(target)
        else:
            default_path = paths.ensure_daemon_home() / "runtime"
            logger.info("no active runtime — auto-provisioning default runtime at %s", default_path)
            RuntimeDir.init(default_path)
            runtimes.register(default_path)
        reg = runtimes.load()
        if reg.active is None:
            # Defensive: if provisioning still yields no active runtime,
            # fall back to idle rather than raising. This path should be
            # unreachable in practice.
            logger.error("runtime auto-provision failed — starting in idle mode")
            return None
    return RuntimeDir.load(reg.active)


@_startup_span("build_state")
def _build_state(settings: Settings, *, lock_proof: LockProof | None = None,
                 source: Launch | None = None) -> DaemonState:
    from runtime.workflows.sequential_history import prepare_layout_references
    prepare_layout_references()
    if source is None:
        runtime = _ordinary_runtime()
    else:
        try:
            runtime = source.load_runtime()
        except Exception:
            raise SystemExit("Source registration refused during state construction.") from None
    if runtime is None:
        return DaemonState.idle(settings)
    owner = {"runtime": runtime, "candidate": None}
    try:
        state = DaemonState.from_runtime(runtime, settings,
                                         construction_owner=owner,
                                         startup_lock_proof=lock_proof)
        # Outstanding host obligations are latched in from_runtime before any
        # org startup sweep. Lifespan starts their due-now native observations.
    except BaseException as primary:
        # The original exception carries its original candidate/close owner
        # through the normal startup traceback; no second constructor or retry.
        primary._attachment_owner = owner
        raise
    try:
        _initialize_runnable_startup(state, lock_proof=lock_proof)
    except BaseException as primary:
        state._fail_construction(owner, primary)
        primary._attachment_owner = owner
        raise
    return state


def _initialize_runnable_startup(state: DaemonState, *, lock_proof: LockProof | None = None) -> None:
    """Contain the final original per-org tail before serving any attachment."""
    from runtime.daemon.thread_delivery_release_service import _StartupThreadReleases
    # Capture every initial population before any org can admit current-boot
    # work. Keep unexpected capture errors for the same contained org tail;
    # the release owner's own capture_unavailable remains an empty population.
    initial = []
    for org in state.orgs_snapshot().values():
        try:
            org.db.execute('PRAGMA busy_timeout=0')
            startup_releases = _StartupThreadReleases(org.db, org.slug, lock_proof)
            startup_releases.no_launch_drains = org.db._team_move_coordinator.threads.capture_no_launch_drains(lock_proof)
            startup_preparations = getattr(org.orchestrator, "_startup_preparations", None)
        except Exception as exc:
            initial.append((org, None, None, exc))
        else:
            initial.append((org, startup_releases, startup_preparations, None))
    failed = False
    for org, startup_releases, startup_preparations, capture_error in initial:
        try:
            if capture_error is not None:
                raise capture_error
            # from_runtime also serves direct attachment callers, which restore
            # their serving timeout. This final startup tail must not inherit
            # a fresh five-second wait at every native statement.
            org.db.execute('PRAGMA busy_timeout=0')
            # THR-229 checkpoint C3d4b: bind the REAL owning-process boot marker
            # (the existing ``authority_v2_origin_boot_id``) and the existing
            # server-owned permission-surface reader before any startup recovery or
            # publication.  These bindings are the production owner setup; they were
            # previously exercised only by tests/store forwarders.
            org.bind_authority_v2_owner()
            # THR-229 checkpoint B2b2: initialize the eligible Engineering selector
            # through the existing serialized transaction owner BEFORE any startup
            # recovery/enqueue and before the API becomes available. Initialization
            # is observation of authentic v1 history or genuine empty state, never
            # activation: missing/corrupt histories or an initializer-audit failure
            # hold this original attachment before any runner can admit launch.
            for team in org.teams.teams():
                manager = org.teams.executable_manager_for_team(team)
                if manager is not None and is_eligible_policy_manager(
                    root=org.root, agent_name=manager, team=team, teams=org.teams,
                ):
                    org.workflow_authority.ensure_authority_selector(
                        team=team,
                        publisher="daemon-startup:selector-initialization",
                    )
            recovered_tokens = _sweep_on_startup(
                org.db, state.queue, org.slug, org.orchestrator,
                startup_releases=startup_releases, startup_preparations=startup_preparations,
            )
            # THR-229 checkpoint C3d4b: publish every pending v2 generation for this
            # org after the sweep (covers ordinary continuations with no recovery Q,
            # a lost in-memory queue after a committed ``published``, an old-boot
            # ``publishing`` lease and exact already-consumed receipts) and before
            # the API/worker pool admits work.
            _publish_v2_generations_on_startup(org, state.queue)
            # GitHub #688 Slice B: startup reply-delivery recovery returns the
            # queued/replacement tokens to re-enqueue once the event loop is live
            # (the lifespan enqueues them before thread workers start).
            org._startup_recovered_thread_tokens = recovered_tokens
        except Exception as exc:
            # Retain the same open attachment/fence and original error. No
            # close, reconstruction, rollback claim or retry follows this tail.
            # Process cancellation remains a BaseException and propagates to
            # _build_state's original construction/cleanup owner.
            org._startup_publication_held = True
            org._startup_authority_error = exc
            reason = _startup_failure_reason(exc)
            state._hold_startup_orgs({org.slug: reason})
            failed = True
            if state.profile_coordinator is not None:
                state.profile_coordinator._startup_unknown = True
            logger.error("org %r entry startup held: %s", org.slug, reason)
    if failed and state.profile_coordinator is not None:
        # A failed org can no longer certify a dependency's current profile
        # membership. Classify after independent later tails have completed.
        state.profile_coordinator.reconcile_startup()
    for org in state.orgs_snapshot().values():
        try:
            org.db.execute('PRAGMA busy_timeout=5000')
        except Exception as exc:
            org._startup_publication_held = True
            org._startup_authority_error = exc
            state._hold_startup_orgs({org.slug: _startup_failure_reason(exc)})
            if state.profile_coordinator is not None:
                state.profile_coordinator._startup_unknown = True
    # Worker-pool bootstrap is deferred to the FastAPI lifespan startup
    # event because we need a running event loop. See `create_app` →
    # lifespan.


def _bind_port(host: str, port: int = 0) -> tuple[socket.socket, int]:
    """Bind to `port` (0 = ephemeral) and return (socket, actual_port)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    return sock, sock.getsockname()[1]


def _install_stack_dump() -> None:
    """Keep a dedicated append fd until process exit, independent of log rotation."""
    try:
        logs = paths.daemon_home() / "logs"
        logs.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(logs / "daemon-stacks.log",
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("invalid stack dump target")
            faulthandler.register(signal.SIGUSR1, file=fd, all_threads=True)
        except BaseException:
            os.close(fd)
            raise
    except (OSError, RuntimeError, ValueError):
        logger.warning("SIGUSR1 stack dumps unavailable")
    else:
        logger.info("SIGUSR1 stack dumps enabled in logs/daemon-stacks.log")


def _install_signal_handlers(state: DaemonState) -> None:
    def _handle(signum: int, _frame: FrameType | None) -> None:
        logger.info("received signal %s — shutting down", signum)
        # Uvicorn re-emits captured signals after its lifespan has run. Only
        # positive completion of the shared close barrier is a clean shutdown.
        # A direct/early signal or a timed-out drain never closes DBs here and
        # leaves lifecycle files as uncertainty rather than advertising clean.
        if not state._shutdown_complete:
            logger.error("shutdown incomplete; retaining database/lifecycle barriers")
            sys.exit(1)
        for f in (paths.pid_file(), paths.port_file()):
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)


def _daemon_pid_alive() -> bool:
    """True when the daemon pid file names a live process (fail-closed).

    A pid file naming a live process means a normal daemon is (or may be)
    serving traffic — offline maintenance must refuse.  A missing or
    dead/stale pid is fine; an ambiguous probe (e.g. PermissionError) is
    treated as alive so destructive compaction is never attempted when the
    daemon state cannot be verified.
    """
    try:
        raw = paths.pid_file().read_text().strip()
        pid = int(raw)
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)  # signal 0 = existence check, no signal sent
    except ProcessLookupError:
        return False
    except OSError:
        # PermissionError / undeterminable → fail closed (don't run
        # destructive compaction when we cannot verify the daemon is stopped).
        return True
    return True


def run_maintenance() -> int:
    """Run the offline/startup-only metrics maintenance one-shot and exit.

    This function IS the entire process when ``--maintenance`` is passed:
    it runs BEFORE ``_build_state`` (no org load, no startup sweep, no
    task-state mutation), before ``create_app``, before ``_bind_port`` and
    before uvicorn — so no HTTP listener, lifespan, scheduler loop, worker,
    or task/job/session producer ever starts.  It opens the active runtime's
    ``metrics.db`` through ``MetricsStore``, runs the ordered
    prune → WAL checkpoint → integrity check → controlled VACUUM →
    post-VACUUM WAL checkpoint → final integrity check sequence, logs the
    bounded telemetry report, and returns a process exit code.

    Fail-closed and bounded: every preflight step that can throw — daemon-home
    initialization, the pid probe, the runtime registry load, ``RuntimeDir.load``
    (stale/malformed runtime state), the store open, and the ordered maintenance
    sequence — sits inside ONE controlled failure boundary.  Any failure returns 1
    with a stable, non-sensitive classification (``MetricsMaintenanceError.code``
    or ``operational-error``) plus fixed recovery guidance — never raw
    exception text, tracebacks, filesystem paths, IDs, or injected secrets,
    and never a success claim or an automatic retry.  A fresh explicit
    invocation is required for retry.
    """
    from datetime import datetime, timedelta, timezone

    from runtime.daemon.metrics_store import (
        MetricsMaintenanceError,
        MetricsStore,
        _RETENTION_DAYS,
    )

    # The ENTIRE maintenance preflight + run sits inside the bounded
    # failure boundary: daemon-home initialization, pid probe, registry load,
    # RuntimeDir.load (which raises on stale/malformed runtime state), store
    # open, and the ordered maintenance sequence.  Any throw converts to exit
    # 1 with bounded recovery guidance — never a raw traceback out of
    # ``main()``.
    try:
        # Daemon-home initialization first — inside the same controlled
        # boundary as every other maintenance preflight, so a hostile or
        # malformed home (unwritable parent, path-as-file, injected marker)
        # returns exit 1 with fixed redacted guidance instead of an uncaught
        # traceback out of ``main()``.
        paths.ensure_daemon_home()

        # Serialize offline DB work with normal startup, including the interval
        # before a serving daemon has published daemon.pid. Keep lock failures
        # inside this existing redacted boundary. The fd lives until exit.
        from runtime.daemon.lifetime_lock import acquire_daemon_lock
        lifetime_lock = acquire_daemon_lock(paths.daemon_home())

        # Offline guard (belt-and-suspenders): SQLite fail-closes on a
        # concurrent holder anyway (checkpoint busy / VACUUM locked), but a
        # live-daemon pid probe fails fast with an actionable message.
        if _daemon_pid_alive():
            logger.error(
                "metrics maintenance aborted: a daemon process appears to be "
                "running (the daemon pid file in the daemon home names a "
                "live process). Maintenance is OFFLINE/STARTUP-ONLY — stop "
                "the daemon first, then re-run "
                "'python -m runtime.daemon --maintenance'."
            )
            return 1

        reg = runtimes.load()
        if reg.active is None:
            logger.error(
                "metrics maintenance aborted: no active runtime is registered "
                "(runtimes.yaml has no active runtime); nothing to maintain. "
                "Register/activate a runtime, then re-run "
                "'python -m runtime.daemon --maintenance'."
            )
            return 1

        runtime = RuntimeDir.load(reg.active)
        store = MetricsStore(str(runtime.root / "metrics.db"))
        try:
            now = datetime.now(timezone.utc)
            cutoff = (now - timedelta(days=_RETENTION_DAYS)).isoformat()
            report = store.maintenance(cutoff)
        finally:
            try:
                store.close()
            except Exception:
                pass
    except MetricsMaintenanceError as exc:
        logger.error(
            "metrics maintenance FAILED (%s). No automatic retry — re-run "
            "'python -m runtime.daemon --maintenance' after resolving the "
            "cause. The store was left queryable where SQLite guarantees it; "
            "metrics.db/-wal/-shm were never deleted or hand-edited.",
            exc.code,
        )
        return 1
    except Exception:
        logger.error(
            "metrics maintenance FAILED (operational-error). No automatic "
            "retry — re-run 'python -m runtime.daemon --maintenance' after "
            "resolving the cause. The store was left queryable where SQLite "
            "guarantees it; metrics.db/-wal/-shm were never deleted or "
            "hand-edited."
        )
        return 1

    logger.info("metrics maintenance complete: %s", report)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m runtime.daemon",
        description="HappyRanch daemon (or offline metrics maintenance one-shot).",
    )
    parser.add_argument(
        "--maintenance",
        action="store_true",
        help=(
            "Run the OFFLINE/STARTUP-ONLY metrics maintenance sequence "
            "(strict-before prune at the 30-day cutoff, WAL checkpoint, "
            "integrity check, controlled VACUUM, post-VACUUM WAL "
            "checkpoint, final integrity check) against the active "
            "runtime's metrics.db, log the bounded telemetry report, and "
            "exit. Never starts the normal daemon; failure returns a "
            "bounded, redacted classification plus fixed recovery guidance "
            "and requires a fresh explicit invocation for retry."
        ),
    )
    parser.add_argument("--source-home-v1", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--reader-guarded-start", nargs="?", const="online-team-move@1",
        choices=("online-team-move@1", "online-team-move@2", "online-team-move@3"),
        help="Accepted for launcher compatibility; no effect.")
    parser.add_argument('--cleanup-helper', nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    return parser


class _DiagnosticServer(uvicorn.Server):
    """Signal only after actual ASGI startup AND listener creation returned."""

    def __init__(self, config: uvicorn.Config, app, *, startup_origin: float | None = None) -> None:
        super().__init__(config)
        self._startup_origin = startup_origin
        self._diagnostic_app = app
        self._diagnostic_signalled = False
        self.source_launch = None

    async def startup(self, sockets=None) -> None:
        from runtime.daemon.__main__ import _startup_span, _startup_log, _startup_clock, _STARTUP_PARTITION
        started = _startup_clock()
        try:
            await super().startup(sockets=sockets)
        except BaseException:
            _startup_log("server_startup", "incomplete", started)
            raise
        if (self._diagnostic_signalled or not self.started or self.should_exit
                or self.lifespan.should_exit or self.config.app is not self._diagnostic_app):
            _startup_log("server_startup", "incomplete", started)
            return
        _startup_log("server_startup", "complete", started)
        # This is the actual same-app ASGI + listener endpoint, before signals.
        total_elapsed = _startup_log("startup_total", "serving", self._startup_origin)
        elapsed = _startup_log("normal_startup", "serving", self._startup_origin)
        monitor = getattr(self._diagnostic_app.state.daemon, "runtime_health", None)
        if monitor is not None:
            monitor.serving()
        try:
            totals = _STARTUP_PARTITION.get()
            if totals is not None:
                totals["serving"] = True
                totals["active"] = False
                if elapsed is not None and totals["available"]:
                    partition = {phase: totals[phase] for phase in _STARTUP_PHASES}
                    partition["remaining_startup"] = max(0.0, elapsed - sum(partition.values()))
                    partition.update(launcher=totals.get("launcher"), imports=totals.get("imports"))
                    partition["startup_total"] = total_elapsed
                    partition["launcher_to_serving"] = (
                        partition["launcher"] + partition["imports"] + elapsed
                        if partition["launcher"] is not None and partition["imports"] is not None
                        else None
                    )
                    logger.info("startup_partition outcome=serving seconds=%s", partition)
        except BaseException:
            pass
        with _startup_span("diagnostic_signals"):
            self._diagnostic_signalled = True
            try:
                app = self._diagnostic_app
                coordinator = app.state.daemon._cleanup_diagnostics
                if coordinator is not None:
                    coordinator.signal_ready(app)
            except Exception:
                # Scheduling/logging/diagnostic results never gate successful serve.
                pass
            # Independent of B's signalling outcome. Only actual successful ASGI
            # AND listener startup admits this dormant private service.
            try:
                service = self._diagnostic_app.state.daemon._thread_release_service
                if service is not None:
                    service.signal_ready(self._diagnostic_app)
            except Exception:
                pass  # C stays unavailable, never substitutes readiness success

        # Pure telemetry runs on the next event-loop turn, after this actual
        # ASGI/listener startup endpoint returns. It grants no readiness.
        from runtime.daemon.metrics_store import start_metrics_persistence
        start_metrics_persistence(self._diagnostic_app.state.daemon)
        if self.source_launch is not None:
            self.source_launch.serving()


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ['--job-guardian']:
        from runtime.daemon.job_guardian import main as job_guardian_main
        return job_guardian_main(arguments[1:])
    if arguments[:1] == ['--workflow-integrity-helper']:
        from runtime.daemon.org_integrity_monitor import helper_main as integrity_helper_main
        return integrity_helper_main(arguments[1:])
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    from runtime.org_secrets import output
    output.install_closed_secret_logging()
    # Parse the command line BEFORE any daemon-home initialization that can
    # throw: a hostile/malformed daemon home must never leak an uncaught
    # traceback out of an otherwise-controlled invocation.
    args = _build_parser().parse_args(argv)

    source = _source_launch
    if args.source_home_v1 != (source is not None):
        return 2

    if args.cleanup_helper is not None:
        from runtime.daemon.cleanup_helpers import DISPATCH_HELPERS, dispatch
        if args.maintenance or not args.cleanup_helper or args.cleanup_helper[0] not in DISPATCH_HELPERS:
            _build_parser().error('cleanup helper requires one known helper and cannot use maintenance')
        return dispatch(args.cleanup_helper)

    # Offline maintenance is the ENTIRE process: it must run before any
    # HTTP listener binds, before the FastAPI lifespan, and before any
    # scheduler/worker starts — then exit.  It can never coexist with
    # serving normal traffic.  Daemon-home initialization for the
    # maintenance path happens INSIDE run_maintenance()'s single bounded
    # failure boundary.
    if args.maintenance:
        return run_maintenance()

    from runtime.daemon.__main__ import _STARTUP_PARTITION, _startup_clock, _startup_log, _startup_pre_backend
    startup_origin = _startup_clock()
    pre_backend = _startup_pre_backend(startup_origin)
    observation = None
    timing_token = None
    try:
        observation = dict.fromkeys(_STARTUP_PHASES, 0.0)
        observation.update(active=True, serving=False, available=True, **pre_backend)
        timing_token = _STARTUP_PARTITION.set(observation)
    except BaseException:
        pass  # Missing diagnostics never gate the actual normal startup.
    from runtime.daemon.runtime_health import RuntimeHealthMonitor
    monitor = RuntimeHealthMonitor(boot_origin=_PROCESS_START_MONOTONIC)
    monitor.start()
    try:
        paths.ensure_daemon_home()

        from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
        try:
            lifetime_lock = acquire_daemon_lock(paths.daemon_home())
        except OSError as exc:
            logger.error("daemon startup refused: %s", exc)
            return 1
        # Do not close this fd on main's return/error tail: kernel process exit
        # releases it after all shutdown work. Helpers dispatched above skip it.
        proof = lifetime_lock.proof
        if source is not None:
            try:
                source.locked()
            except Exception:
                logger.error("source registration changed under lock")
                return 1
        _install_stack_dump()
        logger.info("daemon_lock path=%s proof=%s transition_boot=%s reason=%s previous_pid=%s",
                    paths.daemon_home() / "daemon.lock",
                    "PROVEN" if proof.proven else "NOT_PROVEN",
                    proof.transition_boot, proof.reason, proof.previous_pid)
        # Only the lock owner may discard a previous listener marker.
        paths.port_file().unlink(missing_ok=True)

        paths.ensure_token()

        settings = Settings()
        # Normalise PATH so the bundled happyranch CLI and standard tool
        # directories are available even when the daemon is launched by
        # Finder/launchd with a stripped PATH (/usr/bin:/bin).  Executor
        # binary resolution is handled separately via the machine-local
        # executors.json registry (THR-107 seq155).  Must happen before any
        # executor is constructed (issue #254).
        from runtime.orchestrator.executors import _normalize_path
        _normalize_path()
        if source is not None:
            try:
                source.locked()
            except Exception:
                logger.error("source registration changed before state construction")
                return 1
            state = _build_state(settings, lock_proof=proof, source=source)
        else:
            state = _build_state(settings, lock_proof=proof)
        monitor.bind(state)
        app = create_app(state)

        if source is not None:
            try:
                source.before_bind(settings, state)
            except Exception:
                logger.error("source registration or bind refused")
                return 1
        record_daemon_pid(paths.daemon_home())
        sock, port = _bind_port(settings.daemon_bind_host, settings.daemon_port)
        paths.port_file().write_text(str(port))
        paths.pid_file().write_text(str(os.getpid()))
        _install_signal_handlers(state)

        logger.info("HappyRanch daemon listening on %s:%d", settings.daemon_bind_host, port)
        # Bound HTTP/SSE draining before lifespan can send job TERM. Within
        # the wrappers' 60s, reserve 30s job grace plus finalizers/other drains.
        config = uvicorn.Config(
            app, log_level="info", lifespan="on", timeout_graceful_shutdown=5,
        )
        server = _DiagnosticServer(config, app, startup_origin=startup_origin)
        server.source_launch = source
        # Hand the bound socket to uvicorn so we don't race the port number.
        server.run(sockets=[sock])
        return 0 if state._shutdown_complete else 1
    finally:
        monitor.stop()
        try:
            if observation is not None:
                if not observation["serving"]:
                    _startup_log("normal_startup", "incomplete", startup_origin)
                observation["active"] = False
            if timing_token is not None:
                _STARTUP_PARTITION.reset(timing_token)
        except BaseException:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
