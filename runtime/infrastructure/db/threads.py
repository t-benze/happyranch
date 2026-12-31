from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from runtime.infrastructure.thread_archive import after_thread_invocations_commit

import base64
import binascii
import json
import re
import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from runtime.orchestrator.teams import TeamsRegistry

from runtime.infrastructure.db._shared import _late_database_now as _now, _synchronized
from runtime.infrastructure.thread_mentions import MessageAddresses, parse_mentions
from runtime.models import (
    ThreadAttachment,
    ThreadInvocation,
    ThreadInvocationPurpose,
    ThreadInvocationStatus,
    ThreadMessage,
    ThreadMessageKind,
    ThreadParticipant,
    ThreadRecord,
    ThreadStatus,
)


def _thread_page_order(bucket: str) -> list[tuple[str, str]]:
    if bucket == "open":
        return [
            ("CASE WHEN t.pinned_at IS NOT NULL THEN 0 ELSE 1 END", "ASC"),
            ("CASE WHEN t.pinned_at IS NOT NULL THEN CAST(SUBSTR(t.id, 5) AS INTEGER) ELSE 0 END", "DESC"),
            ("t.started_at COLLATE BINARY", "DESC"),
            ("t.id COLLATE BINARY", "DESC"),
        ]
    stamp = "COALESCE(t.archived_at, t.started_at)" if bucket == "archived" else "t.started_at"
    return [(f"{stamp} COLLATE BINARY", "DESC"), ("t.id COLLATE BINARY", "DESC")]


def _thread_page_cursor(
    cursor: str, *, org: str, bucket: str, page_size: int,
) -> list[int | str]:
    """Validate an unsigned continuation hint against its complete read scope."""
    try:
        if not cursor or len(cursor) > 4096 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in cursor):
            raise ValueError
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
            fields: dict[str, object] = {}
            for name, value in pairs:
                if name in fields:
                    raise ValueError
                fields[name] = value
            return fields

        value = json.loads(raw, object_pairs_hook=unique_fields)
        if not isinstance(value, dict) or set(value) != {"v", "org", "bucket", "size", "key"}:
            raise ValueError
        if type(value["v"]) is not int or value["v"] != 1 or type(value["size"]) is not int:
            raise ValueError
        if (value["org"], value["bucket"], value["size"]) != (org, bucket, page_size):
            raise ValueError
        key = value["key"]
        types = [int, int, str, str] if bucket == "open" else [str, str]
        if not isinstance(key, list) or len(key) != len(types) or any(type(k) is not kind for k, kind in zip(key, types)):
            raise ValueError
        if bucket == "open" and (key[0] not in (0, 1) or not -(2**63) <= key[1] < 2**63 or (key[0] == 1 and key[1] != 0)):
            raise ValueError
        if not key[-1] or not key[-2]:
            raise ValueError
        return key
    except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError) as exc:
        raise ValueError("invalid_thread_cursor") from exc


# The complete archive-owner relation for automatic settlement admission.
# Breaker history is an owner, never a live obligation.
_THREAD_ARCHIVE_OWNERS_SQL = """
    SELECT agent_name, 'invocation' AS source, purpose, 1 AS live
    FROM thread_invocations WHERE thread_id=:thread_id AND status='pending'
    UNION ALL
    SELECT agent_name, 'delivery', NULL,
        queued_invocation_token IS NOT NULL OR running_invocation_token IS NOT NULL
        OR required_through_seq > acknowledged_through_seq
    FROM thread_reply_delivery_state WHERE thread_id=:thread_id
    UNION ALL
    SELECT agent_name, 'breaker', NULL, 0
    FROM thread_reply_breaker_episodes WHERE thread_id=:thread_id
    UNION ALL
    SELECT d.agent_name, 'deferral', NULL, 1 FROM thread_exchange_deferrals d
    JOIN thread_reply_exchange e ON e.thread_id=d.thread_id AND e.exchange_id=d.exchange_id
    WHERE d.thread_id=:thread_id AND d.state='held' AND e.state='open'
"""


class ThreadForwardRefused(ValueError):
    """A task-linked source cannot be forwarded via compose."""

    code = "task_thread_forward_refused"


class ThreadResolutionError(ValueError):
    """Resolution refusal from the transaction owner; never a partial callback."""

    def __init__(self, status_code: int, code: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code


class ThreadsMixin:
    # --- Threads Core ---

    def _thread_has_founder_hold_uncommitted(self, thread_id: str) -> bool:
        """Current pending founder addresses; NULL history uses lexical IDs only."""
        with closing(self._conn.execute(
            "SELECT addresses_founder, body_markdown FROM thread_messages "
            "WHERE thread_id = ? AND kind = 'message' AND speaker != 'founder' "
            "AND seq > (SELECT COALESCE(MAX(seq), 0) FROM thread_messages "
            "WHERE thread_id = ? AND kind = 'message' AND speaker = 'founder')",
            (thread_id, thread_id),
        )) as rows:
            return any(
                bool(row["addresses_founder"]) if row["addresses_founder"] is not None
                else any(token.casefold() == "founder" for token in parse_mentions(row["body_markdown"]))
                for row in rows
            )

    def _validate_thread_resolution_uncommitted(
        self, thread_id: str, speaker: str, *, founder_addressed: bool,
        next_owner: str | None = None, teams: TeamsRegistry | None = None,
        known_agents: set[str] | None = None,
    ) -> None:
        thread = self._conn.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)).fetchone()
        if thread is None or thread["status"] != "open":
            raise ThreadResolutionError(400, "thread_not_open")
        if (thread["composed_from_task_id"] is None or thread["composed_by"] == "founder"
                or thread["composed_from_dream_id"] is not None):
            raise ThreadResolutionError(403, "thread_not_task_composed")
        team = teams.team_for_agent(thread["composed_by"]) if teams is not None else None
        manager = teams.executable_manager_for_team(team) if team is not None else None
        if speaker != thread["composed_by"] and speaker != manager:
            raise ThreadResolutionError(403, "thread_resolution_not_authorized")
        if not self._conn.execute(
            "SELECT 1 FROM thread_participants WHERE thread_id = ? AND agent_name = ?",
            (thread_id, speaker),
        ).fetchone():
            raise ThreadResolutionError(403, "not_a_participant")
        if next_owner == "founder":
            raise ThreadResolutionError(409, "founder_decision_pending")
        if next_owner is not None and next_owner not in (known_agents or set()):
            raise ThreadResolutionError(422, "unknown_next_owner")
        if founder_addressed or self._thread_has_founder_hold_uncommitted(thread_id):
            raise ThreadResolutionError(409, "founder_decision_pending")

    def _validate_invocation_resolution_uncommitted(
        self, thread_id: str, speaker: str, token: str, *, founder_addressed: bool,
        next_owner: str | None, teams: TeamsRegistry | None, known_agents: set[str] | None,
    ) -> ThreadInvocation:
        """Recheck the actual turn and current thread before any callback effect."""
        self._validate_thread_resolution_uncommitted(
            thread_id, speaker, founder_addressed=founder_addressed,
            next_owner=next_owner, teams=teams, known_agents=known_agents,
        )
        inv = self.get_pending_invocation(token)
        if inv is None:
            raise ThreadResolutionError(409, "invocation_token_consumed")
        if inv.thread_id != thread_id or inv.agent_name != speaker:
            raise ThreadResolutionError(401, "invocation_token_invalid")
        if inv.purpose not in (ThreadInvocationPurpose.REPLY, ThreadInvocationPurpose.TASK_FOLLOWUP):
            raise ThreadResolutionError(400, "resolution_wrong_invocation_purpose")
        answer = self._conn.execute(
            "SELECT kind, speaker FROM thread_messages WHERE thread_id=? AND seq=?",
            (thread_id, inv.triggering_seq),
        ).fetchone()
        if answer is None or answer["kind"] != "message" or answer["speaker"] in (speaker, "founder"):
            raise ThreadResolutionError(409, "resolution_not_answer_turn")
        if self._conn.execute(
            "SELECT 1 FROM thread_messages WHERE thread_id=? AND kind='message' AND seq>? LIMIT 1",
            (thread_id, inv.triggering_seq),
        ).fetchone():
            raise ThreadResolutionError(409, "resolution_stale")
        return inv

    def _resolve_thread_uncommitted(
        self, thread_id: str, *, seq: int, speaker: str, task_id: str | None,
        next_owner: str | None, via: str = "send", invocation: ThreadInvocation | None = None,
        reason: str | None = None,
    ) -> None:
        self._conn.execute(
            "UPDATE threads SET resolved_seq = ?, resolved_by = ?, resolved_at = ?, "
            "resolved_from_task_id = ?, resolution_next_owner = ? WHERE id = ?",
            (seq, speaker, _now().isoformat(), task_id, next_owner, thread_id),
        )
        payload = {"seq": seq, "resolved_from_task_id": task_id, "next_owner": next_owner,
                   "via": via, "triggering_seq": invocation.triggering_seq if invocation else None}
        if invocation is not None:
            payload["invocation_id"] = invocation.id
        if via == "decline":
            payload["reason"] = reason
        self.insert_audit_log_uncommitted(
            task_id=thread_id, agent=speaker, action="thread_resolved",
            payload=payload,
        )

    def _clear_thread_resolution_uncommitted(self, thread_id: str) -> int | None:
        row = self._conn.execute("SELECT resolved_seq FROM threads WHERE id = ?", (thread_id,)).fetchone()
        if row is None or row["resolved_seq"] is None:
            return None
        self._conn.execute(
            "UPDATE threads SET resolved_seq = NULL, resolved_by = NULL, resolved_at = NULL, "
            "resolved_from_task_id = NULL, resolution_next_owner = NULL WHERE id = ?",
            (thread_id,),
        )
        return row["resolved_seq"]

    @_synchronized
    def resume_thread_with_audit(self, thread_id: str) -> None:
        """Reopen and forget resolution atomically with the existing resume audit."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute("SELECT archived_at FROM threads WHERE id = ?", (thread_id,)).fetchone()
            cleared_seq = self._clear_thread_resolution_uncommitted(thread_id)
            self._conn.execute("UPDATE threads SET status = 'open' WHERE id = ?", (thread_id,))
            self.insert_audit_log_uncommitted(
                task_id=thread_id, agent="founder", action="thread_resumed",
                payload={"prior_archived_at": row["archived_at"], "cleared_resolution_seq": cleared_seq},
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def next_thread_id(self) -> str:
        """Return the next available THR-NNN id.

        Callers must hold DaemonState.db_lock across the next_thread_id() +
        insert_thread() pair to avoid duplicate IDs under concurrent requests
        (same requirement as next_task_id).
        """
        cursor = self._conn.execute(
            "SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) AS m "
            "FROM threads WHERE id GLOB 'THR-[0-9]*'"
        )
        maximum = cursor.fetchone()["m"] or 0
        # P5 reserves a real compose ID in a private durable intent before the
        # filesystem move. Ordinary writers must not allocate that same ID.
        if self._conn.execute("SELECT 1 FROM sqlite_schema WHERE name='thread_message_operations_v1'").fetchone():
            reserved = self._conn.execute("SELECT MAX(CAST(SUBSTR(thread_id,5) AS INTEGER)) FROM "
                "thread_message_operations_v1 WHERE thread_id GLOB 'THR-[0-9]*'").fetchone()[0] or 0
            maximum = max(maximum, reserved)
        reserved = self._conn.execute("SELECT MAX(CAST(SUBSTR(json_extract(metadata_json,'$.thread_id'),5) AS INTEGER)) "
            "FROM shared_artifact_operations WHERE operation='compose_private' AND phase NOT IN ('committed','aborted')").fetchone()[0] or 0
        maximum = max(maximum, reserved)
        n = maximum + 1
        return f"THR-{n:03d}"

    @_synchronized
    def insert_thread(
        self, t: ThreadRecord, *, uncommitted: bool = False, guard_source: str | None = None,
    ) -> None:
        # Agent compose doesn't store forward attribution. Fence an explicit
        # declaration under the same writer without adding it to the record.
        if guard_source is not None and not uncommitted:
            self._conn.execute("BEGIN IMMEDIATE")
        try:
            if guard_source is not None and self.has_task_thread_link(guard_source):
                raise ThreadForwardRefused(ThreadForwardRefused.code)
            self._insert_thread_uncommitted(t)
        except BaseException as exc:
            # Attachment writers own rollback and compensation.
            refused = isinstance(exc, sqlite3.IntegrityError) and str(exc) == ThreadForwardRefused.code
            if not uncommitted and (refused or guard_source is not None):
                self._conn.rollback()
            if refused:
                raise ThreadForwardRefused(ThreadForwardRefused.code) from exc
            raise
        if not uncommitted:
            self._conn.commit()

    @_synchronized
    def has_task_thread_link(self, thread_id: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM task_thread_links WHERE thread_id=? LIMIT 1", (thread_id,),
        ).fetchone() is not None

    def _task_thread_audience_json_uncommitted(self, thread_id: str) -> str:
        """Read inside the caller's preview snapshot or link writer, without guest credentials."""
        agents = self._conn.execute(
            "SELECT agent_name FROM thread_participants WHERE thread_id=? ORDER BY agent_name", (thread_id,),
        ).fetchall()
        guests = self._conn.execute(
            "SELECT guest_id, state FROM thread_guests WHERE thread_id=? ORDER BY guest_id", (thread_id,),
        ).fetchall()
        thread = self._conn.execute("SELECT status FROM threads WHERE id=?", (thread_id,)).fetchone()
        if thread is None or thread["status"] not in ("open", "archived"):
            raise ValueError("task_thread_ineligible_audience")
        return json.dumps({
            "founder": True, "agents": [row["agent_name"] for row in agents],
            "guests": [dict(row) for row in guests], "archived": thread["status"] == "archived",
        }, sort_keys=True, separators=(",", ":"))

    def _task_thread_audience_matches_uncommitted(self, thread_id: str, confirmed: str) -> bool:
        # Inactivity is a confirmation fact. Recheck the complete live roster,
        # including those historical IDs, and every other audience field.
        current = self._task_thread_audience_json_uncommitted(thread_id)
        if current == confirmed:
            return True
        snapshot = json.loads(confirmed)
        inactive = snapshot.pop("inactive_agents", None)
        if not isinstance(inactive, list) or not inactive or inactive != sorted(set(inactive)):
            return False
        return (current == json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
                and set(inactive) < set(snapshot["agents"]))

    def _insert_task_thread_link_uncommitted(
        self, *, root_task_id: str, selected_task_id: str, thread_id: str, question_seq: int,
        audience_json: str, card_json: str, request_key: str, request_digest: str,
        preview_digest: str, terminal_status: str | None = None,
    ) -> None:
        """Join the Founder question writer after ancestry, access and content checks."""
        if not self._conn.in_transaction:
            raise RuntimeError("task_thread_writer_required")
        if not self._task_thread_audience_matches_uncommitted(thread_id, audience_json):
            raise ValueError("task_thread_audience_changed")
        now = _now().isoformat()
        self._conn.execute(
            """INSERT INTO task_thread_links (
                root_task_id, selected_task_id, thread_id, linked_by, linked_at,
                question_message_id, question_seq, audience_json, card_json,
                request_key, request_digest, preview_digest, state, terminal_status, decided_at
            ) VALUES (?, ?, ?, 'founder', ?,
                (SELECT id FROM thread_messages WHERE thread_id=? AND seq=?), ?, ?, ?,
                ?, ?, ?, ?, ?, ?)""",
            (root_task_id, selected_task_id, thread_id, now, thread_id, question_seq, question_seq,
             audience_json, card_json, request_key, request_digest, preview_digest,
             "inline" if terminal_status is not None else "pending", terminal_status,
             now if terminal_status is not None else None),
        )

    def _settle_task_thread_link_uncommitted(
        self, root_task_id: str, *, terminal_status: str | None = None,
        delayed_seq: int | None = None, reason: str | None = None,
    ) -> bool:
        """Settle once. The writer must roll back any appended result on a lost claim."""
        if not self._conn.in_transaction:
            raise RuntimeError("task_thread_writer_required")
        return self._conn.execute(
            """UPDATE task_thread_links SET state=?, terminal_status=?, decided_at=?, reason=?,
                delayed_seq=?, delayed_message_id=(SELECT id FROM thread_messages
                    WHERE thread_id=task_thread_links.thread_id AND seq=?)
               WHERE root_task_id=? AND state='pending'""",
            ("withheld" if reason is not None else "posted", terminal_status, _now().isoformat(),
             reason, delayed_seq, delayed_seq, root_task_id),
        ).rowcount == 1

    def compose_shared_thread(
        self, *, thread: ThreadRecord, speaker: str, participants: list[str],
        recipients: list[str], initial_recipients: list[str], body_markdown: str | None,
        attachments: list[ThreadAttachment], service: object,
        uploads: list[tuple[str, bytes, str | None]] | None = None,
        private_store: object | None = None,
        private_uploads: list[tuple[str, bytes, str | None]] | None = None,
        file_service: object | None = None,
        guard_source: str | None = None,
        addresses: MessageAddresses | None = None,
        revalidate: Callable[[], None] | None = None,
    ) -> tuple[str, int, list]:
        if private_uploads:
            return self.compose_private_thread(thread=thread, speaker=speaker, participants=participants,
                recipients=recipients, initial_recipients=initial_recipients, body_markdown=body_markdown,
                attachments=attachments, service=service, uploads=private_uploads, file_service=file_service,
                guard_source=guard_source, addresses=addresses, revalidate=revalidate)
        with self._lock:
            return self._compose_artifact_thread(thread=thread, speaker=speaker, participants=participants,
                recipients=recipients, initial_recipients=initial_recipients, body_markdown=body_markdown,
                attachments=attachments, service=service, uploads=uploads,
                empty_private=private_uploads is not None, guard_source=guard_source,
                addresses=addresses, revalidate=revalidate)

    def compose_private_thread(
        self, *, thread: ThreadRecord, speaker: str, participants: list[str],
        recipients: list[str], initial_recipients: list[str], body_markdown: str | None,
        attachments: list[ThreadAttachment], service: object,
        uploads: list[tuple[str, bytes, str | None]], file_service: object,
        guard_source: str | None = None,
        addresses: MessageAddresses | None = None,
        revalidate: Callable[[], None] | None = None,
    ) -> tuple[str, int, list]:
        """Legacy private compose joins private rows, routing and accounting."""
        from contextlib import ExitStack
        from runtime.infrastructure.thread_message_operations import _observed_publication
        from runtime.org_secrets.content import snapshot_for

        addresses = addresses or self.prepare_thread_message(body_markdown)
        with ExitStack() as readers:
            selected = []
            snapshot = snapshot_for(self.db_path.parent) if attachments else None
            for attachment in attachments:
                frozen = service.select_for_bind(attachment.artifact_name, getattr(attachment, 'generation', None))
                readers.callback(frozen.reader.close)
                frozen.sha256 = self._thread_message_operations._scan(frozen.reader, snapshot, lambda: None)
                selected.append(frozen)
            if revalidate is not None:
                revalidate()
            with self.private_thread_uploads(file_service, uploads=uploads, speaker=speaker) as (tid, written, allocations):
                thread.id = tid
                def publish() -> tuple[str, int, list]:
                    with self._thread_message_operations.publication(file_service, materializations=allocations) as conn, service.frozen_bindings(selected):
                        if revalidate is not None:
                            revalidate()
                        else:
                            self.validate_thread_message(addresses)
                        for frozen in selected:
                            service.validate_frozen_bind(conn, frozen)
                        self.insert_thread(thread, uncommitted=True, guard_source=guard_source)
                        stamp = _now().isoformat()
                        for name in dict.fromkeys(participants):
                            if name not in ('founder', '@founder'):
                                conn.execute('INSERT INTO thread_participants(thread_id,agent_name,added_at,added_by) VALUES(?,?,?,?)',
                                    (tid, name, stamp, speaker))
                        all_attachments = attachments + self.publish_private_uploads_in(conn, written, speaker)
                        seq, arrivals = self.record_conversational_arrival_in(conn, thread_id=tid, speaker=speaker,
                            kind=ThreadMessageKind.MESSAGE, body_markdown=body_markdown, attachments=all_attachments,
                            recipients=recipients, _addresses=addresses)
                        conn.execute('UPDATE threads SET turns_used=turns_used+1 WHERE id=?', (tid,))
                        self.insert_audit_log_uncommitted(task_id=tid, agent=speaker, action='thread_started',
                            payload=dict(subject=thread.subject, initial_recipients=initial_recipients,
                                forwarded_from_id=thread.forwarded_from_id, composed_by=speaker,
                                composed_from_task_id=thread.composed_from_task_id,
                                composed_from_dream_id=thread.composed_from_dream_id))
                        self.insert_audit_log_uncommitted(task_id=tid, agent=speaker, action='thread_message_sent',
                            payload=dict(seq=seq, kind='message', **(dict(attachment_count=len(all_attachments),
                                attachment_names=[a.artifact_name or a.thread_attachment_id or '' for a in all_attachments]) if all_attachments else {})))
                        for frozen in selected:
                            service.validate_frozen_bind(conn, frozen)
                        if revalidate is not None:
                            revalidate()
                    attachments[:] = all_attachments
                    return tid, seq, arrivals
                return _observed_publication(self, thread_id=tid, write=publish)

    def _compose_artifact_thread(
        self, *, thread: ThreadRecord, speaker: str, participants: list[str],
        recipients: list[str], initial_recipients: list[str], body_markdown: str | None,
        attachments: list[ThreadAttachment], service: object,
        uploads: list[tuple[str, bytes, str | None]] | None = None,
        empty_private: bool = False,
        guard_source: str | None = None,
        addresses: MessageAddresses | None = None,
        revalidate: Callable[[], None] | None = None,
    ) -> tuple[str, int, list]:
        """New shared compose: allocation, blob admission, attribution and message.

        Unlike the ordinary compose route this owns all SQL under one writer
        transaction. New threads have no prior exchange/closure to settle.
        Request-owned blobs stay compensated through the actual COMMIT.
        """
        from runtime.infrastructure.thread_mentions import resolve_wake_set
        from runtime.infrastructure.db.shared_artifacts import SharedThreadAttachment
        addresses = addresses or self.prepare_thread_message(body_markdown)
        # Keep the connection fence through intent COMMIT, caller COMMIT and
        # compensation. Readers cannot observe the uncommitted publication.
        thread.id = self.next_thread_id()
        written = []
        for filename,content,content_type in uploads or []:
            basename = re.sub(r'[^A-Za-z0-9._-]+','-',filename).strip('.-') or 'attachment.bin'
            prefix = f'{thread.id}-{uuid4()}-'
            key = prefix+basename[:200-len(prefix)]
            written.append(dict(operation_id=str(uuid4()),name=key,path=service.store.path_for(key),
                identity=None,private=False,thread_id=thread.id,owner=speaker,filename=filename,content=content,content_type=content_type))
        # A rollback must restore an already durable custody receipt. No nested
        # transaction or intermediate thread COMMIT is used.
        if revalidate is not None:
            revalidate()
        service.reserve_compose_uploads(written)
        try:
            with self.shared_artifact_transaction() as conn:
                if revalidate is not None:
                    revalidate()
                else:
                    self.validate_thread_message(addresses)
                self.insert_thread(thread, uncommitted=True, guard_source=guard_source)
                stamp = _now().isoformat()
                for name in dict.fromkeys(participants):
                    if name not in ('founder','@founder'):
                        conn.execute('INSERT INTO thread_participants(thread_id,agent_name,added_at,added_by) VALUES(?,?,?,?)',
                                     (thread.id,name,stamp,speaker))
                for owned in written:
                    filename,content,content_type = owned['filename'],owned['content'],owned['content_type']
                    # The caller replaces its own durable intent transactionally;
                    # rollback restores it, including on final COMMIT failure.
                    conn.execute('DELETE FROM shared_artifact_operations WHERE operation_id=?',(owned['operation_id'],))
                    if not owned['private']:
                        key = owned['name']
                        metadata = service.metadata(agent=speaker,thread_id=thread.id,
                            purpose='thread attachment',retention='default')
                        row = service._prepare_row(conn,key,content,metadata,owned['operation_id'])
                        service.store.put(key,content)
                        owned['identity'] = service.identity(owned['path'])
                        operation = conn.execute('SELECT * FROM shared_artifact_operations WHERE operation_id=?',(owned['operation_id'],)).fetchone()
                        service._finalize_put(conn,operation,row)
                        attachments.append(SharedThreadAttachment(artifact_name=key,display_name=filename,
                            size_bytes=len(content),content_type=content_type,uploaded_by=speaker,generation=row['generation']))
                mentions = self._derive_conversational_mentions(thread.id,speaker,ThreadMessageKind.MESSAGE,
                                                                 body_markdown,addresses=addresses)
                seq = self._append_thread_message_uncommitted(thread_id=thread.id,speaker=speaker,
                    kind=ThreadMessageKind.MESSAGE,body_markdown=body_markdown,attachments=attachments,
                    mentions=mentions,addresses_founder=addresses.founder_addressed)
                wake_set = resolve_wake_set(mentions or [],recipients,speaker,founder_only=addresses.founder_only)
                arrivals = [self._apply_arrival_uncommitted(thread.id,name,seq) for name in wake_set]
                for name in recipients:
                    if name not in wake_set:
                        self._raise_required_uncommitted(thread.id,name,seq)
                if speaker == 'founder' and mentions and any(name not in mentions for name in recipients):
                    self._open_reply_exchange_uncommitted(thread_id=thread.id,open_seq=seq,speaker=speaker,
                        mentions=mentions,recipients=recipients)
                conn.execute('UPDATE threads SET turns_used=turns_used+1 WHERE id=?',(thread.id,))
                self.insert_audit_log_uncommitted(task_id=thread.id,agent=speaker,action='thread_started',
                    payload={'subject':thread.subject,'initial_recipients':initial_recipients,
                             'forwarded_from_id':thread.forwarded_from_id,'composed_by':speaker,
                             'composed_from_task_id':thread.composed_from_task_id,
                             'composed_from_dream_id':thread.composed_from_dream_id})
                self.insert_audit_log_uncommitted(task_id=thread.id,agent=speaker,action='thread_message_sent',
                    payload={'seq':seq,'kind':'message', **({'attachment_count':len(attachments),
                             'attachment_names':[a.artifact_name for a in attachments]} if attachments or not empty_private else {})})
                if revalidate is not None:
                    revalidate()
            return thread.id,seq,arrivals
        except BaseException as error:
            # SQL rollback restores each custody receipt. Unknown or replaced
            # bytes stay held; only captured, still-matching identities unlink.
            try:
                service.compensate_compose_uploads(written,private_store=None)
            except BaseException as cleanup_error:
                error.add_note(f'compose custody remains pending: {type(cleanup_error).__name__}')
            raise

    def _row_to_thread(self, row) -> ThreadRecord:
        keys = row.keys()
        return ThreadRecord(
            id=row["id"],
            subject=row["subject"],
            status=ThreadStatus(row["status"]),
            started_at=datetime.fromisoformat(row["started_at"]),
            archived_at=datetime.fromisoformat(row["archived_at"]) if row["archived_at"] else None,
            forwarded_from_id=row["forwarded_from_id"],
            forwarded_from_kind=row["forwarded_from_kind"],
            turn_cap=row["turn_cap"],
            turns_used=row["turns_used"],
            summary=row["summary"],
            transcript_path=row["transcript_path"],
            composed_by=row["composed_by"] if "composed_by" in keys else "founder",
            composed_from_task_id=row["composed_from_task_id"] if "composed_from_task_id" in keys else None,
            composed_from_dream_id=row["composed_from_dream_id"] if "composed_from_dream_id" in keys else None,
            resolved_seq=row["resolved_seq"],
            resolved_by=row["resolved_by"],
            resolved_at=row["resolved_at"],
            resolved_from_task_id=row["resolved_from_task_id"],
            resolution_next_owner=row["resolution_next_owner"],
            last_speaker=row["last_speaker"] if "last_speaker" in keys else None,
            pinned_at=(
                datetime.fromisoformat(row["pinned_at"]) if row["pinned_at"] else None
            ) if "pinned_at" in keys else None,
            last_activity_at=(
                datetime.fromisoformat(row["last_activity_at"]) if row["last_activity_at"] else None
            ) if "last_activity_at" in keys else None,
        )

    @_synchronized
    def get_thread(self, thread_id: str) -> ThreadRecord | None:
        row = self._conn.execute(
            "SELECT * FROM threads WHERE id = ?", (thread_id,)
        ).fetchone()
        return self._row_to_thread(row) if row else None

    @_synchronized
    def list_threads(self, *, status: str | None = None, limit: int = 50) -> list[ThreadRecord]:
        query = (
            "SELECT t.*, "
            "(SELECT tm.speaker FROM thread_messages tm "
            " WHERE tm.thread_id = t.id ORDER BY tm.seq DESC LIMIT 1) AS last_speaker, "
            "(SELECT MAX(tm.created_at) FROM thread_messages tm "
            " WHERE tm.thread_id = t.id) AS last_activity_at "
            "FROM threads t "
        )
        # THR-209 message-9 correction (TASK-5976): pinned threads rank above
        # unpinned ONLY in the OPEN list, ordered by immutable NUMERIC thread
        # ID descending (THR-10 above THR-2 — never lexicographic subject/text
        # and never activity). The numeric key is conditional on pinned_at
        # being set, so unpinned rows tie on it (NULL → 0) and fall through to
        # the exact existing ordinary key — ordinary order is byte-for-byte
        # unchanged when no pins exist. ARCHIVED and status-less views have
        # ZERO pin presentation: no pin rank at all, ordinary ordering only
        # (archived → archived_at DESC; status-less → started_at DESC), so
        # archived pin state can never leak into a mixed view.
        pinned_rank = "CASE WHEN t.pinned_at IS NOT NULL THEN 0 ELSE 1 END"
        pinned_numeric_id = (
            "CASE WHEN t.pinned_at IS NOT NULL THEN "
            "CAST(SUBSTR(t.id, 5) AS INTEGER) END DESC"
        )
        params: tuple
        if status == "archived":
            base_order = "COALESCE(t.archived_at, t.started_at) DESC"
            query += f"WHERE t.status = ? ORDER BY {base_order} LIMIT ?"
            params = (status, limit)
        elif status:
            query += (
                f"WHERE t.status = ? ORDER BY {pinned_rank}, {pinned_numeric_id}, "
                f"t.started_at DESC LIMIT ?"
            )
            params = (status, limit)
        else:
            query += f"ORDER BY t.started_at DESC LIMIT ?"
            params = (limit,)
        rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_thread(r) for r in rows]

    @_synchronized
    def list_threads_page(
        self, *, org: str, status: str | None = None,
        page_size: int = 50, cursor: str | None = None,
    ) -> dict:
        """One live keyset page and org-wide totals from one owned read snapshot.

        The saved tuple need not identify a surviving anchor. No transaction,
        cursor or cross-request snapshot is held beyond this call. An ambient
        caller transaction remains owned by that caller, even on failure.
        """
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError("invalid_thread_page_size")
        if status not in (None, "open", "archived"):
            raise ValueError("invalid_thread_bucket")
        bucket = status or "all"
        order = _thread_page_order(bucket)
        key = _thread_page_cursor(cursor, org=org, bucket=bucket, page_size=page_size) if cursor is not None else None
        conditions = ["t.status IN ('open', 'archived')"]
        params: list = []
        if status:
            conditions.append("t.status = ?")
            params.append(status)
        if key is not None:
            after = []
            for index, (expression, direction) in enumerate(order):
                prefix = [f"{order[j][0]} = ?" for j in range(index)]
                prefix.append(f"{expression} {'>' if direction == 'ASC' else '<'} ?")
                after.append("(" + " AND ".join(prefix) + ")")
                params.extend(key[:index + 1])
            conditions.append("(" + " OR ".join(after) + ")")
        keys = ", ".join(f"{expression} AS page_key_{i}" for i, (expression, _) in enumerate(order))
        ordering = ", ".join(f"{expression} {direction}" for expression, direction in order)
        # Unique name avoids colliding with an ambient savepoint on this connection.
        savepoint = f"thread_page_{uuid4().hex}"
        self._conn.execute(f"SAVEPOINT {savepoint}")
        try:
            totals_row = self._conn.execute(
                "SELECT COALESCE(SUM(status = 'open'), 0) AS open, "
                "COALESCE(SUM(status = 'archived'), 0) AS archived, "
                "COUNT(*) AS 'all', "
                "COALESCE(SUM(composed_from_dream_id IS NOT NULL), 0) AS dream_origin "
                "FROM threads WHERE status IN ('open', 'archived')"
            ).fetchone()
            sampled_at = _now().isoformat()
            rows = self._conn.execute(
                f"SELECT t.*, {keys}, "
                "(SELECT tm.speaker FROM thread_messages tm WHERE tm.thread_id = t.id "
                "ORDER BY tm.seq DESC LIMIT 1) AS last_speaker, "
                "(SELECT MAX(tm.created_at) FROM thread_messages tm WHERE tm.thread_id = t.id) AS last_activity_at "
                f"FROM threads t WHERE {' AND '.join(conditions)} ORDER BY {ordering} LIMIT ?",
                (*params, page_size + 1),
            ).fetchall()
            has_more = len(rows) > page_size
            returned = rows[:page_size]
            records = [self._row_to_thread(row) for row in returned]
            participants = self.list_thread_participant_names_for_threads([t.id for t in records])
            next_cursor = None
            if has_more:
                value = {"v": 1, "org": org, "bucket": bucket, "size": page_size,
                         "key": [returned[-1][f"page_key_{i}"] for i in range(len(order))]}
                next_cursor = base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")
            result = {"threads": records, "participants": participants,
                      "totals": dict(totals_row), "has_more": has_more,
                      "next_cursor": next_cursor, "sampled_at": sampled_at}
            self._conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            return result
        except BaseException:
            self._conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            self._conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise

    @_synchronized
    def list_threads_by_composed_from_task_id(
        self, task_id: str,
    ) -> list[ThreadRecord]:
        """Threads composed from a given task (daemon-cleanup provenance).

        Targeted identity lookup (THR-195 / TASK-6043) backed by the existing
        ``idx_threads_composed_from_task`` index: unlike a bounded
        presentation-page scan of open threads, this can locate an older
        thread no matter how many newer threads exist. Ordered newest-started
        first.
        """
        rows = self._conn.execute(
            "SELECT * FROM threads WHERE composed_from_task_id = ? "
            "ORDER BY started_at DESC",
            (task_id,),
        ).fetchall()
        return [self._row_to_thread(r) for r in rows]

    def _thread_has_open_participant_uncommitted(self, thread_id: str, agent_name: str) -> bool:
        """Replay only for current participants of open threads. Caller holds the DB lock."""
        return self._conn.execute(
            "SELECT 1 FROM threads t JOIN thread_participants p ON p.thread_id=t.id "
            "WHERE t.id=? AND t.status='open' AND p.agent_name=?",
            (thread_id, agent_name),
        ).fetchone() is not None

    @_synchronized
    def is_thread_participant(self, thread_id: str, agent_name: str) -> bool:
        cursor = self._conn.execute(
            "SELECT 1 FROM thread_participants WHERE thread_id = ? AND agent_name = ?",
            (thread_id, agent_name),
        )
        return cursor.fetchone() is not None

    @_synchronized
    def list_thread_participants(self, thread_id: str) -> list[ThreadParticipant]:
        rows = self._conn.execute(
            "SELECT thread_id, agent_name, added_at, added_by "
            "FROM thread_participants WHERE thread_id = ? ORDER BY added_at",
            (thread_id,),
        ).fetchall()
        return [
            ThreadParticipant(
                thread_id=r["thread_id"],
                agent_name=r["agent_name"],
                added_at=datetime.fromisoformat(r["added_at"]),
                added_by=r["added_by"],
            )
            for r in rows
        ]

    @_synchronized
    def list_thread_participant_names_for_threads(
        self, thread_ids: list[str],
    ) -> dict[str, list[str]]:
        """Batch-read current participant names for a list projection.

        The public list endpoint deliberately preserves SQLite's historical
        negative-limit behaviour (``LIMIT -1`` means unbounded).  Therefore
        this *new* projection must not assume its input is capped: keep every
        returned id, but issue finite IN batches so one legacy response cannot
        exceed SQLite's parameter ceiling.  Ordering within each membership is
        still the real ``added_at`` order, and the result keys retain the
        caller's row order.
        """
        if not thread_ids:
            return {}
        result = {thread_id: [] for thread_id in thread_ids}
        for start in range(0, len(thread_ids), 500):
            batch = thread_ids[start:start + 500]
            placeholders = ", ".join("?" for _ in batch)
            rows = self._conn.execute(
                "SELECT thread_id, agent_name FROM thread_participants "
                f"WHERE thread_id IN ({placeholders}) ORDER BY thread_id, added_at",
                tuple(batch),
            ).fetchall()
            for row in rows:
                result[row["thread_id"]].append(row["agent_name"])
        return result

    @_synchronized
    def remove_thread_participant(
        self, thread_id: str, agent_name: str
    ) -> bool:
        """Hard-delete a participant row. Returns True if a row was deleted."""
        cursor = self._conn.execute(
            "DELETE FROM thread_participants WHERE thread_id = ? AND agent_name = ?",
            (thread_id, agent_name),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    @after_thread_invocations_commit("thread_id")
    @_synchronized
    def archive_thread_and_reset_sessions(
        self,
        thread_id: str,
        *,
        summary: str,
        audit_scope_id: str,
        audit_agent: str,
        append_archive_message: bool = False,
        archive_message_speaker: str = "founder",
        auto_archive_trigger: str | None = None,
    ) -> int | None:
        """Own the complete native archive transaction and its status predicates.

        The DB RLock spans BEGIN IMMEDIATE through COMMIT. Automatic archival
        checks resolution, origin, live owners and the Founder hold before
        changing state. Refusal or failure leaves status, resume pointers,
        delivery obligations, breaker/exchange continuity and audits unchanged.
        Standalone discard/reaper callers keep their own commit ownership.
        Transcript filesystem work and event publication follow this commit.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            thread = self.get_thread(thread_id)
            if thread is not None and thread.status is ThreadStatus.ARCHIVED:
                self._conn.commit()
                return None
            if auto_archive_trigger is not None and (
                thread is None or thread.status is not ThreadStatus.OPEN
                or thread.resolved_seq is None or thread.composed_from_task_id is None
                or thread.composed_by == "founder" or thread.composed_from_dream_id is not None
                or self._conn.execute(
                    "SELECT 1 FROM (" + _THREAD_ARCHIVE_OWNERS_SQL + ") WHERE live LIMIT 1",
                    {"thread_id": thread_id},
                ).fetchone() is not None
                or self._thread_has_founder_hold_uncommitted(thread_id)
            ):
                self._conn.commit()
                return None
            self._discard_reply_delivery_uncommitted(
                thread_id, decline_reason="archive_started",
            )
            self._reap_pending_invocations_uncommitted(
                thread_id, purposes=[ThreadInvocationPurpose.BOOTSTRAP],
                decline_reason="archive_started",
            )
            self._set_thread_status_archived_uncommitted(thread_id, summary=summary)
            self._end_thread_guests_for_archive_uncommitted(thread_id)
            rows = self._reset_thread_sessions_for_thread_uncommitted(thread_id)
            if rows:
                self.insert_audit_log_uncommitted(
                    task_id=audit_scope_id,
                    agent=audit_agent,
                    action="thread_session_invalidated",
                    payload={"reason": "archive", "rows": rows},
                )
            seq = None
            if append_archive_message:
                seq = self._append_thread_message_uncommitted(
                    thread_id=thread_id, speaker=archive_message_speaker, kind=ThreadMessageKind.SYSTEM,
                    system_payload={"kind_tag": "archived", "summary": summary},
                )
            if auto_archive_trigger is not None:
                from runtime.infrastructure.audit_logger import AuditLogger
                AuditLogger(self).log_thread_archived(
                    thread_id, turns_used=thread.turns_used, agent=audit_agent,
                    extra_payload={"trigger": auto_archive_trigger,
                                   "resolved_by": thread.resolved_by, "resolved_seq": thread.resolved_seq},
                    uncommitted=True,
                )
            self._conn.commit()
            self.cleanup_ended_thread_guest_files()
            return seq
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def append_thread_message(
        self,
        *,
        thread_id: str,
        speaker: str,
        kind: ThreadMessageKind,
        body_markdown: str | None = None,
        decline_reason: str | None = None,
        system_payload: dict | None = None,
        attachments: list[ThreadAttachment] | None = None,
        sent_from_task_id: str | None = None,
    ) -> int:
        """Append a message and return its allocated seq.

        Atomic against concurrent appends — both the seq allocation and the
        insert happen under the connection's transaction, and the unique
        index on (thread_id, seq) guards against any race.
        """
        try:
            self._conn.execute("BEGIN")
            next_seq = self._append_thread_message_uncommitted(
                thread_id=thread_id,
                speaker=speaker,
                kind=kind,
                body_markdown=body_markdown,
                decline_reason=decline_reason,
                system_payload=system_payload,
                attachments=attachments,
                sent_from_task_id=sent_from_task_id,
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return next_seq

    def _attachments_for_messages(
        self, thread_id: str, seqs: list[int]
    ) -> dict[int, list[ThreadAttachment]]:
        if not seqs:
            return {}
        placeholders = ",".join("?" for _ in seqs)
        rows = self._conn.execute(
            "SELECT * FROM thread_message_attachments "
            f"WHERE thread_id = ? AND message_seq IN ({placeholders}) "
            "ORDER BY message_seq, ordinal",
            (thread_id, *seqs),
        ).fetchall()
        out: dict[int, list[ThreadAttachment]] = {seq: [] for seq in seqs}
        for row in rows:
            out.setdefault(row["message_seq"], []).append(
                ThreadAttachment(
                    artifact_name=row["artifact_name"],
                    display_name=row["display_name"],
                    size_bytes=row["size_bytes"],
                    content_type=row["content_type"],
                    uploaded_by=row["uploaded_by"],
                    thread_attachment_id=row["thread_attachment_id"],
                )
            )
        return out

    @_synchronized
    def list_thread_messages(
        self, thread_id: str, *, since_seq: int = 0, limit: int | None = 1000
    ) -> list[ThreadMessage]:
        """Messages for ``thread_id`` with ``seq > since_seq``, ascending.

        ``limit`` caps the returned row count; pass ``None`` for an uncapped
        load — the daemon's resume seam needs the complete canonical
        transcript to prove delta completeness (TASK-5989).
        """
        sql = (
            "SELECT * FROM thread_messages "
            "WHERE thread_id = ? AND seq > ? ORDER BY seq"
        )
        params: list = [thread_id, since_seq]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        attachments_by_seq = self._attachments_for_messages(
            thread_id,
            [r["seq"] for r in rows],
        )
        return [
            ThreadMessage(
                id=r["id"],
                thread_id=r["thread_id"],
                seq=r["seq"],
                speaker=r["speaker"],
                kind=ThreadMessageKind(r["kind"]),
                body_markdown=r["body_markdown"],
                decline_reason=r["decline_reason"],
                system_payload=json.loads(r["system_payload_json"]) if r["system_payload_json"] else None,
                attachments=attachments_by_seq.get(r["seq"], []),
                mentions=json.loads(r["mentions_json"]) if r["mentions_json"] else [],
                addresses_founder=r["addresses_founder"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    @_synchronized
    def get_thread_max_message_seq(self, thread_id: str) -> int:
        """Authoritative highest transcript seq for ``thread_id`` (0 if empty).

        Read-only — the independent upper bound the thread runner uses to
        prove that the loaded transcript covers the complete required range
        before authorizing a resumed delta prompt (TASK-5989).
        """
        return self._thread_tail_seq(thread_id)

    @_synchronized
    def get_thread_message_by_seq(
        self, thread_id: str, seq: int
    ) -> ThreadMessage | None:
        row = self._conn.execute(
            "SELECT * FROM thread_messages WHERE thread_id = ? AND seq = ?",
            (thread_id, seq),
        ).fetchone()
        if not row:
            return None
        attachments_by_seq = self._attachments_for_messages(thread_id, [seq])
        return ThreadMessage(
            id=row["id"],
            thread_id=row["thread_id"],
            seq=row["seq"],
            speaker=row["speaker"],
            kind=ThreadMessageKind(row["kind"]),
            body_markdown=row["body_markdown"],
            decline_reason=row["decline_reason"],
            system_payload=json.loads(row["system_payload_json"]) if row["system_payload_json"] else None,
            attachments=attachments_by_seq.get(seq, []),
            mentions=json.loads(row["mentions_json"]) if row["mentions_json"] else [],
            addresses_founder=row["addresses_founder"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def _insert_thread_uncommitted(self, t: ThreadRecord) -> None:
        """Insert a thread row WITHOUT committing — caller owns the transaction.

        Mirrors ``insert_audit_log_uncommitted`` / ``_append_thread_message_uncommitted``:
        the row joins the caller's open BEGIN IMMEDIATE transaction and is
        rolled back with it on any later failure.

        TASK-6082 (founder ruling): the legacy ``threads.mention_routing_enabled``
        column is OMITTED from the insert (TASK-6027 removed the field from
        ``ThreadRecord`` — routing is unconditional), matching ``insert_thread``;
        the shipped column keeps its NOT NULL DEFAULT 1 (inert storage).
        """
        self._conn.execute(
            """INSERT INTO threads (
                id, subject, started_at, archived_at, status,
                forwarded_from_id, forwarded_from_kind,
                turn_cap, turns_used, summary,
                transcript_path,
                composed_by, composed_from_task_id, composed_from_dream_id,
                pinned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                t.id,
                t.subject,
                t.started_at.isoformat(),
                t.archived_at.isoformat() if t.archived_at else None,
                t.status.value,
                t.forwarded_from_id,
                t.forwarded_from_kind,
                t.turn_cap,
                t.turns_used,
                t.summary,
                t.transcript_path,
                t.composed_by,
                t.composed_from_task_id,
                t.composed_from_dream_id,
                t.pinned_at.isoformat() if t.pinned_at else None,
            ),
        )

    def _increment_thread_turns_used_uncommitted(
        self, thread_id: str, *, by: int = 1,
    ) -> None:
        """Raise ``threads.turns_used`` WITHOUT committing (caller owns the
        transaction)."""
        self._conn.execute(
            "UPDATE threads SET turns_used = turns_used + ? WHERE id = ?",
            (by, thread_id),
        )

    def _row_to_invocation(self, row) -> ThreadInvocation:
        return ThreadInvocation(
            id=row["id"],
            thread_id=row["thread_id"],
            agent_name=row["agent_name"],
            invocation_token=row["invocation_token"],
            triggering_seq=row["triggering_seq"],
            purpose=ThreadInvocationPurpose(row["purpose"]),
            status=ThreadInvocationStatus(row["status"]),
            enqueued_at=datetime.fromisoformat(row["enqueued_at"]),
            started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
            consumed_at=datetime.fromisoformat(row["consumed_at"]) if row["consumed_at"] else None,
            session_id=row["session_id"],
            executor=row["executor"],
            model=row["model"],
            reply_message_seq=row["reply_message_seq"],
            dispatched_task_id=row["dispatched_task_id"],
            decline_reason=row["decline_reason"],
        )

    @after_thread_invocations_commit("token")
    @_synchronized
    def mark_invocation_declined(
        self, token: str, *, decline_reason: str | None = None
    ) -> bool:
        """Set invocation status to 'declined' with an optional reason.

        Returns True if the row was updated (was pending), False otherwise.
        """
        move = getattr(self, "_team_move_coordinator", None)
        if move is not None:
            move.threads.callback_uncommitted(token)
        cursor = self._conn.execute(
            "UPDATE thread_invocations SET status = 'declined', "
            "consumed_at = ?, decline_reason = ? "
            "WHERE invocation_token = ? AND status = 'pending'",
            (_now().isoformat(), decline_reason, token),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    @_synchronized
    def get_pending_invocation(self, token: str) -> ThreadInvocation | None:
        row = self._conn.execute(
            "SELECT * FROM thread_invocations "
            "WHERE invocation_token = ? AND status = 'pending'",
            (token,),
        ).fetchone()
        return self._row_to_invocation(row) if row else None

    @_synchronized
    def get_invocation_any_status(self, token: str) -> ThreadInvocation | None:
        row = self._conn.execute(
            "SELECT * FROM thread_invocations WHERE invocation_token = ?",
            (token,),
        ).fetchone()
        return self._row_to_invocation(row) if row else None

    @_synchronized
    def get_thread_dispatch(self, token: str, request_digest: str) -> dict | None:
        """Read the original dispatch result without allocating or enqueueing."""
        row = self._conn.execute(
            """SELECT d.task_id, t.team, t.assigned_agent, m.seq AS system_message_seq
                 FROM thread_invocation_dispatches d
                 JOIN tasks t ON t.id = d.task_id
                 JOIN thread_invocations i ON i.invocation_token = d.invocation_token
                 JOIN thread_messages m ON m.thread_id = i.thread_id
                  AND m.kind = 'system'
                  AND json_extract(m.system_payload_json, '$.kind_tag') = 'task_dispatched'
                  AND json_extract(m.system_payload_json, '$.task_id') = d.task_id
                WHERE d.invocation_token = ? AND d.request_digest = ?""",
            (token, request_digest),
        ).fetchone()
        return dict(row) if row is not None else None

    def _record_dispatch_on_invocation_uncommitted(
        self, token: str, *, task_id: str, request_digest: str,
    ) -> None:
        """Caller owns the dispatch transaction; retain the legacy FIRST task."""
        self._conn.execute(
            "INSERT INTO thread_invocation_dispatches "
            "(invocation_token, task_id, request_digest, created_at) VALUES (?, ?, ?, ?)",
            (token, task_id, request_digest, _now().isoformat()),
        )
        self._conn.execute(
            "UPDATE thread_invocations SET dispatched_task_id = COALESCE(dispatched_task_id, ?) "
            "WHERE invocation_token = ?",
            (task_id, token),
        )

    @_synchronized
    def thread_invocation_resolved_task(self, invocation_id: int, task_id: str) -> bool:
        """The existing resolution audit pins a replay to one invocation/task."""
        return self._conn.execute(
            """SELECT 1 FROM audit_log WHERE task_id = ? AND action = 'escalation_resolved'
                 AND json_extract(payload, '$.thread_invocation_id') = ?
                 AND json_extract(payload, '$.resolution_path') = 'thread_manual_supersede'
                 AND json_extract(payload, '$.decision') = 'supersede'""",
            (task_id, invocation_id),
        ).fetchone() is not None

    @_synchronized
    def thread_resolution_successor(self, invocation_id: int, task_id: str) -> str | None:
        """Recover the successor from the committed resolution/supersession pair."""
        row = self._conn.execute(
            """SELECT json_extract(s.payload, '$.successor_root') AS successor
                 FROM audit_log r JOIN audit_log s ON s.task_id = r.task_id AND s.id < r.id
                WHERE r.task_id = ? AND r.action = 'escalation_resolved'
                  AND json_extract(r.payload, '$.thread_invocation_id') = ?
                  AND json_extract(r.payload, '$.resolution_path') = 'thread_manual_supersede'
                  AND json_extract(r.payload, '$.decision') = 'supersede'
                  AND s.action = 'escalation_superseded'
                ORDER BY r.id DESC, s.id DESC LIMIT 1""",
            (task_id, invocation_id),
        ).fetchone()
        return row["successor"] if row is not None else None

    @_synchronized
    def list_thread_invocations(
        self,
        thread_id: str,
        *,
        status: ThreadInvocationStatus | None = None,
    ) -> list[ThreadInvocation]:
        if status is not None:
            rows = self._conn.execute(
                "SELECT * FROM thread_invocations "
                "WHERE thread_id = ? AND status = ? ORDER BY id",
                (thread_id, status.value),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM thread_invocations WHERE thread_id = ? ORDER BY id",
                (thread_id,),
            ).fetchall()
        return [self._row_to_invocation(r) for r in rows]

    @_synchronized
    def list_pending_thread_invocations(self) -> list[ThreadInvocation]:
        """Return every org-wide ``pending`` thread invocation (any thread).

        Used by the portability preflight quiescence check: a pending reply/
        bootstrap/task-followup invocation is in-flight work and must block.
        """
        rows = self._conn.execute(
            "SELECT * FROM thread_invocations "
            "WHERE status = ? ORDER BY id",
            (ThreadInvocationStatus.PENDING.value,),
        ).fetchall()
        return [self._row_to_invocation(r) for r in rows]

    @_synchronized
    def list_started_invocations_for_agent(
        self, agent_name: str,
    ) -> list[tuple[str, str]]:
        """Return (invocation_token, thread_id) for pending invocations that
        have already started (``started_at`` is set) for ``agent_name``.
        """
        rows = self._conn.execute(
            "SELECT invocation_token, thread_id FROM thread_invocations "
            "WHERE agent_name = ? AND status = 'pending' AND started_at IS NOT NULL",
            (agent_name,),
        ).fetchall()
        return [(row["invocation_token"], row["thread_id"]) for row in rows]

    @_synchronized
    def list_invocations_for_thread_grouped_by_seq(
        self, thread_id: str
    ) -> dict[int, list[dict[str, object]]]:
        """Return {triggering_seq: [{agent_name, purpose, status, consumed_at}, ...]}
        for every REPLY and TASK_FOLLOWUP invocation in this thread.

        Used by GET /threads/{id} to build the per-message responder_status
        strip. Status values are the raw DB values (pending/consumed/declined/
        failed); the route's response builder renames consumed → replied.

        Each entry carries the authoritative ``purpose`` (''reply'' |
        ''task_followup'') so classification/dedup on the wire NEVER has to
        infer purpose from the triggering row's kind. A conversational REPLY
        invocation can hang off a SYSTEM row — the coalesced delivery range
        starts at the first unacknowledged sequence, which may be a system row
        (e.g. a resumed/terminal divider) rather than the founder message that
        caused the arrival. TASK_FOLLOWUP invocations hang off the SYSTEM row
        (task_completed / task_failed / task_escalated) that wakes a
        thread-dispatched agent (run_step._append_followup_system_and_reinvoke).
        Including TASK_FOLLOWUP lets the in-flight strip surface the woken agent
        on its system row. BOOTSTRAP is deliberately excluded — it has no
        triggering message row to attach a responder strip to.

        Note: ``consumed_at`` is set by both reply (``status='consumed'``) and
        decline (``status='declined'``) paths — the schema has no separate
        ``declined_at`` column. The wire ``responded_at`` field is sourced from
        this single timestamp regardless of which path consumed the invocation.
        """
        rows = self._conn.execute(
            "SELECT triggering_seq, agent_name, purpose, status, consumed_at, "
            "started_at, decline_reason "
            "FROM thread_invocations "
            "WHERE thread_id = ? AND purpose IN ('reply', 'task_followup') "
            "ORDER BY triggering_seq, agent_name",
            (thread_id,),
        ).fetchall()
        grouped: dict[int, list[dict[str, object]]] = {}
        for r in rows:
            entry = {
                "agent_name": r["agent_name"],
                "purpose": r["purpose"],
                "status": r["status"],
                "consumed_at": r["consumed_at"],
                "started_at": r["started_at"],
                "decline_reason": r["decline_reason"],
            }
            grouped.setdefault(r["triggering_seq"], []).append(entry)
        return grouped

    def _thread_tail_seq(self, thread_id: str) -> int:
        """Highest transcript seq for ``thread_id`` (0 for an empty thread)."""
        row = self._conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS tail "
            "FROM thread_messages WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        return int(row["tail"])

    @_synchronized
    def list_open_resolved_thread_ids(self) -> list[str]:
        return [r["id"] for r in self._conn.execute(
            "SELECT id FROM threads WHERE status='open' AND resolved_seq IS NOT NULL",
        )]

    @_synchronized
    def list_open_thread_ids(self) -> list[str]:
        """Every OPEN thread id (activation cutover sweep at startup)."""
        rows = self._conn.execute(
            "SELECT id FROM threads WHERE status = 'open' ORDER BY id",
        ).fetchall()
        return [r["id"] for r in rows]

    @_synchronized
    def increment_thread_turns_used(self, thread_id: str, *, by: int = 1) -> None:
        self._conn.execute(
            "UPDATE threads SET turns_used = turns_used + ? WHERE id = ?",
            (by, thread_id),
        )
        self._conn.commit()

    @_synchronized
    def set_thread_status(
        self,
        thread_id: str,
        *,
        status: ThreadStatus,
        summary: str | None = None,
    ) -> None:
        if status is ThreadStatus.ARCHIVED:
            self._set_thread_status_archived_uncommitted(
                thread_id, summary=summary,
            )
            self._end_thread_guests_for_archive_uncommitted(thread_id)
        else:
            # OPEN (resume): plain status flip; archived_at + summary preserved as historical record.
            self._conn.execute(
                "UPDATE threads SET status = ? WHERE id = ?",
                (status.value, thread_id),
            )
        self._conn.commit()

        if status is ThreadStatus.ARCHIVED:
            self.cleanup_ended_thread_guest_files()

    @_synchronized
    def set_thread_subject(self, thread_id: str, *, subject: str) -> None:
        """Update a thread's display title (THR-209 rename).

        Identity (id), participants, routing, unread, and lifecycle are
        untouched — only the durable ``subject`` changes. The caller is
        responsible for the ``thread_renamed`` audit row.
        """
        self._conn.execute(
            "UPDATE threads SET subject = ? WHERE id = ?",
            (subject, thread_id),
        )
        self._conn.commit()

    @_synchronized
    def set_thread_subject_uncommitted(self, thread_id: str, *, subject: str) -> None:
        """Update a thread's subject WITHOUT committing (THR-209 rename).

        Deliberately left UNCOMMITTED: the caller owns the surrounding
        transaction (``BEGIN IMMEDIATE`` … ``commit()``/``rollback()``) so the
        rename and its ``thread_renamed`` audit row commit atomically. This
        helper never commits independently inside an atomic unit (TASK-5644).
        """
        self._conn.execute(
            "UPDATE threads SET subject = ? WHERE id = ?",
            (subject, thread_id),
        )

    @_synchronized
    def rename_thread_with_audit(
        self, thread_id: str, *, subject: str, actor: str = "founder",
    ) -> bool:
        """Atomic founder rename + ``thread_renamed`` audit row (THR-209).

        ONE rollback-safe transaction: the authoritative subject read, the
        idempotence decision, the subject UPDATE, and the audit row insert
        commit together — and roll back together on ANY failure — so a rename
        can never survive without its audit row and concurrent renames always
        record the truthful sequential old→new chain (last successful save
        wins). The whole unit holds the connection lock, so no other thread
        can join or commit the open transaction from the inside.

        The audit row keeps the documented ``audit_log.task_id`` = THR-* scope
        (``task_id`` = thread id), the founder ``actor``, and the
        ``{old_subject, new_subject}`` payload shape.

        Returns True when a durable transition occurred; False for an
        identical (no-op) save — true no-ops write nothing and are not
        audited. Raises ValueError for an unknown thread.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT subject FROM threads WHERE id = ?", (thread_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"thread {thread_id} not found")
            old_subject = row["subject"]
            if old_subject == subject:
                self._conn.rollback()
                return False
            self.set_thread_subject_uncommitted(thread_id, subject=subject)
            self.insert_audit_log_uncommitted(
                task_id=thread_id,
                agent=actor,
                action="thread_renamed",
                payload={"old_subject": old_subject, "new_subject": subject},
            )
            self._conn.commit()
            return True
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def set_thread_pinned_with_audit(
        self, thread_id: str, *, pinned: bool, actor: str = "founder",
    ) -> bool:
        """Atomic founder pin/unpin + audit row (THR-209).

        ONE rollback-safe transaction: the authoritative ``pinned_at`` read,
        the idempotence decision, the pin state UPDATE, and the
        ``thread_pinned``/``thread_unpinned`` audit row commit together — and
        roll back together on ANY failure — so pin state can never survive
        without its audit row. Concurrent same-state requests yield exactly
        one audit row for the one durable transition (the loser is a true
        no-op); opposite-state requests re-read the durable state inside their
        transaction, so neither is misclassified from a stale pre-lock
        snapshot. The whole unit holds the connection lock, so no other thread
        can join the open transaction.

        The audit row keeps the documented ``audit_log.task_id`` = THR-* scope
        (``task_id`` = thread id), the founder ``actor``, and the
        ``{pinned}`` payload shape.

        Returns True when a durable transition occurred; False for a
        same-state (no-op) save — true no-ops write nothing and are not
        audited. Raises ValueError for an unknown thread.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT pinned_at FROM threads WHERE id = ?", (thread_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"thread {thread_id} not found")
            currently_pinned = row["pinned_at"] is not None
            if currently_pinned == pinned:
                self._conn.rollback()
                return False
            self.set_thread_pinned_uncommitted(thread_id, pinned=pinned)
            self.insert_audit_log_uncommitted(
                task_id=thread_id,
                agent=actor,
                action="thread_pinned" if pinned else "thread_unpinned",
                payload={"pinned": pinned},
            )
            self._conn.commit()
            return True
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def set_thread_transcript_path(
        self, thread_id: str, transcript_path: str,
    ) -> None:
        """Persist the transcript path for an archived thread."""
        self._conn.execute(
            "UPDATE threads SET transcript_path = ? WHERE id = ?",
            (transcript_path, thread_id),
        )
        self._conn.commit()

    @_synchronized
    def set_thread_turn_cap(self, thread_id: str, *, new_cap: int) -> None:
        self._conn.execute(
            "UPDATE threads SET turn_cap = ? WHERE id = ?",
            (new_cap, thread_id),
        )
        self._conn.commit()

    @_synchronized
    def bump_thread_turn_cap(self, thread_id: str, *, delta: int = 1) -> int:
        """Atomically increment turn_cap by ``delta`` and return the new value.

        Used by the task-followup hook to make room for the system-triggered
        re-invocation when the projected turn count would exceed the current
        cap.  Each bump is audited at the call site via
        log_thread_turn_cap_auto_extended.
        """
        cursor = self._conn.execute(
            "UPDATE threads SET turn_cap = turn_cap + ? WHERE id = ? "
            "RETURNING turn_cap",
            (delta, thread_id),
        )
        row = cursor.fetchone()
        self._conn.commit()
        if row is None:
            raise KeyError(f"thread {thread_id} not found")
        return int(row["turn_cap"])

    @_synchronized
    def mint_followup_invocation_with_cap_extend(
        self,
        thread_id: str,
        *,
        agent_name: str,
        triggering_seq: int,
        cap_delta_if_over: int = 1,
        uncommitted: bool = False,
    ) -> "tuple[ThreadInvocation, int | None]":
        """Atomically mint a TASK_FOLLOWUP invocation, auto-extending turn_cap
        by ``cap_delta_if_over`` if the projection (turns_used + pending + 1)
        would exceed the current cap.

        Returns (minted_invocation, new_cap_if_bumped_else_None).

        Closes the TOCTOU race where two concurrent root-task completions on the
        same thread both observe pending=N, both skip the bump, both mint, and
        leave the thread with more counted obligations than turn_cap permits.
        The @_synchronized lock on this method (backed by threading.RLock)
        serializes the read-compare-bump-mint sequence.

        With uncommitted=True, join the caller's writer transaction instead
        of committing the invocation and cap change independently.

        Because Database._lock is an RLock (re-entrant), calling
        self.mint_thread_invocation from within this @_synchronized method is
        safe — the same thread can re-acquire the lock without deadlock.
        """
        # Read thread state under the @_synchronized lock.
        row = self._conn.execute(
            "SELECT turns_used, turn_cap FROM threads WHERE id = ?",
            (thread_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"thread {thread_id} not found")
        turns_used = int(row["turns_used"])
        turn_cap = int(row["turn_cap"])

        counted = (
            ThreadInvocationPurpose.REPLY.value,
            ThreadInvocationPurpose.BOOTSTRAP.value,
            ThreadInvocationPurpose.TASK_FOLLOWUP.value,
        )
        cur = self._conn.execute(
            "SELECT COUNT(*) AS n FROM thread_invocations "
            "WHERE thread_id = ? AND status = ? AND purpose IN ({})".format(
                ",".join("?" * len(counted))
            ),
            (thread_id, ThreadInvocationStatus.PENDING.value, *counted),
        )
        pending = int(cur.fetchone()["n"])

        projected = turns_used + pending + 1
        new_cap: int | None = None
        if projected > turn_cap:
            self._conn.execute(
                "UPDATE threads SET turn_cap = turn_cap + ? WHERE id = ?",
                (cap_delta_if_over, thread_id),
            )
            new_cap = turn_cap + cap_delta_if_over

        # Delegate to mint_thread_invocation — safe because RLock is re-entrant.
        inv = self.mint_thread_invocation(
            thread_id=thread_id,
            agent_name=agent_name,
            triggering_seq=triggering_seq,
            purpose=ThreadInvocationPurpose.TASK_FOLLOWUP,
            uncommitted=uncommitted,
        )
        # The invocation commits the cap change too, unless the caller owns
        # the surrounding transaction via uncommitted=True.
        return inv, new_cap

    def escalation_followup_if_current(
        self, *, thread_id: str, dispatcher: str, original_id: str,
        source_task_id: str, system_payload: dict,
        episode_owner: tuple[int, str, str | None], dispatch_id: int | None,
    ) -> ThreadInvocation | None:
        """Commit the ordinary escalation post only while its cause still owns delivery."""
        from runtime.models import TaskStatus

        episode, agent, session_id = episode_owner
        with self.thread_continuation_transaction():
            root, latest = self.get_continue_snapshot(source_task_id)
            if (root is None or root.parent_task_id is not None or root.cancelled_at is not None
                    or root.status != TaskStatus.ESCALATED or root.assigned_agent != agent
                    or root.current_session_id != session_id or latest != episode
                    or system_payload.get("causal_escalation_audit_id") != episode
                    or not self._thread_has_open_participant_uncommitted(thread_id, dispatcher)):
                return None
            chain = self.walk_revisit_chain(source_task_id, max_hops=200, truncate=True)
            if not chain or chain[-1].id != original_id or chain[-1].dispatched_from_thread_id != thread_id:
                return None
            dispatch = self.execute(
                """SELECT id, agent, json_extract(payload, '$.dispatcher') FROM audit_log
                   WHERE task_id=? AND action='thread_dispatch'
                     AND CASE WHEN json_valid(payload) THEN json_extract(payload, '$.task_id') END=?
                   ORDER BY id DESC LIMIT 1""", (thread_id, original_id),
            ).fetchone()
            if dispatch is None or tuple(dispatch) != (dispatch_id, dispatcher, dispatcher):
                return None
            seq = self._append_thread_message_uncommitted(
                thread_id=thread_id, speaker=dispatcher, kind=ThreadMessageKind.SYSTEM,
                system_payload=system_payload,
            )
            return self._mint_followup_uncommitted(thread_id, dispatcher, original_id, source_task_id, seq)

    def supersession_followup_once(
        self, *, thread_id: str, dispatcher: str, original_id: str,
        source_task_id: str, system_payload: dict,
    ) -> tuple[ThreadInvocation | None, bool]:
        """Commit one superseded-terminal message, invocation and audit set.

        Existing SYSTEM payload fields identify the terminal event; the
        invocation's triggering_seq identifies its publication. Replays reuse
        those records, including when the invocation is already consumed.
        """
        with self.thread_continuation_transaction():
            row = self._conn.execute(
                """SELECT seq FROM thread_messages
                    WHERE thread_id = ? AND kind = 'system'
                      AND json_extract(system_payload_json, '$.task_id') = ?
                      AND json_extract(system_payload_json, '$.status') = 'superseded'
                      AND json_extract(system_payload_json, '$.kind_tag') = 'task_completed'
                    ORDER BY seq LIMIT 1""",
                (thread_id, source_task_id),
            ).fetchone()
            if row is None:
                seq = self._append_thread_message_uncommitted(
                    thread_id=thread_id, speaker=dispatcher,
                    kind=ThreadMessageKind.SYSTEM, system_payload=system_payload,
                )
            else:
                seq = row['seq']
            saved = self._conn.execute(
                """SELECT invocation_token FROM thread_invocations
                    WHERE thread_id = ? AND agent_name = ? AND triggering_seq = ?
                      AND purpose = 'task_followup' ORDER BY id LIMIT 1""",
                (thread_id, dispatcher, seq),
            ).fetchone()
            if saved is not None:
                if not self._thread_has_open_participant_uncommitted(thread_id, dispatcher):
                    return None, False
                return self.get_pending_invocation(saved['invocation_token']), False
            return self._mint_followup_uncommitted(thread_id, dispatcher, original_id, source_task_id, seq), True

    def _mint_followup_uncommitted(
        self, thread_id: str, dispatcher: str, original_id: str, source_task_id: str, seq: int,
    ) -> ThreadInvocation:
        from runtime.infrastructure.audit_logger import AuditLogger

        inv, new_cap = self.mint_followup_invocation_with_cap_extend(
            thread_id=thread_id, agent_name=dispatcher, triggering_seq=seq, uncommitted=True,
        )
        audit = AuditLogger(self)
        if new_cap is not None:
            audit.log_thread_turn_cap_auto_extended(
                thread_id, original_task_id=original_id,
                reason='task_followup', new_cap=new_cap, uncommitted=True,
            )
        audit.log_thread_task_followup_enqueued(
            thread_id, original_task_id=original_id,
            terminal_task_id=source_task_id, dispatcher=dispatcher,
            invocation_token=inv.invocation_token, uncommitted=True,
        )
        return inv

    @_synchronized
    def set_thread_pinned_uncommitted(self, thread_id: str, *, pinned: bool) -> None:
        """Set/clear thread pin state WITHOUT committing (THR-209).

        Same contract as ``set_thread_subject_uncommitted``: the caller owns
        the surrounding transaction so the pin transition and its audit row
        are atomic.
        """
        if pinned:
            self._conn.execute(
                "UPDATE threads SET pinned_at = ? WHERE id = ?",
                (_now().isoformat(), thread_id),
            )
        else:
            self._conn.execute(
                "UPDATE threads SET pinned_at = NULL WHERE id = ?",
                (thread_id,),
            )
    @_synchronized
    def _set_thread_status_archived_uncommitted(
        self, thread_id: str, *, summary: str | None = None,
    ) -> None:
        """Flip one thread to ARCHIVED (summary/archived_at preserved) WITHOUT
        committing. Callers own the transaction
        (``set_thread_status``, ``archive_thread_and_reset_sessions``)."""
        now = _now().isoformat()
        self._conn.execute(
            "UPDATE threads SET status = ?, summary = COALESCE(?, summary), "
            "archived_at = COALESCE(archived_at, ?) WHERE id = ?",
            (ThreadStatus.ARCHIVED.value, summary, now, thread_id),
        )
