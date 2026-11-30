"""In-memory metrics registry for daemon runtime observability.

PR-1 (THR-066): registry singleton + uptime anchor + pull-gauge scaffolds.
PR-2 fills ``loops`` (per-loop tick store) and ``http`` (per-route histogram)
via loop-tick hooks and HTTP middleware.
"""
from __future__ import annotations

import math
import time as _time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from runtime.daemon import _PROCESS_START_EPOCH, _PROCESS_START_MONOTONIC

# Process identity survives registry/runtime replacement, never a persisted ID.
_BOOT_ID = str(uuid4())
_DAEMON_STARTED_AT = (
    datetime.fromtimestamp(_PROCESS_START_EPOCH, timezone.utc).isoformat()
    if _PROCESS_START_EPOCH is not None else None
)

# Inventory of tasks started by app._lifespan. Recorded intervals override
# defaults. Missing instrumentation must stay unknown; never infer a tick.
_EXPECTED_LOOPS = {
    "dream_scheduler": 60,
    "work_hours_scheduler": 60,
    "schedule_scheduler": 60,
    "zombie_reaper": 30,
    "exchange_reaper": 30,
    "direct_connect_projection_sweep": 3,
    "workspace_cleanup_scheduler": 60,
    "thread_breaker_scheduler": 5,
    "shared_artifacts_scheduler": 60,
    "dashboard_projection": 10,  # one refresh task per loaded org
    "disk_sweeper": None,  # civil-time schedule: local 03:00, DST-aware
    "run_step_worker": 0,  # demand-driven, not periodic
}


def monotonic_observed_at(value: float) -> str | None:
    """Translate a source's monotonic probe clock using fixed boot anchors."""
    if value <= 0 or _PROCESS_START_EPOCH is None or _PROCESS_START_MONOTONIC is None:
        return None
    return datetime.fromtimestamp(
        _PROCESS_START_EPOCH + value - _PROCESS_START_MONOTONIC, timezone.utc,
    ).isoformat()


def source_freshness(observed_at: str | None, now: datetime, *,
                     available: bool = True, stale_after: float = 45) -> dict[str, Any]:
    """Describe source evidence, independently of request/compose time."""
    status = "unavailable" if not available else "missing"
    if available and observed_at is not None:
        age = (now - datetime.fromisoformat(observed_at)).total_seconds()
        status = "stale" if age > stale_after else "fresh"
    return {"status": status, "observed_at": observed_at}

# Maximum number of latency samples retained per route.
_RING_SIZE = 1024

# Stable fallback labels for route-template bucketing (THR-066 remediation,
# Slice 1).  These are bounded by construction — they never contain a raw
# URL path, org slug, task/thread/job ID, or any other per-request value.
UNMATCHED_LABEL = "__unmatched__"
ERROR_LABEL = "__error__"


def route_template_label(method: str, route_path: str | None) -> str:
    """Return the bounded per-route metric label for a request.

    ``route_path`` is the matched FastAPI route template, resolved AFTER
    routing (e.g. ``/api/v1/orgs/{slug}/tasks/{task_id}/completion``).  When
    no template exists (an unmatched 404), emit the bounded
    ``METHOD __unmatched__`` fallback.  A literal ``request.url.path`` must
    never be used as a label source.
    """
    if route_path is None:
        return f"{method} {UNMATCHED_LABEL}"
    return f"{method} {route_path}"


def error_label(method: str) -> str:
    """Return the bounded label recorded when ``call_next`` raises."""
    return f"{method} {ERROR_LABEL}"


class _RouteHistogram:
    """Bounded ring buffer of raw latencies for a single route.

    Stores up to ``_RING_SIZE`` samples.  Quantiles (p50, p95, max) are
    computed on read (snapshot), never stored cumulatively.
    """

    __slots__ = ("_buf", "_head", "_count")

    def __init__(self) -> None:
        self._buf: list[float] = [0.0] * _RING_SIZE
        self._head: int = 0
        self._count: int = 0

    def record(self, latency_s: float) -> None:
        """Record a single latency sample in seconds."""
        self._buf[self._head] = latency_s
        self._head = (self._head + 1) % _RING_SIZE
        if self._count < _RING_SIZE:
            self._count += 1

    def snapshot(self) -> dict[str, Any]:
        """Return {count, p50, p95, max} computed from current samples."""
        if self._count == 0:
            return {"count": 0, "p50": None, "p95": None, "max": None}
        # Collect valid samples from the ring buffer.
        if self._count < _RING_SIZE:
            # Buffer is still filling; only first _count entries are valid.
            samples = sorted(self._buf[: self._count])
        else:
            samples = sorted(self._buf)
        n = len(samples)
        return {
            "count": n,
            "p50": _quantile(samples, 0.50),
            "p95": _quantile(samples, 0.95),
            "max": samples[-1],
        }


def _quantile(sorted_vals: list[float], q: float) -> float:
    """Compute the q-th quantile of sorted values (linear interpolation).

    ``q`` in [0, 1].  Returns float seconds.
    """
    if not sorted_vals:
        return 0.0
    n = len(sorted_vals)
    idx = q * (n - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


class MetricsRegistry:
    """Singleton in-memory metrics store held on the daemon (app.state).

    Construction captures the process start timestamp (monotonic + wall
    clock) as the uptime anchor.
    """

    def __init__(self) -> None:
        self._start_monotonic: float = _time.monotonic()
        from runtime.daemon.job_liveness import JobLivenessCache
        self.job_liveness = JobLivenessCache()
        from runtime.daemon.launch_attempts import LaunchAttemptCache
        self.launch_attempts = LaunchAttemptCache()
        self._wall_clock_start: float = _time.time()
        # Per-loop tick store: {loop_name: dict}
        self._loops: dict[str, dict] = {}
        # Per-route histograms: {route_key: _RouteHistogram}
        self._http: dict[str, _RouteHistogram] = {}
        self._http_observed_at: str | None = None
        self._source_observations: dict[str, str] = {}
        self.last_persist_success_at: str | None = None
        self.persist_failures_total = 0
        self.persist_failed = False

    def observe_source(self, name: str, observed_at: str | None, now: datetime,
                       *, available: bool = True) -> dict[str, Any]:
        """Retain only successful source clocks across a failed read."""
        if available and observed_at is not None:
            self._source_observations[name] = observed_at
        return source_freshness(self._source_observations.get(name), now, available=available)

    def persistence_status(self, now: datetime, *, available: bool) -> dict[str, Any]:
        result = source_freshness(self.last_persist_success_at, now,
                                  available=available and not self.persist_failed,
                                  stale_after=180)
        return {"status": result["status"], "last_success_at": self.last_persist_success_at,
                "failures_total": self.persist_failures_total}

    def loop_health(self, now: datetime) -> dict[str, Any]:
        """Report scheduling lateness, never useful progress or a cause."""
        expected = {}
        late, healthy, unknown = [], [], []
        for name, default_interval in _EXPECTED_LOOPS.items():
            tick = self._loops.get(name, {})
            interval = tick.get("interval_seconds", default_interval)
            last = tick.get("last_tick_iso")
            duration = tick.get("last_duration_seconds")
            age = (now - datetime.fromisoformat(last)).total_seconds() if last else None
            threshold = (max(3 * interval, 2 * duration + interval, 45)
                         if interval is not None and interval > 0 and duration is not None else None)
            status = "unknown"
            if interval == 0:
                status = "not_periodic"
            elif last is not None and threshold is not None:
                status = "late" if age > threshold else "healthy"
            expected[name] = {"interval_seconds": interval, "last_tick_iso": last,
                              "last_duration_seconds": duration, "age_seconds": age,
                              "late_after_seconds": threshold, "status": status}
            if status == "late":
                late.append(name)
            elif status == "healthy":
                healthy.append(name)
            elif status == "unknown":
                unknown.append(name)
        return {"expected": expected, "late": late, "healthy": healthy, "unknown": unknown}

    # ------------------------------------------------------------------
    # Uptime
    # ------------------------------------------------------------------

    def uptime_seconds(self) -> float:
        """Return seconds since the registry (and thus the process) started."""
        return _time.monotonic() - self._start_monotonic

    # ------------------------------------------------------------------
    # Loop tick recording (PR-2)
    # ------------------------------------------------------------------

    def record_loop_tick(
        self,
        loop_name: str,
        interval_seconds: int,
        last_duration_s: float,
    ) -> None:
        """Record a single iteration's completion for a resident scheduler loop.

        ``interval_seconds`` is the configured sleep between iterations (0
        for non-sleeping loops like the run_step worker).
        """
        self._loops[loop_name] = {
            "last_tick_iso": datetime.now(timezone.utc).isoformat(),
            "interval_seconds": interval_seconds,
            "last_duration_seconds": round(last_duration_s, 6),
        }

    # ------------------------------------------------------------------
    # HTTP latency recording (PR-2)
    # ------------------------------------------------------------------

    def record_http_latency(self, route: str, latency_s: float) -> None:
        """Record a single request latency for *route* AND the aggregate bucket.

        Each recording updates both the concrete per-route histogram and a
        single stable aggregate histogram (key ``__all__``) so the /metrics
        snapshot surfaces per-route AND aggregate count/p50/p95/max.
        """
        # Per-route histogram.
        hist = self._http.get(route)
        if hist is None:
            hist = _RouteHistogram()
            self._http[route] = hist
        hist.record(latency_s)
        # Aggregate histogram (same bounded ring-buffer class, keyed by stable tag).
        agg = self._http.get("__all__")
        if agg is None:
            agg = _RouteHistogram()
            self._http["__all__"] = agg
        agg.record(latency_s)
        self._http_observed_at = datetime.now(timezone.utc).isoformat()

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------

    def snapshot(self) -> dict:
        """Return a JSON-safe snapshot of the metrics registry.

        Callers that need live pull-gauges (tasks, jobs, sessions, queue
        depth) compose them alongside this snapshot in the route handler —
        they are NOT stored in the registry.
        """
        http_snap: dict[str, dict] = {}
        for route, hist in self._http.items():
            http_snap[route] = hist.snapshot()
        return {
            "uptime_seconds": self.uptime_seconds(),
            "daemon_started_at": _DAEMON_STARTED_AT,
            "boot_id": _BOOT_ID,
            "loops": dict(self._loops),
            "http": http_snap,
        }
