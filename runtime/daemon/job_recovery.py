"""Bounded, non-signalling recovery of retained jobs and persisted waiters."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import time
from typing import Any

from runtime.daemon import jobs_runner
from runtime.daemon.job_settlement import notify_settled_job, recover_dead_retained_job
from runtime.infrastructure.async_work import joined_thread

logger = logging.getLogger(__name__)
RECOVERY_INTERVAL_SECONDS = 30
MAX_JOB_LIST_BYTES = 8192
MAX_JOB_IDS = 64


def waiter_job_ids(raw: str | None) -> list[str] | None:
    """Bound before decoding; malformed lists never reach the noisy predicate."""
    if not isinstance(raw, str) or len(raw) > MAX_JOB_LIST_BYTES or len(raw.encode()) > MAX_JOB_LIST_BYTES:
        return None
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if (not isinstance(values, list) or not 0 < len(values) <= MAX_JOB_IDS
            or any(not isinstance(value, str) or not value or len(value) > 128 for value in values)):
        return None
    return values


@dataclass
class _Cursor:
    general: str = ''
    priority: str = ''
    priority_offset: int = 0
    waiter: str = ''
    lane: int = 0
    waiter_first: bool = False
    retirement_first: bool = False


class JobRecovery:
    """One serial owner; cursors store continuation keys, never row backlogs."""

    def __init__(self) -> None:
        self._org = ''
        self._cursors: dict[object, _Cursor] = {}

    @staticmethod
    def _waiter_page(db: Any, cursor: str) -> list:
        # Only one metadata row per slot; oversized payloads never leave SQL.
        return db.fetch_all_readonly("""SELECT id,status,block_kind,cancelled_at,
            CASE WHEN length(CAST(blocked_on_job_ids AS BLOB))<=8192
                THEN blocked_on_job_ids END AS jobs
            FROM tasks WHERE id>? AND status='in_progress'
                AND block_kind='blocked_on_job' AND cancelled_at IS NULL
            ORDER BY id LIMIT 1""", (cursor,))

    def _next_job(self, org: Any, cursor: _Cursor, deadline: float) -> str | None:
        db = org.db
        priority = cursor.lane != 3
        cursor.lane = (cursor.lane + 1) % 4
        if priority:
            # At most four projections/status lookups per priority slot.
            # Terminal-job waiters belong to the independent retry lane; they
            # must not occupy all running slots while their hints are queued.
            for _ in range(4):
                if time.monotonic() >= deadline:
                    return None
                rows = self._waiter_page(db, cursor.priority)
                if not rows:
                    cursor.priority, cursor.priority_offset = '', 0
                    break
                row = rows[0]
                if (row['status'] != 'in_progress' or row['block_kind'] != 'blocked_on_job'
                        or row['cancelled_at'] is not None):
                    cursor.priority, cursor.priority_offset = row['id'], 0
                    continue
                ids = waiter_job_ids(row['jobs'])
                offset = cursor.priority_offset
                if ids is None or offset >= len(ids):
                    cursor.priority, cursor.priority_offset = row['id'], 0
                    return None
                result = ids[offset]
                if offset + 1 < len(ids):
                    cursor.priority_offset += 1
                else:
                    cursor.priority, cursor.priority_offset = row['id'], 0
                if db.get_job_status(result) == 'running':
                    return result
            else:
                return None
        if time.monotonic() >= deadline:
            return None
        rows = db.fetch_all_readonly("SELECT id,status FROM jobs WHERE id>? AND status='running' ORDER BY id LIMIT 1",
                                     (cursor.general,))
        if not rows:
            cursor.general = ''
            return None
        cursor.general = rows[0]['id']
        return cursor.general if rows[0]['status'] == 'running' else None

    async def run_pass(self, state: Any) -> None:
        deadline = time.monotonic() + 1
        orgs = state.orgs_snapshot()
        # Drop detached attachments. A newly attached DB starts its own cursors.
        self._cursors = {db: c for db, c in self._cursors.items() if any(o.db is db for o in orgs.values())}
        slugs = sorted(orgs)
        selected = [s for s in slugs if s > self._org] + [s for s in slugs if s <= self._org]
        if selected:
            self._org = selected[0]  # Rotate the FIRST org even after two visits.
        for slug in selected[:2]:
            if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                break
            org = orgs[slug]
            db = org.db
            cursor = self._cursors.setdefault(db, _Cursor())
            waiter_first = cursor.waiter_first
            cursor.waiter_first = not waiter_first
            with org._runner_lifetime() as admitted:
                if not admitted:
                    continue
                # Alternate which independent lane owns the first opportunity;
                # a slow positive candidate cannot starve durable waiter retries.
                failure_logged = False
                lanes: tuple[str, ...] = ('waiter', 'running') if waiter_first else ('running', 'waiter')
                with jobs_runner._REGISTRATION_LOCK:
                    if getattr(db, '_cancelled_job_retirements', None):
                        # Alternate with both ordinary first opportunities.
                        cursor.retirement_first = not cursor.retirement_first
                        if cursor.retirement_first:
                            lanes = ('retire', *lanes)
                            cursor.waiter_first = waiter_first
                        else:
                            lanes = (*lanes, 'retire')
                for lane in lanes:
                    seen: set[str] = set()
                    for _ in range({'waiter': 2, 'running': 4, 'retire': 1}[lane]):
                        if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                            break
                        try:
                            if lane == 'retire':
                                await self._retire_one(org)
                                continue
                            if lane == 'waiter':
                                await joined_thread(self._retry_waiter, org, cursor)
                                continue
                            receipt = await joined_thread(self._candidate, org, cursor, seen, deadline)
                            if (receipt is not None and time.monotonic() < deadline
                                    and not jobs_runner._JOBS_SHUTTING_DOWN and org.db is db):
                                job_id, reason = receipt
                                await notify_settled_job(org, job_id, reason, wake_waiters=False)
                        except Exception:
                            if not failure_logged:
                                logger.exception('Job recovery %s unavailable in org %s', lane, slug)
                                failure_logged = True

    @staticmethod
    async def _retire_one(org: Any) -> None:
        # Only the original done callback can enqueue a released registration.
        # No asyncio task inspection or scan of unrelated live registrations.
        from runtime.workflows.sequential_jobs import _retire_original, cancel_recheck
        with jobs_runner._REGISTRATION_LOCK:
            pending = getattr(org.db, '_cancelled_job_retirements', None)
            if not pending:
                return
            original = next(iter(pending))
            owner = pending[original]
            pending.move_to_end(original)
        if owner.org is org and await joined_thread(_retire_original, owner, original):
            await joined_thread(cancel_recheck, org, original.task_id)

    def _retry_waiter(self, org: Any, cursor: _Cursor) -> None:
        rows = self._waiter_page(org.db, cursor.waiter)
        if not rows:
            cursor.waiter = ''
            return
        cursor.waiter = rows[0]['id']  # Advance even malformed/held/failed rows.
        from runtime.infrastructure.task_pause_controls import PauseControlError
        from runtime.orchestrator.team_move import DeferredTeamMove
        try:
            if (rows[0]['status'] == 'in_progress' and rows[0]['block_kind'] == 'blocked_on_job'
                    and rows[0]['cancelled_at'] is None):
                jobs_runner.retry_terminal_job_waiter(org, cursor.waiter, rows[0]['jobs'])
        except (DeferredTeamMove, PauseControlError):
            pass  # A current hold or unavailable evidence remains quiet/retryable.

    def _candidate(self, org: Any, cursor: _Cursor, seen: set[str], deadline: float) -> tuple[str, str] | None:
        job_id = self._next_job(org, cursor, deadline)
        if job_id is None or job_id in seen or time.monotonic() >= deadline:
            return None
        seen.add(job_id)
        record = org.db.get_job(job_id)
        if record is None or record.status.value != 'running':
            return None
        reason = recover_dead_retained_job(org, record, admission_deadline=deadline)
        return (job_id, reason) if reason is not None else None


async def job_recovery_loop(state: Any) -> None:
    """Readiness never awaits the initial pass; cancellation joins native work."""
    recovery = JobRecovery()
    while True:
        await recovery.run_pass(state)
        await asyncio.sleep(RECOVERY_INTERVAL_SECONDS)
