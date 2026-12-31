"""Ongoing zombie-task reaper (THR-090 Track B).

Periodically scans in_progress tasks with no block_kind for zombie signatures
(dead process + stale heartbeat, with optional task_result fingerprint) and
applies flag-then-cancel-on-TTL discipline.

Design authority: THR-090 seq10 (consultant_head umbrella) + seq12 (founder
approval). This is a NARROW periodic reaper, NOT a general health monitor.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time as _time
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from runtime.daemon.queue import HEARTBEAT_INTERVAL_SECONDS
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.async_work import joined_thread
from runtime.models import TaskStatus

if TYPE_CHECKING:
    from runtime.daemon.state import DaemonState
    from runtime.daemon.queue import TaskQueue
    from runtime.infrastructure.database import Database
    from runtime.orchestrator.orchestrator import Orchestrator
    from runtime.models import TaskRecord

logger = logging.getLogger("happyranch.daemon.zombie_reaper")

# ---------------------------------------------------------------------------
# Tuning constants (founder-approved design — THR-090 seq10/seq12)
# ---------------------------------------------------------------------------

# Staleness threshold: ≥ 2 missed heartbeat intervals.
# A heartbeat that hasn't been stamped for this long is definitely stale.
STALE_HEARTBEAT_SECONDS = 2 * HEARTBEAT_INTERVAL_SECONDS  # 60s

# Tier 1 (WITH task_result fingerprint): shorter TTL — high confidence the
# task actually completed, so we can consume the result sooner.
FLAG_TTL_FINGERPRINT_SECONDS = HEARTBEAT_INTERVAL_SECONDS  # 30s

# Tier 2 (WITHOUT fingerprint): longer TTL — cancel-on-TTL is an inference
# that work didn't complete; stay flag-heavy and conservative.
FLAG_TTL_NO_FINGERPRINT_SECONDS = 5 * HEARTBEAT_INTERVAL_SECONDS  # 150s

# Interval between reaper sweeps. Aligned with the heartbeat cadence.
REAPER_INTERVAL_SECONDS = 30


def _session_policy_family(db: Database, task) -> str:
    """Classify the immutable launch binding; malformed/mixed fails closed."""
    if not task.assigned_agent or not task.current_session_id:
        return "legacy_or_none"
    from runtime.orchestrator.active_authority_policy import (
        load_session_policy_binding,
        load_session_policy_snapshot,
    )
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    try:
        binding = load_session_policy_binding(
            db=db, task_id=task.id, session_id=task.current_session_id,
            agent_name=task.assigned_agent,
        )
        if binding is None:
            return "legacy_or_none"
        if isinstance(binding, dict) and binding.get("mode") == "v2":
            return "v2"
        # The version-aware reader deliberately returns the legacy payload
        # without validating it.  Authenticate that immutable payload before
        # granting the unchanged generic v1 reaper path; unknown, corrupt or
        # mixed evidence must not become no-policy permission.
        load_session_policy_snapshot(
            db=db, store=AuthorityPolicyStore(db), task_id=task.id,
            session_id=task.current_session_id, agent_name=task.assigned_agent,
        )
    except Exception:
        return "malformed"
    return "legacy_or_none"


# ---------------------------------------------------------------------------
# PID liveness probe
# ---------------------------------------------------------------------------

def _pid_is_dead(pid: int) -> bool:
    """Return True if the given OS pid is definitively dead (ProcessLookupError).

    False for pid alive, None pid, or indeterminate (PermissionError, etc.).
    Err toward a miss: indeterminate → treat as alive (don't reap).
    """
    try:
        os.kill(pid, 0)  # signal 0 = existence check, no signal sent
    except ProcessLookupError:
        return True  # definitively dead
    except Exception:
        # PermissionError, recycled-pid uncertainty, etc. → indeterminate.
        # Err toward a miss: treat as alive.
        return False
    else:
        return False  # pid exists → alive


# ---------------------------------------------------------------------------
# Per-org sweep
# ---------------------------------------------------------------------------

def _sweep_org_zombies(
    db: Database,
    *,
    now: datetime,
    uptime: float,
    warm_up_seconds: float,
    orchestrator: Orchestrator | None = None,
    queue: TaskQueue | None = None,
    deferred_child_worktrees: list[TaskRecord] | None = None,
) -> None:
    """Sweep one org for zombie tasks.

    The periodic caller runs DB/lifecycle work natively. TaskQueue marshals raw
    puts to its loop; child hooks and captured root cleanup remain deferred.
    Synchronous callers retain the original inline hook behavior.
    """
    # Warm-up grace: don't trust staleness until daemon has been up >= 1
    # heartbeat interval. Prevents false-reaping freshly-spawned sessions
    # whose heartbeat hasn't been stamped yet after a boot.
    from runtime.orchestrator.run_step import _capture_root_worktree_transition, _root_worktree_batch, _RootWorktreeTransitions, _ROOT_WORKTREE_OWNER_EVENTS
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    root_delivery = dict(orch=orchestrator, events=root_transitions, active=True, teardown_incomplete=False)
    root_token = _ROOT_WORKTREE_OWNER_EVENTS.set(root_delivery)
    try:
        if uptime < warm_up_seconds:
            return

        audit = AuditLogger(db)

        for task_id in db.get_nonterminal_task_ids():
            t = db.get_task(task_id)
            if t is None:
                continue

            from runtime.orchestrator.task_pause import ordinary_unknown_owner, pause_deferred_owner
            unknown_owner = ordinary_unknown_owner(db, t)
            if pause_deferred_owner(db, task_id) and unknown_owner is None:
                # Startup may have seen a live process or a held root. Reuse
                # the same narrow observation for flagging and TTL, never
                # for ordinary cancellation or a new v2 decision.
                unknown_owner = ordinary_unknown_owner(db, t, refusal_only=True)
                if orchestrator is None or unknown_owner is None:
                    continue
            from runtime.workflows.recovery import classify_task
            ownership = classify_task(db, task_id, org_slug=getattr(orchestrator, "_slug", None))
            if ownership.kind != "legacy":
                # TTL/dead PID are never proof of workflow host quiescence.
                continue

            # ── STATE ALLOWLIST (requirement 3) ──
            # Explicit allowlist: in_progress + block_kind NULL. Never touch a
            # healthy in_progress (fresh heartbeat), nor any blocked/terminal task.
            if t.status != TaskStatus.IN_PROGRESS or t.block_kind is not None:
                continue

            # ── PREDICATE (AND-gate) ──
            # All must hold to even consider a task as zombie.

            # 1. Stale heartbeat — must be older than STALE_HEARTBEAT_SECONDS.
            if t.last_heartbeat is None:
                continue  # err toward miss — can't determine staleness
            hb_age = (now - t.last_heartbeat).total_seconds()
            if hb_age < STALE_HEARTBEAT_SECONDS:
                # Heartbeat is fresh → healthy. If previously flagged, clear.
                if t.zombie_flagged_at is not None:
                    with unknown_owner.writer(allow_result=True, require_dead=False) if unknown_owner is not None else nullcontext(True) as current_owner:
                        if not current_owner:
                            continue
                        db.update_task(task_id, zombie_flagged_at=None)
                        audit.log_zombie_cleared(
                            task_id, t.assigned_agent or "unknown",
                        )
                continue

            # 2. Dead executor pid — must be definitively not alive.
            if t.executor_pid is None and unknown_owner is None:
                continue  # err toward miss — can't probe
            if not (unknown_owner.process_dead() if unknown_owner is not None else _pid_is_dead(t.executor_pid)):
                # Pid is alive (or indeterminate). If previously flagged, clear.
                if t.zombie_flagged_at is not None:
                    with unknown_owner.writer(allow_result=True, require_dead=False) if unknown_owner is not None else nullcontext(True) as current_owner:
                        if not current_owner:
                            continue
                        db.update_task(task_id, zombie_flagged_at=None)
                        audit.log_zombie_cleared(
                            task_id, t.assigned_agent or "unknown",
                        )
                continue

            # ── PREDICATE MATCHED — task is a zombie candidate ──

            # Determine fingerprint tier: is there an unconsumed task_result
            # from the current session?
            fingerprint = None
            if t.current_session_id is not None and t.assigned_agent is not None:
                fingerprint = db.get_callback_result_row(
                    task_id, t.assigned_agent, t.current_session_id,
                )

            if unknown_owner is not None and unknown_owner.refusal_generation is not None and fingerprint is not None:
                continue  # A concurrent callback owns consumption.

            # Tier-based TTL selection (requirement 2: fingerprint-tiered confidence)
            if fingerprint is not None:
                ttl = FLAG_TTL_FINGERPRINT_SECONDS  # shorter — high confidence
            else:
                ttl = FLAG_TTL_NO_FINGERPRINT_SECONDS  # longer — conservative

            agent = t.assigned_agent or "unknown"
            policy_family = _session_policy_family(db, t)

            if t.zombie_flagged_at is None:
                # ── FIRST DETECTION: FLAG only, do NOT cancel ──
                with unknown_owner.writer(allow_result=True) if unknown_owner is not None else nullcontext(True) as current_owner:
                    if not current_owner:
                        continue
                    db.update_task(task_id, zombie_flagged_at=now.isoformat())
                    audit.log_zombie_flagged(task_id, agent)
            else:
                # ── ALREADY FLAGGED ──
                # If a task_result fingerprint appears on an already-flagged zombie,
                # treat it as recovery IMMEDIATELY (recovery contract).
                # A real result is never a false-reap — honoring it immediately is
                # the safe direction (founder-approved loss function, THR-090 seq12).
                # Design note: merely clearing zombie_flagged_at without consuming
                # would re-flag next tick (task still in_progress + stale-hb +
                # dead-pid), so clear MUST be paired with consumption.
                if fingerprint is not None:
                    if orchestrator is not None:
                        consumption = _consume_zombie_fingerprint(
                            db, task_id, fingerprint, t, orchestrator,
                        )
                        from runtime.orchestrator.run_step import _HumanFailedRecoveryOperation
                        if isinstance(consumption, _HumanFailedRecoveryOperation) or consumption == "lost_owner":
                            # The exact selected operation owns legacy bookkeeping;
                            # pending/loss must never clear through this fallback.
                            continue
                        if unknown_owner is not None:
                            unknown_owner.settle()
                        if policy_family == "v2":
                            # The real common consumer committed first.  The
                            # Database-owned CAS now re-reads the exact immutable
                            # result/session binding, v2 consumption receipt,
                            # owner/session and original marker under
                            # BEGIN IMMEDIATE.  A race preserves the winner.
                            db.consume_v2_fingerprint_and_clear_zombie(
                                task_id=task_id,
                                expected_agent=agent,
                                expected_session_id=t.current_session_id or "",
                                result_id=fingerprint.get("id"),
                                expected_zombie_flagged_at=t.zombie_flagged_at,
                            )
                        elif policy_family == "legacy_or_none":
                            _clear_matching_zombie_flag(db, t)
                        # Malformed/mixed binding: the real consumer already
                        # failed closed; never clear through a legacy fallback.
                    # No orchestrator (unit-test context): leave flagged, retry
                    # next sweep when orchestrator is present.
                    continue
                # No fingerprint — check TTL for cancel.
                # zombie_flagged_at is parsed from TEXT column by Pydantic.
                # It may be a datetime object or a string.
                flag_time: datetime
                if isinstance(t.zombie_flagged_at, datetime):
                    flag_time = t.zombie_flagged_at
                else:
                    flag_time = datetime.fromisoformat(t.zombie_flagged_at)
                if (now - flag_time).total_seconds() >= ttl:
                    if unknown_owner is not None and unknown_owner.refusal_generation is not None:
                        from runtime.orchestrator.task_pause import close_unknown_refusal
                        close_unknown_refusal(orchestrator, unknown_owner)
                        continue
                    from runtime.orchestrator.run_step import _close_invalid_escalation
                    if orchestrator is not None and _close_invalid_escalation(
                            orchestrator, t, unknown_owner=unknown_owner):
                        continue
                    if policy_family == "malformed":
                        continue
                    if policy_family == "v2":
                        with _capture_root_worktree_transition(orchestrator, task_id, '_sweep_org_zombies.v2', root_transitions):
                            committed = db.cancel_zombie_without_fingerprint(
                                task_id=task_id,
                                expected_agent=agent,
                                expected_session_id=t.current_session_id or "",
                                expected_zombie_flagged_at=t.zombie_flagged_at,
                                cancelled_at=now.isoformat(),
                            )
                        if committed and orchestrator is not None:
                            from runtime.orchestrator.run_step import (
                                _enqueue_parent_if_waiting,
                                _reclaim_terminal_task_worktree,
                            )
                            _enqueue_parent_if_waiting(orchestrator, task_id)
                            if t.parent_task_id is not None and deferred_child_worktrees is not None:
                                deferred_child_worktrees.append(t)
                            else:
                                _reclaim_terminal_task_worktree(orchestrator, task_id, original_task=t)
                        continue
                    # TTL expired — cancel.
                    # THR-079 ruling: no auto-revisit. Cancel via the existing
                    # cancelled status transition, routed through shared
                    # terminal side-effects so a delegated parent parked on
                    # this child is woken (code_reviewer FIX 2).
                    with (unknown_owner.writer() if unknown_owner is not None else nullcontext(True)) as current_owner, db._lock:
                        if not current_owner:
                            continue
                        if (t.task_type == "task" and t.parent_task_id is None and t.current_session_id
                                and (db.get_task(task_id) != t
                                     or db.get_callback_result_id(task_id, agent, t.current_session_id) is not None
                                     or db._escalation_refusal(task_id, agent, t.current_session_id, t.orchestration_step_count))):
                            continue  # The new owner, result or refusal wins over this stale flag.
                        with _capture_root_worktree_transition(orchestrator, task_id, '_sweep_org_zombies.legacy', root_transitions):
                            db.update_task(
                                task_id,
                                status=TaskStatus.CANCELLED,
                                cancelled_at=now.isoformat(),
                                completed_at=now.isoformat(),
                                block_kind=None,
                                note="zombie reaped: session died without completing",
                            )
                        audit.log_zombie_cancelled(task_id, agent)
                    if unknown_owner is not None:
                        unknown_owner.settle()
                    if orchestrator is not None:
                        from runtime.orchestrator.run_step import (
                            _enqueue_parent_if_waiting,
                            _reclaim_terminal_task_worktree,
                        )
                        _enqueue_parent_if_waiting(orchestrator, task_id)
                        if t.parent_task_id is not None and deferred_child_worktrees is not None:
                            deferred_child_worktrees.append(t)
                        else:
                            _reclaim_terminal_task_worktree(orchestrator, task_id, original_task=t)
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        root_delivery['active'] = False
        _ROOT_WORKTREE_OWNER_EVENTS.reset(root_token)
        _root_worktree_batch(orchestrator, root_transitions,
            teardown_incomplete=root_tail_failed or root_delivery['teardown_incomplete'])


# ---------------------------------------------------------------------------
# Fingerprint consumption
# ---------------------------------------------------------------------------

def _clear_matching_zombie_flag(db: Database, task: TaskRecord) -> None:
    """Consumption may have lost its owner or published after commit."""
    with db._lock:
        current = db.get_task(task.id)
        if (current is not None and current.cancelled_at is None
                and current.assigned_agent == task.assigned_agent
                and current.current_session_id == task.current_session_id
                and current.zombie_flagged_at == task.zombie_flagged_at
                and current.zombie_flagged_at is not None):
            db.update_task(task.id, zombie_flagged_at=None)
            AuditLogger(db).log_zombie_cleared(task.id, task.assigned_agent or "unknown")


def _consume_zombie_fingerprint(
    db: Database,
    task_id: str,
    fingerprint: dict,
    task: TaskRecord,
    orchestrator: Orchestrator,
) -> object:
    """Consume an orphaned task_result discovered by the ongoing zombie reaper.

    As at startup, select the accepted recovery before ordinary effects.
    Leave human-leaf bookkeeping with the common consumer below.
    """
    from runtime.orchestrator.run_step import (
        _consume_accepted_completion_recovery, _consume_completion_report,
        _read_accepted_result, _recovery_diagnostic,
    )
    with db.coherent_read_view():
        if (db.get_task(task_id) != task or task.cancelled_at is not None
                or (fingerprint["task_id"], fingerprint["agent"], fingerprint["session_id"])
                != (task_id, task.assigned_agent, task.current_session_id)):
            return "lost_owner"
        # An accepted session with a broken result join cannot become ordinary.
        accepted = None
        if db.fetch_one_readonly(
            "SELECT 1 FROM task_completion_recoveries WHERE recovery_session_id=? AND state='callback_accepted'",
            (task.current_session_id,),
        ):
            accepted = db.get_accepted_task_completion_recovery_result(task_id=task_id, agent=task.assigned_agent)
            if accepted is None or accepted["id"] != fingerprint["id"]:
                return "lost_owner"

    orphaned_report = _read_accepted_result(orchestrator, task_id, accepted or fingerprint)
    if orphaned_report is None:
        return "lost_owner"
    structured = orphaned_report.decision and orphaned_report.decision.escalation
    if accepted is not None and (
        structured or (orphaned_report.status == "blocked" and orphaned_report.waiting_on_job_ids)
        or _recovery_diagnostic(orchestrator, task, orphaned_report)
    ):
        return _consume_accepted_completion_recovery(
            orchestrator, task_id, orphaned_report, agent=task.assigned_agent,
            session_id=task.current_session_id, result_row_id=accepted["id"])
    if structured:
        db.log_escalation_completion_once(orphaned_report, fingerprint["id"])

    return _consume_completion_report(
        orchestrator, task_id, orphaned_report,
        result_row_id=fingerprint.get("id"),
        recovery_reentry=True,
        reclaim_terminal_worktree=False,
        after_human_recovery=lambda: _clear_matching_zombie_flag(db, task),
    )


# ---------------------------------------------------------------------------
# Periodic loop
# ---------------------------------------------------------------------------

async def zombie_reaper_loop(
    state: DaemonState,
    *,
    interval_seconds: int = REAPER_INTERVAL_SECONDS,
) -> None:
    """Periodic zombie-task reaper loop (THR-090 Track B).

    Runs per-org sweep on every tick. Mirrors the work_hours_scheduler_loop /
    dream_scheduler_loop pattern: asyncio.sleep interval, per-org iteration,
    metrics recording. Registered in runtime/daemon/app.py _lifespan alongside
    the existing scheduler tasks.
    """
    boot_time = _time.monotonic()
    warm_up_seconds = HEARTBEAT_INTERVAL_SECONDS  # 30s post-boot grace

    # Startup already settles closed visits and publishes after wiring. Do
    # not repeat synchronous history scans in the ASGI startup completion turn.
    await asyncio.sleep(interval_seconds)
    first_sweep = True
    while True:
        t0 = _time.monotonic()
        now = datetime.now(timezone.utc)
        uptime = t0 - boot_time

        for org in list(state.orgs_snapshot().values()):
            with org._runner_lifetime() as admitted:
                if not admitted:
                    continue
                # Independent business settlement/publication/alarm boundaries run
                # even when ordinary reaping or another workflow owner fails.
                from runtime.workflows.sequential_settlement import sweep_sequential
                await sweep_sequential(org, state.queue)
                try:
                    from runtime.orchestrator.task_pause import discover_pause_work
                    await discover_pause_work(org, state.queue)
                    from runtime.orchestrator.run_step import (
                        _defer_root_worktree_batches, _RootWorktreeTransitions,
                        _await_root_worktree_batch, _await_terminal_task_worktree,
                    )
                    root_transitions = _RootWorktreeTransitions()
                    child_worktrees = []
                    root_tail_failed = False
                    try:
                        with _defer_root_worktree_batches(org.orchestrator, root_transitions) as delivery:
                            await joined_thread(_sweep_org_zombies,
                                org.db, now=now, uptime=uptime,
                                warm_up_seconds=warm_up_seconds,
                                orchestrator=org.orchestrator, queue=state.queue,
                                deferred_child_worktrees=child_worktrees,
                            )
                        for task in child_worktrees:
                            await _await_terminal_task_worktree(org.orchestrator, task.id)
                    except BaseException:
                        root_tail_failed = True
                        raise
                    finally:
                        if root_transitions:
                            await _await_root_worktree_batch(org.orchestrator, root_transitions,
                                teardown_incomplete=root_tail_failed or delivery['teardown_incomplete'])
                except Exception:
                    logger.exception(
                        "zombie reaper sweep failed for org %s", org.slug,
                    )

        if first_sweep:
            from runtime.daemon.__main__ import _startup_log
            _startup_log('reaper_first_sweep', 'complete', t0)
            first_sweep = False
        duration = _time.monotonic() - t0
        state.metrics_registry.record_loop_tick(
            "zombie_reaper", interval_seconds, duration,
        )
        await asyncio.sleep(interval_seconds)
