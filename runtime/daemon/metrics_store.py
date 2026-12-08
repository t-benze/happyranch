"""Durable metrics persistence store (THR-066 PR-1).

Provides an append-only snapshot store for the daemon's runtime metrics.
This is a daemon-global store (NOT per-org — the metrics aggregate spans
all orgs), stored at ``<runtime_root>/metrics.db``.

Pattern: same durable append-only pattern as audit_log, but a SEPARATE
additive store with its own schema.  Do NOT overload audit_log — its
task_id scope-prefix semantics are a load-bearing invariant.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time as _time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Any

from runtime.daemon.host_session_store import compose_host_sessions_block
from runtime.daemon.metrics import monotonic_observed_at, source_freshness
from runtime.daemon import metrics_history

if TYPE_CHECKING:
    from runtime.daemon.state import DaemonState

logger = logging.getLogger(__name__)

_RETENTION_DAYS = 30
_THROTTLE_SECONDS = 55

# Explicit snapshot-payload format/version marker (THR-066 remediation,
# Slice 1).  ``2`` marks the route-template label semantics; a stored row
# WITHOUT this field is legacy raw-URL-path label format and remains
# queryable/readable (never rewritten in place).
_SNAPSHOT_FORMAT_VERSION = 2  # live route-template labels; persisted aggregates use 3
_SNAPSHOT_FORMAT_FIELD = "format_version"


class MetricsMaintenanceError(Exception):
    """A daemon-owned offline metrics maintenance operation failed.

    Carries only a stable, non-sensitive classification ``code`` (never raw
    SQL results, filesystem paths, IDs, or exception text).  The optional
    ``detail`` is structured context for store-level debugging and is NEVER
    logged or interpolated into the message by the daemon entry seam.

    Raised only when the ordered maintenance sequence did NOT complete in
    full (e.g. a busy WAL checkpoint, or ``PRAGMA integrity_check`` did not
    return exactly ``ok``).  It never signals a partial success — callers
    must surface it and require a fresh explicit invocation.
    """

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail
        # The message is the stable code only — ``str(exc)`` never embeds
        # raw content even if ``detail`` carried any.
        super().__init__(code)


class MetricsStore:
    """Append-only metrics snapshot store backed by a daemon-global SQLite file.

    Constructed once at daemon startup on ``DaemonState``.  For idle state
    (no runtime), pass ``db_path=None`` to get an in-memory store.
    """

    def __init__(self, db_path: str | None) -> None:
        self._db_path = db_path
        # FastAPI sync routes and the sampler share this connection. Reentrant
        # ownership also covers health/maintenance calling other store methods.
        self._lock = RLock()
        with self._lock:
            self._conn = sqlite3.connect(
                db_path if db_path is not None else ":memory:", check_same_thread=False,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema()

    def _init_schema(self) -> None:
        """Create tables and indexes if they don't exist (idempotent)."""
        with self._lock:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS metrics_snapshots (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                captured_at  TEXT NOT NULL,
                snapshot_json TEXT NOT NULL
            )"""
            )
            self._conn.execute(
                """CREATE INDEX IF NOT EXISTS idx_metrics_snapshots_captured
               ON metrics_snapshots(captured_at)"""
            )
            metrics_history.initialize(self._conn)
            self._conn.commit()

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def append_snapshot(self, captured_at_iso: str, snapshot: dict[str, Any]) -> None:
        """Atomically append aggregate JSON, scalar projection and uptime evidence."""
        snapshot = metrics_history.compact_snapshot(snapshot)
        encoded = json.dumps(snapshot, separators=(',', ':'), allow_nan=False)
        if len(encoded.encode()) > metrics_history.MAX_SNAPSHOT_BYTES:
            raise ValueError('aggregate metrics snapshot exceeds 16 KiB')
        captured_at_iso = metrics_history.utc(captured_at_iso).isoformat()
        with self._lock:
            with self._conn:
                row = self._conn.execute(
                    "INSERT INTO metrics_snapshots (captured_at, snapshot_json) VALUES (?, ?)",
                    (captured_at_iso, encoded),
                )
                metrics_history.project(self._conn, row.lastrowid, captured_at_iso, snapshot)

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------

    def prune(self, before_iso: str) -> int:
        """Delete all rows whose captured_at is strictly before *before_iso*.

        Returns the number of rows deleted.
        """
        with self._lock:
            with self._conn:
                self._conn.execute('DELETE FROM metrics_history_samples WHERE captured_epoch < ?',
                                   (metrics_history.utc(before_iso).timestamp(),))
                cur = self._conn.execute(
                    "DELETE FROM metrics_snapshots WHERE captured_at < ?",
                    (before_iso,),
                )
                # An older daemon can prune without knowing this additive table.
                self._conn.execute('''DELETE FROM metrics_uptime_evidence
                    WHERE NOT EXISTS (SELECT 1 FROM metrics_snapshots s
                                      WHERE s.id=metrics_uptime_evidence.snapshot_id)''')
            return cur.rowcount

    def history(self, since: str, until: str, buckets: int = 400) -> dict[str, Any]:
        with self._lock:
            with self._conn:
                return metrics_history.query(self._conn, since, until, buckets)

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def query(
        self,
        since: str | None = None,
        until: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Return snapshot rows, newest-first.  *limit* caps returned rows.

        ``since`` / ``until`` are ISO-8601 strings filtering on ``captured_at``
        (inclusive bounds).
        """
        with self._lock:
            clauses: list[str] = []
            params: list[str | int] = []

            if since is not None:
                clauses.append("captured_at >= ?")
                params.append(since)
            if until is not None:
                clauses.append("captured_at <= ?")
                params.append(until)

            where = ""
            if clauses:
                where = " WHERE " + " AND ".join(clauses)

            rows = self._conn.execute(
                f"SELECT * FROM metrics_snapshots{where} ORDER BY captured_at DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Storage telemetry (read-only, non-sensitive)
    # ------------------------------------------------------------------

    def row_count(self) -> int:
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) FROM metrics_snapshots")
            return int(cur.fetchone()[0])

    def oldest_captured_at(self) -> str | None:
        with self._lock:
            cur = self._conn.execute("SELECT MIN(captured_at) FROM metrics_snapshots")
            return cur.fetchone()[0]

    def newest_captured_at(self) -> str | None:
        with self._lock:
            cur = self._conn.execute("SELECT MAX(captured_at) FROM metrics_snapshots")
            return cur.fetchone()[0]

    def page_count(self) -> int | None:
        with self._lock:
            if self._db_path is None:
                return None
            cur = self._conn.execute("PRAGMA page_count")
            return int(cur.fetchone()[0])

    def freelist_count(self) -> int | None:
        with self._lock:
            if self._db_path is None:
                return None
            cur = self._conn.execute("PRAGMA freelist_count")
            return int(cur.fetchone()[0])

    def db_bytes(self) -> int | None:
        if self._db_path is None:
            return None
        return _file_size(self._db_path)

    def wal_bytes(self) -> int | None:
        if self._db_path is None:
            return None
        return _file_size(self._db_path + "-wal")

    # ------------------------------------------------------------------
    # Health / offline maintenance (startup-only, daemon-owned)
    # ------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Return non-sensitive storage-health aggregates (no row identifiers).

        Row count, oldest/newest ``captured_at``, total stored snapshot
        payload bytes, the latest snapshot's route-label count, SQLite
        page/free-list counts, and on-disk DB/WAL byte sizes (the last three
        are ``None`` for an in-memory store).
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, MIN(captured_at) AS oldest,"
                " MAX(captured_at) AS newest FROM metrics_snapshots"
            ).fetchone()
            result: dict[str, Any] = {
                "row_count": int(row["n"]),
                "oldest_captured_at": row["oldest"],
                "newest_captured_at": row["newest"],
                "total_snapshot_bytes": self._total_snapshot_bytes(),
                "route_label_count": self._latest_route_label_count(),
            }
            if self._db_path is None:
                result["page_count"] = None
                result["freelist_count"] = None
                result["db_bytes"] = None
                result["wal_bytes"] = None
                return result
            result["page_count"] = int(
                self._conn.execute("PRAGMA page_count").fetchone()[0]
            )
            result["freelist_count"] = int(
                self._conn.execute("PRAGMA freelist_count").fetchone()[0]
            )
            result["db_bytes"] = _file_size(self._db_path)
            result["wal_bytes"] = _file_size(self._db_path + "-wal")
            return result

    def _total_snapshot_bytes(self) -> int:
        """Sum of stored ``snapshot_json`` lengths (drives the DB footprint)."""
        with self._lock:
            cur = self._conn.execute(
                "SELECT COALESCE(SUM(LENGTH(snapshot_json)), 0) FROM metrics_snapshots"
            )
            return int(cur.fetchone()[0])

    def _latest_route_label_count(self) -> int:
        """Distinct route-label count of the newest stored snapshot (0 if none)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT snapshot_json FROM metrics_snapshots"
                " ORDER BY captured_at DESC, id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return 0
            try:
                parsed = json.loads(row["snapshot_json"])
            except (ValueError, TypeError):
                return 0
            return _route_label_count(parsed)

    def _wal_checkpoint(self) -> dict[str, int]:
        """Checkpoint + truncate the WAL; return the raw PRAGMA result row."""
        with self._lock:
            row = self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            return {
                "busy": int(row[0]),
                "log_frames": int(row[1]),
                "checkpointed_frames": int(row[2]),
            }

    def _integrity_check(self) -> str:
        """Return the joined ``PRAGMA integrity_check`` result."""
        with self._lock:
            rows = self._conn.execute("PRAGMA integrity_check").fetchall()
            return "\n".join(r[0] for r in rows)

    def _vacuum(self) -> None:
        """Run the controlled SQLite compaction (``VACUUM``)."""
        with self._lock:
            self._conn.execute("VACUUM")

    def maintenance(self, cutoff_iso: str) -> dict[str, Any]:
        """Run the offline maintenance sequence through this store connection.

        Ordered sequence: bounded pre-telemetry → unchanged strict-before
        prune at *cutoff_iso* → WAL checkpoint (TRUNCATE, fail-closed on
        ``busy``) → ``PRAGMA integrity_check`` (must be exactly ``ok``
        before compaction) → controlled ``VACUUM`` → post-VACUUM WAL
        checkpoint (TRUNCATE, fail-closed on ``busy``) → final
        ``PRAGMA integrity_check`` (must be exactly ``ok``) → bounded after
        telemetry.

        Returns a deterministic report dict (before/after DB/WAL bytes, rows,
        cutoff, page/free-list counts, duration, pre- and post-vacuum
        checkpoint outcomes, integrity outcomes, prune count, snapshot-size
        and route-label cardinality — no labels, IDs, slugs, or snapshot
        content).  Raises ``MetricsMaintenanceError`` (or a SQLite error) on
        any failure — never a partial success and never a success report
        after a failed post-VACUUM checkpoint.  Never touches the SQLite
        files at the filesystem level and never shells out; all work goes
        through this connection.  Intended for the startup-only maintenance
        one-shot — do not run against a live serving daemon.
        """
        with self._lock:
            t0 = _time.monotonic()
            before = self.health()
            pruned = self.prune(cutoff_iso)
            checkpoint = self._wal_checkpoint()
            if checkpoint["busy"] != 0:
                raise MetricsMaintenanceError("checkpoint-busy")
            integrity_before = self._integrity_check()
            if integrity_before != "ok":
                raise MetricsMaintenanceError("integrity-before-vacuum")
            self._vacuum()
            # Post-VACUUM WAL checkpoint: after controlled compaction, checkpoint
            # (TRUNCATE) the WAL again so the compaction's journal frames are
            # checkpointed back into the main file before the final integrity
            # evidence is recorded.  Fail closed on busy — a success report is
            # never produced after a failed post-vacuum checkpoint.
            post_vacuum_checkpoint = self._wal_checkpoint()
            if post_vacuum_checkpoint["busy"] != 0:
                raise MetricsMaintenanceError("post-vacuum-checkpoint-busy")
            integrity_after = self._integrity_check()
            if integrity_after != "ok":
                raise MetricsMaintenanceError("integrity-after-vacuum")
            after = self.health()
            duration_s = round(_time.monotonic() - t0, 6)
            return {
                "before": before,
                "after": after,
                "cutoff": cutoff_iso,
                "pruned_rows": pruned,
                "checkpoint": checkpoint,
                "post_vacuum_checkpoint": post_vacuum_checkpoint,
                "integrity_check_before_vacuum": integrity_before,
                "integrity_check_after_vacuum": integrity_after,
                "vacuum": "ok",
                "duration_seconds": duration_s,
            }


# ------------------------------------------------------------------
# Shared composer — called by BOTH the /metrics route and the
# periodic writer. Persistence keeps aggregates rather than evidence lists.
# ------------------------------------------------------------------

def compose_metrics_snapshot(state: DaemonState) -> dict[str, Any]:
    """Return the full composed /metrics payload dict.

    Aggregates the in-memory registry snapshot + live pull-gauges
    (tasks, jobs, sessions, queue depth) across all loaded orgs, plus the
    bounded ``host_sessions`` observability block (THR-207): receipt
    aggregates/recent window from the daemon's HostSessionStore and the
    live supervisor admission/backpressure/capability view.
    """
    now = datetime.now(timezone.utc)
    registry = state.metrics_registry
    snap = registry.snapshot()
    sources = snap["sources"] = {}
    # Each global gauge succeeds only when every loaded org was observed.
    # Keep unrelated sources usable on failure; never present a partial sum
    # or a source-read exception as a measured zero.
    readers = {
        "tasks": lambda org: org.db.health_task_counts([
            (task, agent, session, (org.sessions.get_pid(task, agent) or 0) > 0
             and org.sessions.get_active(task, agent) == session)
            for task, agent, session in org.sessions.iter_active()
        ]),
        "jobs": lambda org: (str(org.root), org.db, *org.db.health_running_jobs()),
        "executor_sessions": lambda org: org.sessions.count_active(),
    }
    values = dict.fromkeys(readers)
    try:
        with state.capture_orgs() as orgs:
            for name, read in readers.items():
                try:
                    values[name] = [read(org) for org in orgs.values()]
                except Exception:
                    sources[name] = registry.observe_source(name, None, now, available=False)
                else:
                    observed = datetime.now(timezone.utc).isoformat()
                    sources[name] = registry.observe_source(name, observed, now)
    except Exception:
        for name in readers:
            values[name] = None
            sources[name] = registry.observe_source(name, None, now, available=False)

    task_reads = values['tasks']
    task_states = dict.fromkeys(('internal_carrier', 'executing', 'parked_delegated',
        'human_waiting', 'waiting_on_jobs', 'waiting_control', 'queued_eligible', 'unknown'), 0)
    if task_reads is not None:
        for item in task_reads:
            for name, count in item['states'].items():
                task_states[name] += count
    task_total = sum(item['population'] for item in task_reads) if task_reads is not None else None
    snap["tasks"] = {"pending_and_in_flight": task_total,
        'states': task_states if task_reads is not None else None,
        'conflicting': sum(item['conflicting'] for item in task_reads) if task_reads is not None else None,
        'reconciliation_delta': task_total - sum(task_states.values()) if task_total is not None else None}
    snap["jobs_in_flight"] = sum(item[2] for item in values['jobs']) if values['jobs'] is not None else None
    snap['jobs_liveness'] = registry.job_liveness.snapshot(
        tuple(values['jobs']) if values['jobs'] is not None else None)
    snap["executor_sessions_active"] = sum(values["executor_sessions"]) if values['executor_sessions'] is not None else None
    try:
        snap["run_step_queue_depth"] = state.queue._queue.qsize()
    except Exception:
        snap["run_step_queue_depth"] = None
        sources["run_step_queue"] = registry.observe_source("run_step_queue", None, now, available=False)
    else:
        sources["run_step_queue"] = registry.observe_source(
            "run_step_queue", datetime.now(timezone.utc).isoformat(), now,
        )
    sources["http"] = source_freshness(registry._http_observed_at, now)
    latest_tick = max((tick["last_tick_iso"] for tick in snap["loops"].values()), default=None)
    sources["loops"] = source_freshness(latest_tick, now)
    host = snap["host_sessions"] = compose_host_sessions_block(state)
    # A receipt page is pinned to process identity and publication sequence;
    # the next read cannot shift it when a newer receipt arrives.
    from runtime.daemon.health_evidence import first_receipt_page
    first_receipt_page(host, snap['boot_id'])
    observations = host.pop("source_observations")
    for name in ("host_receipts", "host_admission", "host_residue", "backend_probe"):
        observed = observations.get(name)
        if name == "backend_probe":
            observed = monotonic_observed_at(observed or 0)
        available = name in observations and (name != "backend_probe" or observed is not None)
        sources[name] = registry.observe_source(name, observed, now, available=available)
    snap["loop_health"] = registry.loop_health(now)
    snap["persistence"] = registry.persistence_status(now, available=state.metrics_store is not None)
    snap[_SNAPSHOT_FORMAT_FIELD] = _SNAPSHOT_FORMAT_VERSION
    snap["as_of"] = datetime.now(timezone.utc).isoformat()

    return snap


def _file_size(path: str) -> int | None:
    """Return the on-disk size in bytes of *path*, or None if absent."""
    try:
        return Path(path).stat().st_size
    except OSError:
        return None


def _route_label_count(snapshot: dict[str, Any]) -> int:
    """Number of distinct route labels, excluding the ``__all__`` aggregate."""
    if type(snapshot.get('http_route_label_count')) is int:
        return snapshot['http_route_label_count']
    http = snapshot.get("http")
    if not isinstance(http, dict):
        return 0
    return len(http) - (1 if "__all__" in http else 0)


def measure_storage_telemetry(
    store: MetricsStore, snapshot: dict[str, Any], prune_count: int
) -> dict[str, Any]:
    """Return a bounded, non-sensitive telemetry dict for one persist cycle.

    Deterministic given a fixed store + snapshot.  Contains only counts,
    byte sizes, ISO timestamps, and SQLite page counts — never route IDs,
    task IDs, thread IDs, org slugs, or snapshot contents.
    """
    return {
        "route_label_count": _route_label_count(snapshot),
        "serialized_bytes": len(json.dumps(metrics_history.compact_snapshot(snapshot), separators=(',', ':')).encode()),
        "row_count": store.row_count(),
        "oldest_captured_at": store.oldest_captured_at(),
        "newest_captured_at": store.newest_captured_at(),
        "prune_count": prune_count,
        "db_bytes": store.db_bytes(),
        "wal_bytes": store.wal_bytes(),
        "page_count": store.page_count(),
        "freelist_count": store.freelist_count(),
    }


# ------------------------------------------------------------------
# Periodic writer helper — called once per scheduler-loop tick.
# Throttled (write only if >= _THROTTLE_SECONDS since last write);
# prune old rows after each successful append.
# ------------------------------------------------------------------

def start_metrics_persistence(state: DaemonState) -> None:
    """Queue the first telemetry snapshot after successful server startup.

    Scheduler recovery remains before serving. Its early metrics calls do
    nothing; the same composer/throttle owns this and subsequent snapshots.
    """
    import asyncio

    from runtime.infrastructure.async_work import joined_thread

    state._metrics_serving = True
    state._metrics_startup_task = asyncio.create_task(
        joined_thread(maybe_persist_metrics_snapshot, state, datetime.now(timezone.utc)),
        name='startup-metrics',
    )


def maybe_persist_metrics_snapshot(
    state: DaemonState, now: datetime
) -> None:
    """Append a metrics snapshot if the throttle window has elapsed.

    Errors are logged but never propagate — a persistence failure must
    NOT crash the hosting scheduler loop.
    """
    if not state._metrics_persist_lock.acquire(blocking=False):
        return
    try:
        _persist_metrics_snapshot(state, now)
    finally:
        state._metrics_persist_lock.release()


def _persist_metrics_snapshot(state: DaemonState, now: datetime) -> None:
    if state.metrics_store is None or not state._metrics_serving:
        return

    import time as _time

    elapsed = _time.monotonic() - state._last_metrics_snapshot_at
    if elapsed < _THROTTLE_SECONDS:
        return

    try:
        snapshot = compose_metrics_snapshot(state)
        state.metrics_store.append_snapshot(now.isoformat(), snapshot)
        state._last_metrics_snapshot_at = _time.monotonic()
        # Stamp success only after the durable append returns. Reads never
        # renew this clock, even if persistence has stopped or pruning fails.
        state.metrics_registry.last_persist_success_at = datetime.now(timezone.utc).isoformat()
        state.metrics_registry.persist_failed = False

        # Prune rows older than retention window
        cutoff = (now - timedelta(days=_RETENTION_DAYS)).isoformat()
        prune_count = state.metrics_store.prune(cutoff)
    except Exception:
        state.metrics_registry.persist_failures_total += 1
        state.metrics_registry.persist_failed = True
        logger.exception("Failed to persist metrics snapshot")
        return

    # Operational telemetry is measured and logged separately so a telemetry
    # failure can never mask a successful persist or crash the hosting loop.
    try:
        telemetry = measure_storage_telemetry(
            state.metrics_store, snapshot, prune_count
        )
    except Exception:
        logger.exception("Failed to measure metrics storage telemetry")
    else:
        logger.info("metrics snapshot persisted: %s", telemetry)
