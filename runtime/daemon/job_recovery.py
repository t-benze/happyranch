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
    first: int = 0
    pending: int = 0
    pending_upper: int = 0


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
        lane = cursor.lane
        cursor.lane = (lane + 1) % 4
        if lane != 3:
            # Per org: 4+3+3 priority probes (two rows each), up to four
            # general fallbacks and four selections, two waiter projections
            # and two pending pairs (upper and key). An empty priority page
            # costs no row, so each fallback there replaces a probe pair.
            # Terminal-job waiters belong to the independent retry lane; they
            # must not occupy all running slots while their hints are queued.
            for _ in range(4 if lane == 0 else 3):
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
            with org._runner_lifetime() as admitted:
                if not admitted:
                    continue
                # Alternate which independent lane owns the first opportunity;
                # a slow positive candidate cannot starve durable waiter retries.
                failure_logged = False
                lanes = ('running', 'waiter', 'pending', 'retire')
                first = cursor.first
                cursor.first = (first + 1) % len(lanes)
                for lane in lanes[first:] + lanes[:first]:
                    seen: set[str] = set()
                    for _ in range({'waiter': 2, 'running': 4, 'pending': 2, 'retire': 1}[lane]):
                        if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                            break
                        try:
                            if lane == 'pending':
                                if not await joined_thread(self._pending_one, org, cursor, deadline):
                                    break
                                continue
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
    def _pending_one(org: Any, cursor: _Cursor, deadline: float) -> bool:
        """Seek one never-started job. Advance past damage and freeze the sweep."""
        from runtime.workflows.sequential_jobs import retire_pending_job
        db = org.db
        if not cursor.pending_upper:
            rows = db.fetch_all_readonly(
                "SELECT rowid FROM jobs INDEXED BY jobs_status_idx WHERE status='pending' ORDER BY rowid DESC LIMIT 1")
            if not rows:
                return False
            cursor.pending_upper = rows[0][0]
        rows = db.fetch_all_readonly(
            "SELECT rowid, CASE WHEN typeof(id)='text' AND length(CAST(id AS BLOB)) BETWEEN 1 AND 512 THEN id END, "
            "CASE WHEN typeof(task_id)='text' AND length(CAST(task_id AS BLOB)) BETWEEN 1 AND 128 THEN task_id END "
            "FROM jobs INDEXED BY jobs_status_idx WHERE status='pending' AND rowid>? AND rowid<=? "
            "ORDER BY rowid LIMIT 1", (cursor.pending, cursor.pending_upper))
        if not rows:
            cursor.pending = cursor.pending_upper = 0
            return False
        cursor.pending, jid, task_id = rows[0]
        more = cursor.pending < cursor.pending_upper
        if not more:
            cursor.pending = cursor.pending_upper = 0
        if jid and task_id and org.db is db and time.monotonic() < deadline:
            retire_pending_job(org, task_id, jid, deadline=deadline)
        return more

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
