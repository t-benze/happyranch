from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from typing import Any

logger = logging.getLogger(__name__)
_recovery_dispatch = ContextVar("task_recovery_dispatch", default=None)

# Audit action strings emitted by the throttle (issue #85 layer-1 surfacing).
# Additive action+payload via the existing ``insert_audit_log`` — no new
# columns, no audit-row-shape change (precedent: ``revisit_of``,
# ``agent_session_evicted_fallback``).
RATE_LIMIT_BACKOFF_ACTION = "executor_rate_limit_backoff"

# ``on_throttle_event(action, payload)`` — wired by the two call sites
# (Orchestrator._run_agent for tasks, thread_runner for threads) to a closure
# that writes via ``insert_audit_log`` scoped to the task_id / THR- id + agent.
OnThrottleEvent = Callable[[str, dict], None]

# A launch is any zero-arg callable that runs the subprocess once and returns
# an object exposing a ``rate_limited`` attribute (an ``ExecutorResult``). Kept
# duck-typed on purpose so this module never imports ``executors`` (which
# imports config/models) — avoids an import cycle.
Launch = Callable[[], Any]


class ProviderThrottle:
    """Process-wide, per-provider launch throttle (issue #85).

    Serialize only the launch timestamp for each key. Host admission owns
    concurrency. Direct launches own bounded 429 retry unless overridden.
    """

    def __init__(
        self,
        *,
        ceiling_default: int | None = None,
        ceiling_overrides: dict[str, int] | None = None,
        spacing_seconds: float = 0.0,
        backoff_seconds: "list[int] | tuple[int, ...]" = (),
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        # Legacy constructor inputs are accepted but never gate a launch.
        self._spacing_seconds = spacing_seconds
        self._backoff_seconds = tuple(backoff_seconds)
        self._sleep = sleep
        self._monotonic = monotonic
        self._registry_lock = threading.Lock()
        self._spacing_locks: dict[str, threading.Lock] = {}
        self._last_launch: dict[str, float] = {}
        # Same synchronous attempt only; concurrent workers and other providers
        # still observe spacing. Reset on every exit, including vetoes.
        self._contained_provider: ContextVar[str | None] = ContextVar(
            "contained_throttle_provider", default=None,
        )

    def _spacing_lock_for(self, provider: str) -> threading.Lock:
        with self._registry_lock:
            lock = self._spacing_locks.get(provider)
            if lock is None:
                lock = threading.Lock()
                self._spacing_locks[provider] = lock
            return lock

    def _spacing_gate(self, provider: str) -> None:
        """Honor the minimum inter-launch interval for ``provider``.

        Serializes per-provider stamping (so two concurrent same-provider
        launches are spaced), then sleeps the residual interval before stamping
        the new launch time. Different providers take different locks, so they
        are never cross-throttled.
        """
        if self._spacing_seconds <= 0:
            return
        recovery = _recovery_dispatch.get() if provider == "codex" else None
        lock = self._spacing_lock_for(provider)
        if recovery is None:
            lock.acquire()
        else:
            while not lock.acquire(timeout=recovery.wait_slice()):
                pass
        try:
            last = self._last_launch.get(provider)
            now = self._monotonic()
            if last is not None:
                wait = self._spacing_seconds - (now - last)
                if wait > 0:
                    if recovery is None:
                        self._sleep(wait)
                    else:
                        while wait > 0:
                            self._sleep(min(wait, recovery.wait_slice()))
                            wait = self._spacing_seconds - (self._monotonic() - last)
                    now = self._monotonic()
            self._last_launch[provider] = now
        finally:
            lock.release()

    def run_contained(
        self,
        provider: str,
        launch: Launch,
        on_event: OnThrottleEvent | None = None,
    ) -> Any:
        """Admit one supervisor attempt BEFORE final validation and spawn.

        Run spacing and abort checks once. The executor reuses this admission instead
        of waiting/revalidating after spawn. Only the supervisor retries 429s.
        """
        def admitted() -> Any:
            token = self._contained_provider.set(provider)
            try:
                return launch()
            finally:
                self._contained_provider.reset(token)

        return self.run(provider, admitted, on_event, backoff_seconds=())

    def run(
        self,
        provider: str,
        launch: Launch,
        on_event: OnThrottleEvent | None = None,
        *,
        backoff_seconds: "Sequence[float] | None" = None,
    ) -> Any:
        """Space launches and retry failed rate limits only.

        An empty backoff disables internal retries. In particular the host
        supervisor owns cleanup, lease release and re-admission for each
        supervised attempt. The spacing lock never spans launch or backoff.
        """
        if self._contained_provider.get() == provider:
            # The enclosing attempt already passed spacing. In
            # particular, do not put before_fifo or spacing before stdin here.
            return launch()
        from runtime.orchestrator.thread_move import current_thread_preparation
        abort_owner = current_thread_preparation()
        recovery = _recovery_dispatch.get() if provider == "codex" else None
        if abort_owner is not None:
            abort_owner.before_fifo()
        schedule = (
            self._backoff_seconds if backoff_seconds is None else tuple(backoff_seconds)
        )
        if recovery is not None:
            schedule = ()
        attempts = 1 + len(schedule)
        result: Any = None
        from runtime.orchestrator.task_pause import current_invocation
        invocation = current_invocation()
        from runtime.orchestrator.producer_move import current_producer_preparation
        thread_owner = abort_owner or current_producer_preparation()
        first_attempt = 0
        if invocation is not None and backoff_seconds != ():
            with invocation.store.db._lock:
                row = invocation.store.row_uncommitted(invocation.store.root_uncommitted(invocation.task.id)["id"])
                retry = invocation._entry(row)["retry"]
            if retry and retry["boundary"] == "provider":
                first_attempt = retry["ordinal"]
                schedule = tuple(retry["schedule"])
                attempts = 1 + retry["budget"]
            elif invocation.owner not in {"draft", "recovery"}:
                invocation.retry_attempt(boundary="provider", ordinal=0, budget=len(schedule), schedule=tuple(schedule))
        if thread_owner is not None and backoff_seconds != ():
            first_attempt, schedule = thread_owner.retry_schedule("provider", tuple(schedule))
            attempts = 1 + len(schedule)
        for attempt in range(first_attempt, attempts):
            if abort_owner is not None:
                abort_owner.before_fifo()
            self._spacing_gate(provider)
            if abort_owner is not None:
                abort_owner.before_fifo()
            result = launch()
            # The reactive 429 retry fires ONLY for a launch that BOTH
            # matched a rate-limit signature AND did not succeed. A
            # successful session is never relaunched even if its output
            # happened to contain a rate-limit phrase — relaunching it would
            # duplicate side effects (commits, pushes, completion rows,
            # thread replies). ``success`` defaults True so an indeterminate
            # result is treated as success (conservative: never spuriously
            # relaunched). Genuine transient 429s ARE failures, so this gate
            # does not weaken de-bursting. Return on a non-retry-worthy
            # result, or once the backoff schedule is exhausted — the
            # survivor then falls through to the existing classifier /
            # terminal failure path (TASK-3604: no auto-revisit).
            retry_worthy = getattr(result, "rate_limited", False) and not getattr(
                result, "success", True
            )
            if not retry_worthy or attempt == attempts - 1:
                return result
            backoff = schedule[attempt]
            if thread_owner is not None:
                thread_owner.direct_terminal()
                thread_owner.next_attempt(attempt + 1)
            if invocation is not None:
                invocation.retry_attempt(boundary="provider", ordinal=attempt + 1,
                                         budget=len(schedule), backoff=backoff, schedule=tuple(schedule))
            if on_event is not None:
                self._emit(
                    on_event,
                    RATE_LIMIT_BACKOFF_ACTION,
                    {"provider": provider, "attempt": attempt + 1, "backoff_seconds": backoff},
                )
            if abort_owner is not None:
                abort_owner.abort_control.token.wait(backoff)
                abort_owner.before_fifo()
            else:
                self._sleep(backoff)
        return result

    @staticmethod
    def _emit(on_event: OnThrottleEvent, action: str, payload: dict) -> None:
        # An audit-event failure must never break a launch.
        try:
            on_event(action, payload)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("throttle on_event(%s) raised: %s", action, exc)


# --- Process-wide default instance -----------------------------------------
# One throttle per daemon process, lazily built from ``runtime.config.settings``
# the first time ``_run_command`` runs. ``set_throttle``/``reset_throttle`` exist
# so tests can install a deterministic instance (zero spacing, no real sleeps).

_default_lock = threading.Lock()
_default_throttle: ProviderThrottle | None = None


def _throttle_from_settings() -> ProviderThrottle:
    from runtime.config import settings

    return ProviderThrottle(
        spacing_seconds=settings.executor_launch_spacing_seconds,
        backoff_seconds=settings.executor_rate_limit_backoff_seconds,
    )


def get_throttle() -> ProviderThrottle:
    global _default_throttle
    with _default_lock:
        if _default_throttle is None:
            _default_throttle = _throttle_from_settings()
        return _default_throttle


def set_throttle(throttle: ProviderThrottle | None) -> None:
    """Install a specific throttle instance (or ``None`` to force a rebuild
    from settings on the next ``get_throttle``). For tests + reconfiguration."""
    global _default_throttle
    with _default_lock:
        _default_throttle = throttle


def reset_throttle() -> None:
    set_throttle(None)
