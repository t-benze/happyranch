"""Disposable SQLite decisions with a synthetic, serialized authority."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock
from time import monotonic, sleep, time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest

from runtime.infrastructure.database import Database
from runtime.org_secrets.store import store_for
from runtime.infrastructure.subthread_history import Unavailable
from runtime.infrastructure.subthread_intent import (
    Authority, Conflict, IntentStore, Lost, Receipt, Scope, Scratch, new_key,
)
from scripts.test_subthread_input import (
    LATE, PREFIX, QUESTION, SID, compose, parent_run, post, rights, seed, state, venue,
)

PAIR = ("other", "keeper")


def query(org: Any, sql: str, *args: Any) -> list:
    with closing(sqlite3.connect(org.db.path)) as conn, closing(conn.execute(sql, args)) as rows:
        return rows.fetchall()


class Owner:
    def __init__(self, org: Any, parent: str) -> None:
        self.org = org
        self.scope = Scope("local", "alpha", "founder", parent)
        self.live = Authority(self.scope, rights(parent), "policy", int(time()) + 600, 1, monotonic() + 60)
        self.gate = Lock()
        self.scratch = Scratch(org.db.path, tuple(query(org,
            "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name")), True,
            query(org, "PRAGMA schema_version")[0][0])

    def open(self, org: Any = None) -> IntentStore:
        return IntentStore(org or self.org, self.scratch, self.gate, lambda: self.live)

    def install(self) -> IntentStore:
        self.open().initialize()
        self.scratch = replace(self.scratch, fresh=False)
        return self.open()


def compact(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def group(scope: Scope, prefix: str, size: int) -> list[str]:
    keys = set()
    while len(keys) < size:
        key = new_key(scope)
        if digest(key).startswith(prefix):
            keys.add(key)
    return sorted(keys, key=digest)


def links(org: Any, keys: list[str]) -> None:
    ordered = sorted(map(digest, keys))
    assert query(org, "SELECT intent FROM st_receipt ORDER BY intent") == [(k,) for k in ordered]
    expected = []
    for anchor in "0123456789abcdef":
        chain = [anchor] + [k for k in ordered if k.startswith(anchor)]
        for src, dest in zip(chain, chain[1:] + [""], strict=True):
            seal = hashlib.sha256(compact(["st-edge-v1", anchor, src, dest])).hexdigest()
            expected.append((src, dest, seal))
    assert query(org, "SELECT * FROM st_occupancy ORDER BY source") == expected


def unit(owner: Owner, key: str, status: str, rows: list, cutoff: int = 1) -> Receipt:
    """Read identity from disk and reconstruct the complete unit from fixture inputs."""
    org, scope = owner.org, owner.scope
    k = digest(key)
    binding = ("local", "alpha", "founder", scope.parent)
    assert re.fullmatch("[0-9a-f]{128}", key)
    assert key[64:] == hashlib.sha256(compact([key[:64], binding])).hexdigest()
    assert query(org, "SELECT * FROM st_receipt WHERE intent=?", k) == [(k, compact(binding), status)]
    child = budget = agents = ()
    identity = None
    if status == "started":
        (identity,), = query(org, "SELECT child FROM st_child WHERE intent=?", k)
        assert re.fullmatch("[0-9a-f]{64}", identity)
        members = query(org, """SELECT agent_name,added_at FROM thread_participants
            WHERE thread_id=? ORDER BY agent_name""", scope.parent)
        witnesses = query(org, """SELECT reply_message_seq,id,hex(consumed_at) FROM thread_invocations
            WHERE thread_id=? AND purpose='reply' AND status='consumed'
            AND reply_message_seq BETWEEN 1 AND ? ORDER BY reply_message_seq""", scope.parent, cutoff)
        assert [w[0] for w in witnesses] == [n for n, speaker, _ in rows if speaker != "founder"]
        rights_tuple = ("alpha", scope.parent, "founder", 1, "worker", PAIR[::-1], PAIR[::-1])
        snapshot = hashlib.sha256(compact([rights_tuple, [cutoff, members, rows]])).hexdigest()
        child = (identity, scope.parent, QUESTION, cutoff, 1, "policy", owner.live.deadline,
                 compact(rights_tuple).decode(), compact(members).decode(), snapshot,
                 compact(witnesses).decode(), "discussing", 1)
        budget = ("other", 2, 2, "worker", owner.live.attempts)
        agents = ("worker", *PAIR)
    for table, expected in (("child", child), ("budget", budget)):
        assert query(org, f"SELECT * FROM st_{table} WHERE intent=?", k) == ([(k, *expected)] if expected else [])
    assert query(org, "SELECT * FROM st_role WHERE intent=? ORDER BY ordinal", k) == [
        (k, i, agent) for i, agent in enumerate(agents)]
    assert query(org, "SELECT * FROM st_text WHERE intent=? ORDER BY seq", k) == [(k, *row) for row in rows]
    seal = hashlib.sha256(compact([k, binding, [status, identity], child, budget, agents])).hexdigest()
    assert query(org, "SELECT * FROM st_event WHERE intent=?", k) == [(k, status, seal)]
    progress = []
    if identity:
        current = (1, "opening", 1, "other", 2, 0)
        witness = hashlib.sha256(compact([seal, current, [], []])).hexdigest()
        progress = [(k, *current, witness)]
    assert query(org, "SELECT * FROM st_progress WHERE intent=?", k) == progress
    for table in ("st_step", "st_final"):
        assert not query(org, f"SELECT * FROM {table} WHERE intent=?", k)
    return Receipt(status, identity)


def denied(call: Any, *args: Any) -> None:
    with pytest.raises(Unavailable) as error:
        call(*args)
    assert error.value.args == ("history_unavailable",)


def lose(call: Any, *args: Any) -> None:
    connect = sqlite3.connect
    committed = []

    class LostReturn(sqlite3.Connection):
        def commit(self) -> None:
            super().commit()
            committed.append(not self.in_transaction)
            raise sqlite3.OperationalError()

    with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=LostReturn)):
        with pytest.raises(Lost):
            call(*args)
    assert committed == [True]


def check(org: Any, key: str, receipt: Receipt, expected: list) -> None:
    assert receipt.status == "started" and receipt.child
    key = hashlib.sha256(key.encode()).hexdigest()
    assert query(org, "SELECT status FROM st_receipt WHERE intent=?", key) == [("started",)]
    assert query(org, "SELECT seq,speaker,body FROM st_text WHERE intent=? ORDER BY seq", key) == expected
    assert query(org, "SELECT ordinal,agent FROM st_role WHERE intent=? ORDER BY ordinal", key) == [
        (0, "worker"), (1, "other"), (2, "keeper")]
    assert query(org, "SELECT child,question,state,version FROM st_child WHERE intent=?", key) == [
        (receipt.child, QUESTION, "discussing", 1)]
    assert query(org, "SELECT owed,openings,followups,summary,attempts FROM st_budget WHERE intent=?", key) == [
        ("other", 2, 2, "worker", 1)]
    assert query(org, "SELECT kind FROM st_event WHERE intent=?", key) == [("started",)]
    assert query(org, "SELECT version,phase,slot,speaker,remaining,answers FROM st_progress WHERE intent=?", key) == [
        (1, "opening", 1, "other", 2, 0)]


@pytest.mark.parametrize("excluded", [12, 4])
async def test_decision(venue: Any, excluded: int) -> None:
    org, client = venue
    parent, expected = await seed(org, client, excluded)
    owner = Owner(org, parent)
    store = owner.install()
    review = store.review()
    key = new_key(owner.scope)
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    # Abort after writing the receipt but before completing the child.
    with patch("runtime.infrastructure.subthread_intent._seal", side_effect=ValueError), pytest.raises(Unavailable):
        store.start(review, key, QUESTION, PAIR)
    assert not query(org, "SELECT * FROM st_receipt")
    await post(client, f"/{parent}/send", body_markdown=LATE)
    call = await parent_run(org, client, parent, 19)
    assert LATE in call["prompt"] and call["resume_session_id"] == SID
    before = state(org)
    result = store.start(review, key, QUESTION, PAIR)
    check(org, key, result, expected)
    assert unit(owner, key, "started", expected, 18) == result
    assert len(expected) == 17 and state(org) == before
    assert query(org, "SELECT parent,cutoff,generation,deadline,policy FROM st_child") == [
        (parent, 18, 1, owner.live.deadline, "policy")]
    await post(client, f"/{parent}/rename", subject="renamed")
    assert store.start(review, key, QUESTION, PAIR) == store.lookup(owner.scope, key) == result
    another = new_key(owner.scope)
    fresh = store.start(store.review(), another, QUESTION, PAIR)
    check(org, another, fresh, expected + [(19, "founder", LATE)])
    assert unit(owner, another, "started", expected + [(19, "founder", LATE)], 19) == fresh
    assert fresh.child != result.child
    uploaded = await client.post(f"{PREFIX}/threads/{parent}/attachments?agent=founder",
                                 files={"file": ("text.txt", b"not in the snapshot", "text/plain")})
    assert uploaded.status_code == 200
    mixed = "  exact **mixed** e\u0301 @worker 漢字😀\n"
    await post(client, f"/{parent}/send", body_markdown=mixed,
               attachments=[dict(attachment_id=uploaded.json()["attachment_id"])])
    with patch.object(org.db, "_attachments_for_messages", side_effect=AssertionError("hydration")):
        third = new_key(owner.scope)
        check(org, third, store.start(store.review(), third, QUESTION, PAIR),
              expected + [(19, "founder", LATE), (20, "founder", mixed)])
    with pytest.raises(Conflict):
        store.start(store.review(), key, QUESTION, PAIR)


async def test_authority(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review, key = store.review(), new_key(owner.scope)
    good = owner.live
    for text, who in [("  ", PAIR), ("private-canary", PAIR), (QUESTION, ()), (QUESTION, ("worker",)),
                      (QUESTION, ("other", "other")), (QUESTION, ("missing",))]:
        with pytest.raises(Unavailable):
            store.start(review, key, text, who)
    assert not query(org, "SELECT * FROM st_event")
    for altered in (replace(review, digest="0" * 64),
                    replace(review, projection=replace(review.projection, rows=()))):
        with pytest.raises(Unavailable):
            store.start(altered, key, QUESTION, PAIR)
    other = await compose(client)
    result = store.start(review, key, QUESTION, PAIR)
    check(org, key, result, [(1, "founder", "first")])
    owner.live = replace(good, scope=replace(owner.scope, parent=other), rights=rights(other))
    with pytest.raises(Unavailable):
        store.start(store.review(), key, QUESTION, PAIR)
    with pytest.raises(Unavailable):
        store.reconcile(owner.live.scope, key)
    owner.live = good
    for text, who in [(QUESTION.strip(), PAIR), (QUESTION, PAIR[::-1])]:
        with pytest.raises(Conflict):
            store.start(review, key, text, who)
    for text, who in [(" ", PAIR), (QUESTION, ()), (QUESTION, ("worker",)),
                      (QUESTION, ("other", "other")), (QUESTION, ("missing",))]:
        denied(store.start, review, key, text, who)
    denied(store.start, replace(review, replies="invalid"), key, QUESTION, PAIR)
    denied(store.start, review, key, "private-canary", PAIR)
    assert store.lookup(owner.scope, key) == result
    owner.live = replace(good, rights=replace(good.rights, common=("other",)))
    narrowed = store.review()
    with pytest.raises(Unavailable):
        store.start(narrowed, new_key(owner.scope), QUESTION, PAIR)
    denied(store.lookup, owner.scope, key)
    denied(store.reconcile, owner.scope, key)
    allowed = new_key(owner.scope)
    subset = store.start(narrowed, allowed, QUESTION, ("other",))
    assert query(org, "SELECT agent FROM st_role WHERE intent=? ORDER BY ordinal",
                 digest(allowed)) == [("worker",), ("other",)]
    assert store.lookup(owner.scope, allowed) == subset
    for bad in [replace(good, scope=replace(owner.scope, **{k: "wrong"}))
                for k in ("org", "parent", "target", "viewer")] + [
        replace(good, expires=0), replace(good, expires=float("inf")), replace(good, expires=float("nan")),
        replace(good, attempts=0), replace(good, attempts=129),
        replace(good, policy="new"), replace(good, allowed=False),
        replace(good, rights=replace(good.rights, common=("other",))),
        replace(good, rights=replace(good.rights, lead="different")),
    ]:
        owner.live = bad
        with pytest.raises(Unavailable):
            store.start(review, key, QUESTION, PAIR)
        for op in (store.lookup, store.reconcile):
            with pytest.raises(Unavailable):
                op(owner.scope, key)
    owner.live = replace(good, rights=replace(good.rights, generation=3))
    with pytest.raises(Unavailable):
        store.start(review, key, QUESTION, PAIR)
    assert store.reconcile(owner.scope, key) == result
    assert query(org, "SELECT kind FROM st_event WHERE intent=?", digest(key)) == [("started",)]
    assert query(org, "SELECT kind FROM st_event") == [("started",)] * 2
    # With a valid scope even an existence conflict waits for content clearance.
    restored, other_key = store.review(), new_key(owner.scope)
    store.start(restored, other_key, QUESTION, PAIR)
    with pytest.raises(Conflict):
        store.start(restored, other_key, "new question", PAIR)
    await post(client, f"/{owner.scope.parent}/send", body_markdown="only-in-long-prefix")
    long_key = new_key(owner.scope)
    long_result = store.start(store.review(), long_key, QUESTION, PAIR)
    with pytest.raises(Conflict):
        store.start(restored, long_key, QUESTION, PAIR)
    store_for(org.root).mutate("create", "BLOCK_PREFIX", "only-in-long-prefix", str(uuid4()))
    # The blocked row exists only in the longer winner. It cannot
    # manufacture a pre-existing winner on a clean short submission.
    pending, closed = new_key(owner.scope), new_key(owner.scope)
    before = original(org)
    assert store.lookup(owner.scope, pending) == Receipt("unknown")
    assert store.reconcile(owner.scope, closed) == Receipt("closed")
    short_result = store.start(restored, pending, QUESTION, PAIR)
    check(org, pending, short_result, [(1, "founder", "first")])
    assert store.lookup(owner.scope, pending) == short_result
    frozen = decisions(org)
    denied(store.review)
    denied(store.lookup, owner.scope, long_key)
    denied(store.reconcile, owner.scope, long_key)
    denied(store.start, restored, long_key, QUESTION, PAIR)
    assert store.lookup(owner.scope, key) == result
    assert decisions(org) == frozen and original(org) == before
    store_for(org.root).mutate("delete", "BLOCK_PREFIX", None, str(uuid4()))
    assert store.lookup(owner.scope, long_key) == long_result
    store_for(org.root).mutate("create", "SUPPLIED_ONLY", "new question", str(uuid4()))
    missing = new_key(owner.scope)
    for k, answer in ((other_key, store.lookup(owner.scope, other_key)), (closed, Receipt("closed")),
                      (missing, Receipt("unknown"))):
        denied(store.start, restored, k, "new question", PAIR)
        assert store.lookup(owner.scope, k) == answer
        assert decisions(org) == frozen and original(org) == before
    assert store.lookup(owner.scope, other_key).status == "started"
    assert store.reconcile(owner.scope, missing) == Receipt("closed")
    assert store.reconcile(owner.scope, pending) == short_result
    store_for(org.root).mutate("delete", "SUPPLIED_ONLY", None, str(uuid4()))
    store_for(org.root).mutate("create", "BLOCK_PRIOR", "Q?", str(uuid4()))
    with pytest.raises(Unavailable):
        store.start(restored, other_key, "new question", PAIR)
    with pytest.raises(Unavailable):
        store.lookup(owner.scope, key)


def reopen(org: Any, db: Database) -> Any:
    return SimpleNamespace(db=db, root=org.root, slug=org.slug)


def grow(org: Any, parent: str, axis: str, offset: int) -> None:
    """Independent inputs. Change only one budget, measured on committed rows."""
    with closing(sqlite3.connect(org.db.path)) as c:
        bodies = []
        if axis == "positions":
            bodies = ["界"] * (4095 + offset)
        elif axis in ("text", "row"):
            remaining = (1048576 - 5 if axis == "text" else 98304) + offset
            while remaining:
                n = min(96000, remaining) if axis == "text" else remaining
                bodies.append("x" * (n - 4) + "😀")
                remaining -= n
        elif axis == "total":
            bodies = ["字"] * 65
        for seq, body in enumerate(bodies, 2):
            c.execute("""INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
                VALUES(?,?,'founder','message',?,'2026-01-01')""", (parent, seq, body))
            c.execute("""INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                VALUES(?,'founder','thread_message_sent',?,'2026-01-01')""",
                      (parent, compact(dict(seq=seq, kind="message")).decode()))
        if axis == "count":
            count, = c.execute("SELECT count(*) FROM audit_log WHERE task_id=?", (parent,)).fetchone()
            c.executemany("""INSERT INTO audit_log(task_id,agent,action,timestamp)
                VALUES(?,'founder','unrelated','2026-01-01')""", [(parent,)] * (16384 + offset - count))
        if axis in ("single", "total"):
            events = c.execute("""SELECT id,length(CAST(payload AS BLOB)) FROM audit_log
                WHERE task_id=? AND action IN ('thread_message_sent','thread_started','thread_renamed')
                ORDER BY id""", (parent,)).fetchall()
            remaining = (65536 + offset - events[-1][1] if axis == "single"
                         else 4194304 + offset - sum(n for _, n in events))
            for event, size in reversed(events):
                pad = min(remaining, 64000 - size) if axis == "total" else remaining
                c.execute("UPDATE audit_log SET payload=payload||? WHERE id=?", (" " * pad, event))
                remaining -= pad
                if not remaining:
                    break
            assert not remaining
        c.commit()
    messages = query(org, """SELECT seq,length(CAST(body_markdown AS BLOB)) FROM thread_messages
        WHERE thread_id=? ORDER BY seq""", parent)
    assert messages == list(enumerate([5, *(len(t.encode()) for t in bodies)], 1))
    audits = query(org, """SELECT action,payload,length(CAST(payload AS BLOB))
        FROM audit_log WHERE task_id=? ORDER BY id""", parent)
    lengths = [n for action, raw, n in audits if action in ("thread_message_sent", "thread_started", "thread_renamed")]
    assert lengths == [len(raw.encode()) for action, raw, _ in audits
                       if action in ("thread_message_sent", "thread_started", "thread_renamed")]
    sizes = [n for _, n in messages]
    for name, actual, limit in (("positions", len(messages), 4096), ("text", sum(sizes), 1048576),
                                ("row", max(sizes), 98304), ("count", len(audits), 16384),
                                ("single", max(lengths), 65536), ("total", sum(lengths), 4194304)):
        assert (actual == limit + offset if axis == name else actual < limit)


@pytest.mark.parametrize("growth", ["none", "peers", "text", "positions"])
@pytest.mark.parametrize("first,second", [("start", "start"), ("close", "start"), ("start", "close"),
                                          ("left", "right"), ("right", "left")])
async def test_writers(venue: Any, first: str, second: str, growth: str) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    distinct = first in ("left", "right")
    keys = group(owner.scope, "a", 34 if growth == "peers" else 2)
    key, other_key = keys[16:18] if growth == "peers" else keys
    peers = [k for k in keys if k not in (key, other_key)]
    if first == "right":
        key, other_key = other_key, key
    if not distinct:
        other_key = key
    review = store.review()
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    assert query(org, "SELECT * FROM st_receipt") == []
    for peer in peers:
        assert store.reconcile(owner.scope, peer) == Receipt("closed")
    if growth in ("text", "positions"):
        grow(org, parent, growth, 1)
        denied(store.review)
    before = original(org)
    ready, admitted = Barrier(2), Event()
    writers, timeline, visible = [], [], []
    connect = sqlite3.connect

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if sql == "BEGIN IMMEDIATE":
                timeline.append(("begin", self.connection))
            result = super().execute(sql, parameters)
            if sql == "BEGIN IMMEDIATE":
                writers.append(self.connection)
                timeline.append(("acquired", self.connection))
                if len(writers) == 1:
                    admitted.set()
                    sleep(0.08)  # bounded storage latency, no wait on another owner
                else:
                    with closing(self.connection.execute("""SELECT r.status,o.successor FROM st_receipt r
                            JOIN st_occupancy o ON r.intent=o.source WHERE r.intent=?""", (digest(key),))) as rows:
                        visible.extend(rows.fetchall())
            return result

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

        def commit(self) -> None:
            timeline.append(("committing", self))
            super().commit()
            assert not self.in_transaction
            timeline.append(("committed", self))
            if self is writers[0]:
                raise sqlite3.OperationalError("lost return")

    def run(candidate: IntentStore, action: str, late: bool) -> Receipt:
        ready.wait(3)
        if late:
            assert admitted.wait(3)
        k = other_key if late else key
        if action == "close":
            return candidate.reconcile(owner.scope, k)
        return candidate.start(review, k, QUESTION, PAIR)

    with closing(Database(org.db.path)) as other, ThreadPoolExecutor(2) as pool:
        assert other._lock is not org.db._lock
        tab = IntentStore(reopen(org, other), owner.scratch, Lock(), lambda: owner.live)
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            a = pool.submit(run, store, first, False)
            b = pool.submit(run, tab, second, True)
            with pytest.raises(Lost):
                a.result(5)
            second_answer = b.result(5)
        one, two = writers
        assert one is not two
        assert timeline[:4] == [("begin", one), ("acquired", one), ("begin", two), ("committing", one)]
        for handle in writers:
            assert [event for event, c in timeline if c is handle] == ["begin", "acquired", "committing", "committed"]
        status = "closed" if first == "close" else "started"
        assert visible == [(status, min((digest(p) for p in peers if digest(p) > digest(key)), default=""))]
        rows = [(1, "founder", "first")]
        winner = unit(owner, key, status, rows if status == "started" else [])
        assert tab.reconcile(owner.scope, key) == winner
        if distinct:
            assert second_answer == unit(owner, other_key, "started", rows)
            assert winner.child != second_answer.child
        else:
            assert second_answer == winner
    chosen = [*peers, *{key, other_key}]
    frozen = decisions(org)
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            again = owner.open(reopen(org, db))
            again.initialize()
            for k, result in ((key, winner), (other_key, second_answer)):
                assert again.lookup(owner.scope, k) == again.start(review, k, QUESTION, PAIR) == result
                assert again.reconcile(owner.scope, k) == result
        if first != "close":
            check(org, key, winner, rows)
        else:
            assert winner == Receipt("closed")
            for table in ("st_child", "st_role", "st_budget", "st_text"):
                assert not query(org, "SELECT * FROM " + table)
        assert query(org, "SELECT kind FROM st_event ORDER BY kind") == sorted(
            [("closed",)] * len(peers) + [(status,)] * (1 + distinct))
        assert query(org, "SELECT owed FROM st_budget") == [("other",)] * ((first != "close") + distinct)
        assert original(org) == before and decisions(org) == frozen
        links(org, chosen)
    for _ in range(2):
        deliberate = new_key(owner.scope)
        result = store.start(review, deliberate, QUESTION, PAIR)
        check(org, deliberate, result, rows)
    dropped = new_key(owner.scope)
    assert store.lookup(owner.scope, dropped) == Receipt("unknown")
    assert store.reconcile(owner.scope, dropped) == Receipt("closed")
    assert store.start(review, dropped, QUESTION, PAIR) == Receipt("closed")
    assert query(org, "SELECT count(*) FROM st_receipt") == [(len(chosen) + 3,)]
    assert query(org, "SELECT count(DISTINCT child) FROM st_child") == [(2 + (first != "close") + distinct,)]
    assert original(org) == before


def original(org: Any) -> tuple:
    # Compare all ordinary tables, including empty retry/chain relations.
    schema = query(org, "SELECT * FROM sqlite_schema WHERE name NOT GLOB 'st_*' ORDER BY name")
    with closing(sqlite3.connect(org.db.path)) as conn:
        tables = [(table, sorted(conn.execute(f'SELECT * FROM "{table}"'), key=repr))
                  for kind, table, *_ in schema if kind == "table"]
    transcripts = [(p.relative_to(org.root), p.read_bytes()) for p in sorted((org.root / "threads").rglob("*.md"))]
    return tuple(schema), tables, transcripts, getattr(getattr(org, "thread_queue", None), "size", None)


async def test_layout_and_history(venue: Any) -> None:
    org, client = venue
    parent, expected = await seed(org, client, 12)
    linked = await compose(client)
    archived = await compose(client)
    db = org.db
    db.execute("UPDATE threads SET status='archived', archived_at='2026-01-01' WHERE id=?", (archived,))
    db.execute("""INSERT INTO thread_guests(guest_id,thread_id,app_id,label_ordinal,state,read_from_seq,
        created_by,created_at,expires_at) VALUES('old',?,'codex_desktop',1,'ended',9,'founder','a','b')""",
               (archived,))
    db.execute("""UPDATE tasks SET active_chain='{"legs":[]}',revision_count=2
                  WHERE id='TASK-003'""")
    db.execute("""INSERT INTO session_token_usage(task_id,agent,session_id,executor,input_tokens,created_at)
                  VALUES('TASK-003','worker','old','synthetic',42,'2026-01-01')""")
    db.execute("""INSERT INTO task_thread_links(root_task_id,selected_task_id,thread_id,linked_by,
        linked_at,question_message_id,question_seq,audience_json,card_json,request_key,request_digest,
        preview_digest,state) SELECT 'TASK-003','TASK-003',thread_id,'founder','2026-01-01',id,
        seq,'{}','{}','key','digest','preview','pending' FROM thread_messages WHERE thread_id=? AND seq=1""",
               (linked,))
    db.insert_audit_log_uncommitted(task_id="chain:synthetic", agent="worker", action="unrelated", payload={})
    db.commit()
    assert query(org, "SELECT thread_id FROM task_thread_links") == [(linked,)]
    before = original(org)
    owner = Owner(org, parent)
    with pytest.raises(Unavailable):
        owner.open().lookup(owner.scope, new_key(owner.scope))
    assert original(org) == before and not query(org, "SELECT name FROM sqlite_schema WHERE name GLOB 'st_*'")
    with pytest.raises(Unavailable):
        IntentStore(org, replace(owner.scratch, fresh=False), owner.gate, lambda: owner.live).initialize()
    assert original(org) == before
    denied(IntentStore(org, replace(owner.scratch, schema_version=-1), owner.gate, lambda: owner.live).initialize)
    store = owner.install()
    store.initialize()
    review, key = store.review(), new_key(owner.scope)
    result = store.start(review, key, QUESTION, PAIR)
    check(org, key, result, expected)
    assert original(org) == before
    # Hold every other fact constant while independently excluding each parent.
    for target in (linked, archived):
        proof = replace(owner.live, scope=replace(owner.scope, parent=target), rights=rights(target))
        denied(IntentStore(org, owner.scratch, owner.gate, lambda: proof).review)
    guest = replace(owner.live, scope=replace(owner.scope, parent=archived), rights=rights(archived))
    with pytest.raises(Unavailable):
        IntentStore(org, owner.scratch, owner.gate, lambda: guest).review()
    for damage in ("UPDATE st_occupancy SET digest=printf('%064d', 0)",
                   "DELETE FROM st_event", "DELETE FROM st_receipt", "DELETE FROM st_text WHERE seq=1",
                   "UPDATE st_budget SET openings=1", "UPDATE st_child SET question='changed'",
                   "UPDATE st_role SET agent='unknown' WHERE ordinal=1",
                   "UPDATE thread_invocations SET consumed_at='bad' WHERE reply_message_seq=2",
                   "UPDATE thread_invocations SET reply_message_seq=NULL WHERE reply_message_seq=2",
                   "UPDATE thread_participants SET added_at='changed'",
                   "UPDATE thread_messages SET body_markdown=CAST(X'FF' AS TEXT) WHERE seq=2"):
        # Each fault uses its own committed scratch copy and real SQLite reopen.
        with TemporaryDirectory() as folder:
            path = Path(folder) / "happyranch.db"
            with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(path)) as dst:
                src.backup(dst)
            with closing(Database(path)) as copy:
                source = SimpleNamespace(db=copy, root=path.parent, slug=org.slug)
                store_for(path.parent)
                altered = IntentStore(source, replace(owner.scratch, path=path), Lock(), lambda: owner.live)
                assert altered.lookup(owner.scope, key) == result
                with closing(sqlite3.connect(path)) as damaged_db:
                    assert damaged_db.execute(damage).rowcount > 0
                    damaged_db.commit()
                with pytest.raises(Unavailable):
                    altered.lookup(owner.scope, key)
                assert not copy.in_transaction
    assert original(org) == before
    for damage in ("DROP TABLE st_step; DROP TABLE st_final; DROP TABLE st_progress",
                   "DROP TABLE st_step; DROP TABLE st_final; DROP TABLE st_progress;"
                   "DROP TABLE st_text; DROP TABLE st_role; DROP TABLE st_budget; DROP TABLE st_child;"
                   "DROP TABLE st_event; DROP TABLE st_receipt; DROP TABLE st_occupancy; DROP TABLE st_version",
                   "DROP TABLE st_occupancy; CREATE TABLE st_occupancy(prefix TEXT PRIMARY KEY,digest TEXT)",
                   "DROP INDEX st_distinct",
                   "DROP INDEX st_distinct; CREATE UNIQUE INDEX st_distinct ON st_role(agent,intent)",
                   "CREATE TRIGGER corrupt AFTER INSERT ON st_receipt BEGIN SELECT 1; END",
                   "DROP TABLE st_text", "DROP TABLE st_text; CREATE TABLE st_text(intent TEXT PRIMARY KEY)",
                   "DELETE FROM st_occupancy WHERE source='a'",
                   "DELETE FROM st_version", "DROP TABLE st_version; CREATE TABLE st_version(version INTEGER, target, org); INSERT INTO st_version VALUES(2,'local','alpha')"):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "happyranch.db"
            with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(path)) as dst:
                src.backup(dst)
            with closing(Database(path)) as copy:
                source = SimpleNamespace(db=copy, root=path.parent, slug=org.slug)
                altered = IntentStore(source, replace(owner.scratch, path=path), Lock(), lambda: owner.live)
                altered.initialize()
                with closing(sqlite3.connect(path)) as damaged_db:
                    damaged_db.executescript(damage)
                damaged = query(source, "SELECT * FROM sqlite_schema")
                with pytest.raises(Unavailable):
                    altered.initialize()
                assert query(source, "SELECT * FROM sqlite_schema") == damaged
                for _ in range(2):
                    with closing(Database(path)) as boot:
                        tab = IntentStore(reopen(source, boot), altered.scratch, Lock(), lambda: owner.live)
                        denied(tab.initialize)
                        denied(tab.lookup, owner.scope, key)
                        assert query(source, "SELECT * FROM sqlite_schema") == damaged
    assert original(org) == before
    frozen = decisions(org)
    await post(client, f"/{parent}/send", body_markdown="ordinary append")
    assert decisions(org) == frozen and store.lookup(owner.scope, key) == result
    db.execute("UPDATE threads SET archived_at='2026-01-01', status='archived' WHERE id=?", (parent,))
    db.commit()
    for op, args in ((store.review, ()), (store.lookup, (owner.scope, key)),
                     (store.reconcile, (owner.scope, key)), (store.start, (review, key, QUESTION, PAIR))):
        denied(op, *args)
        assert decisions(org) == frozen
    db.execute("UPDATE threads SET archived_at=NULL, status='open' WHERE id=?", (parent,))
    db.commit()
    assert store.start(review, key, QUESTION, PAIR) == result
    # A current open parent with a guest is still ineligible, even if its
    # transcript and review bytes agree.
    db.execute("""INSERT INTO thread_guests(guest_id,thread_id,app_id,label_ordinal,state,read_from_seq,
        created_by,created_at,expires_at) VALUES('new',?,'codex_desktop',1,'joined',19,'founder','a','b')""",
               (parent,))
    db.commit()
    with pytest.raises(Unavailable):
        store.lookup(owner.scope, key)
    db.execute("UPDATE thread_guests SET state='ended' WHERE thread_id=?", (parent,))
    db.commit()
    denied(store.review)
    denied(store.start, review, key, QUESTION, PAIR)
    denied(store.reconcile, owner.scope, key)
    denied(store.lookup, owner.scope, key)
    assert decisions(org) == frozen
    assert query(org, "SELECT count(*) FROM st_event") == [(1,)]


async def test_faults(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    db = org.db
    connect = sqlite3.connect
    busy = tuple(db.execute("PRAGMA busy_timeout").fetchone())
    cursors: list[sqlite3.Cursor] = []
    handles: list[sqlite3.Connection] = []
    observed = []

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if fault == "duplicate" and sql.startswith("INSERT INTO st_receipt"):
                super().execute(sql, parameters)
                try:
                    super().execute(sql, parameters)
                except sqlite3.IntegrityError as exc:
                    observed.append(exc.sqlite_errorname)
                    raise
            if fault == "miss" and sql.startswith("UPDATE st_occupancy"):
                parameters = (*parameters[:-1], "wrong")
            result = super().execute(sql, parameters)
            if sql.startswith("UPDATE st_occupancy"):
                observed.append(("changed", self.rowcount))
            if sql.startswith(fault):
                raise ValueError("synthetic")
            return result

        def executemany(self, sql: str, parameters: Any) -> Any:
            if (fault == "partial" and sql.startswith("INSERT INTO st_role")) or (
                    fault == "partial_text" and sql.startswith("INSERT INTO st_text")):
                super().execute(sql, next(parameters))
                observed.append(("partial", self.rowcount))
                raise ValueError()
            result = super().executemany(sql, parameters)
            if sql.startswith(fault):
                raise ValueError("synthetic")
            return result

        def close(self) -> None:
            assert db._lock._is_owned()
            observed.append(("close", self))
            super().close()
            if fault == "cursor":
                raise sqlite3.OperationalError()

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            cursor = super().cursor(Cursor)
            cursors.append(cursor)
            return cursor

        def rollback(self) -> None:
            if fault == "rollback":
                observed.append("rollback failed")
                raise sqlite3.OperationalError()
            super().rollback()

        def commit(self) -> None:
            if fault in ("before", "rollback"):
                raise sqlite3.OperationalError()
            super().commit()
            if fault == "expire":
                owner.live = replace(owner.live, expires=0)
            if fault == "after":
                raise sqlite3.OperationalError()

        def close(self) -> None:
            super().close()
            if fault == "dispose":
                raise sqlite3.OperationalError()

        def set_progress_handler(self, handler: Any, count: int) -> None:
            if handler is None:
                observed.append("restore")
                if fault == "hook":
                    raise RuntimeError()
            if handler is not None and fault == "budget":
                def interrupt() -> int:
                    observed.append("interrupted")
                    return 1
                handler, count = interrupt, 1
            super().set_progress_handler(handler, count)

    def factory(*args: Any, **kw: Any) -> Any:
        c = connect(*args, **kw, factory=Connection)
        handles.append(c)
        if fault in ("factory", "fetch"):
            visited = 0

            def broken(cursor: sqlite3.Cursor, row: tuple) -> tuple:
                nonlocal visited
                if len(row) != 4:
                    return row
                visited += 1
                if visited == (2 if fault == "fetch" else 1):
                    assert db._lock._is_owned()
                    observed.append(("failure", cursor))
                    raise ValueError("synthetic")
                return row
            c.row_factory = broken
        return c

    before = original(org)
    for fault in ("CREATE TABLE st_version", "CREATE TABLE st_occupancy", "CREATE TABLE st_receipt",
                  "CREATE TABLE st_child", "CREATE UNIQUE INDEX st_identity", "CREATE TABLE st_role",
                  "CREATE UNIQUE INDEX st_distinct", "CREATE TABLE st_text", "CREATE TABLE st_budget",
                  "CREATE TABLE st_event", "CREATE TABLE st_progress", "CREATE TABLE st_step",
                  "CREATE TABLE st_final", "INSERT INTO st_version", "INSERT INTO st_occupancy", "before"):
        with patch.object(sqlite3, "connect", factory), pytest.raises(Unavailable):
            owner.open().initialize()
        assert not query(org, "SELECT name FROM sqlite_schema WHERE name GLOB 'st_*'")
        assert query(org, "PRAGMA schema_version") == [(owner.scratch.schema_version,)]
        assert original(org) == before
    # A lost installation acknowledgment must not invite reseeding.
    fault = "after"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        owner.open().initialize()
    assert query(org, "SELECT * FROM st_version") == [(1, "local", "alpha")]
    links(org, [])
    installed = decisions(org)
    catalog = query(org, "SELECT * FROM sqlite_schema ORDER BY name")
    owner.scratch = replace(owner.scratch, fresh=False)
    store = owner.open()
    for _ in range(2):
        with closing(Database(org.db.path)) as boot:
            owner.open(reopen(org, boot)).initialize()
            assert decisions(org) == installed and original(org) == before
            assert query(org, "SELECT * FROM sqlite_schema ORDER BY name") == catalog
    review, key = store.review(), new_key(owner.scope)

    def send() -> Receipt:
        return store.start(review, key, QUESTION, PAIR)

    traces, metered = [], []
    with db.observe_trace(lambda statement: traces.append(statement.split()[0])) as trace:
        limit = db._conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
        db._conn.set_progress_handler(lambda: metered.append(1) or 0, 1)
        try:
            assert store.lookup(owner.scope, key) == Receipt("unknown")
            assert not metered and not traces
            assert db._conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == limit
            assert tuple(db.execute("SELECT 1").fetchone()) == (1,)
            assert metered and traces == ["SELECT"] and not trace.failed
        finally:
            db._conn.set_progress_handler(None, 0)
    empty_ranges = query(org, "SELECT * FROM st_occupancy ORDER BY source")
    faults = ("factory", "fetch", "partial_text", "budget", "cursor", "before", "miss", "duplicate", "partial", "UPDATE st_occupancy",
              *("INSERT INTO st_" + table for table in ("receipt", "role", "text", "child", "event", "budget", "progress",
                                                        "occupancy")))
    for action, fault in ([(send, f) for f in faults] + [
            (lambda: store.reconcile(owner.scope, key), f)
            for f in ("before", "miss", "duplicate", "UPDATE st_occupancy", "INSERT INTO st_occupancy",
                      "INSERT INTO st_receipt", "INSERT INTO st_event")]):
        observed.clear()
        with patch.object(sqlite3, "connect", factory), pytest.raises(Unavailable) as error:
            action()
        if fault in ("miss", "UPDATE st_occupancy"):
            assert ("changed", int(fault != "miss")) in observed
        if fault == "duplicate":
            assert "SQLITE_CONSTRAINT_PRIMARYKEY" in observed
        if fault in ("partial", "partial_text"):
            assert ("partial", 1) in observed
        if fault in ("factory", "fetch"):
            failed, = [entry[1] for entry in observed if entry[0] == "failure"]
            assert observed.index(("failure", failed)) < observed.index(("close", failed)) < observed.index("restore")
        assert str(error.value) == "history_unavailable" and observed[-1] == "restore"
        assert any(entry[0] == "close" for entry in observed) and not db.in_transaction
        assert tuple(db.execute("PRAGMA busy_timeout").fetchone()) == busy
        if fault == "budget":
            assert "interrupted" in observed
        with pytest.raises(sqlite3.ProgrammingError):
            handles[-1].cursor()
        for table in ("receipt", "role", "text", "child", "event", "budget"):
            assert query(org, "SELECT * FROM st_" + table) == []
        assert query(org, "SELECT * FROM st_occupancy ORDER BY source") == empty_ranges
        with closing(connect(db.path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            marker = str(uuid4())
            writer.execute("""INSERT INTO audit_log(task_id,action,agent,timestamp)
                VALUES(?,'unrelated','founder','2026-01-01')""", (marker,))
            writer.commit()
        assert query(org, "SELECT action FROM audit_log WHERE task_id=?", marker) == [("unrelated",)]

    fault = "rollback"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        send()
    assert "rollback failed" in observed
    with pytest.raises(sqlite3.ProgrammingError):
        handles[-1].cursor()
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    with ThreadPoolExecutor(1) as pool:
        with db._lock:
            with pytest.raises(Unavailable):
                pool.submit(send).result(3)
    assert not query(org, "SELECT * FROM st_receipt")
    with closing(connect(db.path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(Unavailable):
            send()
        writer.rollback()
    db.execute("BEGIN")
    try:
        db.execute("UPDATE threads SET subject='borrowed' WHERE id=?", (owner.scope.parent,))
        with pytest.raises(Unavailable):
            send()
        assert db.in_transaction
        assert db.execute("SELECT subject FROM threads WHERE id=?", (owner.scope.parent,)).fetchone()[0] == "borrowed"
        assert query(org, "SELECT subject FROM threads WHERE id=?", owner.scope.parent) == [("private",)]
    finally:
        db.rollback()
    await post(client, f"/{owner.scope.parent}/send", body_markdown=LATE)
    fault = "after"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        send()
    assert query(org, "SELECT owed FROM st_budget") == [("other",)]
    check(org, key, send(), [(1, "founder", "first")])
    lost = new_key(owner.scope)
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        store.reconcile(owner.scope, lost)
    assert store.lookup(owner.scope, lost) == Receipt("closed")
    for fault in ("dispose", "expire"):
        extra = new_key(owner.scope)
        saved = owner.live
        with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
            store.start(review, extra, QUESTION, PAIR)
        owner.live = saved
        check(org, extra, store.reconcile(owner.scope, extra), [(1, "founder", "first")])
    release_key = new_key(owner.scope)
    with patch.object(store, "gate", wraps=owner.gate) as gate:
        def release() -> None:
            owner.gate.release()
            raise RuntimeError()
        gate.release.side_effect = release
        with pytest.raises(Lost):
            store.reconcile(owner.scope, release_key)
    assert unit(owner, release_key, "closed", []) == store.lookup(owner.scope, release_key)
    fault = "hook"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        send()
    with pytest.raises(sqlite3.ProgrammingError):
        handles[-1].cursor()
    assert store.lookup(owner.scope, key) == send()
    assert query(org, "SELECT kind FROM st_event ORDER BY kind") == [("closed",)] * 2 + [("started",)] * 3
    for close_first in (True, False):
        delayed = new_key(owner.scope)
        fault = "before"
        with patch.object(sqlite3, "connect", factory):
            if close_first:
                denied(store.reconcile, owner.scope, delayed)
            else:
                denied(store.start, review, delayed, QUESTION, PAIR)
        assert store.lookup(owner.scope, delayed) == Receipt("unknown")
        if close_first:
            check(org, delayed, store.start(review, delayed, QUESTION, PAIR), [(1, "founder", "first")])
        else:
            assert store.reconcile(owner.scope, delayed) == store.start(review, delayed, QUESTION, PAIR) == Receipt("closed")
    assert query(org, "SELECT kind FROM st_event ORDER BY kind") == [("closed",)] * 3 + [("started",)] * 4


async def test_gate(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review, key = store.review(), new_key(owner.scope)
    ready = Barrier(2)

    def attempt() -> Receipt:
        ready.wait(3)
        return store.start(review, key, QUESTION, PAIR)

    with ThreadPoolExecutor(1) as pool:
        with owner.gate:
            pending = pool.submit(attempt)
            ready.wait(3)
            owner.live = replace(owner.live, allowed=False)
        with pytest.raises(Unavailable):
            pending.result(3)
    owner.live = replace(owner.live, allowed=True, rights=replace(owner.live.rights, generation=3))
    with pytest.raises(Unavailable):
        store.start(review, key, QUESTION, PAIR)
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    review = store.review()
    # A later revocation can acquire the gate only after release.
    acquired = Event()

    def retire() -> None:
        with owner.gate:
            owner.live = replace(owner.live, allowed=False)
            acquired.set()

    with ThreadPoolExecutor(1) as pool:
        current = owner.open()
        pending = []

        def read() -> Any:
            if not pending:
                pending.append(pool.submit(retire))
            assert not acquired.is_set()
            return owner.live

        current.current = read
        result = current.start(review, key, QUESTION, PAIR)
        pending[0].result(3)
    assert acquired.is_set()
    check(org, key, result, [(1, "founder", "first")])
    with pytest.raises(Unavailable):
        store.lookup(owner.scope, key)
    owner.live = review.proof
    # Commit a changed stamp after the caller reaches BEGIN. The review
    # was valid before the wait and cannot be admitted from that snapshot.
    delayed = new_key(owner.scope)
    entered = Event()
    connect = sqlite3.connect

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if sql == "BEGIN IMMEDIATE":
                entered.set()
            return super().execute(sql, parameters)

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

    with closing(connect(org.db.path)) as writer, ThreadPoolExecutor(1) as pool:
        statement = "UPDATE thread_participants SET added_at=? WHERE thread_id=?"
        ((stamp,),) = query(org, "SELECT added_at FROM thread_participants WHERE thread_id=?", owner.scope.parent)
        assert writer.execute(statement, ("2025-02-01", owner.scope.parent)).rowcount == 1
        frozen = decisions(org)
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            action = pool.submit(store.start, review, delayed, QUESTION, PAIR)
            assert entered.wait(2)
            writer.commit()
            with pytest.raises(Unavailable):
                action.result(3)
        assert decisions(org) == frozen and store.review().projection.members == (("worker", "2025-02-01"),)
        writer.execute(statement, (stamp, owner.scope.parent))
        writer.commit()
    assert store.lookup(owner.scope, delayed) == Receipt("unknown") and store.review() == review
    # Advance only the owner clock after the real database lock acquisition.
    acquired_db = []
    now = monotonic()

    def clock() -> float:
        if org.db._lock._is_owned():
            acquired_db.append(True)
            return owner.live.expires
        return now

    with patch("runtime.infrastructure.subthread_intent.monotonic", clock):
        denied(store.reconcile, owner.scope, key)
    assert acquired_db and store.lookup(owner.scope, key) == result
    pending_key = new_key(owner.scope)
    frozen = decisions(org)
    with patch("runtime.infrastructure.subthread_intent.time", return_value=owner.live.deadline):
        denied(store.start, review, pending_key, QUESTION, PAIR)
        assert decisions(org) == frozen
        assert store.lookup(owner.scope, pending_key) == Receipt("unknown")
        assert store.reconcile(owner.scope, pending_key) == Receipt("closed")
        assert store.start(review, pending_key, QUESTION, PAIR) == Receipt("closed")
        assert store.start(review, key, QUESTION, PAIR) == store.reconcile(owner.scope, key) == result
    with patch("runtime.infrastructure.subthread_intent.time", return_value=owner.live.deadline + 1):
        denied(store.start, review, new_key(owner.scope), QUESTION, PAIR)
        assert store.lookup(owner.scope, key) == result
    # Each second read happens after the writer returns. Even a conflict
    # must be withheld. Independently recover any committed decision.
    live = owner.live
    before = original(org)
    for changed in (replace(live, allowed=False), replace(live, expires=0),
                    replace(live, scope=replace(owner.scope, parent="different")),
                    replace(live, policy="changed"),
                    replace(live, rights=replace(live.rights, generation=5))):
        fresh = new_key(owner.scope)
        frozen = decisions(org)
        for call, args in ((store.lookup, (owner.scope, fresh)), (store.lookup, (owner.scope, key)),
                           (store.reconcile, (owner.scope, pending_key)),
                           (store.start, (review, key, "changed", PAIR))):
            with patch.object(store, "current", side_effect=[live, changed]) as current:
                denied(call, *args)
                assert current.call_count == 2
            assert decisions(org) == frozen and original(org) == before
        with patch.object(store, "current", side_effect=[live, changed]) as current, pytest.raises(Lost):
            store.start(review, fresh, QUESTION, PAIR)
        assert current.call_count == 2
        (identity,), = query(org, "SELECT child FROM st_child WHERE intent=?", digest(fresh))
        recovered = Receipt("started", identity)
        check(org, fresh, recovered, [(1, "founder", "first")])
        frozen = decisions(org)
        for _ in range(2):
            with closing(Database(org.db.path)) as db:
                tab = owner.open(reopen(org, db))
                tab.initialize()
                assert tab.reconcile(owner.scope, fresh) == tab.start(review, fresh, QUESTION, PAIR) == recovered
                assert decisions(org) == frozen and original(org) == before
    with pytest.raises(Conflict):
        store.start(review, key, "changed", PAIR)


async def test_bounds(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    db = org.db
    expected = [(1, "founder", "first")]

    def append(text: str) -> None:
        n = len(expected) + 1
        db.execute("""INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
            VALUES(?,?,'founder','message',?,'2026-01-01')""", (parent, n, text))
        db.insert_audit_log_uncommitted(task_id=parent, agent="founder", action="thread_message_sent",
                                        payload={"seq": n, "kind": "message"})
        expected.append((n, "founder", text))

    def freeze() -> None:
        db.commit()
        key = new_key(owner.scope)
        check(org, key, store.start(store.review(), key, QUESTION, PAIR), expected)

    for table in ("st_text", "st_budget", "st_role", "st_event", "st_receipt", "st_child",
                  "st_progress", "st_step", "st_final"):
        plan = query(org, "EXPLAIN QUERY PLAN SELECT * FROM " + table + " WHERE intent=?", "x")
        assert any("SEARCH " + table in step[-1] for step in plan)
    for length in (98303, 98304, 98305):
        text = "x" * (length - 4) + "😀"
        key = new_key(owner.scope)
        if length > 98304:
            with pytest.raises(Unavailable):
                store.start(store.review(), key, text, PAIR)
        else:
            result = store.start(store.review(), key, text, PAIR)
            assert query(org, "SELECT question FROM st_child WHERE child=?", result.child) == [(text,)]
    closed_hit = new_key(owner.scope)
    assert store.reconcile(owner.scope, closed_hit) == Receipt("closed")
    denied(store.start, store.review(), closed_hit, text, PAIR)
    initial = owner.live
    for count in (127, 128, 129):
        candidates = PAIR + tuple(f"peer{i}" for i in range(count - 2))
        owner.live = replace(initial, rights=replace(initial.rights, common=candidates, eligible=candidates),
                             attempts=128)
        if count > 128:
            denied(store.review)
        else:
            sized = new_key(owner.scope)
            assert store.start(store.review(), sized, QUESTION, candidates).status == "started"
            assert query(org, "SELECT openings,attempts FROM st_budget WHERE intent=?", digest(sized)) == [(count, 128)]
            assert store.lookup(owner.scope, sized).status == "started"
        owner.live = initial
    with closing(sqlite3.connect(db.path)) as writer:
        for count in (127, 128, 129):
            writer.executemany("""INSERT INTO thread_participants(thread_id,agent_name,added_at,added_by)
                VALUES(?,?,'2026-01-01','founder')""",
                [(parent, f"peer{i}") for i in range(count - 1)])
            writer.commit()
            if count > 128:
                denied(store.review)
                denied(store.lookup, owner.scope, closed_hit)
            else:
                assert len(store.review().projection.members) == count
                assert store.lookup(owner.scope, closed_hit) == Receipt("closed")
            writer.execute("DELETE FROM thread_participants WHERE thread_id=? AND agent_name LIKE 'peer%'", (parent,))
            writer.commit()
    for size in (199, 200, 201, 999, 1000, 1001, 4096):
        while len(expected) < size:
            append(f"  漢字 {len(expected)}😀")
        freeze()
    append("excess")
    db.commit()
    with pytest.raises(Unavailable):
        store.review()
    db.execute("DELETE FROM thread_messages WHERE thread_id=? AND seq=4097", (parent,))
    db.execute("DELETE FROM audit_log WHERE task_id=? AND id=(SELECT max(id) FROM audit_log WHERE task_id=?)",
               (parent, parent))
    db.commit()
    expected.pop()
    count, = query(org, "SELECT count(*) FROM audit_log WHERE task_id=?", parent)
    db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<?)
        INSERT INTO audit_log(task_id,agent,action,timestamp)
        SELECT ?,'founder','unrelated','2026-12-01' FROM n""", (16384 - count[0], parent))
    freeze()
    reviewed = store.review()
    db.insert_audit_log(task_id=parent, agent="founder", action="unrelated")
    with pytest.raises(Unavailable):
        store.start(reviewed, new_key(owner.scope), QUESTION, PAIR)
    parent = await compose(client)
    owner.scope = replace(owner.scope, parent=parent)
    owner.live = replace(owner.live, scope=owner.scope, rights=rights(parent))
    expected = [(1, "founder", "first")]
    delayed = store.review()
    pending, closed = new_key(owner.scope), new_key(owner.scope)
    assert store.lookup(owner.scope, pending) == Receipt("unknown")
    assert store.reconcile(owner.scope, closed) == Receipt("closed")
    remaining = 1048576 - len(b"first")
    while remaining:
        n = min(98304, remaining)
        append("x" * (n - 4) + "😀")
        remaining -= n
    freeze()
    assert store.lookup(owner.scope, pending) == Receipt("unknown")
    assert store.lookup(owner.scope, closed) == Receipt("closed")
    append("z")
    db.commit()
    with pytest.raises(Unavailable):
        store.review()

    assert store.lookup(owner.scope, pending) == Receipt("unknown")
    assert store.reconcile(owner.scope, pending) == Receipt("closed")
    assert store.lookup(owner.scope, closed) == Receipt("closed")
    assert store.start(delayed, pending, QUESTION, PAIR) == Receipt("closed")


async def test_historical_schema(venue: Any, tmp_path: Path) -> None:
    # Take only retained table definitions. No historical workflow or data import.
    raw = (Path(__file__).parent / "fixtures/held-consume-prechange.sql").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == "80db7773444c034bc8ba69fe41b99d8336ec40678e963133240b615e12a09aa7"
    path = tmp_path / "happyranch.db"
    store_for(path.parent)  # venue supplies the synthetic keyring
    with closing(sqlite3.connect(path)) as c:
        for table in ("threads", "thread_participants", "thread_messages", "thread_invocations",
                      "thread_reply_delivery_state", "audit_log", "thread_guests"):
            ddl = "CREATE TABLE " + table + " ("
            c.execute(ddl + raw.decode().split(ddl, 1)[1].split(";", 1)[0])
        c.executescript("""
            INSERT INTO threads(id,subject,started_at) VALUES('open','old','2026-01-01');
            INSERT INTO threads(id,subject,started_at,status,archived_at,transcript_path)
                VALUES('past','old','2026-01-01','archived','2026-02-01','old.md');
            INSERT INTO thread_guests(guest_id,thread_id,app_id,label_ordinal,state,read_from_seq,
                created_by,created_at,expires_at) VALUES('prior','past','codex_desktop',1,'ended',7,'founder','a','b');
            INSERT INTO thread_participants VALUES('open','worker','2026-01-01','founder','prior',4);
            INSERT INTO thread_reply_delivery_state(thread_id,agent_name,acknowledged_through_seq,
                required_through_seq,updated_at) VALUES('open','worker',4,4,'2026-01-01');
            INSERT INTO audit_log VALUES(NULL,'open','founder','thread_started',
                '{"subject":"old","initial_recipients":["worker"],"forwarded_from_id":null}','2026-01-01');
            INSERT INTO audit_log VALUES(NULL,'open','worker','prior_attempt',
                '{"retry_initialized":true,"schedule":[15],"ordinal":1}','2026-01-01');
        """)
        for seq, purpose in enumerate((None, "reply", "bootstrap", "task_followup"), 1):
            speaker = "worker" if purpose else "founder"
            c.execute("""INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
                         VALUES('open',?,?,'message',?,'2026-01-01')""", (seq, speaker, f"row {seq}"))
            c.execute("""INSERT INTO audit_log VALUES(NULL,'open',?,'thread_message_sent',
                         json_object('seq',?,'kind','message'),'2026-01-01')""", (speaker, seq))
            if purpose:
                c.execute("""INSERT INTO thread_invocations(thread_id,agent_name,invocation_token,
                    triggering_seq,purpose,status,enqueued_at,consumed_at,reply_message_seq)
                    VALUES('open','worker',?,1,?,'consumed','2026-01-01','2026-01-01',?)""",
                          (f"synthetic-{seq}", purpose, seq))
        c.commit()
    with closing(Database(path)) as db:
        source = SimpleNamespace(db=db, root=path.parent, slug="alpha")
        before = original(source)
        owner = Owner(source, "open")
        store = owner.install()
        review, key = store.review(), new_key(owner.scope)
        with patch("runtime.infrastructure.subthread_intent._seal", side_effect=ValueError), pytest.raises(Unavailable):
            store.start(review, key, QUESTION, PAIR)
        assert original(source) == before and not query(source, "SELECT * FROM st_receipt")
        result = store.start(review, key, QUESTION, PAIR)
        frozen = decisions(source)
        with closing(sqlite3.connect(path)) as c:
            assert c.execute("UPDATE thread_invocations SET reply_message_seq=NULL WHERE purpose='reply'").rowcount == 1
            c.commit()
            denied(store.review)
            denied(store.lookup, owner.scope, key)
            denied(store.reconcile, owner.scope, key)
            denied(store.start, review, key, QUESTION, PAIR)
            assert decisions(source) == frozen
            c.execute("UPDATE thread_invocations SET reply_message_seq=2 WHERE purpose='reply'")
            c.commit()
        check(source, key, result, [(1, "founder", "row 1"), (2, "worker", "row 2")])
        assert original(source) == before
    for _ in range(2):
        with closing(Database(path)) as db:
            source = reopen(source, db)
            owner.org = source
            tab = owner.open()
            tab.initialize()
            assert tab.lookup(owner.scope, key) == tab.reconcile(owner.scope, key) == result
            assert unit(owner, key, "started", [(1, "founder", "row 1"), (2, "worker", "row 2")], 4) == result
            assert original(source) == before


async def test_reply_replacement(venue: Any) -> None:
    org, client = venue
    parent, expected = await seed(org, client, 12)
    owner = Owner(org, parent)
    store = owner.install()
    review = store.review()
    key = new_key(owner.scope)
    db = org.db
    stamp, = query(org, "SELECT consumed_at FROM thread_invocations WHERE reply_message_seq=2")
    changed = "2025-07-08T12:34:56+00:00"
    assert stamp[0] != changed

    def substitute(value: str) -> None:
        db.execute("UPDATE thread_invocations SET consumed_at=? WHERE reply_message_seq=2", (value,))
        db.commit()
        assert query(org, "SELECT consumed_at FROM thread_invocations WHERE reply_message_seq=2") == [(value,)]

    substitute(changed)
    assert store.review().projection == review.projection
    with pytest.raises(Unavailable):
        store.start(review, key, QUESTION, PAIR)
    assert not query(org, "SELECT * FROM st_receipt")
    substitute(stamp[0])
    fresh = store.review()
    result = store.start(fresh, key, QUESTION, PAIR)
    closed = new_key(owner.scope)
    assert store.reconcile(owner.scope, closed) == Receipt("closed")
    ident, = query(org, "SELECT id FROM thread_invocations WHERE reply_message_seq=2")
    with closing(sqlite3.connect(db.path)) as writer:
        for replacement in (ident[0] + 1000000, ident[0]):
            assert writer.execute("UPDATE thread_invocations SET id=? WHERE reply_message_seq=2",
                                  (replacement,)).rowcount == 1
            writer.commit()
            assert query(org, "SELECT id FROM thread_invocations WHERE reply_message_seq=2") == [(replacement,)]
            if replacement != ident[0]:
                assert store.review().projection == fresh.projection
                assert store.review().replies != fresh.replies
                denied(store.start, fresh, closed, QUESTION, PAIR)
                denied(store.start, fresh, key, QUESTION, PAIR)
                denied(store.lookup, owner.scope, key)
                denied(store.reconcile, owner.scope, key)
                assert store.lookup(owner.scope, closed) == Receipt("closed")
    assert store.lookup(owner.scope, key) == result
    for n in (127, 128, 129):
        substitute("2026-01-01T00:00:00.".ljust(n, "1"))
        if n <= 128:
            assert store.review().replies != fresh.replies
        else:
            denied(store.review)
        denied(store.start, fresh, closed, QUESTION, PAIR)
        denied(store.lookup, owner.scope, key)
        denied(store.reconcile, owner.scope, key)
        assert store.lookup(owner.scope, closed) == Receipt("closed")
    substitute(changed)
    with pytest.raises(Unavailable):
        store.reconcile(owner.scope, key)
    check(org, key, result, expected)


def decisions(org: Any) -> tuple:
    return tuple(query(org, "SELECT * FROM st_" + table + " ORDER BY 1,2")
                 for table in ("receipt", "event", "budget", "text", "role", "child",
                               "progress", "step", "final", "occupancy", "version"))


@pytest.mark.parametrize("status", ["closed", "started"])
async def test_selective_loss(venue: Any, status: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    sibling = group(owner.scope, "f", 1)[0]
    previous, left, key, right, following = group(owner.scope, "9", 5)
    for peer in (previous, following):
        assert store.reconcile(owner.scope, peer) == Receipt("closed")
    before = original(org)
    survivor = store.start(review, sibling, QUESTION, PAIR)
    check(org, sibling, survivor, [(1, "founder", "first")])
    retained = decisions(org)[:-2]
    result = (store.reconcile(owner.scope, key) if status == "closed"
              else store.start(review, key, QUESTION, PAIR))
    assert result.status == status and store.lookup(owner.scope, key) == result
    lost_key = digest(key)
    with closing(sqlite3.connect(org.db.path)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        if status == "started":
            for table in ("role", "text", "budget", "progress", "child"):
                assert c.execute("DELETE FROM st_" + table + " WHERE intent=?", (lost_key,)).rowcount > 0
        assert c.execute("DELETE FROM st_event WHERE intent=?", (lost_key,)).rowcount == 1
        assert c.execute("DELETE FROM st_receipt WHERE intent=?", (lost_key,)).rowcount == 1
        assert c.execute("DELETE FROM st_occupancy WHERE source=?", (lost_key,)).rowcount == 1
        c.commit()
    assert decisions(org)[:-2] == retained
    ranges = query(org, "SELECT * FROM st_occupancy ORDER BY source")
    for boot in range(3):
        with closing(Database(org.db.path)) as db:
            again = owner.open(reopen(org, db)) if boot else store
            if boot:
                again.initialize()
            for x in (left, right):
                denied(again.reconcile, owner.scope, x)
                denied(again.start, review, x, QUESTION, PAIR)
                assert decisions(org)[:-2] == retained
                assert query(org, "SELECT * FROM st_occupancy ORDER BY source") == ranges
            assert again.lookup(owner.scope, sibling) == survivor
            for operation in (again.lookup, again.reconcile):
                with pytest.raises(Unavailable):
                    operation(owner.scope, key)
            with pytest.raises(Unavailable):
                again.start(review, key, QUESTION, PAIR)
            assert not db.in_transaction
        assert decisions(org)[:-2] == retained and original(org) == before
        assert query(org, "SELECT * FROM st_occupancy ORDER BY source") == ranges
        check(org, sibling, survivor, [(1, "founder", "first")])


async def test_membership(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    key = new_key(owner.scope)

    def stamp(value: str | bytes) -> None:
        org.db.execute("UPDATE thread_participants SET added_at=? WHERE thread_id=?", (value, parent))
        org.db.commit()

    stamp("2026-01-01")
    good = store.review()
    stamp("changed")
    with pytest.raises(ValueError):
        org.db.list_thread_participants(parent)
    # At byte 129 the decoded character count still fits, and the prefix
    # parses as a date-time. Extra fractional digits must not disappear.
    prefix = "2026-01-01😀12:34:56.".ljust(126, "1")
    assert len(prefix.encode()) == 129
    for invalid in ("changed", "", b"2026-01-01", prefix, prefix + "junk"):
        stamp(invalid)
        before = state(org), decisions(org)
        with pytest.raises(Unavailable):
            store.review()
        with pytest.raises(Unavailable):
            store.start(good, key, QUESTION, PAIR)
        for operation in (store.lookup, store.reconcile):
            with pytest.raises(Unavailable):
                operation(owner.scope, key)
        assert (state(org), decisions(org)) == before
    org.db.execute("UPDATE thread_participants SET added_at=CAST(X'FF' AS TEXT) WHERE thread_id=?", (parent,))
    org.db.commit()
    with pytest.raises(Unavailable):
        store.review()
    assert query(org, "SELECT hex(added_at) FROM thread_participants WHERE thread_id=?", parent) == [("FF",)]
    assert not query(org, "SELECT * FROM st_receipt")

    stamp("2026-01-01")
    pending, closed, won = [new_key(owner.scope) for _ in range(3)]
    assert store.reconcile(owner.scope, closed) == Receipt("closed")
    winner = store.start(good, won, QUESTION, PAIR)
    for invalid in ("changed", "", b"2026-01-01", prefix, prefix + "junk", None):
        if invalid is None:
            org.db.execute("UPDATE thread_participants SET added_at=CAST(X'FF' AS TEXT) WHERE thread_id=?", (parent,))
            org.db.commit()
        else:
            stamp(invalid)
        frozen = decisions(org)
        for k in (pending, closed, won):
            denied(store.start, good, k, QUESTION, PAIR)
            denied(store.lookup, owner.scope, k)
            denied(store.reconcile, owner.scope, k)
            assert decisions(org) == frozen
    stamp("2026-01-01")
    assert store.lookup(owner.scope, won) == winner
    for valid in ("2026-01-01", "2026-01-01T12:34:56.123456+08:00", prefix[:-2], prefix[:-1]):
        stamp(valid)
        assert org.db.list_thread_participants(parent)
        review, key = store.review(), new_key(owner.scope)
        assert review.projection.members == (("worker", valid),)
        result = store.start(review, key, QUESTION, PAIR)
        check(org, key, result, [(1, "founder", "first")])
        if valid == "2026-01-01":
            stamp("2026-01-01T00:00:00")
            assert store.review().projection.members != review.projection.members
            denied(store.start, review, new_key(owner.scope), QUESTION, PAIR)
            denied(store.start, review, key, QUESTION, PAIR)
            denied(store.lookup, owner.scope, key)
            denied(store.reconcile, owner.scope, key)
        stamp(valid.encode())  # Same decoded bytes, wrong storage class.
        before = state(org), decisions(org)
        for operation in (store.lookup, store.reconcile):
            with pytest.raises(Unavailable):
                operation(owner.scope, key)
        assert (state(org), decisions(org)) == before
        stamp(valid)
        assert store.lookup(owner.scope, key) == result


@pytest.mark.parametrize("status", ["closed", "started"])
async def test_foreign_key(venue: Any, status: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    other = await compose(client)
    store = owner.install()
    a = owner.live
    b = replace(a, scope=replace(a.scope, parent=other), rights=rights(other))
    review, key = store.review(), new_key(owner.scope)

    connect = sqlite3.connect
    reads = []

    def traced(*args: Any, **kw: Any) -> Any:
        c = connect(*args, **kw)

        def trace(sql: str) -> None:
            if "st_receipt" in sql or "st_occupancy" in sql:
                reads.append(sql.split()[0])

        c.set_trace_callback(trace)
        return c

    def observe() -> tuple:
        owner.live = b
        before = state(org), decisions(org)
        own = store.review()
        reads.clear()
        with patch.object(sqlite3, "connect", traced):
            for invalid in (key, key[:-1], "z" + key[1:], key[:-1] + ("0" if key[-1] != "0" else "1")):
                denied(store.lookup, b.scope, invalid)
                denied(store.reconcile, b.scope, invalid)
                denied(store.start, own, invalid, QUESTION, PAIR)
            assert not reads
            assert store.lookup(b.scope, new_key(b.scope)) == Receipt("unknown")
            assert "SELECT" in reads
        try:
            receipt = store.lookup(b.scope, key)
            outcome = (receipt.status, receipt.child)
        except Unavailable as exc:
            outcome = (type(exc), exc.args)
        own = store.review()
        with pytest.raises(Unavailable, match="^history_unavailable$"):
            store.start(own, key, QUESTION, PAIR)
        with pytest.raises(Unavailable, match="^history_unavailable$"):
            store.reconcile(b.scope, key)
        assert (state(org), decisions(org)) == before
        owner.live = a
        return outcome

    absent = observe()
    winner = (store.reconcile(a.scope, key) if status == "closed"
              else store.start(review, key, QUESTION, PAIR))
    assert winner.status == status
    assert observe() == absent == (Unavailable, ("history_unavailable",))
    assert store.reconcile(a.scope, key) == winner
    if status == "closed":
        assert store.start(review, key, QUESTION, PAIR) == Receipt("closed")
        assert not query(org, "SELECT * FROM st_budget")
    else:
        with pytest.raises(Conflict):
            store.start(review, key, "different", PAIR)
        check(org, key, winner, [(1, "founder", "first")])
    owner.live = replace(a, rights=replace(a.rights, generation=3))
    with pytest.raises(Unavailable):
        store.start(review, key, QUESTION, PAIR)
    assert store.reconcile(a.scope, key) == winner


async def test_range_capacity(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    small = [(1, "founder", "first")]
    ledger: list[str] = []
    links(org, ledger)
    before = original(org)
    connect = sqlite3.connect
    probes = []
    steps = 0

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if "st_" in sql and sql.startswith(("SELECT", "UPDATE")):
                probes.append((sql, parameters))
            return super().execute(sql, parameters)

        def fetchall(self) -> list:
            rows = super().fetchall()
            if probes and probes[-1][0].startswith(("SELECT intent ", "SELECT source ")):
                assert len(rows) <= 1
            return rows

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

        def set_progress_handler(self, handler: Any, count: int) -> None:
            def meter() -> int:
                nonlocal steps
                steps += 1
                return handler()
            super().set_progress_handler(meter if handler else None, count)

    def measured(k: str) -> tuple:
        nonlocal steps
        probes.clear()
        steps = 0
        started = monotonic()
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            assert store.reconcile(owner.scope, k) == Receipt("closed")
        assert monotonic() - started < 1
        assert sum(sql.startswith("SELECT successor,digest") for sql, _ in probes) == 17
        for column in ("intent", "source"):
            seeks = [sql for sql, _ in probes if sql.startswith(f"SELECT {column} FROM")]
            assert len(seeks) == 3
            assert sum("LIMIT 1" in sql for sql in seeks) == 2
        assert sum(sql.startswith("UPDATE st_occupancy") for sql, _ in probes) == 1
        for sql, args in probes:
            if "st_version" in sql:
                continue
            plan = query(org, "EXPLAIN QUERY PLAN " + sql, *args)
            assert all("SEARCH" in row[-1] and "TEMP" not in row[-1] for row in plan)
        ledger.append(k)
        links(org, ledger)
        return len(probes), steps

    for prefix in "09af":
        left, center, right = group(owner.scope, prefix, 3)
        baseline = measured(center)
        measured(left)
        measured(right)
    # A is issued before growth. Keep it in the middle of an initially empty range.
    peers = group(owner.scope, "b", 517)
    extra = peers.pop(258)
    delayed = peers.pop(259)
    assert store.lookup(owner.scope, delayed) == Receipt("unknown")
    assert store.lookup(owner.scope, extra) == Receipt("unknown")
    for i, key in enumerate(peers, 1):
        assert store.reconcile(owner.scope, key) == Receipt("closed")
        ledger.append(key)
        if i in (31, 32, 33, 34, 513):
            links(org, ledger)
            assert store.lookup(owner.scope, peers[0]) == Receipt("closed")
        if i == 32:
            assert store.lookup(owner.scope, extra) == Receipt("unknown")
            lose(store.reconcile, owner.scope, extra)
            ledger.append(extra)
            assert store.reconcile(owner.scope, extra) == Receipt("closed")
            assert store.start(review, extra, QUESTION, PAIR) == Receipt("closed")
            assert not query(org, "SELECT * FROM st_budget")
    assert len(peers) > 512
    assert store.lookup(owner.scope, delayed) == Receipt("unknown")
    lose(store.reconcile, owner.scope, delayed)
    ledger.append(delayed)
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            tab = owner.open(reopen(org, db))
            tab.initialize()
            for k in (extra, delayed):
                assert tab.lookup(owner.scope, k) == tab.reconcile(owner.scope, k) == Receipt("closed")
                assert tab.start(review, k, QUESTION, PAIR) == unit(owner, k, "closed", [])
            assert not query(org, "SELECT * FROM st_budget")
            links(org, ledger)
            assert original(org) == before
    count, work = measured(group(owner.scope, "b", 1)[0])
    assert count == baseline[0] and work <= baseline[1] + 2
    fresh = group(owner.scope, "e", 1)[0]
    check(org, fresh, store.start(review, fresh, QUESTION, PAIR), small)
    links(org, [*ledger, fresh])
    assert original(org) == before


async def test_restored_key(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    key, *peers = group(owner.scope, "9", 33)
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    for peer in peers:
        assert store.reconcile(owner.scope, peer) == Receipt("closed")
    owner.live = replace(owner.live, allowed=False)
    denied(store.reconcile, owner.scope, key)
    owner.live = replace(owner.live, allowed=True, rights=replace(owner.live.rights, generation=3))
    denied(store.start, review, key, QUESTION, PAIR)
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    lose(store.reconcile, owner.scope, key)
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            tab = owner.open(reopen(org, db))
            tab.initialize()
            assert tab.reconcile(owner.scope, key) == unit(owner, key, "closed", [])
            denied(tab.start, review, key, QUESTION, PAIR)
            assert tab.start(tab.review(), key, QUESTION, PAIR) == Receipt("closed")
            links(org, [*peers, key])
            assert not query(org, "SELECT * FROM st_budget")


@pytest.mark.parametrize("axis", ["count", "single", "total", "text", "positions", "row"])
@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("first", ["start", "close"])
async def test_settlement_bounds(venue: Any, axis: str, offset: int, first: str) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    scope = owner.scope
    a, b, c = [new_key(scope) for _ in range(3)]
    review = store.review()
    assert store.lookup(scope, a) == Receipt("unknown")
    lose(store.reconcile, scope, b)
    lose(store.start, review, c, QUESTION, PAIR)
    closed = unit(owner, b, "closed", [])
    rows = [(1, "founder", "first")]
    started = unit(owner, c, "started", rows)
    if axis in ("single", "total", "count") and first == "close":
        await post(client, f"/{parent}/rename", subject="outside")
        await post(client, f"/{parent}/rename", subject="private")
    grow(org, parent, axis, offset)
    before = original(org)
    exhausted = offset > 0 and axis in ("count", "single", "total")
    if offset > 0:
        denied(store.review)
    else:
        latest = store.review()
        expected = query(org, """SELECT seq,speaker,body_markdown FROM thread_messages
            WHERE thread_id=? ORDER BY seq""", parent)
        assert latest.projection.rows == tuple(expected)
        fresh = new_key(scope)
        assert store.start(latest, fresh, QUESTION, PAIR) == unit(owner, fresh, "started", expected, len(expected))
    frozen = decisions(org)
    assert original(org) == before
    if axis in ("count", "single", "total") and first == "close" and offset == 0:
        # Break one intermediate transition without changing any charged
        # length or the final subject. Even the opener depends on it.
        with closing(sqlite3.connect(org.db.path)) as db:
            event, raw = db.execute("""SELECT id,payload FROM audit_log WHERE task_id=?
                AND action='thread_renamed' ORDER BY id LIMIT 1""", (parent,)).fetchone()
            broken = raw.replace("private", "invalid")
            assert broken != raw and len(broken.encode()) == len(raw.encode())
            db.execute("UPDATE audit_log SET payload=? WHERE id=?", (broken, event))
            db.commit()
            damaged = original(org)
            denied(store.review)
            for k in (a, b, c):
                for op, args in ((store.lookup, (scope, k)), (store.reconcile, (scope, k)),
                                 (store.start, (review, k, QUESTION, PAIR))):
                    denied(op, *args)
                    assert decisions(org) == frozen and original(org) == damaged
            db.execute("UPDATE audit_log SET payload=? WHERE id=?", (raw, event))
            db.commit()
        assert original(org) == before and store.review() == latest
    if not exhausted:
        assert store.lookup(scope, a) == Receipt("unknown")
        assert decisions(org) == frozen
        if first == "start":
            lose(store.start, review, a, QUESTION, PAIR)
            answer = unit(owner, a, "started", rows)
            assert answer.child != started.child
        else:
            lose(store.reconcile, scope, a)
            answer = unit(owner, a, "closed", [])
        assert original(org) == before
        frozen = decisions(org)
    else:
        answer = None
    for boot in range(3):
        with closing(Database(org.db.path)) as db:
            current = owner.open(reopen(org, db))
            if boot:
                current.initialize()
            for key, receipt in ((a, answer), (b, closed), (c, started)):
                for call, args in ((current.lookup, (scope, key)), (current.reconcile, (scope, key)),
                                   (current.start, (review, key, QUESTION, PAIR)),
                                   (current.start, (review, key, "different", PAIR))):
                    if exhausted:
                        denied(call, *args)
                    elif receipt.status == "started" and "different" in args:
                        with pytest.raises(Conflict):
                            call(*args)
                    else:
                        assert call(*args) == receipt
                    assert decisions(org) == frozen and original(org) == before
        assert original(org) == before


@pytest.mark.parametrize("first", ["close", "start"])
async def test_return_of_proof(venue: Any, first: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    scope = owner.scope
    a, b, c = [new_key(scope) for _ in range(3)]
    review = store.review()
    closed = store.reconcile(scope, b)
    started = store.start(review, c, QUESTION, PAIR)
    frozen = decisions(org), original(org)
    connect = sqlite3.connect
    interrupted = []

    def obstruct(*args: Any, **kw: Any) -> Any:
        db = connect(*args, **kw)

        def authorize(action: int, table: str, *unused: Any) -> int:
            if action == sqlite3.SQLITE_READ and table == "audit_log":
                interrupted.append(table)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        return db

    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            tab = owner.open(reopen(org, db))
            tab.initialize()
            for key in (a, b, c):
                for call, args in ((tab.review, ()), (tab.lookup, (scope, key)), (tab.reconcile, (scope, key)),
                                   (tab.start, (review, key, QUESTION, PAIR)),
                                   (tab.start, (review, key, "different", PAIR))):
                    interrupted.clear()
                    with patch.object(sqlite3, "connect", obstruct):
                        denied(call, *args)
                    assert interrupted and (decisions(org), original(org)) == frozen
    assert store.review() == review and store.lookup(scope, a) == Receipt("unknown")
    if first == "close":
        lose(store.reconcile, scope, a)
        expected = Receipt("closed")
    else:
        lose(store.start, review, a, QUESTION, PAIR)
        expected = unit(owner, a, "started", [(1, "founder", "first")])
    assert owner.open().reconcile(scope, a) == store.start(review, a, QUESTION, PAIR) == expected
    assert store.lookup(scope, b) == closed and store.lookup(scope, c) == started
    links(org, [a, b, c])
    assert original(org) == frozen[1]


def interval_image(org: Any, expected: dict, ordinary: tuple, catalog: list, cookie: int,
                   orphan: str | None) -> None:
    """Compare the complete committed image, including deliberate holes."""
    assert original(org) == ordinary
    with closing(sqlite3.connect(org.db.path)) as reader:
        def read(sql: str, *args: Any) -> list:
            with closing(reader.execute(sql, args)) as cursor:
                result = cursor.fetchall()
                assert cursor.fetchone() is None
                return result

        read("PRAGMA foreign_keys=ON")
        assert read("PRAGMA foreign_keys") == [(1,)]
        assert read("PRAGMA schema_version") == [(cookie,)]
        assert read("SELECT * FROM sqlite_schema ORDER BY name") == catalog
        assert read("SELECT stage FROM remote_runner_schema_migrations WHERE name=?",
                    "generic_remote_runner_identity_enrollment_v1") == [("complete",)]
        assert not read("SELECT name FROM remote_runner_schema_migrations WHERE stage!='complete'")
        for table, rows in expected.items():
            actual = read(f"SELECT * FROM st_{table} ORDER BY 1,2")
            assert actual == sorted(rows)
            assert [[type(v) for v in row] for row in actual] == [
                [type(v) for v in row] for row in sorted(rows)]
        assert not read("PRAGMA foreign_key_list(st_occupancy)")
        violations = []
        for table in ("st_event", "st_child"):
            relations = read(f"PRAGMA foreign_key_list({table})")
            (fk,) = [r[0] for r in relations if r[2:5] == ("st_receipt", "intent", None)]
            if table == "st_child":
                assert [r[2:5] for r in relations if r[0] != fk] == [("threads", "parent", "id")]
            dangling = read(f"""SELECT d.intent FROM {table} d LEFT JOIN st_receipt r
                                ON r.intent=d.intent WHERE r.intent IS NULL""")
            if orphan and (table == "st_event" or any(row[0] == orphan for row in expected["child"])):
                assert dangling == [(orphan,)]
                violations.append((table, None, "st_receipt", fk))
            else:
                assert not dangling
        assert sorted(read("PRAGMA foreign_key_check")) == sorted(violations)


def refused_opens(path: Path, check_image: Any) -> None:
    """No private access is possible after the shared constructor refuses."""
    from runtime.infrastructure.remote_job_schema import migrate_identity_enrollment_schema

    connect = sqlite3.connect
    owners: list[dict] = []
    handles = []

    class Opening(sqlite3.Connection):
        def execute(self, sql: str, *args: Any) -> Any:
            statements.append(sql.split()[0] if not sql.startswith("PRAGMA") else sql)
            return super().execute(sql, *args)

        def close(self) -> None:
            disposed.append((self, self.in_transaction))
            super().close()

    def opening(filename: str, **kwargs: Any) -> Any:
        assert Path(filename) == path
        handles.append(connect(filename, factory=Opening, **kwargs))
        return handles[-1]

    for attempt in (1, 2):
        statements: list[str] = []
        disposed = []
        owners.append({})
        check_image()
        with patch.object(sqlite3, "connect", opening), pytest.raises(sqlite3.IntegrityError) as caught:
            Database(path, construction_owner=owners[-1])
        err = caught.value
        assert type(err) is sqlite3.IntegrityError
        assert err.args == ("identity/enrollment schema foreign-key validation failed",)
        assert caught.traceback[-1].frame.code.raw is migrate_identity_enrollment_schema.__code__
        assert statements[0] == "PRAGMA foreign_keys=ON"
        assert statements[-1] == "PRAGMA foreign_key_check" and "PRAGMA journal_mode=WAL" not in statements
        assert len(set(handles)) == len(handles) == attempt
        assert disposed == [(handles[-1], False)]
        record = owners[-1]
        failed = record["load_db"]
        assert failed.path == path and record["primary"] is err and record["load_db_closed"] is True
        assert "load_close_error" not in record and not getattr(err, "__notes__", ())
        assert all(failed is not previous["load_db"] for previous in owners[:-1])
        with failed._lock, pytest.raises(sqlite3.ProgrammingError, match="closed"):
            handles[-1].cursor()
        check_image()
        with closing(connect(path, timeout=0)) as writer:
            with closing(writer.execute("PRAGMA foreign_keys=ON")):
                pass
            with closing(writer.execute("BEGIN IMMEDIATE")):
                assert writer.in_transaction
            writer.rollback()
            assert not writer.in_transaction
        check_image()


@pytest.mark.parametrize("side,first", [("X", "close"), ("L", "close"), ("X", "start"), ("L", "start")])
@pytest.mark.parametrize("damage,status", [
    (damage, status) for status in ("started", "closed")
    for damage in ("healthy", "first", "last", "only", "span", "full", "receipt",
                   "link", "seal", "orphan", "event", "budget")
    if damage != "budget" or status == "started"
])
async def test_damaged_interval(venue: Any, tmp_path: Path, damage: str, status: str,
                                side: str, first: str) -> None:
    """Try either gap before reprobing the decision, including across actual owner loss."""
    org, client = venue
    parent = await compose(client)
    baseline = original(org)
    path = tmp_path / "trial" / "happyranch.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(org.db.path)) as src, closing(sqlite3.connect(path)) as dst:
        src.backup(dst)
    store_for(path.parent)
    trial = SimpleNamespace(root=path.parent, slug=org.slug, db=Database(path), thread_queue=org.thread_queue)
    owner = Owner(trial, parent)
    scope = owner.scope
    # Reserve extra points before fixing the original 41 ranks.
    pool = group(scope, "f", 47)
    keys = [pool[0], *pool[3:21], *pool[23:43], *pool[45:]]
    assert len(keys) == 41
    left = [keys[18], pool[21], pool[22]]
    right = [keys[22], keys[21], keys[20]]
    remote = [keys[-1], pool[44], pool[43]] if damage == "first" else [keys[0], pool[1], pool[2]]
    other = group(scope, "0", 3)
    sibling = group(scope, "a", 1)[0]
    p, key, n = keys[17], keys[19], keys[23]
    ordered = list(map(digest, [p, *left, key, *reversed(right), n]))
    assert ordered == sorted(set(ordered))
    span = [key, keys[21]] if damage == "span" else [key]
    peers = keys[2:18] + keys[23:39]
    if damage in ("first", "only"):
        peers = [x for x in peers if digest(x) > digest(span[-1])]
    if damage in ("last", "only"):
        peers = [x for x in peers if digest(x) < digest(span[0])]

    before = original(trial)
    results: dict[str, Receipt] = {}
    expected: dict[str, list] = {t: [] for t in (
        "receipt", "event", "child", "role", "text", "budget", "progress", "step", "final")}
    family = tuple(expected)
    expected["version"] = [(1, "local", "alpha")]
    edges = {digit: "" for digit in "0123456789abcdef"}
    orphan = None
    damaged = False
    connect = sqlite3.connect
    handles = set()

    def edge(source: str, target: str) -> tuple:
        seal = hashlib.sha256(compact(["st-edge-v1", source[0], source, target])).hexdigest()
        if damaged and damage == "seal" and source == digest(key):
            seal = "0" * 64
        return source, target, seal

    def image() -> None:
        expected["occupancy"] = [edge(src, dst) for src, dst in edges.items()]
        interval_image(trial, expected, before, catalog, cookie, orphan)
        assert original(org) == baseline
        assert owner.live.expires > monotonic() and owner.live.deadline > time()

    def neighbors(index: list[str], k: str) -> tuple:
        points = sorted(x for x in index if x.startswith(k[0]) and len(x) == 64)
        return (max((x for x in points if x < k), default=k[0]), k in points,
                min((x for x in points if x > k), default=""))

    def call(k: str, action: str, refuse: bool = False) -> None:
        image()
        db = trial.db
        assert tab.db is db and not db.in_transaction and not owner.gate.locked()
        settings = [tuple(db.execute("PRAGMA " + name).fetchone()) for name in ("foreign_keys", "busy_timeout")]
        assert settings[0] == (1,)
        target = digest(k)
        prev, hit, after = receipt_seek = neighbors([row[0] for row in expected["receipt"]], target)
        link_seek = neighbors(list(edges), target)
        seeks, checked, reads, writes, changes, events = [], [], [], [], [], []
        cursors = set()
        active = []
        submitting = action in ("start", "changed")
        question = "different" if action == "changed" else QUESTION

        class Cursor(sqlite3.Cursor):
            def execute(self, sql: str, parameters: tuple = ()) -> Any:
                self.statement = " ".join(sql.split())
                self.args = parameters
                result = super().execute(sql, parameters)
                if sql == "BEGIN IMMEDIATE":
                    events.append("begin")
                if sql.startswith(("INSERT", "UPDATE", "DELETE")):
                    writes.append(sql.split()[2 if sql.startswith("INSERT") else 1])
                if sql.startswith("UPDATE st_occupancy"):
                    changes.append((parameters, self.rowcount))
                if "FROM st_" in self.statement:
                    reads.append(self.statement.split("FROM st_")[1].split()[0])
                assert "foreign_key_check" not in sql.lower()
                return result

            def fetchall(self) -> list:
                rows = super().fetchall()
                if self.statement.startswith(("SELECT intent FROM st_receipt", "SELECT source FROM st_occupancy")):
                    assert len(rows) <= 1
                    seeks.append((self.args, rows))
                if self.statement.startswith("SELECT successor,digest"):
                    checked.append((self.args[0], rows))
                if self.statement == "PRAGMA foreign_keys":
                    assert rows == [(1,)]
                    events.append("fk")
                return rows

            def close(self) -> None:
                assert db._lock._is_owned() and active
                super().close()
                cursors.remove(self)

        class Connection(sqlite3.Connection):
            def execute(self, sql: str, parameters: tuple = ()) -> Any:
                return self.cursor().execute(sql, parameters)

            def cursor(self) -> Any:
                cursor = super().cursor(Cursor)
                cursors.add(cursor)
                return cursor

            def set_progress_handler(self, handler: Any, count: int) -> None:
                assert db._lock._is_owned() and not cursors
                if handler is None:
                    active.pop()
                else:
                    assert count == 1000 and self.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == 2 * 1024 * 1024
                    active.append(count)
                super().set_progress_handler(handler, count)

            def commit(self) -> None:
                super().commit()
                events.append("commit")

            def rollback(self) -> None:
                super().rollback()
                events.append("rollback")

            def close(self) -> None:
                assert db._lock._is_owned() and not self.in_transaction and not active and not cursors
                super().close()
                events.append("closed")

        def opening(name: str, **kwargs: Any) -> Any:
            assert name == path.as_uri() + "?mode=rw" and kwargs["uri"] and kwargs["timeout"] <= .25
            assert owner.gate.locked() and db._lock._is_owned()
            handle = connect(name, factory=Connection, **kwargs)
            assert handle not in handles
            handles.add(handle)
            return handle

        op, args = ((tab.start, (review, k, question, PAIR)) if submitting else
                    (tab.reconcile if action == "close" else tab.lookup, (scope, k)))
        with patch.object(sqlite3, "connect", opening):
            if refuse:
                with pytest.raises(Unavailable) as caught:
                    op(*args)
                assert type(caught.value) is Unavailable and caught.value.args == ("history_unavailable",)
            else:
                answer = op(*args)
        assert events == ["fk", "begin", "rollback" if refuse else "commit", "closed"]
        assert not db.in_transaction and not owner.gate.locked() and not db._lock._is_owned()
        assert settings == [tuple(db.execute("PRAGMA " + name).fetchone()) for name in ("foreign_keys", "busy_timeout")]
        expected_seeks = []
        for lower, present, upper in (receipt_seek, link_seek):
            expected_seeks.extend([((target[0], target), [(lower,)] if len(lower) > 1 else []),
                                   ((target,), [(target,)] if present else []),
                                   ((target, chr(ord(target[0]) + 1)), [(upper,)] if upper else [])])
        assert seeks == expected_seeks
        sources = list("0123456789abcdef")
        if receipt_seek == link_seek:
            sources.append(prev)
            if hit and edges[prev] == target and not (damaged and damage == "seal" and prev == digest(key)):
                sources.append(target)
        assert checked == [(src, [edge(src, edges[src])[1:]]) for src in sources]
        if refuse and damage not in ("event", "budget"):
            assert reads == (["version"] + ["occupancy"] * 16 + ["receipt"] * 3
                             + ["occupancy"] * 3 + ["occupancy"] * len(sources[16:]))
        else:
            assert "event" in reads and "child" in reads and "budget" in reads
        if not refuse and not hit and action != "lookup":
            assert k not in results and edges[prev] == after
            assert changes == [((target, edge(prev, target)[2], prev, after, edge(prev, after)[2]), 1)]
            disposition = "started" if submitting else "closed"
            rows = [(1, "founder", "first")] if submitting else []
            # Pin only independently checked rows. Keep the original decision even after loss.
            result = unit(owner, k, disposition, rows)
            if submitting:
                assert all(old.child != result.child for old in results.values())
            results[k] = result
            for table in family:
                expected[table].extend(query(trial, f"SELECT * FROM st_{table} WHERE intent=?", target))
            edges[prev], edges[target] = target, after
        else:
            assert not writes and not changes
        if not refuse:
            assert answer == results.get(k, Receipt("unknown"))
        image()

    def probe(k: str, refuse: bool, actions: tuple = ("close", "start", "lookup")) -> None:
        for action in actions:
            call(k, action, refuse)

    def recheck_key() -> None:
        for lost in span:
            probe(lost, damage != "healthy", ("lookup", "close", "start"))
            if damage in ("event", "budget"):
                call(lost, "changed", True)

    def pass_on_owner(boot: int) -> None:
        nonlocal tab
        image()
        assert tab.review() == review
        image()
        complete = damage in ("healthy", "event", "budget")
        # On usable sides check the original endpoint before it is displaced.
        if complete or damage == "seal":
            probe(p, False)
        if complete:
            probe(n, False)
        gaps = [(right[boot] if complete else right[0], not complete),
                (left[boot] if complete or damage == "seal" else left[0], not complete and damage != "seal")]
        if side == "L":
            gaps.reverse()
        for candidate, blocked in gaps:
            probe(candidate, blocked, (first, "start" if first == "close" else "close", "lookup"))
            if not blocked:
                recheck_key()
        if damage == "span":
            probe(keys[20], True)
        for lost in span:
            probe(lost, damage != "healthy")
        recheck_key()
        for endpoint in (p, n):
            if endpoint in peers:
                probe(endpoint, not complete and not (endpoint == p and damage == "seal"))
        for intact in (sibling, keys[8], keys[30]):
            if intact in results:
                call(intact, "lookup")
        for prior in other[:boot] + (remote[:boot] if damage != "only" else []):
            probe(prior, False)
        for fresh in [other[boot]] + ([remote[boot]] if damage != "only" else []):
            assert fresh not in results
            call(fresh, "lookup")
            call(fresh, "close")
            call(fresh, "lookup")
            recheck_key()
        tab = owner.open(trial)
        for candidate, blocked in gaps:
            probe(candidate, blocked)
        for endpoint in (p, n):
            if endpoint in peers:
                probe(endpoint, not complete and not (endpoint == p and damage == "seal"))
        recheck_key()
        for prior in (*left[:boot], *right[:boot]):
            if prior in results and prior not in span:
                call(prior, "lookup")
        image()

    with closing(trial.db):
        tab = owner.install()
        catalog = query(trial, "SELECT * FROM sqlite_schema ORDER BY name")
        cookie = owner.scratch.schema_version + 13  # eleven tables and two unique indexes
        assert not owner.scratch.fresh
        assert {r[1] for r in catalog if r[1].startswith("st_")} == {
            "st_" + name for name in (*family, "occupancy", "version", "identity", "distinct")}
        image()
        review = tab.review()
        assert review.projection.rows == ((1, "founder", "first"),)
        image()
        call(key, "lookup")
        for peer in peers:
            call(peer, "close")
        call(sibling, "start")
        for current in span:
            call(current, "start" if status == "started" else "close")
            call(current, "lookup")
        links(trial, [*peers, sibling, *span])
        image()
        if damage != "healthy":
            with closing(connect(path)) as writer:
                enabled = int(damage != "orphan")
                assert not writer.in_transaction
                with closing(writer.execute(f"PRAGMA foreign_keys={enabled}")):
                    pass
                with closing(writer.execute("PRAGMA foreign_keys")) as rows:
                    assert rows.fetchall() == [(enabled,)]
                for current in span:
                    target = digest(current)
                    if damage == "seal":
                        with closing(writer.execute("UPDATE st_occupancy SET digest=? WHERE source=?",
                                                    ("0" * 64, target))) as update:
                            assert update.rowcount == 1
                        continue
                    if damage in ("budget", "event"):
                        remove = [damage]
                    else:
                        remove = []
                        if damage not in ("receipt", "orphan"):
                            if status == "started":
                                remove.extend(["role", "text", "budget", "progress", "child"])
                            remove.append("event")
                        if damage != "receipt":
                            remove.append("receipt")
                        if damage != "link":
                            with closing(writer.execute("DELETE FROM st_occupancy WHERE source=?", (target,))) as delete:
                                assert delete.rowcount == 1
                            del edges[target]
                    for table in remove:
                        with closing(writer.execute(f"DELETE FROM st_{table} WHERE intent=?", (target,))) as delete:
                            assert delete.rowcount == (3 if table == "role" else 1)
                        expected[table] = [row for row in expected[table] if row[0] != target]
                writer.commit()
                assert not writer.in_transaction
            damaged = True
            if damage == "orphan":
                orphan = digest(key)
            image()
        pass_on_owner(0)
    image()
    if orphan:
        refused_opens(path, image)
    else:
        for boot in (1, 2):
            image()
            with closing(Database(path)) as db:
                trial.db = db
                tab = owner.open(trial)
                image()
                tab.initialize()
                image()
                pass_on_owner(boot)
            image()


async def test_prefix_evidence(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    scope, short = owner.scope, store.review()
    a, b, c, long_key = [new_key(scope) for _ in range(4)]
    assert store.reconcile(scope, b) == Receipt("closed")
    started = store.start(short, c, QUESTION, PAIR)
    await post(client, f"/{parent}/send", body_markdown="second")
    long = store.review()
    later = store.start(long, long_key, QUESTION, PAIR)
    await post(client, f"/{parent}/rename", subject="outside")
    await post(client, f"/{parent}/rename", subject="private")
    with closing(sqlite3.connect(org.db.path)) as db:
        events = db.execute("""SELECT id,action,agent,payload FROM audit_log
            WHERE task_id=? AND action IN ('thread_started','thread_message_sent','thread_renamed') ORDER BY id""",
                            (parent,)).fetchall()
        start, opener, second, away, back = events
        assert [r[1] for r in events] == ["thread_started", "thread_message_sent", "thread_message_sent",
                                           "thread_renamed", "thread_renamed"]
        db.execute("UPDATE audit_log SET agent='other' WHERE id=?", (second[0],))
        db.commit()
        frozen = decisions(org)
        denied(store.review)
        denied(store.start, long, b, QUESTION, PAIR)
        denied(store.lookup, scope, long_key)
        denied(store.reconcile, scope, long_key)
        denied(store.start, short, long_key, QUESTION, PAIR)
        assert store.lookup(scope, a) == Receipt("unknown")
        assert store.reconcile(scope, b) == Receipt("closed")
        assert store.start(short, c, QUESTION, PAIR) == started
        assert decisions(org) == frozen
        db.execute("UPDATE audit_log SET agent='founder' WHERE id=?", (second[0],))
        db.commit()
        for row, field, altered in [
            (start, "action", "noise"), (start, "agent", "other"), (opener, "action", "noise"),
            (opener, "agent", "other"), (opener, "payload", "{"),
            (opener, "payload", '{"seq":1,"seq":1,"kind":"message"}'),
            (away, "payload", away[3].replace("private", "invalid")),
            (back, "payload", back[3].replace("outside", "invalid")),
            *((opener, "payload", json.dumps({"seq": n, "kind": kind}))
              for n, kind in [(0, "message"), (3, "message"), ("1", "message"), (1, "decline")]),
        ]:
            assert store.review() == long and store.lookup(scope, long_key) == later
            assert db.execute(f"UPDATE audit_log SET {field}=? WHERE id=?", (altered, row[0])).rowcount == 1
            db.commit()
            before = original(org)
            denied(store.review)
            for key in (a, b, c):
                for op, args in ((store.lookup, (scope, key)), (store.reconcile, (scope, key)),
                                 (store.start, (short, key, QUESTION, PAIR)),
                                 (store.start, (short, key, "different", PAIR))):
                    denied(op, *args)
                    assert decisions(org) == frozen and original(org) == before
            db.execute("UPDATE audit_log SET action=?,agent=?,payload=? WHERE id=?", (*row[1:], row[0]))
            db.commit()
        assert store.review() == long
    # Match candidate count and payload size while moving a duplicate
    # opener between buried and final positions in a valid rename chain.
    with closing(sqlite3.connect(org.db.path)) as db:
        for source in (start, opener):
            for tail in (False, True):
                event = db.execute("""INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                    VALUES(?,'founder','noise',?,'2026-01-01')""", (parent, source[3])).lastrowid
                if not tail:
                    db.executemany("""INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                        VALUES(?,'founder','noise','{}','2026-01-01')""", [(parent,)] * 32)
                db.commit()
                assert store.review() == long and store.lookup(scope, a) == Receipt("unknown")
                db.execute("UPDATE audit_log SET action=? WHERE id=?", (source[1], event))
                db.commit()
                denied(store.review)
                denied(store.reconcile, scope, a)
                denied(store.start, short, a, QUESTION, PAIR)
                denied(store.lookup, scope, b)
                denied(store.lookup, scope, c)
                assert decisions(org) == frozen
                db.execute("UPDATE audit_log SET action='noise' WHERE id=?", (event,))
                db.commit()
    assert store.reconcile(scope, a) == Receipt("closed")


async def test_terminal_reply(venue: Any) -> None:
    from runtime.config import Settings
    from runtime.daemon import thread_runner
    from runtime.orchestrator.executors import ExecutorResult
    from runtime.orchestrator.thread_move import current_thread_preparation

    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    short = store.review()
    for seq in range(2, 18):
        await post(client, f"/{parent}/send", body_markdown=f"item {seq}")
    job = await asyncio.wait_for(org.thread_queue.get(), 2)
    loop = asyncio.get_running_loop()

    class Provider:
        def run(self, **kwargs: Any) -> ExecutorResult:
            prep = current_thread_preparation()
            assert prep and prep.claim
            prep.retry_schedule("provider", ())
            prep.before_selflaunch()
            kwargs["on_started"](424242)
            callback = post(client, f"/{parent}/reply", thread_id=parent, speaker="worker",
                            invocation_token=job.invocation_token, in_response_to_seq=17, body_markdown="last")
            assert asyncio.run_coroutine_threadsafe(callback, loop).result(5)["seq"] == 18
            return ExecutorResult(success=True, duration_seconds=0, session_id="runtime-only",
                                  returncode=0, agent_session_id=SID, provider_launched=True)

    with patch.object(thread_runner, "_build_executor_for_provider", return_value=Provider()), \
         patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
        await asyncio.wait_for(thread_runner.run_invocation(
            org_state=org, invocation_token=job.invocation_token, settings=Settings()), 15)
    org.thread_queue.acknowledge_once(job)
    scope = owner.scope
    closed, winner = new_key(scope), new_key(scope)
    assert store.reconcile(scope, closed) == Receipt("closed")
    full = store.review()
    expected = [(1, "founder", "first"), *((i, "founder", f"item {i}") for i in range(2, 18)), (18, "worker", "last")]
    assert full.projection.rows == tuple(expected)
    result = store.start(full, winner, QUESTION, PAIR)
    assert result == unit(owner, winner, "started", expected, 18)
    frozen = decisions(org)
    with closing(sqlite3.connect(org.db.path)) as db:
        for column, value in (("agent_name", "other"), ("status", "declined"), ("thread_id", "absent"),
                              ("reply_message_seq", None), ("purpose", "bootstrap"), ("purpose", "task_followup"),
                              ("consumed_at", None), ("consumed_at", b"2026-01-01")):
            ident, old = db.execute(f"SELECT id,{column} FROM thread_invocations WHERE reply_message_seq=18").fetchone()
            assert db.execute(f"UPDATE thread_invocations SET {column}=? WHERE id=?", (value, ident)).rowcount == 1
            db.commit()
            if column == "purpose":
                assert store.review().projection.rows == tuple(expected[:-1])
            else:
                denied(store.review)
            denied(store.start, full, closed, QUESTION, PAIR)
            denied(store.lookup, scope, winner)
            denied(store.reconcile, scope, winner)
            denied(store.start, short, winner, QUESTION, PAIR)
            assert store.start(short, closed, QUESTION, PAIR) == Receipt("closed")
            assert decisions(org) == frozen
            db.execute(f"UPDATE thread_invocations SET {column}=? WHERE id=?", (old, ident))
            db.commit()
            assert store.lookup(scope, winner) == result
