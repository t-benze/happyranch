"""Persistence for scheduled work rows (the ``schedules`` table).

Mirrors ``WorkHoursStore``: shares the owning ``Database``'s single
``sqlite3.Connection`` and ``threading.RLock``; every method acquires the
same lock before touching the connection.

THR-105 Phase 1 — inert additive store; no scheduler/runner/wiring yet.
"""
from __future__ import annotations

from runtime.org_secrets.output import mask_db_text

from runtime.infrastructure.producer_admission import native_owner_uncommitted

import json
import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from runtime.models import ScheduleKind, ScheduleRecord, ScheduleStatus


logger = logging.getLogger(__name__)


class UnknownScheduleKindError(ValueError):
    """A persisted schedule kind unknown to this binary."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# Fields writable via ``update``.  Identity/lifecycle columns (id, agent_name,
# team, kind, created_at) are immutable after insert.  Provenance fields
# (normalized_brief, source_instruction) are also immutable — set at creation
# only.  Runtime fields (status, active, spawned_task_ids, last_fired_at,
# fire_count, session_id, error, transcript_path, expires_at, indefinite,
# updated_at) are writable by the scheduler/runner.  fire_at, recurrence,
# and timezone are editable through the service layer.
_UPDATABLE = {
    "fire_at",
    "recurrence",
    "timezone",
    "status",
    "active",
    "expires_at",
    "indefinite",
    "spawned_task_ids",
    "last_fired_at",
    "fire_count",
    "end_reason",
    "session_id",
    "error",
    "transcript_path",
    "updated_at",
}


class ScheduleStore:
    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock, *, db=None) -> None:
        self._conn = conn
        self._lock = lock
        self._db = db

    # ------------------------------------------------------------------ id alloc

    def next_id(self) -> str:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT MAX(CAST(SUBSTR(id, 10) AS INTEGER)) AS m "
                "FROM schedules WHERE id GLOB 'SCHEDULE-[0-9]*'"
            )
            n = (cursor.fetchone()["m"] or 0) + 1
        return f"SCHEDULE-{n:03d}"

    # ------------------------------------------------------------------- helpers

    def _row_to_model(self, row) -> ScheduleRecord:
        try:
            kind = ScheduleKind(row["kind"])
        except (TypeError, ValueError) as exc:
            raise UnknownScheduleKindError(
                f"unknown schedule kind {row['kind']!r} for {row['id']}"
            ) from exc
        return ScheduleRecord(
            id=row["id"],
            agent_name=row["agent_name"],
            team=row["team"],
            kind=kind,
            fire_at=_parse_dt(row["fire_at"]),
            recurrence=json.loads(row["recurrence"]) if row["recurrence"] else None,
            timezone=row["timezone"],
            normalized_brief=row["normalized_brief"],
            source_instruction=row["source_instruction"],
            status=ScheduleStatus(row["status"]),
            active=row["active"],
            expires_at=_parse_dt(row["expires_at"]) if row["expires_at"] else None,
            indefinite=row["indefinite"],
            spawned_task_ids=json.loads(row["spawned_task_ids"]) if row["spawned_task_ids"] else [],
            last_fired_at=_parse_dt(row["last_fired_at"]) if row["last_fired_at"] else None,
            fire_count=row["fire_count"],
            end_reason=row["end_reason"],
            session_id=row["session_id"],
            error=row["error"],
            transcript_path=row["transcript_path"],
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    # ------------------------------------------------------------------ CRUD

    @staticmethod
    def _utc(dt: datetime) -> datetime:
        """Normalize a datetime to UTC, preserving the absolute instant."""
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def insert(self, record: ScheduleRecord) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO schedules (
                    id, agent_name, team, kind, fire_at, recurrence, timezone,
                    normalized_brief, source_instruction, status, active,
                    expires_at, indefinite, spawned_task_ids, last_fired_at,
                    fire_count, end_reason, session_id, error, transcript_path,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.id,
                    record.agent_name,
                    record.team,
                    record.kind.value,
                    self._utc(record.fire_at).isoformat(),
                    json.dumps(record.recurrence) if record.recurrence else None,
                    record.timezone,
                    record.normalized_brief,
                    record.source_instruction,
                    record.status.value,
                    record.active,
                    record.expires_at.isoformat() if record.expires_at else None,
                    record.indefinite,
                    json.dumps(record.spawned_task_ids),
                    record.last_fired_at.isoformat() if record.last_fired_at else None,
                    record.fire_count,
                    record.end_reason,
                    record.session_id,
                    mask_db_text(self._db, record.error),
                    record.transcript_path,
                    record.created_at.isoformat(),
                    record.updated_at.isoformat(),
                ),
            )
            self._conn.commit()

    def get(self, schedule_id: str) -> ScheduleRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM schedules WHERE id = ?", (schedule_id,)
            ).fetchone()
        return self._row_to_model(row) if row else None

    def list(
        self,
        *,
        agent: str | None = None,
        status: ScheduleStatus | None = None,
        limit: int = 50,
    ) -> list[ScheduleRecord]:
        limit = max(1, min(limit, 500))
        clauses: list[str] = []
        params: list[object] = []
        if agent is not None:
            clauses.append("agent_name = ?")
            params.append(agent)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM schedules {where} ORDER BY created_at DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return self._models_skipping_unknown_kinds(rows)

    def list_ids_by_status(self, statuses: set[str]) -> list[str]:
        """Exhaustive status-filtered schedule-id query (no cap, DB-side filter).

        ``list`` is a presentation list capped at 500 and ordered newest-first;
        using it for a liveness check can hide an old active row behind 500
        newer terminal rows. This returns every id whose status is in
        ``statuses`` so a portability preflight cannot miss an active schedule.
        Read-only.
        """
        if not statuses:
            return []
        placeholders = ",".join("?" * len(statuses))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id FROM schedules WHERE status IN ({placeholders})",
                tuple(sorted(statuses)),
            ).fetchall()
        return [row["id"] for row in rows]

    # ----------------------------------------------------- due / active helpers

    def list_due(self, now: datetime) -> list[ScheduleRecord]:
        """Return ``armed`` rows whose ``fire_at <= now``, ordered by fire_at ASC.

        Both ``fire_at`` (persisted) and ``now`` are normalized to UTC so
        timezone-offset TEXT values compare correctly.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM schedules "
                "WHERE status = ? AND fire_at <= ? "
                "ORDER BY fire_at ASC",
                (ScheduleStatus.ARMED.value, self._utc(now).isoformat()),
            ).fetchall()
        return self._models_skipping_unknown_kinds(rows)

    def _models_skipping_unknown_kinds(self, rows) -> list[ScheduleRecord]:
        records: list[ScheduleRecord] = []
        for row in rows:
            try:
                records.append(self._row_to_model(row))
            except UnknownScheduleKindError:
                logger.warning("Skipping schedule row with unknown schedule kind", exc_info=True)
        return records

    def active_count_for_agent(self, agent_name: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM schedules WHERE status = ? AND agent_name = ?",
                (ScheduleStatus.ARMED.value, agent_name),
            ).fetchone()
        return row["n"]

    def active_count_org(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM schedules WHERE status = ?",
                (ScheduleStatus.ARMED.value,),
            ).fetchone()
        return row["n"]

    @contextmanager
    def locked_due(
        self, selected: ScheduleRecord, cutoff: datetime,
    ) -> Iterator[ScheduleRecord | None]:
        """Revalidate a detached selection and serialize its decision and write.

        Enter after native_claim. Keep the shared lock even without a producer
        owner, and read mutable recurrence and renewal inputs only here.
        """
        with self._lock:
            # Reserve the SQLite writer before reading so another connection
            # cannot invalidate the decision either. The existing update or
            # claim commits before audit/publication. Release on loss or error.
            self._conn.execute("BEGIN IMMEDIATE").close()
            try:
                with closing(self._conn.cursor()) as cursor:
                    cursor.execute(
                        "SELECT * FROM schedules WHERE id = ? AND status = ? "
                        "AND fire_at = ? AND fire_count = ? AND fire_at <= ?",
                        (selected.id, ScheduleStatus.ARMED.value,
                         self._utc(selected.fire_at).isoformat(), selected.fire_count,
                         self._utc(cutoff).isoformat()),
                    )
                    row = cursor.fetchone()
                yield self._row_to_model(row) if row is not None else None
            finally:
                if self._conn.in_transaction:
                    self._conn.rollback()

    def claim_firing(self, schedule_id: str, *, now: datetime | None = None) -> bool:
        """Atomically claim an armed schedule for firing.

        Returns whether this caller changed the row from ``ARMED`` to
        ``FIRING``. A concurrent caller that loses the compare-and-set gets
        ``False`` without changing the row.
        """
        updated_at = self._utc(now if now is not None else _now()).isoformat()
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE schedules SET status = ?, updated_at = ? "
                "WHERE id = ? AND status = ?",
                (
                    ScheduleStatus.FIRING.value,
                    updated_at,
                    schedule_id,
                    ScheduleStatus.ARMED.value,
                ),
            )
            claimed = cursor.rowcount == 1
            self._conn.commit()
        return claimed

    # ------------------------------------------------------------------- update

    def update(self, schedule_id: str, **fields: object) -> None:
        if not fields:
            return
        with self._lock:
            self._update_uncommitted(schedule_id, **fields)
            self._conn.commit()

    def _update_uncommitted(self, schedule_id: str, **fields: object) -> None:
        """Caller holds the shared lock and owns commit/rollback."""
        if isinstance(fields.get('error'), str):
            fields['error'] = mask_db_text(self._db, fields['error'])
        bad = set(fields) - _UPDATABLE
        if bad:
            raise ValueError(f"unsupported schedule fields: {sorted(bad)}")
        # Always bump updated_at unless the caller explicitly passes it.
        fields.setdefault("updated_at", _now())
        assignments = []
        values: list[object] = []
        for key, value in fields.items():
            assignments.append(f"{key} = ?")
            if key in ("recurrence", "spawned_task_ids"):
                value = json.dumps(value)
            elif hasattr(value, "value"):
                value = value.value
            elif hasattr(value, "isoformat"):
                if key in ("fire_at", "expires_at", "last_fired_at") and isinstance(value, datetime):
                    value = self._utc(value)
                value = value.isoformat()
            values.append(value)
        values.append(schedule_id)
        with closing(self._conn.cursor()) as cursor:
            cursor.execute(f"UPDATE schedules SET {', '.join(assignments)} WHERE id = ?", values)

    def update_if(
        self,
        schedule_id: str,
        *,
        expected_status: ScheduleStatus,
        expected_fields: dict[str, object] | None = None,
        **fields: object,
    ) -> bool:
        """Update only the status/occurrence observed by a management caller."""
        expected_fields = expected_fields or {}
        if isinstance(fields.get('error'), str):
            fields['error'] = mask_db_text(self._db, fields['error'])
        bad = (set(fields) | set(expected_fields)) - _UPDATABLE
        if bad:
            raise ValueError(f"unsupported schedule fields: {sorted(bad)}")
        if not fields:
            return False
        fields.setdefault("updated_at", _now())

        def serialize(key: str, value: object) -> object:
            if key in ("recurrence", "spawned_task_ids"):
                return json.dumps(value)
            if hasattr(value, "value"):
                return value.value
            if hasattr(value, "isoformat"):
                if key in ("fire_at", "expires_at", "last_fired_at") and isinstance(value, datetime):
                    value = self._utc(value)
                return value.isoformat()
            return value

        assignments = ", ".join(f"{key} = ?" for key in fields)
        predicates = ["id = ?", "status = ?"]
        values = [serialize(key, value) for key, value in fields.items()]
        values.extend((schedule_id, expected_status.value))
        for key, value in expected_fields.items():
            predicates.append(f"{key} = ?")
            values.append(serialize(key, value))
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE schedules SET {assignments} WHERE {' AND '.join(predicates)}",
                values,
            )
            updated = cursor.rowcount == 1
            self._conn.commit()
        return updated

    def recover_firing(self) -> list[tuple[str, str]]:
        """Mark stale ``firing`` rows ``failed`` after a daemon restart.

        Mirrors ``WorkHoursStore.recover_running``: a schedule left ``firing``
        when the daemon died can never receive its callback.

        Returns a list of ``(schedule_id, agent_name)`` tuples for every
        recovered row so the caller can emit ``schedule_failed`` audit rows.
        """
        with self._lock:
            recovered: list[tuple[str, str]] = []
            records = [self._row_to_model(r) for r in self._conn.execute("SELECT * FROM schedules WHERE status='firing'")]
            admission = native_owner_uncommitted(self._db) if records else None
            states = admission.history_uncommitted() if admission is not None else None
            for record in records:
                if admission is not None:
                    if admission.preserve_uncommitted('schedule', record.id, record.agent_name, states=states):
                        continue
                if record.status == ScheduleStatus.FIRING:
                    self.update(
                        record.id,
                        status=ScheduleStatus.FAILED,
                        active=0,
                        error="daemon_restart",
                        updated_at=_now(),
                    )
                    recovered.append((record.id, record.agent_name))
            return recovered
