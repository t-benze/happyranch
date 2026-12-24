"""Private, synchronous Sub-thread reads. The owner holds its authorization
gate throughout capture/use, including release. No caller-provided history.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import astuple, dataclass
from datetime import datetime
from time import monotonic
from typing import TYPE_CHECKING, Any

from runtime.org_secrets.content import refuse
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import store_for

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState
    from runtime.infrastructure.database import Database

ROW = 96 * 1024
TOTAL = 1024 * 1024
PAGE = 64 * 1024
SCAN = 4096
AUDITS = 16384
MAX_AGENTS = 128


class Unavailable(ValueError):
    def __init__(self) -> None:
        super().__init__("history_unavailable")


def require(condition: object) -> None:
    if not condition:
        raise Unavailable()


def identifier(value: str) -> bool:
    return type(value) is str and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value))


def encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


@dataclass(frozen=True)
class Rights:
    """Current trusted setup evidence, supplied under the owner's gate.

    Eligible means active internal executors with workspaces. Common means
    entitled to the same complete projection as the authorized main lead.
    A revocation advances generation even if later reversed.
    """
    org: str
    parent: str
    viewer: str
    generation: int
    lead: str
    eligible: tuple[str, ...]
    common: tuple[str, ...]


@dataclass(frozen=True, repr=False)
class _Projection:
    cutoff: int
    members: tuple[tuple[str, str], ...]
    rows: tuple[tuple[int, str, str], ...]


# Limit before filtering audit actions. Otherwise a long run of irrelevant
# actions for this parent can hide an unbounded scan behind a small LIMIT.
_AUDIT = """
SELECT CASE WHEN action IN ('thread_started','thread_message_sent','thread_renamed') THEN action END,
       CASE WHEN length(CAST(agent AS BLOB)) <= 128 THEN agent END,
       CASE WHEN action IN ('thread_started','thread_message_sent','thread_renamed')
                 AND length(CAST(payload AS BLOB)) <= 65536 THEN payload END
FROM audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? ORDER BY id LIMIT ?
"""
_MESSAGES = """
SELECT m.seq, substr(CAST(m.speaker AS BLOB),1,129),
       CASE WHEN m.kind IN ('message','decline') THEN m.kind END,
       m.sent_from_task_id IS NOT NULL,
       m.system_payload_json IS NOT NULL OR m.decline_reason IS NOT NULL,
       m.decline_reason IS NOT NULL AND m.body_markdown IS NULL AND m.system_payload_json IS NULL,
       CASE WHEN m.kind='message' AND m.sent_from_task_id IS NULL
            THEN substr(CAST(m.body_markdown AS BLOB),1,?) END,
       i.id IS NOT NULL, i.agent_name=m.speaker AND i.status='consumed',
       CASE WHEN typeof(i.consumed_at)='text'
            THEN substr(CAST(i.consumed_at AS BLOB),1,129) END,
       i.purpose='reply', i.purpose IN ('task_followup','bootstrap')
FROM thread_messages AS m INDEXED BY idx_thread_messages_thread_seq
LEFT JOIN thread_invocations AS i INDEXED BY idx_thread_invocations_reply_message
    ON i.thread_id=m.thread_id AND i.reply_message_seq=m.seq
WHERE m.thread_id=? AND m.seq<=? ORDER BY m.seq LIMIT ?
"""


def _unique(items: list[tuple[str, Any]]) -> dict:
    result = dict(items)
    require(len(items) == len(result))
    return result


def _founder_start(data: dict) -> str:
    # The only writer before composer attribution was Founder compose.
    # Later writers always included both composer and task, even for Founder.
    original = {"subject", "initial_recipients", "forwarded_from_id"}
    attributed = original | {"composed_by", "composed_from_task_id"}
    subject = data["subject"]
    recipients = data["initial_recipients"]
    require(type(subject) is str and subject.strip() and data["forwarded_from_id"] is None
            and type(recipients) is list)
    if data.keys() == original:
        require(subject.strip() == subject and recipients and all(identifier(name) for name in recipients))
    else:
        require(data.keys() in (attributed, attributed | {"composed_from_talk_id"},
                                attributed | {"composed_from_dream_id"}))
        require(data["composed_by"] == "founder" and data["composed_from_task_id"] is None
                and data.get("composed_from_talk_id") is None
                and data.get("composed_from_dream_id") is None)
    return subject


def _read(db: Database, scope: Rights, cutoff: int | None) -> _Projection:
    deadline = monotonic() + 1
    parent = scope.parent
    sends: dict[int, tuple[str, str]] = {}
    audited_subject: str | None = None
    original_start = False
    rows = []
    size = audit_bytes = 0
    # Reject nested transactions, including same-thread uncommitted state.
    require(db._lock.acquire(timeout=1))
    try:
        require(not db.in_transaction)
        with db.coherent_read_view() as c:
            with closing(c.execute("""
                SELECT substr(CAST(subject AS BLOB),1,65537),
                       (SELECT max(seq) FROM thread_messages WHERE thread_id=t.id)
                FROM threads t WHERE id=? AND status='open' AND archived_at IS NULL
                AND composed_by='founder' AND composed_from_task_id IS NULL
                AND composed_from_dream_id IS NULL AND forwarded_from_id IS NULL
                AND forwarded_from_kind IS NULL
                AND NOT EXISTS (SELECT 1 FROM task_thread_links WHERE thread_id=t.id)
                AND NOT EXISTS (SELECT 1 FROM thread_guests WHERE thread_id=t.id)
            """, (parent,))) as threads:
                thread = threads.fetchone()
                require(thread is not None)
                subject, latest = thread
                if cutoff is None:
                    cutoff = latest
                require(type(cutoff) is int and 1 <= cutoff <= SCAN and type(latest) is int and latest >= cutoff)
            with closing(c.execute("""
                SELECT substr(CAST(agent_name AS BLOB),1,129), substr(CAST(added_at AS BLOB),1,129)
                FROM thread_participants WHERE thread_id=? ORDER BY agent_name LIMIT ?
            """, (parent, MAX_AGENTS + 1))) as participants:
                roster = participants.fetchall()
                members = tuple((name.decode(), stamp.decode()) for name, stamp in roster)
                require(len(members) <= MAX_AGENTS and all(identifier(n) and len(t) <= 128 for n, t in members))
                require(scope.lead in dict(members))
            with closing(c.execute(_AUDIT, (parent, AUDITS + 1))) as events:
                count = 0
                for action, actor, raw in events:
                    count += 1
                    require(count <= AUDITS and monotonic() < deadline)
                    if action is None:
                        continue
                    require(type(raw) is str and type(actor) is str)
                    audit_bytes += len(raw.encode())
                    require(audit_bytes <= 4 * TOTAL)
                    data = json.loads(raw, object_pairs_hook=_unique)
                    require(type(data) is dict)
                    if action == "thread_started":
                        require(audited_subject is None and actor == "founder")
                        audited_subject = _founder_start(data)
                        original_start = "composed_by" not in data
                    elif action == "thread_renamed":
                        # Presentation changes leave the message cutoff alone.
                        # Follow every committed transition, even a rename back.
                        new = data["new_subject"]
                        require(actor == "founder" and audited_subject is not None
                                and data["old_subject"] == audited_subject
                                and type(new) is str and new and new.strip() == new
                                and new != audited_subject)
                        audited_subject = new
                    else:
                        seq = data["seq"]
                        require(type(seq) is int and 0 < seq <= latest)
                        if seq <= cutoff:
                            require(seq not in sends and data["kind"] in ("message", "decline"))
                            sends[seq] = actor, data["kind"]
            require(audited_subject is not None and audited_subject.encode() == subject
                    and sends.get(1) == ("founder", "message"))
            with closing(c.execute(_MESSAGES, (ROW + 1, parent, cutoff, SCAN + 1))) as messages:
                seen = 0
                for message in messages:
                    seen += 1
                    seq, name, kind, task, special, decline, body, linked, consumed, stamp, reply, excluded = message
                    require(seq == seen and monotonic() < deadline)
                    speaker = name.decode()
                    # Historical declines had a send audit too. Pair before
                    # filtering so neither kind can vouch for the other.
                    send = sends.get(seq)
                    if send is not None:
                        require(send == (speaker, kind))
                    if seen == 1:
                        require(kind == "message" and speaker == "founder"
                                and not task and not special and not linked)
                        if original_start:
                            require(body and body.decode().strip())
                    if kind == "decline" and (send is not None or decline):
                        require(send is not None and decline and not task and not linked
                                and identifier(speaker) and speaker != "founder")
                    if kind != "message" or special or speaker.startswith("guest:"):
                        continue
                    if task:
                        require(not linked and speaker != "founder")
                        continue
                    if body is None:
                        continue
                    require(len(body) <= ROW)
                    size += len(body)
                    require(size <= TOTAL)
                    text = body.decode()
                    if not text.strip():
                        continue
                    require(send is not None and identifier(speaker))
                    if speaker == "founder":
                        require(not linked)
                    else:
                        # As for participant stamps, fetch one extra byte to detect
                        # overflow. Parse the complete value as _row_to_invocation does.
                        require(linked and consumed and stamp and len(stamp) <= 128)
                        datetime.fromisoformat(stamp.decode())
                        if excluded:
                            continue
                        require(reply)
                    rows.append((seq, speaker, text))
                require(seen == cutoff and monotonic() < deadline)
    finally:
        db._lock.release()
    return _Projection(cutoff, members, tuple(rows))


class SubthreadHistory:
    """One reviewed setup. Only the owner keeps this object, never the child."""

    def __init__(self, org: OrgState, current: Callable[[], Rights]) -> None:
        self._org = org
        self._db = org.db
        self._current = current
        self._scope = s = current()
        require(type(s) is Rights and s.org == org.slug and s.viewer == "founder" and identifier(s.parent)
                and type(s.generation) is int and s.generation >= 0
                and type(s.eligible) is tuple and type(s.common) is tuple
                and len(s.common) <= len(s.eligible) <= MAX_AGENTS)
        ids = (s.lead, *s.eligible)
        require(all(identifier(i) and i != "founder" for i in ids)
                and len(set(ids)) == len(ids) and len(set(s.common)) == len(s.common)
                and set(s.common) <= set(s.eligible))
        self._snapshot = self._capture(None)
        self._digest = hashlib.sha256(encode((astuple(s), astuple(self._snapshot)))).hexdigest()
        self._preview = Pager(self)
        self._check_content(())

    @property
    def scope(self) -> Rights:
        return self._scope

    @property
    def cutoff(self) -> int:
        return self._snapshot.cutoff

    @property
    def digest(self) -> str:
        return self._digest

    def _capture(self, cutoff: int | None) -> _Projection:
        try:
            require(self._org.db is self._db and self._org.slug == self.scope.org)
            return _read(self._db, self.scope, cutoff)
        except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise Unavailable() from None

    def _check_content(self, extra: object) -> None:
        deadline = monotonic() + 3
        try:
            # Bound both store lookup and the per-org mutex/file lease.
            # current_values raises on unreadable records. Only matching uses this snapshot.
            store = store_for(self._org.root, deadline=deadline)
            values = store.current_values(deadline=deadline)
            snapshot = Snapshot(0, "available", tuple(v.encode() for v in values.values()))
            refuse(snapshot, self._snapshot.rows, extra)
        except SecretError:
            raise Unavailable() from None
        require(self._current() == self.scope and monotonic() < deadline)

    def verify(self, extra: object) -> None:
        require(self._current() == self.scope)
        require(self._capture(self.cutoff) == self._snapshot)
        self._check_content(extra)

    def page(self, cursor: str | None = None) -> bytes:
        return self._preview.page(cursor)


class Pager:
    """Single-owner continuation. Position is never parsed from untrusted input."""

    def __init__(self, history: SubthreadHistory, mandatory: object = ()) -> None:
        self._history = history
        self._mandatory = mandatory
        self._next: str | None = None
        self._position = (0, 0)
        self._expires = monotonic() + 300
        self._calls = self._bytes = 0
        self._done = False

    def page(self, cursor: str | None = None) -> bytes:
        self._calls += 1
        require(not self._done and self._calls <= 128 and monotonic() < self._expires)
        require(cursor is None or (type(cursor) is str and len(cursor) == 32))
        require(cursor == self._next)
        rows = self._history._snapshot.rows
        index, offset = self._position
        token = secrets.token_hex(16)
        parts = []
        available = PAGE - len(encode(dict(rows=[], next=token, end=False)))
        while index < len(rows) and len(parts) < 200:
            seq, speaker, text = rows[index]
            tail = text.encode()[offset:].decode()

            def fragment(piece: str) -> bytes:
                return encode(dict(seq=seq, speaker=speaker, offset=offset, text=piece))

            part = fragment(tail)
            if len(part) > available:
                # Find the largest scalar prefix fitting after JSON escaping.
                low, high = 0, min(len(tail), available)
                while low < high:
                    mid = (low + high + 1) // 2
                    if len(fragment(tail[:mid])) <= available:
                        low = mid
                    else:
                        high = mid - 1
                if low:
                    parts.append(fragment(tail[:low]))
                    offset += len(tail[:low].encode())
                break
            parts.append(part)
            available -= len(part) + 1
            index, offset = index + 1, 0
        done = index == len(rows)
        require(parts or done)
        following = None if done else token
        data = b'{"rows":[' + b','.join(parts) + b'],"next":' + encode(following) + b',"end":' + encode(done) + b'}'
        self._bytes += len(data)
        require(len(data) <= PAGE and self._bytes <= 8 * TOTAL)
        self._history.verify((self._mandatory, data))
        require(monotonic() < self._expires)
        self._next, self._position, self._done = following, (index, offset), done
        return data
