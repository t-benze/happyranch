"""Org-only, cooperative Founder-request cutover over the shipped v1 layout.

The store owns short SQLite transactions, never dispatch/cancellation or host
work. Hashes detect incoherent supported history, not hostile same-UID forgery.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema_load import SchemaCertificate, read_org_layout
from runtime.infrastructure.workflow_schema import (
    _CUTOVER_POLICY,
    _CUTOVER_STATES,
    _cutover_event_digest,
    _validate_cutover_data,
    _read_installed,
    draft_migration_guidance,
)

from runtime.workflows._read_exhaustion import exhausted
from runtime.workflows.coding_authority_history import _Budget


class WorkflowCutoverError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class WorkflowCutoverStore:
    def __init__(self, database: Database, *, org_slug: str) -> None:
        if not isinstance(org_slug, str) or not org_slug:
            raise WorkflowCutoverError("cutover_storage_corrupt")
        self._database = database
        self._org_slug = org_slug

    @contextmanager
    def _transaction(self, *, write: bool) -> Iterator[sqlite3.Connection]:
        with self._database._lock:
            conn = self._database._conn
            if conn.in_transaction:
                raise WorkflowCutoverError("cutover_operation_failed")
            try:
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield conn
                if write:
                    conn.commit()
                else:
                    conn.rollback()
            except BaseException:
                conn.rollback()
                raise

    def _read(self, conn: sqlite3.Connection, *, budget: _Budget | None = None,
              load_source: bool = False, load_target: bool = False,
              settle_records: bool = False) -> tuple:
        """Return local validation with marker/history for this unchanged snapshot."""
        try:
            if load_source:
                from runtime.infrastructure.workflow_schema_load import read_installed_for_org_load
                validated = read_installed_for_org_load(conn, expected_org_slug=self._org_slug, budget=budget)
            elif load_target:
                from runtime.infrastructure.workflow_schema_load import read_workflow_schema_target_for_org_load
                validated = read_workflow_schema_target_for_org_load(
                    conn, expected_org_slug=self._org_slug, budget=budget, schema_only=True,
                    legacy=lambda: _read_installed(conn, expected_org_slug=self._org_slug,
                                                   validate_data=False, budget=budget))
            else:
                validated = read_org_layout(conn, expected_org_slug=self._org_slug, budget=budget,
                    settle_records=settle_records,
                    legacy=lambda: _read_installed(conn, expected_org_slug=self._org_slug,
                                                   validate_data=False, budget=budget))
            marker, events = _validate_cutover_data(conn, expected_org_slug=self._org_slug)
            return marker, events, validated
        except (ValueError, sqlite3.DatabaseError) as exc:
            if exhausted(exc):
                raise WorkflowCutoverError("cutover_read_exhausted") from exc
            raise WorkflowCutoverError("cutover_storage_corrupt") from exc

    def _advance(self, conn: sqlite3.Connection, marker: dict, events: list[dict], *,
                 key: str, budget: _Budget) -> None:
        seq = marker["generation"] + 1
        event = {
            "id": f"cutover-event-{seq}", "event_seq": seq,
            "state_before": marker["state"], "state_after": _CUTOVER_STATES[seq - 1],
            "operation_key": key, "created_at": datetime.now(timezone.utc).isoformat(),
        }
        digest = _cutover_event_digest(
            event, org_slug=self._org_slug, previous_digest=events[-1]["event_digest"],
        )
        conn.execute(
            "INSERT INTO workflow_cutover_events VALUES (?,?,?,?,?,?,?)",
            (event["id"], seq, event["state_before"], event["state_after"], key,
             digest, event["created_at"]),
        )
        conn.execute(
            "UPDATE workflow_cutover_state SET state=?,generation=?,operation_key=?,"
            "disable_reason=?,updated_at=? WHERE singleton=1 AND generation=?",
            (event["state_after"], seq, key,
             "founder_disable_requested" if seq >= 5 else None,
             event["created_at"], marker["generation"]),
        )
        self._read(conn, budget=budget)  # Reconstruct changed target before COMMIT.

    def request(self, *, action: str, operation_key: str, expected_generation: int) -> dict:
        if (action not in ("enable", "disable") or not isinstance(operation_key, str)
                or re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", operation_key) is None
                or type(expected_generation) is not int or expected_generation < 1):
            raise WorkflowCutoverError("cutover_invalid_request")
        try:
            with self._transaction(write=True) as conn:
                budget = _Budget()
                marker, events, validated = self._read(conn, budget=budget)
                layout, _ = validated
                original = next((e for e in events if e["event_seq"] in (2, 5)
                                 and e["operation_key"] == operation_key), None)
                if layout in ("E", "G", "H", "I", "J") and self._draft_readiness_blockers(conn, _validated=validated):
                    raise WorkflowCutoverError("cutover_storage_corrupt")
                replayed = original is not None
                if original is not None:
                    original_action = "enable" if original["event_seq"] == 2 else "disable"
                    if action != original_action or expected_generation != original["event_seq"] - 1:
                        raise WorkflowCutoverError("cutover_operation_conflict")
                else:
                    if expected_generation != marker["generation"]:
                        raise WorkflowCutoverError("cutover_generation_stale")
                    allowed = "enable" if marker["state"] == "installed_legacy_only" else (
                        "disable" if marker["state"] == "enabled" else None
                    )
                    if action != allowed:
                        raise WorkflowCutoverError("cutover_transition_not_allowed")
                    if action == "enable" and layout == "F":
                        raise WorkflowCutoverError("draft_schema_migration_required")
                    self._advance(conn, marker, events, key=operation_key, budget=budget)
                    original = {"id": f"cutover-event-{marker['generation'] + 1}",
                                "event_seq": marker["generation"] + 1}
            # The authentic request/fence is durable before reconciliation.
            projection = self.recover_authorized()
            return {
                **projection, "request_event_id": original["id"],
                "request_generation": original["event_seq"], "request_action": action,
                "replayed": replayed,
            }
        except sqlite3.DatabaseError as exc:
            raise WorkflowCutoverError("cutover_operation_failed") from exc

    def recover_authorized(self) -> dict:
        """Advance only a validated committed request, at most three commits.

        Every boundary rechecks the authoritative layout/history and the real
        verification/drain snapshot under a fresh writer reservation.
        """
        try:
            for _ in range(3):
                with self._transaction(write=True) as conn:
                    budget = _Budget()
                    marker, events, validated = self._read(conn, budget=budget, load_source=True)
                    state = marker["state"]
                    if state in ("enable_requested", "compatibility_verified"):
                        if self._compatibility_blockers(conn, _validated=validated):
                            break
                    elif state == "draining":
                        if self._drain_blockers(conn, _validated=validated):
                            break
                    elif state != "disable_requested" or self._draft_readiness_blockers(conn, _validated=validated):
                        break
                    self._advance(conn, marker, events, key=marker["operation_key"], budget=budget)
        except sqlite3.DatabaseError:
            # The request remains durable; projection must report its pending
            # stage rather than turn a failed reconciliation into a rollback.
            projection = self.get()
            projection["blockers"].append(self._blocker(
                "cutover_recovery_unavailable", owner="workflow_cutover_reconciler",
                required_action="retry_same_request_or_cold_reopen",
            ))
            projection["reconciliation_required"] = True
            return projection
        return self.get(_load_target=True)

    def get(self, *, _load_target: bool = False) -> dict:
        try:
            with self._transaction(write=False) as conn:
                marker, events, validated = self._read(conn, load_target=_load_target, settle_records=True)
                return self._projection(conn, marker, events, _validated=validated)
        except sqlite3.DatabaseError as exc:
            raise WorkflowCutoverError("cutover_operation_failed") from exc

    def _projection(self, conn: sqlite3.Connection, marker: dict, events: list[dict], *, _validated=None) -> dict:
        if _validated is None:
            _validated = read_org_layout(conn, expected_org_slug=self._org_slug,
                legacy=lambda: _read_installed(conn, expected_org_slug=self._org_slug, validate_data=False))
        if marker["state"] in ("enable_requested", "compatibility_verified"):
            blockers = self._compatibility_blockers(conn, _validated=_validated)
        elif marker["state"] in ("disable_requested", "draining", "drained"):
            blockers = self._drain_blockers(conn, _validated=_validated)
        else:
            blockers = self._draft_readiness_blockers(conn, _validated=_validated)
        return {
            "org_slug": self._org_slug, **marker, "events": events,
            "allowed_actions": (["enable"] if not blockers else []) if marker["generation"] == 1 else (
                ["disable"] if marker["state"] == "enabled" else []
            ),
            "blockers": blockers, "reconciliation_required": bool(blockers),
            "verification": None if len(events) < 3 else {
                "event_id": events[2]["id"], "policy": _CUTOVER_POLICY,
            },
        }

    @staticmethod
    def _blocker(code: str, *, owner: str, required_action: str, **facts: str) -> dict:
        return {"code": code, "owner": owner, "required_action": required_action, **facts}

    @staticmethod
    def _workflow_tables(conn: sqlite3.Connection) -> list[str]:
        # Immutable inbox/consumption history already represents this derived
        # key-only work list; it adds no cutover or downgrade obligation.
        return [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name LIKE 'workflow\\_%' ESCAPE '\\' AND name!='workflow_seq_pending' ORDER BY name"
        )]

    def _integrity_blockers(self, conn: sqlite3.Connection) -> list[dict]:
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            return [self._blocker("cutover_foreign_key_integrity", owner="workflow_cutover_reconciler",
                                  required_action="reconcile_storage")]
        return []

    def _draft_readiness_blockers(self, conn: sqlite3.Connection, *, _validated=None) -> list[dict]:
        if _validated is None:
            _validated = read_org_layout(conn, expected_org_slug=self._org_slug,
                legacy=lambda: _read_installed(conn, expected_org_slug=self._org_slug, validate_data=False))
        layout = _validated.layout.document if isinstance(_validated, SchemaCertificate) else _validated[0]
        if layout in ("E", "G", "H", "I", "J"):
            # The shared installed reader rejects retired operational rows.
            # Readiness retains only the canonical layout prerequisite.
            return []
        path = self._database.path
        runtime_root = str(path.parent.parent.parent) if (
            path.name == "happyranch.db" and path.parent.name == self._org_slug
            and path.parent.parent.name == "orgs"
        ) else "<absolute-root>"
        return [self._blocker("draft_schema_migration_required", owner="operator",
                             required_action=draft_migration_guidance(org_slug=self._org_slug, runtime_root=runtime_root))]

    def _compatibility_blockers(self, conn: sqlite3.Connection, *, _validated=None) -> list[dict]:
        blockers = self._draft_readiness_blockers(conn, _validated=_validated)
        if not isinstance(_validated, SchemaCertificate):
            blockers += self._integrity_blockers(conn)
        # Inert template and coordinated authority/profile foundations are
        # permitted. Every other workflow work relation must still be empty.
        for table in self._workflow_tables(conn):
            if table in ("workflow_adapter_versions", "workflow_cutover_state", "workflow_cutover_events", "workflow_draft_adapter_versions", "workflow_submission_schema_versions"):
                continue
            if table.startswith(("workflow_template_", "workflow_authority_",
                                 "workflow_publication_", "workflow_profile_")):
                continue
            row = conn.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()
            if row is not None:
                facts = dict(row)
                blockers.append(self._blocker(
                    "cutover_pre_enable_work", record_id=str(facts.get("id", facts.get("record_id", table))),
                    owner=str(facts.get("recovery_owner", "workflow_recovery")),
                    required_action="resolve_pre_enable_work", deferred_to="U2D/U5",
                ))
        return blockers

    def _drain_blockers(self, conn: sqlite3.Connection, *, _validated=None) -> list[dict]:
        # The central coding reader validates complete immutable setup histories and
        # pointers, including metadata paths. Setup/import/mapping history has no
        # run/host tail to drain; source/run/attempt/event/receipt families refuse.
        if _validated is None:
            _validated = read_org_layout(conn, expected_org_slug=self._org_slug,
                legacy=lambda: _read_installed(conn, expected_org_slug=self._org_slug, validate_data=False))
        blockers = self._draft_readiness_blockers(conn, _validated=_validated)
        if isinstance(_validated, SchemaCertificate):
            # D1 positively excluded every retained operational obligation.
            # The local cutover marker/events were authenticated by _read.
            return blockers
        blockers += self._integrity_blockers(conn)
        if _validated[1] is not None:
            saved = _validated[1].queued
            for instance, entry in saved.runs.items():
                if entry['native'].get('returned'):
                    continue  # Complete original native and caller closure.
                blockers.append(self._blocker('cutover_coding_queued', record_id=instance,
                    owner='workflow_coding', required_action='retain_compatible_coding_runtime'))
        return blockers

    def downgrade_preflight(self) -> dict:
        try:
            with self._transaction(write=False) as conn:
                marker, events, validated = self._read(conn)
                blockers = self._integrity_blockers(conn)
                from runtime.infrastructure.task_pause_controls import validate_pause_schema
                if validate_pause_schema(conn, org_slug=self._org_slug, allow_absent=True):
                    blockers.append(self._blocker(
                        "pause_schema_requires_compatible_reader", owner="operator",
                        required_action="retain_pause_compatible_runtime",
                    ))

                from runtime.identities.schema import validate_names
                if validate_names(conn, org_slug=self._org_slug):
                    blockers.append(self._blocker("naming_schema_requires_compatible_reader", owner="operator",
                                                  required_action="retain_compatible_runtime"))
                layout, coding = validated
                if coding is not None:
                    blockers.append(self._blocker("coding_schema_requires_compatible_reader", owner="operator",
                                                  required_action="retain_compatible_runtime"))
                if layout in ("E", "G", "H", "I", "J"):
                    blockers.append(self._blocker("document_revision_schema_requires_compatible_reader" if layout in ("I", "J") else "author_handoff_schema_requires_compatible_reader" if layout == "H" else "submission_schema_requires_compatible_reader" if layout == "G" else "draft_schema_requires_compatible_reader", owner="operator",
                                                  required_action="retain_compatible_runtime"))
                if marker["generation"] != 1:
                    blockers.append(self._blocker(
                        "cutover_history_prevents_downgrade", owner="workflow_cutover_reconciler",
                        required_action="retain_current_runtime",
                    ))
                for table in self._workflow_tables(conn):
                    if table in ("workflow_adapter_versions", "workflow_cutover_state", "workflow_cutover_events", "workflow_draft_adapter_versions", "workflow_submission_schema_versions"):
                        continue
                    if conn.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone() is not None:
                        blockers.append(self._blocker(
                            "cutover_data_prevents_downgrade", record_id=table, owner="workflow_cutover_reconciler",
                            required_action="retain_current_runtime",
                        ))
                return {"eligible": not blockers, "blockers": blockers,
                        "projection": self._projection(conn, marker, events, _validated=validated)}
        except sqlite3.DatabaseError as exc:
            raise WorkflowCutoverError("cutover_operation_failed") from exc
