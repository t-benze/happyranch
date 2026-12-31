"""Persistence for working-hours wake rows (the ``work_hours`` table).

Mirrors the dream CRUD that lives on ``Database`` (``insert_dream`` /
``get_dream`` / ``update_dream`` / ...), but is factored into its own module
per the working-hours design. ``WorkHoursStore`` does **not** open its own
connection: it shares the owning ``Database``'s single ``sqlite3.Connection``
and ``threading.RLock`` so the single-connection serialization invariant (see
``Database._synchronized``) holds across both surfaces. Every method acquires
the SAME lock instance before touching the connection.
"""
from __future__ import annotations

from runtime.org_secrets.output import mask_db_text

from runtime.infrastructure.producer_admission import native_owner_uncommitted

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone

from runtime.models import WorkHourRecord, WorkHourStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# Columns the caller may patch via ``update``; the scheduling-identity columns
# (agent_name, local_date, slot, mode, scheduled_for) and id/created_at are
# immutable after insert.
_UPDATABLE = {
    "started_at",
    "ended_at",
    "status",
    "routine_count",
    "dropped_count",
    "spawned_task_ids",
    "spawned_task_count",
    "summary",
    "transcript_path",
    "session_id",
    "error",
}


class WorkHoursStore:
    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock, *, db=None) -> None:
        self._conn = conn
        self._lock = lock
        self._db = db

    def next_id(self) -> str:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT MAX(CAST(SUBSTR(id, 10) AS INTEGER)) AS m "
                "FROM work_hours WHERE id GLOB 'WORKHOUR-[0-9]*'"
            )
            n = (cursor.fetchone()["m"] or 0) + 1
        return f"WORKHOUR-{n:03d}"

    def _row_to_model(self, row) -> WorkHourRecord:
        return WorkHourRecord(
            id=row["id"],
            agent_name=row["agent_name"],
            local_date=row["local_date"],
            slot=row["slot"],
            mode=row["mode"],
            scheduled_for=_parse_dt(row["scheduled_for"]),
            started_at=_parse_dt(row["started_at"]) if row["started_at"] else None,
            ended_at=_parse_dt(row["ended_at"]) if row["ended_at"] else None,
            status=WorkHourStatus(row["status"]),
            routine_count=row["routine_count"],
            dropped_count=row["dropped_count"],
            spawned_task_ids=json.loads(row["spawned_task_ids"]) if row["spawned_task_ids"] else [],
            spawned_task_count=row["spawned_task_count"],
            summary=row["summary"],
            transcript_path=row["transcript_path"],
            session_id=row["session_id"],
            error=row["error"],
            created_at=_parse_dt(row["created_at"]),
        )

    def insert(self, record: WorkHourRecord) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO work_hours (
                    id, agent_name, local_date, slot, mode, scheduled_for,
                    started_at, ended_at, status, routine_count, dropped_count,
                    spawned_task_ids, spawned_task_count, summary,
                    transcript_path, session_id, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.id, record.agent_name, record.local_date, record.slot,
                    record.mode.value, record.scheduled_for.isoformat(),
                    record.started_at.isoformat() if record.started_at else None,
                    record.ended_at.isoformat() if record.ended_at else None,
                    record.status.value, record.routine_count, record.dropped_count,
                    json.dumps(record.spawned_task_ids), record.spawned_task_count,
                    mask_db_text(self._db, record.summary), record.transcript_path, record.session_id,
                    mask_db_text(self._db, record.error), record.created_at.isoformat(),
                ),
            )
            self._conn.commit()

    def get(self, work_hour_id: str) -> WorkHourRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM work_hours WHERE id = ?", (work_hour_id,)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def get_for_agent_date_slot(
        self, agent_name: str, local_date: str, slot: str
    ) -> WorkHourRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM work_hours "
                "WHERE agent_name = ? AND local_date = ? AND slot = ?",
                (agent_name, local_date, slot),
            ).fetchone()
        return self._row_to_model(row) if row else None

    def list(self, *, agent: str | None = None, limit: int = 50) -> list[WorkHourRecord]:
        limit = max(1, min(limit, 500))
        params: list[object] = []
        where = ""
        if agent is not None:
            where = "WHERE agent_name = ?"
            params.append(agent)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM work_hours {where} ORDER BY scheduled_for DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return [self._row_to_model(row) for row in rows]

    def list_ids_by_status(self, statuses: set[str]) -> list[str]:
        """Exhaustive status-filtered work-hour-id query (no cap, DB-side filter).

        ``list`` is a presentation list capped at 500 and ordered newest-first;
        using it for a liveness check can hide an old active row behind 500
        newer terminal rows. This returns every id whose status is in
        ``statuses`` so a portability preflight cannot miss an active
        work-hour. Read-only.
        """
        if not statuses:
            return []
        placeholders = ",".join("?" * len(statuses))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id FROM work_hours WHERE status IN ({placeholders})",
                tuple(sorted(statuses)),
            ).fetchall()
        return [row["id"] for row in rows]

    def update(self, work_hour_id: str, **fields: object) -> None:
        if not fields:
            return
        with self._lock:
            self._update_uncommitted(work_hour_id, **fields)
            self._conn.commit()

    def _update_uncommitted(self, work_hour_id: str, **fields: object) -> str | None:
        """Return the masked error written for the reply. Caller owns lock and commit."""
        bad = set(fields) - _UPDATABLE
        if bad:
            raise ValueError(f"unsupported work_hour fields: {sorted(bad)}")
        assignments = []
        values: list[object] = []
        saved_error = None
        for key, value in fields.items():
            if key in {'summary', 'error'} and isinstance(value, str):
                value = mask_db_text(self._db, value)
                if key == "error":
                    saved_error = value
            assignments.append(f"{key} = ?")
            if key == "spawned_task_ids":
                value = json.dumps(value)
            elif hasattr(value, "value"):
                value = value.value
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            values.append(value)
        values.append(work_hour_id)
        with closing(self._conn.cursor()) as cursor:
            cursor.execute(f"UPDATE work_hours SET {', '.join(assignments)} WHERE id = ?", values)
        return saved_error

    def recover_running(self) -> int:
        """Mark stale ``running`` rows ``failed`` after a daemon restart.

        Mirrors ``recover_running_dreams``: a wake left ``running`` when the
        daemon died can never receive its callback, so it is terminal-failed
        with ``daemon_restart``. The unique ``(agent, local_date, slot)`` row
        still suppresses a duplicate wake for that slot.
        """
        with self._lock:
            changed = 0
            records = [self._row_to_model(r) for r in self._conn.execute("SELECT * FROM work_hours WHERE status='running'")]
            admission = native_owner_uncommitted(self._db) if records else None
            states = admission.history_uncommitted() if admission is not None else None
            for record in records:
                if admission is not None:
                    if admission.preserve_uncommitted('wake', record.id, record.agent_name, states=states):
                        continue
                if record.status == WorkHourStatus.RUNNING:
                    self.update(
                        record.id,
                        status=WorkHourStatus.FAILED,
                        error="daemon_restart",
                        ended_at=_now(),
                    )
                    changed += 1
            return changed
