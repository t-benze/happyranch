from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from datetime import datetime, timezone

from runtime.infrastructure.db import stage_lookup
from runtime.infrastructure.db._shared import _synchronized
from runtime.models import CompletionReport


class AuditMixin:
    # --- Audit Log ---

    def _bind_stage_lookup(self) -> None:
        if getattr(self, '_stage_writer', None) is not self._conn:
            stage_lookup.register(self._conn)
            self._stage_writer = self._conn

    def install_stage_lookup(self) -> None:
        with self.workflow_schema_transaction() as conn:
            self._bind_stage_lookup()
            stage_lookup.install(conn)

    @_synchronized
    def insert_audit_log(
        self,
        task_id: str,
        agent: str,
        action: str,
        payload: dict | None = None,
    ) -> int:
        if action != stage_lookup.ACTION:
            audit_id = self.insert_audit_log_uncommitted(task_id, agent, action, payload)
            self._conn.commit()
            return audit_id
        try:
            audit_id = self.insert_audit_log_uncommitted(task_id, agent, action, payload)
            self._conn.commit()
            return audit_id
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def insert_audit_log_uncommitted(
        self,
        task_id: str,
        agent: str,
        action: str,
        payload: dict | None = None,
        *,
        canonical_payload: bool = False,
    ) -> int:
        """Insert an audit row WITHOUT committing the transaction.

        The caller must call ``commit()`` to make the row durable.
        If the connection is closed without a commit (or an exception
        propagates through a context manager that closes the handle),
        the row is rolled back — no audit residue.

        This exists so that compound operations (e.g. adapter-profile
        binding) can batch the durable profile write, in-memory registry
        update, and audit write in a single logical transaction with a
        clean rollback path.  The standard ``insert_audit_log`` (which
        commits inline) is retained for all existing callers.
        """
        # New mixed cancellation must satisfy its retained canonical reader.
        # Existing native callers keep their original JSON bytes by default.
        if payload and canonical_payload:
            encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                 ensure_ascii=False, allow_nan=False)
        else:
            encoded = json.dumps(payload) if payload else None
        values = (task_id, agent, action, encoded, datetime.now(timezone.utc).isoformat())
        sql = "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) VALUES (?, ?, ?, ?, ?)"
        with closing(self._conn.cursor()) as cur:
            if action != stage_lookup.ACTION:
                cur.execute(sql, values)
                return cur.lastrowid

            # An outermost SAVEPOINT would commit on RELEASE. Preserve implicit
            # transaction ownership for callers without an explicit BEGIN.
            if not self._conn.in_transaction:
                cur.execute('BEGIN')
            cur.execute('SAVEPOINT insert_stage')
            try:
                cur.execute(sql, values)
                if cur.rowcount != 1:
                    raise sqlite3.IntegrityError('stage insert refused')
                audit_id = cur.lastrowid
                # A handle opened before installation also has to participate.
                # Only a genuinely generic database has no extension objects.
                cur.execute("SELECT 1 FROM main.sqlite_schema WHERE name GLOB 'ordinary_stage_*' LIMIT 1")
                if cur.fetchone() is not None:
                    self._bind_stage_lookup()
                    stage_lookup.promote(self._conn, audit_id)
                    # Check the postcondition at the savepoint boundary. A
                    # missed promotion must not turn a native write into raw debt.
                    cur.execute('SELECT 1 FROM main.ordinary_stage_proof WHERE id=? AND raw=certified',
                                (audit_id,))
                    if cur.fetchone() is None:
                        raise sqlite3.IntegrityError('stage promotion missing')
                cur.execute('RELEASE insert_stage')
                return audit_id
            except BaseException:
                if self._conn.in_transaction:
                    cur.execute('ROLLBACK TO insert_stage')
                    cur.execute('RELEASE insert_stage')
                raise

    @_synchronized
    def get_audit_logs(self, task_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM audit_log WHERE task_id = ? ORDER BY id", (task_id,)
        ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            if d.get("payload"):
                d["payload"] = json.loads(d["payload"])
            result.append(d)
        return result

    @_synchronized
    def get_escalation_episode_audit_tail(
        self, task_id: str, *, limit: int = 256,
    ) -> list[dict]:
        """Return the bounded audit subset needed for escalation display.

        Exact ``task_id`` equality keeps task rows separate from ``config:``,
        thread, and other scope-prefixed audit ids. The primary-key ``id``
        order makes the newest rows authoritative. The refusal writer's causal
        decision is adjacent in this action-filtered stream; the hard cap keeps
        a task with a long audit history from expanding the read model without
        bound and fails absent rather than consulting older rows.
        """
        from runtime.infrastructure.memory_collection import MAX_CENSUS_ROW_BYTES
        rows = self._conn.execute(
            "SELECT id, task_id, agent, action, timestamp FROM audit_log "
            "WHERE task_id = ? AND action IN ('escalation', 'orchestration_step') "
            "ORDER BY id DESC LIMIT ?",
            (task_id, limit),
        ).fetchall()
        # Only the current episode can supply prose. Stop at the preceding
        # escalation or an unreadable step, never step over a gap to older text.
        result = [dict(row, payload=None) for row in rows]
        remaining = MAX_CENSUS_ROW_BYTES
        found = False
        for item in result:
            if item["action"] == "escalation":
                if found:
                    break
                found = True
            elif not found:
                continue
            try:
                empty, payload = self._conn.execute(
                    "SELECT payload IS NULL, CASE WHEN length(CAST(payload AS BLOB)) <= ? THEN payload END "
                    "FROM audit_log WHERE id=?", (remaining, item["id"])).fetchone()
            except sqlite3.DataError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_TOOBIG:
                    raise
                empty, payload = False, None
            if empty:
                continue
            if payload is None:
                item.update(payload={}, unavailable=True)
                break
            remaining -= len(payload.encode())
            item["payload"] = json.loads(payload) if payload else None
            if item["action"] == "escalation" and "result_id" in (item["payload"] or {}):
                break  # An ordinary structured episode needs no older step.
        return result

    @_synchronized
    def get_audit_logs_by_action(self, action: str, since: str | None = None) -> list[dict]:
        """Get audit logs filtered by action, optionally since a date."""
        if since:
            rows = self._conn.execute(
                "SELECT * FROM audit_log WHERE action = ? AND timestamp >= ? ORDER BY id",
                (action, since),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM audit_log WHERE action = ? ORDER BY id", (action,)
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            if d.get("payload"):
                d["payload"] = json.loads(d["payload"])
            result.append(d)
        return result

    def get_audit_logs_for_agent_since(
        self, agent: str, since: str, *, limit: int = 200,
    ) -> list[dict]:
        """Audit rows authored by ``agent`` with ``timestamp >= since`` (ISO),
        capped to the most recent ``limit`` in chronological order.

        Window-scoped accessor for the dream input window (spec "Input Window":
        "audit rows involving the agent since window_start"). Distinct from
        ``get_audit_logs(task_id)``, which is keyed on the scope-id column.
        Delegates to ``query_audit_logs`` to avoid duplicating the filter SQL.
        """
        entries, _ = self.query_audit_logs(agent=agent, since=since, limit=limit)
        return entries

    @_synchronized
    def log_escalation_completion_once(self, report: CompletionReport, result_id: int) -> None:
        """Share a result-keyed receipt across inline, startup and zombie consumption."""
        row = self._conn.execute(
            "SELECT session_id FROM task_results WHERE id=? AND task_id=? AND agent=?",
            (result_id, report.task_id, report.agent),
        ).fetchone()
        if not row or self._conn.execute(
            """SELECT 1 FROM audit_log WHERE task_id=? AND agent=? AND action='completion_report'
               AND json_extract(payload, '$._result_row_id')=?
               AND json_extract(payload, '$._result_session_id')=? LIMIT 1""",
            (report.task_id, report.agent, result_id, row["session_id"]),
        ).fetchone():
            return
        self.insert_audit_log(report.task_id, report.agent, "completion_report",
                              {**report.model_dump(), "_result_row_id": result_id,
                               "_result_session_id": row["session_id"]})

    @_synchronized
    def has_task_completion_report_audit(self, *, task_id: str, agent: str, session_id: str, result_row_id: int) -> bool:
        """Whether recovery re-entry already has a completion-report receipt."""
        row = self._conn.execute(
            """SELECT 1 FROM audit_log WHERE task_id=? AND agent=?
               AND action='completion_report'
               AND json_extract(payload, '$._recovery_session_id')=?
               AND json_extract(payload, '$._result_row_id')=? LIMIT 1""",
            (task_id, agent, session_id, result_row_id),
        ).fetchone()
        return row is not None

    @_synchronized
    def has_orchestration_step_audit(self, *, task_id: str, step_number: int) -> bool:
        """Return whether this durable manager step was already recorded.

        Recovery has one immutable accepted result but the ordinary manager
        consumer records its step audit before applying its decision.  A
        process loss in that gap must re-enter the decision without minting a
        second step audit; the task's already-incremented step number is the
        established durable key for that audit.
        """
        row = self._conn.execute(
            """SELECT 1 FROM audit_log WHERE task_id=? AND agent='orchestrator'
               AND action='orchestration_step'
               AND json_extract(payload, '$.step_number')=? LIMIT 1""",
            (task_id, step_number),
        ).fetchone()
        return row is not None
