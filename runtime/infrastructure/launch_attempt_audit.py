"""Forward-only native launch observations, written off the launch thread.

One bounded queue, one sink worker and one expiry observer per process. A hung
sink consumes that worker. Shared-DB single-row contention remains possible.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from runtime.infrastructure.audit_logger import AuditLogger

KINDS = frozenset({'task', 'thread', 'dream', 'wake', 'schedule'})
PREFIX = 'native_launch_attempt_'
ACTIONS = tuple(PREFIX + phase for phase in ('eligible', 'started', 'failed_before_start'))
MAX_PENDING = 256
WRITE_BUDGET_SECONDS = 0.1


@dataclass(frozen=True)
class AuditSink:
    """Delegate one row to the daemon's existing synchronized audit writer."""

    logger: AuditLogger
    scope_id: str
    session_id: str | None

    def __call__(self, action: str, payload: dict[str, Any]) -> None:
        self.logger.log_native_launch_attempt(self.scope_id, action, payload)


@dataclass(eq=False)
class _Write:
    sink: Callable[[str, dict[str, Any]], None]
    action: str
    payload: dict[str, Any]
    deadline: float = field(default_factory=lambda: time.monotonic() + WRITE_BUDGET_SECONDS)
    counted: bool = False


class BoundedAuditWriter:
    """Non-waiting admission; expired/failed writes count once, including hangs."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._queue: deque[_Write] = deque()
        self._pending: set[_Write] = set()
        self._not_measured = 0
        self._not_measured_observed_at = datetime.now(timezone.utc).isoformat()
        self._available = False
        try:
            threading.Thread(target=self._run, daemon=True, name='launch-audit-writer').start()
            threading.Thread(target=self._expire, daemon=True, name='launch-audit-expiry').start()
            self._available = True
        except BaseException:
            # Thread admission failure disables measurement, never launches.
            pass

    def submit(self, sink: Callable[[str, dict[str, Any]], None], action: str, payload: dict[str, Any]) -> None:
        # Bounded in-memory bookkeeping only; the sink/DB lock is never held
        # under this condition and queue capacity never causes a wait.
        with self._condition:
            if not self._available or len(self._pending) >= MAX_PENDING:
                self._not_measured += 1
                self._not_measured_observed_at = datetime.now(timezone.utc).isoformat()
                return
            item = _Write(sink, action, payload)
            self._pending.add(item)
            self._queue.append(item)
            self._condition.notify()

    def _miss(self, item: _Write) -> None:
        if not item.counted:
            item.counted = True
            self._not_measured += 1
            self._not_measured_observed_at = datetime.now(timezone.utc).isoformat()

    @property
    def not_measured(self) -> int:
        with self._condition:
            return self._not_measured

    @property
    def counter_observation(self) -> tuple[int, str]:
        """Initial zero observation or latest loss; reads never renew it."""
        with self._condition:
            return self._not_measured, self._not_measured_observed_at

    def _expire(self) -> None:
        while True:
            time.sleep(WRITE_BUDGET_SECONDS)
            with self._condition:
                now = time.monotonic()
                for item in self._pending:
                    if item.deadline <= now:
                        self._miss(item)

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: bool(self._queue))
                item = self._queue.popleft()
                expired = item.deadline <= time.monotonic()
                if expired:
                    self._miss(item)
            try:
                if not expired:
                    item.sink(item.action, item.payload)
            except BaseException:
                with self._condition:
                    self._miss(item)
            finally:
                with self._condition:
                    if item.deadline <= time.monotonic():
                        self._miss(item)
                    self._pending.discard(item)


WRITER = BoundedAuditWriter()
_CURRENT: ContextVar[LaunchAttempt | None] = ContextVar('native_launch_attempt', default=None)


class LaunchAttempt:
    """Supervisor-owned identity for one granted attempt, including retries."""

    def __init__(self, request: Any, *, retry_ordinal: int) -> None:
        self.sink = request.launch_audit_sink
        self.payload = {
            'attempt_id': uuid.uuid4().hex,
            'invocation_kind': request.invocation_kind,
            'logical_id': request.logical_id,
            'agent': request.agent_id,
            'session_id': getattr(self.sink, 'session_id', None),
            'retry_ordinal': retry_ordinal,
        }
        self.eligible = False
        self.started = False
        self.enabled = request.invocation_kind in KINDS and self.sink is not None

    def emit(self, phase: str, *, terminal_reason: str | None = None) -> None:
        if not self.enabled:
            return
        # Identity only, never briefs, argv, environment, errors or output.
        payload = dict(self.payload, observed_at=datetime.now(timezone.utc).isoformat())
        if terminal_reason is not None:
            payload['terminal_reason'] = terminal_reason
        try:
            if any(isinstance(v, str) and len(v) > 256 for v in payload.values()):
                raise ValueError('oversized launch identity')
            WRITER.submit(self.sink, PREFIX + phase, payload)
        except BaseException:
            with WRITER._condition:
                WRITER._not_measured += 1
                WRITER._not_measured_observed_at = datetime.now(timezone.utc).isoformat()

    def before_prepare(self) -> None:
        self.eligible = True
        self.emit('eligible')

    def positive_pid(self, pid: int) -> None:
        if self.eligible and pid > 0 and not self.started:
            self.started = True
            self.emit('started')

    def finish(self, reason: str | None) -> None:
        if self.eligible and not self.started and reason not in (None, 'success'):
            self.emit('failed_before_start', terminal_reason=reason)


def observe_positive_pid(pid: int) -> None:
    attempt = _CURRENT.get()
    if attempt is not None:
        attempt.positive_pid(pid)
