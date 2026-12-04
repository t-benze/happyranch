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


class JobRecovery:
    """One serial owner; cursors store continuation keys, never row backlogs."""

    def __init__(self) -> None:
        self._org = ''
        self._cursors: dict[object, _Cursor] = {}

    @staticmethod
    def _waiter_page(db: Any, cursor: str) -> list:
        # Only one metadata row per slot; oversized payloads never leave SQL.
        return db.fetch_all_readonly("""SELECT id,
            CASE WHEN length(CAST(blocked_on_job_ids AS BLOB))<=8192
                THEN blocked_on_job_ids END AS jobs
            FROM tasks WHERE id>? AND status='in_progress'
            AND block_kind='blocked_on_job' AND cancelled_at IS NULL
            ORDER BY id LIMIT 1""", (cursor,))

    def _next_job(self, org: Any, cursor: _Cursor) -> str | None:
        db = org.db
        priority = cursor.lane != 3
        cursor.lane = (cursor.lane + 1) % 4
        if priority:
            rows = self._waiter_page(db, cursor.priority)
            if rows:
                row = rows[0]
                ids = waiter_job_ids(row['jobs'])
                offset = cursor.priority_offset
                # A multi-job waiter consumes one slot per referenced job.
                if ids is not None and offset < len(ids):
                    result = ids[offset]
                    if offset + 1 < len(ids):
                        cursor.priority_offset += 1
                    else:
                        cursor.priority, cursor.priority_offset = row['id'], 0
                    return result
                cursor.priority, cursor.priority_offset = row['id'], 0
                return None
            cursor.priority, cursor.priority_offset = '', 0
        rows = db.fetch_all_readonly("SELECT id FROM jobs WHERE id>? AND status='running' ORDER BY id LIMIT 1",
                                     (cursor.general,))
        if not rows:
            cursor.general = ''
            return None
        cursor.general = rows[0]['id']
        return cursor.general

    async def run_pass(self, state: Any) -> None:
        deadline = time.monotonic() + 1
        orgs = state.orgs_snapshot()
        # Drop detached attachments. A newly attached DB starts its own cursors.
        self._cursors = {db: c for db, c in self._cursors.items() if any(o.db is db for o in orgs.values())}
        slugs = sorted(orgs)
        selected = [s for s in slugs if s > self._org] + [s for s in slugs if s <= self._org]
        for slug in selected[:2]:
            if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                break
            self._org = slug
            org = orgs[slug]
            cursor = self._cursors.setdefault(org.db, _Cursor())
            with org._runner_lifetime() as admitted:
                if not admitted:
                    continue
                seen: set[str] = set()
                for _ in range(4):
                    if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                        break
                    try:
                        receipt = await joined_thread(self._candidate, org, cursor, seen)
                        if receipt is not None and time.monotonic() < deadline and not jobs_runner._JOBS_SHUTTING_DOWN:
                            job_id, reason = receipt
                            # Waiters use the same bridge via bounded durable
                            # rediscovery. Lost hints never own correctness.
                            await notify_settled_job(org, job_id, reason, wake_waiters=False)
                    except Exception:
                        logger.exception('Job recovery candidate unavailable in org %s', slug)

                # The waiter lane uses its own finite slots.
                # These four slots cannot be consumed by unprovable running rows.
                for _ in range(2):
                    if time.monotonic() >= deadline or jobs_runner._JOBS_SHUTTING_DOWN:
                        break
                    try:
                        await joined_thread(self._retry_waiter, org, cursor)
                    except Exception:
                        logger.exception('Job recovery waiter unavailable in org %s', slug)

    def _retry_waiter(self, org: Any, cursor: _Cursor) -> None:
        rows = self._waiter_page(org.db, cursor.waiter)
        if not rows:
            cursor.waiter = ''
            return
        cursor.waiter = rows[0]['id']  # Advance even malformed/held/failed rows.
        jobs_runner.retry_terminal_job_waiter(org, cursor.waiter, rows[0]['jobs'])

    def _candidate(self, org: Any, cursor: _Cursor, seen: set[str]) -> tuple[str, str] | None:
        job_id = self._next_job(org, cursor)
        if job_id is None or job_id in seen:
            return None
        seen.add(job_id)
        record = org.db.get_job(job_id)
        if record is None or record.status.value != 'running':
            return None
        reason = recover_dead_retained_job(org, record)
        return (job_id, reason) if reason is not None else None


async def job_recovery_loop(state: Any) -> None:
    """Readiness never awaits the initial pass; cancellation joins native work."""
    recovery = JobRecovery()
    while True:
        await recovery.run_pass(state)
        await asyncio.sleep(RECOVERY_INTERVAL_SECONDS)
