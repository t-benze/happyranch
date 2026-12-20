"""Org-local registration. A setup is not a participant, grant or invocation."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
import re
import secrets
import time

from runtime.infrastructure.db._shared import _late_database_now

_COUNTER = "external_agent_counter"
_PAGE = 128
_SWEEP = 512
_MAX_ENDS = 32
_NAME_SCAN = 4096
_FIELDS = (
    "agent_id", "name", "setup_rev", "state", "ended_cause", "setup_expires_at",
    "created_at", "claimed_at", "registered_at", "ended_at", "last_seen_at",
)
_COLUMNS = ", ".join(_FIELDS)


class RegistrationError(ValueError):
    def __init__(self, reason: str, current: dict | None = None):
        super().__init__(reason)
        self.current = current


def _facts(row) -> dict:
    return {**{field: row[field] for field in _FIELDS},
            "label": f"{row['name']} (external {row['agent_id']})", "live_grants": []}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _issue(now: datetime) -> tuple[str, str]:
    code = "hrsetup_" + base64.b32encode(secrets.token_bytes(16)).decode("ascii").rstrip("=")
    return code, (now + timedelta(minutes=10)).isoformat()


def _due(row, now: datetime) -> bool:
    return (row["state"] in ("pending", "claimed")
            and datetime.fromisoformat(row["setup_expires_at"]) <= now)


class ExternalAgentsMixin:
    @contextmanager
    def _registration_writer(self):
        # Even a lookup may discover a lapse. All decisions use the clock
        # *after* both writer locks. Never adopt another owner's transaction.
        started = time.monotonic()
        if not self._lock.acquire(timeout=1.0):
            raise RegistrationError("try_again")
        try:
            if self.in_transaction:
                raise RegistrationError("try_again")
            try:
                self.execute("BEGIN IMMEDIATE")
                yield _late_database_now()
                if time.monotonic() - started >= 7:
                    raise RegistrationError("try_again")
                self.commit()
            except BaseException:
                self.rollback()
                raise
        finally:
            self._lock.release()

    def _external_row(self, agent_id: str):
        return self.execute(
            f"SELECT {_COLUMNS} FROM external_agents WHERE agent_id=?", (agent_id,),
        ).fetchone()

    def _external_audit(self, row, actor: str, action: str, now: datetime) -> None:
        scope = "external_agents:" + row["agent_id"]
        payload = _facts(row)
        del payload["live_grants"]
        payload.update(scope=scope, at=now.isoformat())
        if action == "external_agent_ended":
            payload.update(cause=row["ended_cause"], ended_grant_count=0)
        # Use the facade's explicitly closed statement, with the same
        # uncommitted shape as AuditMixin and the writer's decision time.
        self.execute(
            "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) VALUES (?, ?, ?, ?, ?)",
            (scope, actor, action, json.dumps(payload), now.isoformat()),
        )

    def _end_external_setup(self, agent_id: str, cause: str, now: datetime):
        self.execute(
            "UPDATE external_agents SET state='ended',ended_cause=?,ended_at=?,"
            "setup_sha256=NULL,token_sha256=NULL WHERE agent_id=?",
            (cause, now.isoformat(), agent_id),
        )
        row = self._external_row(agent_id)
        actor = "founder" if cause == "cancelled" else "daemon"
        self._external_audit(row, actor, "external_agent_ended", now)
        return row

    def _current_external(self, row, now: datetime) -> dict | None:
        if row is None:
            return None
        if _due(row, now):
            row = self._end_external_setup(row["agent_id"], "setup_lapsed", now)
        return _facts(row)

    def _external_key(self, key: str, now: datetime) -> dict | None:
        row = self.execute(
            f"SELECT {_COLUMNS} FROM external_agents WHERE create_key=?", (key,),
        ).fetchone()
        return self._current_external(row, now)

    def external_agent_by_key(self, key: str) -> dict | None:
        with self._registration_writer() as now:
            return self._external_key(key, now)

    def external_agent(self, agent_id: str) -> dict | None:
        with self._registration_writer() as now:
            return self._current_external(self._external_row(agent_id), now)

    def list_external_agents(self, after: int = 0) -> tuple[list[dict], int | None]:
        with self._registration_writer() as now:
            rows = self.execute(
                f"SELECT rowid,{_COLUMNS} FROM external_agents WHERE rowid>? ORDER BY rowid LIMIT ?",
                (after, _PAGE + 1),
            ).fetchall()
            more = rows[_PAGE - 1]["rowid"] if len(rows) > _PAGE else None
            return [self._current_external(row, now) for row in rows[:_PAGE]], more

    def _reserve_external_name(self, name: str, now: datetime) -> None:
        # Each live identity has exactly one of these hashes. Seek past
        # retained NULLs. SQLite NOCASE does not fold non-ASCII characters.
        folded = name.casefold()
        for column, index in (("setup_sha256", "idx_external_agents_setup"),
                              ("token_sha256", "idx_external_agents_token")):
            rows = self.execute(
                f"SELECT agent_id,name,state,setup_expires_at FROM external_agents INDEXED BY {index} "
                f"WHERE {column} IS NOT NULL LIMIT ?", (_NAME_SCAN + 1,),
            ).fetchall()
            if len(rows) > _NAME_SCAN:
                raise RegistrationError("try_again")
            for row in rows:
                if row["name"].casefold() == folded:
                    if not _due(row, now):
                        raise RegistrationError("name_taken")
                    self._end_external_setup(row["agent_id"], "setup_lapsed", now)

    def start_external_agent(self, key: str, name: str) -> tuple[dict, str | None]:
        with self._registration_writer() as now:
            previous = self._external_key(key, now)
            if previous is not None:
                return previous, None
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
                raise RegistrationError("invalid_key")
            name = name.strip()
            if not 1 <= len(name) <= 40:
                raise RegistrationError("invalid_name")
            self._reserve_external_name(name, now)
            saved = self.execute("SELECT value_json FROM org_settings WHERE section=?", (_COUNTER,)).fetchone()
            number = (json.loads(saved[0]) if saved else 0) + 1
            self.execute(
                "INSERT INTO org_settings(section,value_json,updated_at,updated_by) VALUES(?,?,?,'daemon') "
                "ON CONFLICT(section) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
                (_COUNTER, json.dumps(number), now.isoformat()),
            )
            agent_id = f"EA-{number}"
            code, deadline = _issue(now)
            self.execute(
                "INSERT INTO external_agents(agent_id,name,create_key,state,setup_sha256,setup_expires_at,"
                "created_by,created_at) VALUES(?,?,?,'pending',?,?,'founder',?)",
                (agent_id, name, key, _digest(code), deadline, now.isoformat()),
            )
            row = self._external_row(agent_id)
            self._external_audit(row, "founder", "external_agent_registration_started", now)
            return _facts(row), code

    def replace_external_code(self, agent_id: str, revision: int) -> tuple[dict, str]:
        return self._change_external_setup(agent_id, revision, cancel=False)

    def cancel_external_agent(self, agent_id: str, revision: int) -> dict:
        result, _ = self._change_external_setup(agent_id, revision, cancel=True)
        return result

    def _change_external_setup(self, agent_id: str, revision: int, *, cancel: bool):
        with self._registration_writer() as now:
            current = self._current_external(self._external_row(agent_id), now)
            if current is None:
                raise RegistrationError("not_found")
            if cancel and current["ended_cause"] == "cancelled":
                return current, None
            if current["state"] == "pending" and current["setup_rev"] == revision:
                if cancel:
                    return _facts(self._end_external_setup(agent_id, "cancelled", now)), None
                code, deadline = _issue(now)
                self.execute(
                    "UPDATE external_agents SET setup_rev=setup_rev+1,setup_sha256=?,setup_expires_at=? "
                    "WHERE agent_id=?", (_digest(code), deadline, agent_id),
                )
                row = self._external_row(agent_id)
                self._external_audit(row, "founder", "external_agent_code_replaced", now)
                return _facts(row), code
        # Refuse after committing any independent lapse discovered above.
        raise RegistrationError("setup_changed", current)

    def redeem_external_code(self, code: str) -> str | None:
        digest = _digest(code)
        with self._registration_writer() as now:
            row = self.execute(
                f"SELECT {_COLUMNS},setup_sha256 FROM external_agents WHERE setup_sha256=?", (digest,),
            ).fetchone()
            if row is None or not secrets.compare_digest(row["setup_sha256"], digest):
                return None
            if self._current_external(row, now)["state"] != "pending":
                return None
            agent_id = row["agent_id"]
            login = "hrext_" + secrets.token_urlsafe(32)
            self.execute(
                "UPDATE external_agents SET state='claimed',setup_sha256=NULL,token_sha256=?,"
                "claimed_at=?,last_seen_at=? WHERE agent_id=?",
                (_digest(login), now.isoformat(), now.isoformat(), agent_id),
            )
            self._external_audit(self._external_row(agent_id), "external:" + agent_id, "external_agent_claimed", now)
            return login

    def external_contact(self, login: str, *, confirm: bool = False) -> dict | None:
        digest = _digest(login)
        with self._registration_writer() as now:
            row = self.execute(
                f"SELECT {_COLUMNS},token_sha256 FROM external_agents WHERE token_sha256=?", (digest,),
            ).fetchone()
            if row is None or not secrets.compare_digest(row["token_sha256"], digest):
                return None
            if self._current_external(row, now)["state"] not in ("claimed", "registered"):
                return None
            agent_id = row["agent_id"]
            latest = max(now, datetime.fromisoformat(row["last_seen_at"])) if row["last_seen_at"] else now
            if confirm and row["state"] == "claimed":
                self.execute(
                    "UPDATE external_agents SET state='registered',registered_at=?,last_seen_at=? WHERE agent_id=?",
                    (now.isoformat(), latest.isoformat(), agent_id),
                )
                row = self._external_row(agent_id)
                self._external_audit(row, "external:" + agent_id, "external_agent_registered", now)
            else:
                self.execute("UPDATE external_agents SET last_seen_at=? WHERE agent_id=?",
                             (latest.isoformat(), agent_id))
            return {"agent_id": agent_id, "name": row["name"], "state": row["state"]}

    def sweep_external_agents(self, after: int) -> int:
        with self._registration_writer() as now:
            rows = self.execute(
                "SELECT rowid,agent_id,state,setup_expires_at FROM external_agents "
                "WHERE rowid>? ORDER BY rowid LIMIT ?", (after, _SWEEP),
            ).fetchall()
            ended = 0
            for row in rows:
                if _due(row, now):
                    self._end_external_setup(row["agent_id"], "setup_lapsed", now)
                    ended += 1
                    if ended == _MAX_ENDS:
                        return row["rowid"]
            return rows[-1]["rowid"] if len(rows) == _SWEEP else 0
