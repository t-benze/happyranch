"""Startup-only workflow degradation; incomplete reads never issue a certificate."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from runtime.infrastructure.async_work import joined_thread
from runtime.workflows._read_exhaustion import ReadExhaustion, exhausted
from runtime.workflows.sequential_history import _ReadBudget

LOG = logging.getLogger(__name__)
BACKGROUND_SECONDS = 60.0
PENDING = 'coding_startup_validation_pending'
EXHAUSTED = 'coding_startup_validation_exhausted'


def deadline_interrupt(error: BaseException) -> bool:
    """Only the original sequential progress handler's deadline is degradable."""
    if not (isinstance(error, sqlite3.OperationalError)
            and getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_INTERRUPT):
        return False
    cause = error.__cause__
    return (isinstance(cause, ReadExhaustion) and type(cause.allowance) is _ReadBudget
            and cause.dimension == 'deadline' and cause.code == 'interrupted')


def reason(db: Any) -> str | None:
    owner = getattr(db, '_coding_startup_validation', None)
    return owner.reason if owner is not None else None


def require_ready(db: Any) -> None:
    if cause := reason(db):
        from runtime.workflows.sequential_engine import SequentialRefusal
        raise SequentialRefusal(cause)


@dataclass
class CodingStartupValidation:
    path: Path
    slug: str
    identity: tuple[int, int]
    reason: str | None = PENDING
    seconds: float | None = None
    task: asyncio.Task | None = None

    @classmethod
    def defer(cls, db: Any, slug: str) -> CodingStartupValidation:
        """Positive structure admission only; no installation or data certificate."""
        from runtime.workflows.sequential_history import read_sequential_layout
        layout = read_sequential_layout(db._conn)
        if not layout.sequential or layout.ownership != 2:
            raise ValueError('workflow_schema_object_set_mismatch')
        path = Path(db.db_path).resolve(strict=True)
        info = path.stat()
        owner = cls(path, slug, (info.st_dev, info.st_ino))
        db._coding_startup_validation = owner
        LOG.warning('coding_startup_validation org=%s reason=%s budget_seconds=%s',
                    slug, PENDING, BACKGROUND_SECONDS)
        return owner

    def _identity(self) -> None:
        info = self.path.stat()
        if (info.st_dev, info.st_ino) != self.identity:
            raise ValueError('workflow_load_attachment_changed')

    def validate(self) -> None:
        """One complete same-snapshot read on a privately owned RO connection."""
        from runtime.workflows.sequential_history import read_sequential_history
        started = time.monotonic()
        deadline = started + BACKGROUND_SECONDS
        self._identity()
        conn = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA query_only=ON')
            self._identity()
            history = read_sequential_history(conn, expected_org_slug=self.slug, deadline=deadline, startup=True)
            if (not history.layout.sequential or history.layout.ownership != 2
                    or history.retained is None or history.retained[1] is None):
                raise ValueError('workflow_schema_object_set_mismatch')
            self._identity()
            if time.monotonic() >= deadline:
                raise TimeoutError(EXHAUSTED)
        finally:
            conn.close()
            self.seconds = time.monotonic() - started

    def event(self, outcome: str) -> None:
        """Use the existing daemon-operation audit row shape on a bounded writer."""
        from runtime.infrastructure.db.audit import AuditMixin

        class Writer(AuditMixin):
            def __init__(self, conn: sqlite3.Connection) -> None:
                self._conn = conn
                self._lock = threading.RLock()

        deadline = time.monotonic() + .5
        self._identity()
        conn = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=0)
        try:
            conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            self._identity()
            Writer(conn).insert_audit_log('', 'daemon', 'workflow_startup_validation', {
                'org_slug': self.slug, 'outcome': outcome, 'reason': self.reason,
                'budget_seconds': BACKGROUND_SECONDS, 'validation_seconds': self.seconds,
            })
        finally:
            conn.close()

    def finish(self, org: Any) -> None:
        """Resume the original startup writers only after complete validation.

        Structure admission already proved the team-move/ownership extensions
        exist, so their installation would write nothing. Cutover recovery and
        missing preset registration retain their own ordinary finite readers;
        the 60-second read never owns the shared DB lock.
        """
        from runtime.workflows.cutover import WorkflowCutoverStore
        from runtime.workflows.sequential_builtin import SequentialBuiltinStore
        with org.db._lock:
            row = org.db._conn.execute('SELECT state FROM workflow_cutover_state WHERE singleton=1').fetchone()
        if row is not None and row[0] in (
                'enable_requested', 'compatibility_verified', 'disable_requested', 'draining'):
            WorkflowCutoverStore(org.db, org_slug=org.slug).recover_authorized()
        SequentialBuiltinStore(org).ensure_registered()

    async def run(self, state: Any, org: Any) -> None:
        # The normal runner registry prevents detach/close until this original
        # worker, including its private connection close, has actually exited.
        with org._runner_lifetime() as admitted:
            if not admitted:
                return
            try:
                await joined_thread(self.event, 'degraded')
            except Exception:
                LOG.error('coding_startup_validation org=%s reason=event_unavailable', self.slug)
            try:
                await joined_thread(self.validate)
                await joined_thread(self.finish, org)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if exhausted(exc) or isinstance(exc, TimeoutError):
                    self.reason = EXHAUSTED
                else:
                    from runtime.daemon.state import _startup_failure_reason
                    org._startup_authority_error = exc
                    org._startup_publication_held = True
                    state._hold_startup_orgs({org.slug: _startup_failure_reason(exc)})
                    if coordinator := getattr(state, 'profile_coordinator', None):
                        coordinator._startup_unknown = True
                    self.reason = 'coding_startup_validation_invalid'
                LOG.error('coding_startup_validation org=%s reason=%s seconds=%s',
                          self.slug, self.reason, self.seconds)
            else:
                self.reason = None
                LOG.info('coding_startup_validation org=%s reason=validated seconds=%.6f',
                         self.slug, self.seconds)
            try:
                await joined_thread(self.event, 'validated' if self.reason is None else 'unavailable')
            except Exception:
                LOG.error('coding_startup_validation org=%s reason=event_unavailable', self.slug)

            if self.reason is None:
                from runtime.daemon.queue import _AttachmentNotificationQueue
                loop = asyncio.get_running_loop()
                # Validation can finish before initial thread wiring. Resume
                # its original publisher with the same queues and native owner.
                org.orchestrator.attach_thread_queue(org.thread_queue, loop, rediscover=False)
                queue = _AttachmentNotificationQueue(state.queue, loop, org.thread_queue)
                try:
                    await joined_thread(org.orchestrator._rediscover_returned, queue=queue)
                finally:
                    await queue.join_puts()

    def start(self, state: Any, org: Any) -> None:
        if self.task is None:
            self.task = asyncio.create_task(self.run(state, org), name=f'coding-startup:{self.slug}')
