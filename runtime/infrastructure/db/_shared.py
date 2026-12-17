from __future__ import annotations

import functools
import logging
import sqlite3
import sys
from datetime import datetime


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _late_database_now() -> datetime:
    """Resolve the facade clock late for patched-global rule 3."""
    return sys.modules["runtime.infrastructure.database"]._now()


def _restore_progress_handler(conn: sqlite3.Connection, handler=None) -> None:
    """Never lend another lock owner a connection with a stale Python hook."""
    try:
        conn.set_progress_handler(handler, 1000 if handler is not None else 0)
    except BaseException:
        conn.close()
        raise


def _synchronized(method):
    """Serialize every public ``Database`` call through ``self._lock``.

    Why: the daemon shares ONE sqlite3 connection across the event-loop thread
    (async routes) and the threadpool thread running ``Orchestrator.run_step``
    (see ``runtime/daemon/queue.py``). ``DaemonState.db_lock`` is an ``asyncio.Lock``
    and can't serialize against threads; ``check_same_thread=False`` on the
    connection allows cross-thread access but not concurrent cursor/exec ops —
    overlap raises ``sqlite3.InterfaceError`` or hands back rows with None-valued
    columns. A ``threading.RLock`` inside ``Database`` closes that gap without
    per-thread connections or a migration.

    Lock instrumentation (THR-129): times wait duration (acquire) and hold
    duration (method body). Warns when either exceeds the instance's
    ``_lock_warn_threshold_seconds`` (default 1.0 s). RLock reentrancy is
    respected — nested acquires show near-zero wait time. Database._lock also
    records raw acquires; its independent watchdog logs holder/waiter stacks
    DURING holds over 30 seconds, at most once per 60 seconds per hold.
    Completed-call timing here cannot identify an indefinitely stuck owner.
    """
    _db_logger = logging.getLogger("happyranch.database.lock")

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        _time = sys.modules["runtime.infrastructure.database"]._time
        threshold = getattr(self, '_lock_warn_threshold_seconds', 1.0)
        t_wait_start = _time.monotonic()
        self._lock.acquire(blocking=True)
        try:
            wait_sec = _time.monotonic() - t_wait_start
            if wait_sec > threshold:
                _db_logger.warning(
                    "Database._lock wait %.3fs > threshold %.3fs "
                    "for %s.%s (lock convoy may stall other routes)",
                    wait_sec, threshold,
                    type(self).__name__, method.__name__,
                )
            t_hold_start = _time.monotonic()
            result = method(self, *args, **kwargs)
            hold_sec = _time.monotonic() - t_hold_start
            if hold_sec > threshold:
                _db_logger.warning(
                    "Database._lock hold %.3fs > threshold %.3fs "
                    "for %s.%s",
                    hold_sec, threshold,
                    type(self).__name__, method.__name__,
                )
            return result
        finally:
            self._lock.release()
    return wrapper


def _task_move_admission(method):
    """Outer move-named serialization gate, before the DB decorator.

    A caller-owned DB transaction must never acquire another gate beneath DB.
    Shared lock ordering remains; non-thread task allocation/claims no longer
    require the retired uncommitted move-hold check.
    """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        from contextlib import nullcontext
        move = getattr(self, "_team_move_coordinator", None)
        gate = move.gate if move is not None and not self._lock._is_owned() else nullcontext()
        with gate:
            return method(self, *args, **kwargs)
    return wrapper
