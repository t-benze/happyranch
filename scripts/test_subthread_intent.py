"""Disposable SQLite decisions with a synthetic, serialized authority."""
from __future__ import annotations

import hashlib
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
    assert len(expected) == 17 and state(org) == before
    assert query(org, "SELECT parent,cutoff,generation,deadline,policy FROM st_child") == [
        (parent, 18, 1, owner.live.deadline, "policy")]
    await post(client, f"/{parent}/rename", subject="renamed")
    assert store.start(review, key, QUESTION, PAIR) == store.lookup(owner.scope, key) == result
    another = new_key(owner.scope)
    fresh = store.start(store.review(), another, QUESTION, PAIR)
    check(org, another, fresh, expected + [(19, "founder", LATE)])
    assert fresh.child != result.child
    uploaded = await client.post(f"{PREFIX}/threads/{parent}/attachments?agent=founder",
                                 files={"file": ("text.txt", b"not in the snapshot", "text/plain")})
    assert uploaded.status_code == 200
    mixed = "  exact mixed @worker 漢字\n"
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
    owner.live = replace(good, rights=replace(good.rights, common=("other",)))
    narrowed = store.review()
    with pytest.raises(Unavailable):
        store.start(narrowed, new_key(owner.scope), QUESTION, PAIR)
    for bad in [replace(good, scope=replace(owner.scope, **{k: "wrong"}))
                for k in ("org", "parent", "target", "viewer")] + [
        replace(good, expires=0), replace(good, policy="new"), replace(good, allowed=False),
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
    assert query(org, "SELECT kind FROM st_event") == [("started",)]
    # With a valid scope even an existence conflict waits for content clearance.
    restored, other_key = store.review(), new_key(owner.scope)
    store.start(restored, other_key, QUESTION, PAIR)
    with pytest.raises(Conflict):
        store.start(restored, other_key, "new question", PAIR)
    store_for(org.root).mutate("create", "BLOCK_PRIOR", "Q?", str(uuid4()))
    with pytest.raises(Unavailable):
        store.start(restored, other_key, "new question", PAIR)
    with pytest.raises(Unavailable):
        store.lookup(owner.scope, key)


def reopen(org: Any, db: Database) -> Any:
    return SimpleNamespace(db=db, root=org.root, slug=org.slug)


@pytest.mark.parametrize("first,second", [("start", "start"), ("close", "start"), ("start", "close")])
async def test_writers(venue: Any, first: str, second: str) -> None:
    org, client = venue
    parent = await compose(client)
    owner = Owner(org, parent)
    store = owner.install()
    key, review = new_key(owner.scope), store.review()
    before = state(org)
    assert store.lookup(owner.scope, key) == Receipt("unknown")
    assert query(org, "SELECT * FROM st_receipt") == []
    # Two readers of identical frozen authority, no changes in this schedule.
    # Admit the late contender only after SQLite granted the first writer.
    ready, admitted = Barrier(2), Event()
    writers = []
    timeline = []
    connect = sqlite3.connect

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if sql == "BEGIN IMMEDIATE":
                timeline.append("begin")
            result = super().execute(sql, parameters)
            if sql == "BEGIN IMMEDIATE":
                writers.append(self.connection)
                timeline.append("acquired")
                admitted.set()
                if len(writers) == 1:
                    sleep(0.08)  # bounded storage latency, no wait on another owner
            return result

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

        def commit(self) -> None:
            if self is writers[0]:
                timeline.append("committing")
                super().commit()
                raise sqlite3.OperationalError("lost return")
            super().commit()

    def run(candidate: IntentStore, action: str, late: bool) -> Receipt:
        ready.wait(3)
        if late:
            assert admitted.wait(3)
        if action == "start":
            return candidate.start(review, key, QUESTION, PAIR)
        return candidate.reconcile(owner.scope, key)

    with closing(Database(org.db.path)) as other, ThreadPoolExecutor(2) as pool:
        tab = IntentStore(reopen(org, other), owner.scratch, Lock(), lambda: owner.live)
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            a = pool.submit(run, store, first, False)
            b = pool.submit(run, tab, second, True)
            with pytest.raises(Lost):
                a.result(5)
            assert query(org, "SELECT owed FROM st_budget") == ([("other",)] if first == "start" else [])
            winner = b.result(5)
        assert timeline == ["begin", "acquired", "begin", "committing", "acquired"]
        assert len(writers) == 2 and writers[0] is not writers[1]
        assert tab.reconcile(owner.scope, key) == winner
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            again = owner.open(reopen(org, db))
            again.initialize()
            assert again.lookup(owner.scope, key) == again.start(review, key, QUESTION, PAIR) == winner
        if first == "start":
            check(org, key, winner, [(1, "founder", "first")])
        else:
            assert winner == Receipt("closed")
            for table in ("st_child", "st_role", "st_budget", "st_text"):
                assert not query(org, "SELECT * FROM " + table)
        assert query(org, "SELECT kind FROM st_event") == [(winner.status,)]
        assert state(org) == before
    for _ in range(2):
        deliberate = new_key(owner.scope)
        result = store.start(review, deliberate, QUESTION, PAIR)
        check(org, deliberate, result, [(1, "founder", "first")])
    dropped = new_key(owner.scope)
    assert store.lookup(owner.scope, dropped) == Receipt("unknown")
    assert store.reconcile(owner.scope, dropped) == Receipt("closed")
    assert store.start(review, dropped, QUESTION, PAIR) == Receipt("closed")
    assert query(org, "SELECT count(*) FROM st_receipt") == [(4,)]
    assert query(org, "SELECT count(DISTINCT child) FROM st_child") == [(2 + int(first == "start"),)]
    assert state(org) == before


def original(org: Any) -> tuple:
    # Compare all ordinary tables, including empty retry/chain relations.
    schema = query(org, "SELECT * FROM sqlite_schema WHERE name NOT GLOB 'st_*' ORDER BY name")
    return tuple(schema), tuple((table, query(org, f'SELECT * FROM "{table}"'))
                                for kind, table, *_ in schema if kind == "table")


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
    store = owner.install()
    store.initialize()
    review, key = store.review(), new_key(owner.scope)
    result = store.start(review, key, QUESTION, PAIR)
    check(org, key, result, expected)
    assert original(org) == before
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
    for damage in ("DROP TABLE st_text; DROP TABLE st_role; DROP TABLE st_budget; DROP TABLE st_child;"
                   "DROP TABLE st_event; DROP TABLE st_receipt; DROP TABLE st_occupancy; DROP TABLE st_version",
                   "DROP INDEX st_distinct",
                   "DROP INDEX st_distinct; CREATE UNIQUE INDEX st_distinct ON st_role(agent,intent)",
                   "CREATE TRIGGER corrupt AFTER INSERT ON st_receipt BEGIN SELECT 1; END",
                   "DROP TABLE st_text", "DROP TABLE st_text; CREATE TABLE st_text(intent TEXT PRIMARY KEY)",
                   "DELETE FROM st_occupancy WHERE prefix='a'",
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
    assert original(org) == before
    # A current open parent with a guest is still ineligible, even if its
    # transcript and review bytes agree.
    db.execute("""INSERT INTO thread_guests(guest_id,thread_id,app_id,label_ordinal,state,read_from_seq,
        created_by,created_at,expires_at) VALUES('new',?,'codex_desktop',1,'joined',19,'founder','a','b')""",
               (parent,))
    db.commit()
    with pytest.raises(Unavailable):
        store.lookup(owner.scope, key)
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
            result = super().execute(sql, parameters)
            if sql.startswith(fault):
                raise ValueError("synthetic")
            return result

        def executemany(self, sql: str, parameters: Any) -> Any:
            result = super().executemany(sql, parameters)
            if sql.startswith(fault):
                raise ValueError("synthetic")
            return result

        def close(self) -> None:
            observed.append("close")
            super().close()
            if fault == "cursor":
                raise sqlite3.OperationalError()

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            cursor = super().cursor(Cursor)
            cursors.append(cursor)
            return cursor

        def commit(self) -> None:
            if fault == "before":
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
        if fault == "factory":
            def broken(cursor: sqlite3.Cursor, row: tuple) -> tuple:
                if len(row) == 4:
                    raise ValueError("synthetic")
                return row
            c.row_factory = broken
        return c

    fault = "CREATE TABLE st_role"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Unavailable):
        owner.open().initialize()
    assert not query(org, "SELECT name FROM sqlite_schema WHERE name GLOB 'st_*'")
    store = owner.install()
    review, key = store.review(), new_key(owner.scope)

    def send() -> Receipt:
        return store.start(review, key, QUESTION, PAIR)

    empty_ranges = query(org, "SELECT * FROM st_occupancy ORDER BY prefix")
    for fault in ("factory", "budget", "cursor", "before", "UPDATE st_occupancy",
                  *("INSERT INTO st_" + table for table in ("receipt", "role", "text", "child", "event", "budget"))):
        observed.clear()
        with patch.object(sqlite3, "connect", factory), pytest.raises(Unavailable) as error:
            send()
        assert str(error.value) == "history_unavailable" and observed[-1] == "restore"
        assert "close" in observed and not db.in_transaction
        assert tuple(db.execute("PRAGMA busy_timeout").fetchone()) == busy
        if fault == "budget":
            assert "interrupted" in observed
        with pytest.raises(sqlite3.ProgrammingError):
            handles[-1].cursor()
        for table in ("receipt", "role", "text", "child", "event", "budget"):
            assert query(org, "SELECT * FROM st_" + table) == []
        assert query(org, "SELECT * FROM st_occupancy ORDER BY prefix") == empty_ranges
        with closing(connect(db.path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()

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
        with pytest.raises(Unavailable):
            send()
        assert db.in_transaction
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
    fault = "hook"
    with patch.object(sqlite3, "connect", factory), pytest.raises(Lost):
        send()
    with pytest.raises(sqlite3.ProgrammingError):
        handles[-1].cursor()
    assert store.lookup(owner.scope, key) == send()
    assert query(org, "SELECT kind FROM st_event ORDER BY kind") == [("closed",), ("started",), ("started",), ("started",)]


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

    for table in ("st_text", "st_budget", "st_role", "st_event", "st_receipt", "st_child"):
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
    remaining = 1048576 - len(b"first")
    while remaining:
        n = min(98304, remaining)
        append("x" * (n - 4) + "😀")
        remaining -= n
    freeze()
    append("z")
    db.commit()
    with pytest.raises(Unavailable):
        store.review()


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
        check(source, key, result, [(1, "founder", "row 1"), (2, "worker", "row 2")])
        assert original(source) == before
    with closing(Database(path)) as db:
        source = reopen(source, db)
        assert owner.open(source).lookup(owner.scope, key) == result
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
    substitute(changed)
    with pytest.raises(Unavailable):
        store.reconcile(owner.scope, key)
    check(org, key, result, expected)


def decisions(org: Any) -> tuple:
    return tuple(query(org, "SELECT * FROM st_" + table + " ORDER BY 1,2")
                 for table in ("receipt", "event", "budget", "text", "role", "child"))


@pytest.mark.parametrize("status", ["closed", "started"])
async def test_selective_loss(venue: Any, status: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    key, sibling = new_key(owner.scope), new_key(owner.scope)
    before = original(org)
    survivor = store.start(review, sibling, QUESTION, PAIR)
    check(org, sibling, survivor, [(1, "founder", "first")])
    retained = decisions(org)
    result = (store.reconcile(owner.scope, key) if status == "closed"
              else store.start(review, key, QUESTION, PAIR))
    assert result.status == status and store.lookup(owner.scope, key) == result
    digest = hashlib.sha256(key.encode()).hexdigest()
    with closing(sqlite3.connect(org.db.path)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        if status == "started":
            for table in ("role", "text", "budget", "child"):
                assert c.execute("DELETE FROM st_" + table + " WHERE intent=?", (digest,)).rowcount > 0
        assert c.execute("DELETE FROM st_event WHERE intent=?", (digest,)).rowcount == 1
        assert c.execute("DELETE FROM st_receipt WHERE intent=?", (digest,)).rowcount == 1
        c.commit()
    assert decisions(org) == retained
    ranges = query(org, "SELECT * FROM st_occupancy ORDER BY prefix")
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            again = owner.open(reopen(org, db))
            again.initialize()
            for operation in (again.lookup, again.reconcile):
                with pytest.raises(Unavailable):
                    operation(owner.scope, key)
            with pytest.raises(Unavailable):
                again.start(review, key, QUESTION, PAIR)
            assert not db.in_transaction
        assert decisions(org) == retained and original(org) == before
        assert query(org, "SELECT * FROM st_occupancy ORDER BY prefix") == ranges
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

    for valid in ("2026-01-01", "2026-01-01T12:34:56.123456+08:00", prefix[:-1]):
        stamp(valid)
        assert org.db.list_thread_participants(parent)
        review, key = store.review(), new_key(owner.scope)
        assert review.projection.members == (("worker", valid),)
        result = store.start(review, key, QUESTION, PAIR)
        check(org, key, result, [(1, "founder", "first")])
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

    def observe() -> tuple:
        owner.live = b
        before = state(org), decisions(org)
        assert store.lookup(b.scope, new_key(b.scope)) == Receipt("unknown")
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
    groups: dict[str, list[str]] = {}
    for _ in range(16 * 32 + 1):
        key = new_key(owner.scope)
        prefix = hashlib.sha256(key.encode()).hexdigest()[0]
        group = groups.setdefault(prefix, [])
        group.append(key)
        if len(group) == 33:
            break
    for key in group[:32]:
        assert store.reconcile(owner.scope, key) == Receipt("closed")
    assert store.lookup(owner.scope, group[0]) == Receipt("closed")
    extra = group[32]
    assert store.lookup(owner.scope, extra) == Receipt("unknown")
    before = decisions(org)
    with pytest.raises(Unavailable):
        store.reconcile(owner.scope, extra)
    with pytest.raises(Unavailable):
        store.start(review, extra, QUESTION, PAIR)
    assert decisions(org) == before
    fresh = next(keys[0] for p, keys in groups.items() if p != prefix)
    check(org, fresh, store.start(review, fresh, QUESTION, PAIR), [(1, "founder", "first")])
