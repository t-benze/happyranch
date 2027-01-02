"""Private Start decisions. Only for positively identified disposable fixtures."""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass, replace
from datetime import datetime
from pathlib import Path
from time import monotonic, time
from typing import TYPE_CHECKING, Any

from runtime.infrastructure.subthread_history import (
    MAX_AGENTS, ROW, SCAN, TOTAL, Rights, Unavailable, _content,
    _project, _Projection, encode, identifier, require,
)

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState


@dataclass(frozen=True)
class Scope:
    target: str
    org: str
    viewer: str
    parent: str


@dataclass(frozen=True)
class Authority:
    """Immutable evidence from the owner, including the frozen setup policy."""
    scope: Scope
    rights: Rights
    policy: str
    deadline: int
    attempts: int
    expires: float
    allowed: bool = True


@dataclass(frozen=True, repr=False)
class Scratch:
    path: Path
    original_schema: tuple
    fresh: bool
    schema_version: int


@dataclass(frozen=True, repr=False)
class Review:
    proof: Authority
    projection: _Projection
    digest: str
    replies: str


@dataclass(frozen=True, repr=False)
class Receipt:
    status: str
    child: str | None = None


class Conflict(ValueError):
    """Authorized key reuse with different evidence."""


class Lost(RuntimeError):
    """Commit or release uncertain. Reconcile, never resubmit automatically."""


def _correlation(scope: Scope, nonce: str) -> str:
    # The entire string identifies the intent. Changing the binding changes
    # the key. This checksum is public and supplies no authority.
    return nonce + hashlib.sha256(encode((nonce, astuple(scope)))).hexdigest()


def new_key(scope: Scope) -> str:
    return _correlation(scope, secrets.token_hex(32))


_PREFIXES = "0123456789abcdef"


def _edge(source: str, successor: str) -> str:
    return hashlib.sha256(encode(("st-edge-v1", source[0], source, successor))).hexdigest()


# WITHOUT ROWID gives every lookup an intent-first key without implicit
# secondary indexes. The catalog comparison includes owner and SQL text.
_SCHEMA = (
    """CREATE TABLE st_version (version INTEGER PRIMARY KEY CHECK(version=1),
        target TEXT NOT NULL, org TEXT NOT NULL) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_occupancy (
        source TEXT PRIMARY KEY CHECK(length(source) IN (1,64)
            AND length(CAST(source AS BLOB))=length(source) AND source NOT GLOB '*[^0-9a-f]*'),
        successor TEXT NOT NULL CHECK(successor='' OR (length(successor)=64
            AND length(CAST(successor AS BLOB))=64 AND successor NOT GLOB '*[^0-9a-f]*'
            AND substr(successor,1,1)=substr(source,1,1) AND successor>source)),
        digest TEXT NOT NULL CHECK(length(digest)=64 AND length(CAST(digest AS BLOB))=64
            AND digest NOT GLOB '*[^0-9a-f]*')) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_receipt (intent TEXT PRIMARY KEY, scope BLOB NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('started','closed'))) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_child (intent TEXT PRIMARY KEY REFERENCES st_receipt,
        child TEXT NOT NULL, parent TEXT NOT NULL REFERENCES threads(id),
        question TEXT NOT NULL, cutoff INTEGER NOT NULL, generation INTEGER NOT NULL,
        policy TEXT NOT NULL, deadline INTEGER NOT NULL, rights TEXT NOT NULL,
        members TEXT NOT NULL, digest TEXT NOT NULL, replies TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state='discussing'), version INTEGER NOT NULL CHECK(version=1))
        WITHOUT ROWID, STRICT""",
    "CREATE UNIQUE INDEX st_identity ON st_child(child)",
    """CREATE TABLE st_role (intent TEXT REFERENCES st_child, ordinal INTEGER,
        agent TEXT NOT NULL, PRIMARY KEY(intent,ordinal)) WITHOUT ROWID, STRICT""",
    "CREATE UNIQUE INDEX st_distinct ON st_role(intent,agent)",
    """CREATE TABLE st_text (intent TEXT REFERENCES st_child, seq INTEGER,
        speaker TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(intent,seq)) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_budget (intent TEXT PRIMARY KEY REFERENCES st_child,
        owed TEXT NOT NULL, openings INTEGER NOT NULL, followups INTEGER NOT NULL CHECK(followups=2),
        summary TEXT NOT NULL, attempts INTEGER NOT NULL CHECK(attempts>0)) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_event (intent TEXT PRIMARY KEY REFERENCES st_receipt,
        kind TEXT NOT NULL CHECK(kind IN ('started','closed')), seal TEXT NOT NULL) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_progress (intent TEXT PRIMARY KEY REFERENCES st_child,
        version INTEGER NOT NULL, phase TEXT NOT NULL, slot INTEGER NOT NULL, speaker TEXT NOT NULL,
        remaining INTEGER NOT NULL, answers INTEGER NOT NULL, seal TEXT NOT NULL)
        WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_step (intent TEXT REFERENCES st_child, version INTEGER,
        kind TEXT NOT NULL, slot INTEGER NOT NULL, speaker TEXT NOT NULL,
        preparation TEXT NOT NULL, session TEXT NOT NULL, attempt TEXT NOT NULL,
        reply TEXT NOT NULL, PRIMARY KEY(intent,version)) WITHOUT ROWID, STRICT""",
    """CREATE TABLE st_final (intent TEXT REFERENCES st_child, version INTEGER,
        body BLOB NOT NULL CHECK(length(body) BETWEEN 1 AND 131072),
        PRIMARY KEY(intent,version)) WITHOUT ROWID, STRICT""",
)


@dataclass(frozen=True, repr=False)
class MembershipLayout(Scratch):
    """Private, isolated and incompatible with the original disconnected layout."""
    owner: MembershipOwner


def _membership_trigger(event: str, action: str, row: str) -> str:
    return f"""CREATE TRIGGER st_{action} AFTER {event} ON thread_participants
BEGIN
    INSERT INTO st_loss
    SELECT {row}.thread_id, n, n+1, '{action}', {row}.agent_name, {row}.added_at,
           {row}.added_by, {row}.agent_session_id, {row}.last_resumed_seq, n, -1, ''
    FROM (SELECT ifnull(max(prior)+1, 0) AS n FROM st_loss WHERE parent={row}.thread_id);
END"""


_MEMBERSHIP = (
    "CREATE UNIQUE INDEX st_dependency ON st_child(parent,generation,intent)",
    """CREATE TABLE st_loss (
        parent TEXT NOT NULL REFERENCES threads(id), prior INTEGER NOT NULL CHECK(prior BETWEEN 0 AND 63),
        successor INTEGER NOT NULL CHECK(successor=prior+1),
        action TEXT NOT NULL CHECK(action IN ('add','remove')),
        agent TEXT NOT NULL, stamp TEXT NOT NULL, author TEXT NOT NULL, sid TEXT, watermark INTEGER NOT NULL,
        ceiling INTEGER NOT NULL CHECK(ceiling=prior),
        after_generation INTEGER NOT NULL CHECK(after_generation=-1),
        after_intent TEXT NOT NULL CHECK(after_intent=''),
        PRIMARY KEY(parent,prior)) WITHOUT ROWID, STRICT""",
    _membership_trigger("INSERT", "add", "NEW"),
    _membership_trigger("DELETE", "remove", "OLD"),
)


class MembershipLoss(Unavailable):
    def __init__(self, change: tuple) -> None:
        super().__init__()
        self.change = change


class MembershipOwner:
    """Serial witness for live releases only, starting before the first mutation."""

    def __init__(self, org: OrgState, gate: Any, expires: float) -> None:
        require(type(expires) is float and math.isfinite(expires) and monotonic() < expires)
        self.org, self.handle, self.gate = org, org.db, gate
        self.expires = expires
        self.pending = False
        self.target: str | None = None
        self.committed: dict[tuple[str, int], tuple] = {}
        self.epochs: dict[str, int] = {}

    def _bound(self, store: IntentStore) -> None:
        require(store.org is self.org and self.org.db is self.handle is store.db and store.gate is self.gate
                and not self.pending and monotonic() < self.expires)

    def evidence(self, original: Authority) -> Authority:
        parent = original.scope.parent
        require(not self.pending and self.org.db is self.handle and monotonic() < self.expires
                and original.scope.target == self.target and original.scope.org == self.org.slug
                and original.expires <= self.expires)
        first = self.committed.get((parent, original.rights.generation))
        if first is not None:
            raise MembershipLoss(first)
        require(original.rights.generation == self.epochs.get(parent, 0))
        return original

    def change(self, parent: str, agent: str, operation: str) -> bool:
        require(operation in ("add", "remove"))
        return self._write(((parent, agent),), operation)

    def add_together(self, pairs: tuple[tuple[str, str], ...]) -> bool:
        """The outer transaction owns every provisional success."""
        require(type(pairs) is tuple and 1 < len(pairs) <= MAX_AGENTS)
        return self._write(pairs, "batch")

    def _write(self, pairs: tuple[tuple[str, str], ...], operation: str) -> bool:
        require(self.gate.acquire(timeout=1))
        try:
            require(not self.pending and self.target is not None and self.org.db is self.handle
                    and monotonic() < self.expires and all(type(pair) is tuple and len(pair) == 2
                    and all(map(identifier, pair)) for pair in pairs))
            # An exception, uncertain commit or unverified reversal leaves the
            # owner closed to all use, even when SQLite has ended its unit.
            self.pending = True
            db = self.handle
            until = min(monotonic() + 1, self.expires)
            require(db._lock.acquire(timeout=max(0, until - monotonic())))
            try:
                changed = True
                require(monotonic() < until and not db.in_transaction)
                parent, agent = pairs[0]
                if operation == "batch":
                    with db.shared_artifact_transaction():
                        for i, (parent, agent) in enumerate(pairs):
                            require(monotonic() < until and db.in_transaction)
                            if not db._add_thread_participant_uncommitted(parent, agent, added_by="founder"):
                                require(monotonic() < until and db.in_transaction)
                                raise RefusedAddition(i)
                        require(monotonic() < until and db.in_transaction)
                elif operation == "remove":
                    if not db.remove_thread_participant(parent, agent):
                        require(monotonic() < until and not db.in_transaction)
                        changed = False
                elif not db.add_thread_participant(parent, agent, added_by="founder"):
                    # The facade also catches commit IntegrityError. Neither
                    # a duplicate nor a clean transaction follows from False.
                    require(monotonic() < until and db.in_transaction)
                    db.rollback()
                    require(monotonic() < until and not db.in_transaction)
                    raise RefusedAddition(0)
                require(monotonic() < until and not db.in_transaction)
            finally:
                db._lock.release()
            require(monotonic() < until)
            if not changed:
                self.pending = False
                return False
            for parent, agent in pairs:
                before = self.epochs.get(parent, 0)
                action = "remove" if operation == "remove" else "add"
                self.committed[parent, before] = (parent, before, action, agent)
                self.epochs[parent] = before + 1
            require(monotonic() < until)
            self.pending = False
            return True
        finally:
            self.gate.release()


class RefusedAddition(Unavailable):
    """A native False in a known active transaction. No inference of cause."""

    def __init__(self, provisional: int) -> None:
        super().__init__()
        self.provisional = provisional


@dataclass(frozen=True, repr=False)
class Discovery:
    """Independent storage evidence for this opening. No child or release rights."""
    owner: MembershipOwner
    scope: Scope
    expires: float
    expected: bytes

    def validate(self) -> None:
        require(type(self.scope) is Scope and self.scope.viewer == "founder"
                and all(map(identifier, astuple(self.scope)))
                and type(self.expected) is bytes and len(self.expected) == 32
                and type(self.expires) is float and self.expires == self.owner.expires
                and monotonic() < self.expires)


_CHANGES_AFTER = """SELECT * FROM st_loss WHERE (parent,prior) > (?,?)
                     ORDER BY parent,prior LIMIT 2"""
_FAMILIES_AFTER = """SELECT generation,intent FROM st_child INDEXED BY st_dependency
                     WHERE parent=? AND (generation,intent) > (?,?) AND generation<=?
                     ORDER BY generation,intent LIMIT 2"""
_EARLIEST = "SELECT prior FROM st_loss WHERE parent=? AND prior>=? ORDER BY prior LIMIT 1"


def _registration(c: sqlite3.Connection, scope: Scope, parent: str, key: str, epoch: int,
                  end: float) -> tuple[str, str, str]:
    """Check the frozen dependency, independent of current roster and read rights."""
    scope = replace(scope, parent=parent)
    (_, *values), = _sql(c, "SELECT * FROM st_child WHERE intent=?", key)
    child = tuple(values)
    identity, stored, question, cutoff, generation, policy, deadline, raw, members, digest, _, _, _ = child
    require(stored == parent and generation == epoch and re.fullmatch("[a-f0-9]{64}", identity)
            and 1 <= cutoff <= SCAN and 0 < len(question.encode()) <= ROW and identifier(policy)
            and deadline > 0 and len(raw) <= ROW and len(members) <= ROW)
    require(_sql(c, "SELECT intent FROM st_child INDEXED BY st_identity WHERE child=?", identity) == [(key,)])
    require(_sql(c, "SELECT scope,status FROM st_receipt WHERE intent=?", key)
            == [(encode(astuple(scope)), "started")])
    roles = _sql(c, """SELECT ordinal, CASE WHEN length(CAST(agent AS BLOB)) <= 128 THEN agent END
        FROM st_role WHERE intent=? ORDER BY ordinal LIMIT ?""", key, MAX_AGENTS + 2)
    agents = tuple(a for _, a in roles)
    require(2 <= len(agents) <= MAX_AGENTS + 1 and roles == list(enumerate(agents))
            and all(map(identifier, agents)))
    budget, = _sql(c, "SELECT owed,openings,followups,summary,attempts FROM st_budget WHERE intent=?", key)
    require(budget[:4] == (agents[1], len(agents) - 1, 2, agents[0]) and 1 <= budget[4] <= 128)
    seal = _seal(key, scope, Receipt("started", identity), child, budget, agents)
    require(_sql(c, "SELECT kind,seal FROM st_event WHERE intent=?", key) == [("started", seal)])
    # A changed prefix or step must not pass by retaining its original seal.
    texts = []
    left = TOTAL
    with closing(c.cursor()) as rows:
        rows.execute("SELECT seq,speaker,body FROM st_text WHERE intent=? ORDER BY seq LIMIT ?", (key, SCAN + 1))
        for seq, speaker, text in rows:
            size = len(text.encode())
            left -= size
            require(monotonic() < end and identifier(speaker) and size <= ROW and left >= 0
                    and 1 <= seq <= cutoff and len(texts) < SCAN)
            texts.append((seq, speaker, text))
    require(hashlib.sha256(encode((json.loads(raw), (cutoff, json.loads(members), texts)))).hexdigest() == digest)
    ledger = _ledger(c, key, agents, generation, deadline, seal, end)
    return identity, seal, ledger.seal()


def _pending_membership(c: sqlite3.Connection, proof: Discovery, end: float) -> tuple:
    position = ("", -1)
    changes, matches = [], []
    generations = {}
    while page := _sql(c, _CHANGES_AFTER, *position):
        for change in page:
            parent, prior, successor, op, agent, stamp, author, sid, watermark, ceiling, start, ref = change
            require(monotonic() < end and len(changes) < 64 and (parent, prior) > position
                    and prior == generations.get(parent, 0) and successor == prior + 1 and ceiling == prior
                    and (start, ref) == (-1, "") and all(map(identifier, (parent, agent, author)))
                    and op in ("add", "remove") and 0 < len(stamp) <= 128 and watermark >= 0
                    and (sid is None or identifier(sid)))
            position = parent, prior
            changes.append(change)
            generations[parent] = successor
            cursor = start, ref
            while batch := _sql(c, _FAMILIES_AFTER, parent, *cursor, ceiling):
                for epoch, key in batch:
                    require(monotonic() < end and len(matches) < 128 and (epoch, key) > cursor
                            and 0 <= epoch <= ceiling and re.fullmatch("[a-f0-9]{64}", key))
                    cursor = epoch, key
                    (cause,), = _sql(c, _EARLIEST, parent, epoch)
                    require(cause == epoch and cause <= prior)
                    _neighbors(c, key)
                    child, seal, progress = _registration(c, proof.scope, parent, key, epoch, end)
                    matches.append((parent, prior, epoch, key, cause, child, seal, progress))
    # Only compare after exhausting both strict walks. The digest cannot
    # choose a parent, starting position, generation or family to enumerate.
    require(hashlib.sha256(encode((astuple(proof.scope), changes, matches))).digest() == proof.expected)
    return tuple(changes), tuple(matches), generations


def _sql(c: sqlite3.Connection, query: str, *args: Any) -> list:
    with closing(c.cursor()) as cursor:
        cursor.execute(query, args)
        return cursor.fetchall()


def _layout(c: sqlite3.Connection, scratch: Scratch, scope: Scope, install: bool) -> tuple[str, ...]:
    def catalog() -> tuple:
        with closing(c.cursor()) as rows:
            rows.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name LIMIT 2049")
            result = []
            remaining = 4 * TOTAL
            for row in rows:
                remaining -= sum(len(field.encode()) for field in row if field is not None)
                require(remaining >= 0)
                result.append(row)
            return tuple(result)

    base = scratch.original_schema
    require(0 < len(base) < 2000 and any(row[:3] == ("table", "threads", "threads") for row in base))
    require(not any(row[1].lower().startswith("st_") for row in base))
    definitions = _SCHEMA + _MEMBERSHIP if type(scratch) is MembershipLayout else _SCHEMA
    observed = catalog()
    if type(scratch) is MembershipLayout and install:
        require(scratch.fresh is True and observed == base)
    if install and scratch.fresh is True and observed == base:
        # The owner captured this cookie on the known virgin image. Dropping
        # the entire extension cannot turn that same image into a fresh one.
        require(_sql(c, "PRAGMA schema_version") == [(scratch.schema_version,)])
        for statement in definitions:
            _sql(c, statement)
        _sql(c, "INSERT INTO st_version VALUES(1,?,?)", scope.target, scope.org)
        for prefix in _PREFIXES:
            _sql(c, "INSERT INTO st_occupancy VALUES(?,?,?)", prefix, "", _edge(prefix, ""))
        observed = catalog()
    expected = list(base)
    for statement in definitions:
        if statement.startswith("CREATE TABLE"):
            name = statement.split()[2]
            expected.append(("table", name, name, statement))
        elif statement.startswith("CREATE TRIGGER"):
            expected.append(("trigger", statement.split()[2], "thread_participants", statement))
        else:
            name, _, table = statement.split()[3:]
            expected.append(("index", name, table.split("(")[0], statement))
    require(observed == tuple(sorted(expected, key=lambda row: row[1])))
    if type(scratch) is MembershipLayout:
        require(_sql(c, "PRAGMA schema_version") == [(scratch.schema_version + len(definitions),)])
    require(_sql(c, "SELECT * FROM st_version LIMIT 2") == [(1, scope.target, scope.org)])

    # Anchors are structural. Never reconstruct them from surviving receipts.
    return tuple(_successor(c, prefix) for prefix in _PREFIXES)


def _successor(c: sqlite3.Connection, source: str) -> str:
    (target, seal), = _sql(c, "SELECT successor,digest FROM st_occupancy WHERE source=?", source)
    require(not target or (re.fullmatch("[0-9a-f]{64}", target)
                           and target[0] == source[0] and target > source))
    require(seal == _edge(source, target))
    return target


def _neighbors(c: sqlite3.Connection, key: str) -> tuple[str, str]:
    # Seek both indexes independently. A missing interval still has an
    # incoming edge, even if every row in the interval has disappeared.
    low, high = key[0], chr(ord(key[0]) + 1)

    def seek(table: str, column: str) -> tuple[str, bool, str]:
        select = f"SELECT {column} FROM {table} WHERE {column}"
        before = _sql(c, select + f">? AND {column}<? ORDER BY {column} DESC LIMIT 1", low, key)
        present = _sql(c, select + "=?", key)
        after = _sql(c, select + f">? AND {column}<? ORDER BY {column} LIMIT 1", key, high)
        for (value,) in before + present + after:
            require(re.fullmatch("[0-9a-f]{64}", value))
        return before[0][0] if before else low, bool(present), after[0][0] if after else ""

    previous, hit, following = seek("st_receipt", "intent")
    require(seek("st_occupancy", "source") == (previous, hit, following))
    require(_successor(c, previous) == (key if hit else following))
    if hit:
        require(_successor(c, key) == following)
    return previous, following


def _authorized(proof: Authority, scope: Scope) -> None:
    r = proof.rights
    require(type(proof) is Authority and type(r) is Rights and type(scope) is Scope
            and proof.allowed is True and type(proof.expires) is float
            and math.isfinite(proof.expires) and proof.expires > monotonic() and proof.scope == scope
            and scope == Scope(scope.target, r.org, "founder", r.parent) and r.viewer == "founder"
            and all(identifier(x) for x in (scope.target, scope.org, scope.parent, proof.policy, r.lead))
            and type(proof.deadline) is int and 0 < proof.deadline < 2**63
            and type(proof.attempts) is int and 1 <= proof.attempts <= 128
            and type(r.generation) is int and 0 <= r.generation < 2**63
            and type(r.common) is tuple and type(r.eligible) is tuple
            and len(r.common) <= len(r.eligible) <= MAX_AGENTS
            and all(identifier(x) for x in r.common + r.eligible)
            and len(set(r.common)) == len(r.common) and set(r.common) <= set(r.eligible)
            and len({r.lead, "founder", *r.eligible}) == len(r.eligible) + 2)


def _question(text: str, audience: tuple[str, ...], rights: Rights) -> None:
    require(type(text) is str and 0 < len(text) <= ROW and text.strip() and len(text.encode()) <= ROW
            and type(audience) is tuple and 0 < len(audience) <= len(rights.common)
            and all(identifier(x) for x in audience)
            and len(set(audience)) == len(audience) and set(audience) <= set(rights.common))


def _check_text(org: OrgState, projection: _Projection, question: str) -> None:
    require(type(projection) is _Projection and type(projection.rows) is tuple
            and len(projection.rows) <= SCAN and type(projection.members) is tuple
            and len(projection.members) <= MAX_AGENTS)
    remaining = TOTAL
    for seq, speaker, body in projection.rows:
        require(type(seq) is int and identifier(speaker) and type(body) is str and len(body) <= ROW)
        remaining -= len(body.encode())
        require(remaining >= 0)
    deadline = _content(org, projection, question)
    require(monotonic() < deadline)


def _digest(r: Rights, projection: _Projection) -> str:
    return hashlib.sha256(encode((astuple(r), astuple(projection)))).hexdigest()


def _capture(c: sqlite3.Connection, rights: Rights, cutoff: int | None, end: float) -> tuple[_Projection, str]:
    projection = _project(c, rights, cutoff, end)
    # S1 reads a prefix of the stamp. S2 needs the complete original
    # TEXT, including its storage class and byte bound, in this snapshot.
    stamps = _sql(c, """
        SELECT CASE WHEN typeof(added_at)='text' AND length(CAST(added_at AS BLOB)) BETWEEN 1 AND 128
                    THEN added_at END
        FROM thread_participants WHERE thread_id=? ORDER BY agent_name LIMIT ?
    """, rights.parent, MAX_AGENTS + 1)
    require(stamps == [(stamp,) for _, stamp in projection.members])
    for stamp, in stamps:
        datetime.fromisoformat(stamp)
    # Bind the exact witnesses behind included replies in the same snapshot.
    # A different, well-formed consumption stamp can leave S1 text unchanged.
    needed = {seq for seq, speaker, _ in projection.rows if speaker != "founder"}
    replies = []
    if needed:
        with closing(c.cursor()) as rows:
            rows.execute("""
                SELECT reply_message_seq,id,hex(substr(CAST(consumed_at AS BLOB),1,129))
                FROM thread_invocations INDEXED BY idx_thread_invocations_reply_message
                WHERE thread_id=? AND reply_message_seq BETWEEN 1 AND ?
                ORDER BY reply_message_seq LIMIT ?
            """, (rights.parent, projection.cutoff, SCAN + 1))
            for seq, identity, stamp in rows:
                require(monotonic() < end)
                if seq in needed:
                    replies.append((seq, identity, stamp))
        require(len(replies) == len(needed))
    return projection, encode(replies).decode()


def _seal(key: str, scope: Scope, result: Receipt, child: tuple, budget: tuple, agents: tuple) -> str:
    return hashlib.sha256(encode((key, astuple(scope), astuple(result), child, budget, agents))).hexdigest()


@dataclass(frozen=True, repr=False)
class Ledger:
    original: str
    agents: tuple[str, ...]
    generation: int
    deadline: int
    current: tuple
    steps: tuple = ()
    finals: tuple = ()

    def seal(self) -> str:
        # The Start seal binds the intent, role order and immutable budget.
        # Hash each bounded raw final separately, including its version.
        finals = [(v, hashlib.sha256(raw).hexdigest()) for v, raw in self.finals]
        return hashlib.sha256(encode((self.original, self.current, self.steps, finals))).hexdigest()

    def content(self) -> tuple:
        values = []
        for _, raw in self.finals:
            data = json.loads(raw.decode())
            values.append((raw, data, encode(data)))
        return tuple(values)


def _ledger(c: sqlite3.Connection, key: str, agents: tuple, generation: int,
            deadline: int, original: str, end: float) -> Ledger:
    # Reserve and settle once per slot, with at most one Stop.
    slots = len(agents) + 2
    row, = _sql(c, "SELECT * FROM st_progress WHERE intent=?", key)
    require(len(row[2]) <= 16 and len(row[4]) <= 128 and len(row[-1]) == 64)
    current = row[1:-1]
    steps = []
    with closing(c.cursor()) as cursor:
        cursor.execute("SELECT * FROM st_step WHERE intent=? ORDER BY version LIMIT ?", (key, 2 * slots + 2))
        for i, step in enumerate(cursor, 2):
            require(i <= 2 * slots + 2 and step[1] == i and monotonic() < end
                    and all(len(field) <= 128 for field in (step[2], *step[4:])))
            steps.append(step[1:])
    require(current[0] == len(steps) + 1)
    finals = _sql(c, "SELECT version,body FROM st_final WHERE intent=? ORDER BY version LIMIT ?", key, slots + 1)
    require(len(finals) <= slots and all(0 < len(raw) <= 131072 for _, raw in finals))
    ledger = Ledger(original, agents, generation, deadline, current, tuple(steps), tuple(finals))
    require(ledger.seal() == row[-1] and monotonic() < end)
    return ledger


def _existing(c: sqlite3.Connection, key: str, proof: Authority, end: float,
              submission: tuple | None) -> tuple[Receipt, _Projection | None, str, bool, Ledger | None]:
    """Validate the complete keyed family, including orphaned evidence on a miss."""
    records = _sql(c, "SELECT scope,status FROM st_receipt WHERE intent=?", key)
    events = _sql(c, "SELECT kind,seal FROM st_event WHERE intent=?", key)
    children = _sql(c, """SELECT child,parent,question,cutoff,generation,policy,deadline,
        rights,members,digest,replies,state,version FROM st_child WHERE intent=?""", key)
    budgets = _sql(c, "SELECT owed,openings,followups,summary,attempts FROM st_budget WHERE intent=?", key)
    scope, r = proof.scope, proof.rights
    if not children:
        for table in ("st_progress", "st_step", "st_final"):
            require(not _sql(c, f"SELECT 1 FROM {table} WHERE intent=? LIMIT 1", key))
        require(not budgets and not _sql(c, "SELECT 1 FROM st_role WHERE intent=? LIMIT 1", key)
                and not _sql(c, "SELECT 1 FROM st_text WHERE intent=? LIMIT 1", key))
        if not records:
            require(not events)
            return Receipt("unknown"), None, "", False, None
        result = Receipt("closed")
        require(records == [(encode(astuple(scope)), "closed")]
                and events == [("closed", _seal(key, scope, result, (), (), ()))])
        return result, None, "", False, None
    require(records == [(encode(astuple(scope)), "started")])
    child, = children
    identity, parent, question, cutoff, generation, policy, deadline, raw, members, digest, replies, state, version = child
    require(re.fullmatch("[0-9a-f]{64}", identity) and parent == scope.parent and policy == proof.policy
            and 0 <= generation <= r.generation and state == "discussing" and version == 1)
    original = replace(r, generation=generation)
    require(encode(astuple(original)).decode() == raw)
    projection, current = _capture(c, original, cutoff, end)
    require(current == replies)
    require(encode(projection.members).decode() == members and _digest(original, projection) == digest)
    roles = _sql(c, """SELECT ordinal, CASE WHEN length(CAST(agent AS BLOB)) <= 128 THEN agent END
        FROM st_role WHERE intent=? ORDER BY ordinal LIMIT ?""", key, MAX_AGENTS + 2)
    agents = tuple(agent for _, agent in roles)
    require(roles == list(enumerate(agents)) and agents and agents[0] == r.lead)
    _question(question, agents[1:], r)
    budget, = budgets
    require(budget == (agents[1], len(agents) - 1, 2, r.lead, proof.attempts))
    with closing(c.cursor()) as cursor:
        cursor.execute("SELECT seq,speaker,body FROM st_text WHERE intent=? ORDER BY seq LIMIT ?", (key, SCAN + 1))
        for row in projection.rows:
            require(cursor.fetchone() == row and monotonic() < end)
        require(cursor.fetchone() is None)
    result = Receipt("started", identity)
    require(events == [("started", _seal(key, scope, result, child, budget, agents))])
    mismatch = False
    if submission is not None:
        require(original == r)
        mismatch = submission != (question, agents[1:], projection, digest, replies) or deadline != proof.deadline
    ledger = _ledger(c, key, agents, generation, deadline, events[0][1], end)
    return result, projection, question, mismatch, ledger


def _write(c: sqlite3.Connection, key: str, proof: Authority, submission: tuple | None,
           identity: str, neighbors: tuple[str, str]) -> Receipt:
    previous, following = neighbors
    scope, r = proof.scope, proof.rights
    result = Receipt("closed") if submission is None else Receipt("started", identity)
    _sql(c, "INSERT INTO st_receipt VALUES(?,?,?)", key, encode(astuple(scope)), result.status)
    child = budget = agents = ()
    if submission is not None:
        question, invitees, projection, digest, replies = submission
        agents = (r.lead, *invitees)
        child = (identity, scope.parent, question, projection.cutoff, r.generation, proof.policy,
                 proof.deadline, encode(astuple(r)).decode(), encode(projection.members).decode(),
                 digest, replies, "discussing", 1)
        _sql(c, """INSERT INTO st_child VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             key, *child)
        with closing(c.cursor()) as cursor:
            cursor.executemany("INSERT INTO st_role VALUES(?,?,?)",
                               ((key, i, agent) for i, agent in enumerate(agents)))
            cursor.executemany("INSERT INTO st_text VALUES(?,?,?,?)", ((key, *row) for row in projection.rows))
        budget = (invitees[0], len(invitees), 2, r.lead, proof.attempts)
        _sql(c, "INSERT INTO st_budget VALUES(?,?,?,?,?,?)", key, *budget)
    original = _seal(key, scope, result, child, budget, agents)
    _sql(c, "INSERT INTO st_event VALUES(?,?,?)", key, result.status, original)
    if submission is not None:
        ledger = Ledger(original, agents, r.generation, proof.deadline, (1, "opening", 1, agents[1], 2, 0))
        _sql(c, "INSERT INTO st_progress VALUES(?,?,?,?,?,?,?,?)", key, *ledger.current, ledger.seal())
    _sql(c, "INSERT INTO st_occupancy VALUES(?,?,?)", key, following, _edge(key, following))
    with closing(c.cursor()) as cursor:
        cursor.execute("""UPDATE st_occupancy SET successor=?,digest=?
            WHERE source=? AND successor=? AND digest=?""",
            (key, _edge(previous, key), previous, following, _edge(previous, following)))
        require(cursor.rowcount == 1)
    return result


class IntentStore:
    """Synchronous. The supplied gate retains org lifetime and excludes all
    authority/content changes, including removal followed by restoration.
    No terminal leaf, asynchronous worker, or shared connection callback.
    """

    def __init__(self, org: OrgState, scratch: Scratch, gate: Any, current: Callable[[], Authority]) -> None:
        self.org, self.db, self.scratch = org, org.db, scratch
        self.gate, self.current = gate, current
        if type(scratch) is MembershipLayout:
            def live() -> Authority:
                owner = scratch.owner
                require(self.scratch is scratch)
                owner._bound(self)
                proof = current()
                if scratch.fresh and owner.target is None:
                    require(proof.expires <= owner.expires and proof.rights.generation == 0)
                    return proof
                return owner.evidence(proof)
            self.current = live

    @contextmanager
    def _owner(self, scope: Scope | None = None, *,
               selected: Callable[[Authority], None] | None = None) -> Iterator[Authority]:
        try:
            require(self.gate.acquire(timeout=1))
            try:
                proof = self.current()
                _authorized(proof, proof.scope if scope is None else scope)
                if selected is not None:
                    selected(proof)
                path = self.scratch.path
                require(self.org.db is self.db and self.org.slug == proof.scope.org
                        and path == self.db.path == self.org.root / "happyranch.db"
                        and path.resolve(strict=True) == path and path.is_relative_to(Path(tempfile.gettempdir()))
                        and path.is_file() and path.stat().st_nlink == 1
                        and type(self.scratch.fresh) is bool)
                yield proof
                require(self.current() == proof)
                _authorized(proof, proof.scope)
                if selected is not None:
                    selected(proof)
            finally:
                self.gate.release()
        except Lost:
            raise
        except Exception:
            raise Unavailable() from None

    @contextmanager
    def _transaction(self, proof: Authority | Discovery, *, install: bool = False,
                     selected: Callable[[], None] | None = None,
                     on_rollback: Callable[[], None] | None = None
                     ) -> Iterator[tuple[sqlite3.Connection, float] | tuple[sqlite3.Connection, float, tuple[str, ...]]]:
        tracked = type(self.scratch) is MembershipLayout
        end = min(monotonic() + 1, proof.expires)
        require(self.db._lock.acquire(timeout=max(0, end - monotonic())))
        uncertain = False
        failure = None
        reversed_write = False
        try:
            if tracked:
                require(monotonic() < end)
            require(not self.db.in_transaction and monotonic() < end)
            if selected is not None:
                selected()
                require(monotonic() < end)
            # A one-use handle cannot replace or outlive another owner's
            # progress, busy or trace settings. Never create a missing file.
            with closing(sqlite3.connect(self.db.path.as_uri() + "?mode=rw", uri=True,
                                         timeout=0.25, isolation_level=None)) as c:
                c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
                c.set_progress_handler(lambda: int(monotonic() >= end), 1000)
                try:
                    if selected is not None:
                        selected()
                        require(monotonic() < end)
                    _sql(c, "PRAGMA foreign_keys=ON")
                    require(_sql(c, "PRAGMA foreign_keys") == [(1,)])
                    _sql(c, "BEGIN IMMEDIATE")
                    if type(proof) is Discovery:
                        require(tracked and self.scratch.fresh is False and not install
                                and proof.owner is self.scratch.owner)
                        proof.validate()
                    else:
                        _authorized(proof, proof.scope)
                    require(monotonic() < end)
                    if selected is not None:
                        selected()
                        require(monotonic() < end)
                    if tracked:
                        require(self.scratch.fresh is install)
                    anchors = _layout(c, self.scratch, proof.scope, install)
                    if tracked and type(proof) is Authority:
                        require(monotonic() < end)
                        (epoch,), = _sql(c, "SELECT ifnull(max(prior)+1,0) FROM st_loss WHERE parent=?",
                                         proof.scope.parent)
                        require(monotonic() < end and proof.rights.generation == epoch)
                    yield (c, end) if selected is None else (c, end, anchors)
                    require(monotonic() < end)
                    if selected is not None:
                        selected()
                        require(monotonic() < end)
                    # Keep this set through cursor, meter and handle disposal.
                    uncertain = True
                    try:
                        c.commit()
                    except BaseException:
                        # Still in our transaction means rollback can prove
                        # absence. Otherwise commit may already be durable.
                        uncertain = not c.in_transaction
                        raise
                except BaseException as exc:
                    failure = exc
                    raise
                finally:
                    try:
                        c.set_progress_handler(None, 0)
                        if c.in_transaction:
                            if tracked:
                                require(monotonic() < end)
                            if selected is not None:
                                # If the selected grant fails, only connection
                                # disposal may retire its pending transaction.
                                selected()
                                require(monotonic() < end)
                            c.rollback()
                            if c.in_transaction:
                                raise Lost()
                            reversed_write = True
                    except BaseException:
                        uncertain = True
                        raise
            if tracked:
                # A late close after a possible commit is not a successful return.
                require(monotonic() < end)
        except BaseException as error:
            if uncertain or (reversed_write and error is not failure):
                raise Lost() from None
            # Only a positive rollback followed by clean disposal can release
            # a dormant logical decision. A replacement close error cannot.
            if tracked and reversed_write and monotonic() >= end:
                raise Lost() from None
            if reversed_write and on_rollback is not None:
                on_rollback()
            raise
        finally:
            self.db._lock.release()

    def discover(self, proof: Discovery) -> tuple:
        """Replace the ordinary reopened initialization with a storage-only read."""
        require(self.gate.acquire(timeout=1))
        try:
            require(type(proof) is Discovery)
            proof.validate()
            path = self.scratch.path
            require(type(self.scratch) is MembershipLayout and self.scratch.fresh is False
                    and self.db is self.org.db and self.org.slug == proof.scope.org
                    and self.db.path == path == self.org.root / "happyranch.db"
                    and path.resolve(strict=True) == path and path.is_relative_to(Path(tempfile.gettempdir()))
                    and path.is_file() and path.stat().st_nlink == 1)
            owner = self.scratch.owner
            owner._bound(self)
            require(owner.target is None and proof.owner is owner)
            with self._transaction(proof) as (conn, until):
                found = _pending_membership(conn, proof, until)
            proof.validate()
            require(self.db is self.org.db and monotonic() < until)
            owner._bound(self)
            changes, _, epochs = found
            committed = {(p, n): (p, n, op, agent) for p, n, _, op, agent, *_ in changes}
            owner.epochs = dict(epochs)
            owner.committed = committed
            require(monotonic() < until)
            owner.target = proof.scope.target
            return found
        except Exception:
            raise Unavailable() from None
        finally:
            self.gate.release()

    def initialize(self) -> None:
        installed = False
        try:
            with self._owner() as proof:
                if type(self.scratch) is MembershipLayout:
                    require(self.scratch.owner.target is None)
                with self._transaction(proof, install=True):
                    pass
                installed = True
                if type(self.scratch) is MembershipLayout:
                    self.scratch.owner.target = proof.scope.target
        except Unavailable:
            if installed:
                if type(self.scratch) is MembershipLayout:
                    self.scratch.owner.pending = True
                raise Lost() from None
            raise

    def review(self) -> Review:
        with self._owner() as proof:
            with self._transaction(proof) as (c, end):
                projection, replies = _capture(c, proof.rights, None, end)
            _check_text(self.org, projection, "")
            return Review(proof, projection, _digest(proof.rights, projection), replies)

    def start(self, review: Review, key: str, question: str, invitees: tuple[str, ...]) -> Receipt:
        return self._decide(review.proof.scope, key, False, (review, question, invitees))

    def lookup(self, scope: Scope, key: str) -> Receipt:
        return self._decide(scope, key, False, None)

    def reconcile(self, scope: Scope, key: str) -> Receipt:
        return self._decide(scope, key, True, None)

    def _decide(self, scope: Scope, key: str, close: bool, request: tuple | None) -> Receipt:
        wrote = False
        committed = False
        try:
            with self._owner(scope) as proof:
                require(type(key) is str and re.fullmatch("[0-9a-f]{128}", key)
                        and key == _correlation(proof.scope, key[:64]))
                key = hashlib.sha256(key.encode()).hexdigest()
                submission = None
                if request is not None:
                    review, question, invitees = request
                    require(type(review) is Review and review.proof == proof)
                    _question(question, invitees, proof.rights)
                    _check_text(self.org, review.projection, question)
                    submission = (question, invitees, review.projection, review.digest, review.replies)
                identity = secrets.token_hex(32) if submission else ""
                with self._transaction(proof) as (c, end):
                    if submission:
                        actual, replies = _capture(c, proof.rights, review.projection.cutoff, end)
                        require(actual == review.projection and replies == review.replies
                                and _digest(proof.rights, actual) == review.digest)
                    neighbors = _neighbors(c, key)
                    result, prior, text, mismatch, ledger = _existing(c, key, proof, end, submission)
                    if prior is None and not submission:
                        # No draft to project. The opener still proves origin,
                        # roster and the complete bounded parent audit stream.
                        _capture(c, proof.rights, 1, end)
                    if result.status == "unknown" and (close or submission):
                        if submission:
                            require(time() < proof.deadline)
                        result = _write(c, key, proof, submission, identity, neighbors)
                        wrote = True
                committed = wrote
                if prior is not None:
                    _check_text(self.org, prior, text)
                    if ledger and ledger.finals:
                        limit = _content(self.org, prior, ledger.content())
                        require(monotonic() < limit)
            # Even a conflict must not expose an existing key before both
            # content policy and the final authority check have succeeded.
            if mismatch:
                raise Conflict()
            return result
        except Unavailable:
            if committed:
                raise Lost() from None
            raise
