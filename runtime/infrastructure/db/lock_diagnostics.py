"""Observational RLock wrapper and one process-wide, non-DB watchdog thread."""
from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
import weakref


logger = logging.getLogger('happyranch.database.lock')
HOLD_SECONDS = 30.0
REPORT_INTERVAL_SECONDS = 60.0
POLL_SECONDS = 1.0
_registry_lock = threading.Lock()
_locks: weakref.WeakSet[DiagnosticRLock] = weakref.WeakSet()
_watchdog: threading.Thread | None = None


class DiagnosticRLock:
    """Delegate admission/reentrancy to the native RLock; record only metadata.

    Never wait for the native lock while holding the metadata mutex. The
    watchdog takes only that short mutex, never Database._lock or SQLite.
    """

    def __init__(self) -> None:
        self._native = threading.RLock()
        self._metadata = threading.Lock()
        self._owner: threading.Thread | None = None
        self._depth = 0
        self._since = 0.0
        self._last_report = float('-inf')
        self._waiters: dict[int, tuple[str, float]] = {}
        global _watchdog
        with _registry_lock:
            _locks.add(self)
            if _watchdog is None:
                _watchdog = threading.Thread(target=_watch, name='database-lock-watchdog', daemon=True)
                _watchdog.start()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        thread = threading.current_thread()
        ident = threading.get_ident()
        with self._metadata:
            self._waiters[ident] = (thread.name, time.monotonic())
        acquired = False
        try:
            acquired = self._native.acquire(blocking, timeout)
            return acquired
        finally:
            with self._metadata:
                self._waiters.pop(ident, None)
                if acquired:
                    if self._depth == 0:
                        self._owner = thread
                        self._since = time.monotonic()
                        self._last_report = float('-inf')
                    self._depth += 1

    def release(self) -> None:
        with self._metadata:
            # The native primitive enforces wrong-thread/unowned release.
            self._native.release()
            self._depth -= 1
            if self._depth == 0:
                self._owner = None

    def _is_owned(self) -> bool:
        return self._native._is_owned()

    def __enter__(self) -> DiagnosticRLock:
        self.acquire()
        return self

    def __exit__(self, *args: object) -> None:
        self.release()

    def report_overdue(self) -> None:
        now = time.monotonic()
        with self._metadata:
            if (self._owner is None or now - self._since < HOLD_SECONDS
                    or now - self._last_report < REPORT_INTERVAL_SECONDS):
                return
            owner, since, depth = self._owner, self._since, self._depth
            waiters = tuple(self._waiters.items())
            self._last_report = now
        # Frames are captured only for overdue owners. Format code locations,
        # never frame locals, SQL, parameters or DB contents.
        frames = sys._current_frames()
        def stack(ident: int | None) -> str:
            frame = frames.get(ident)
            return ''.join(traceback.format_stack(frame, limit=32)) if frame is not None else '<thread frame unavailable>'
        logger.warning(
            'Database._lock ongoing hold %.3fs lock=%#x holder=%s ident=%s alive=%s depth=%d\nholder stack:\n%s\nwaiters:\n%s',
            now - since, id(self), owner.name, owner.ident, owner.is_alive(), depth, stack(owner.ident) if owner.is_alive() else '<holder thread exited>',
            '\n'.join(f'{name} ident={ident} wait={now - began:.3f}s\n{stack(ident)}'
                      for ident, (name, began) in waiters) or '<none>',
        )


def _watch() -> None:
    while True:
        time.sleep(POLL_SECONDS)
        with _registry_lock:
            locks = tuple(_locks)
        for lock in locks:
            try:
                lock.report_overdue()
            except Exception:
                # Diagnostics cannot retire the watchdog or interfere with DB
                # ownership. Retry only on its next ordinary tick.
                # A failing logging handler must not kill the watchdog too.
                continue
        del locks
        # Do not retain the final Database lock through the next sleep.
        lock = None
