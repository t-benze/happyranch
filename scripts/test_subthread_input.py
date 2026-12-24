"""Synthetic S1 R controls. No lifespan, network, provider or live keyring."""
from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest

from runtime.config import Settings
from runtime.daemon import thread_runner
from runtime.daemon.subthread_input import Admission, Reply, SubthreadAttempt
from runtime.infrastructure.subthread_history import Rights, SubthreadHistory, Unavailable
from runtime.models import TaskRecord, TaskStatus, ThreadMessageKind
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.thread_move import current_thread_preparation
from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from scripts.test_agent_retirement import fixture, PREFIX

LEAD = "worker"
QUESTION = "  Q?\n漢字 e\u0301 "
LATE = "fresh-only-19"
SID = "parent-only-session"


@pytest.fixture
async def venue(tmp_path: Path) -> Any:
    with patch.object(OSKeyring, "read", return_value=b"s" * 32):
        async with fixture(tmp_path / "org", second_slug="beta") as (org, client):
            store_for(org.root).mutate("create", "TEST_ONLY", "private-canary", str(uuid4()))
            write_canonical_instruction_pair(org.root / "workspaces" / LEAD, "Ambient-only.\n")
            yield org, client


async def post(client: Any, path: str, **body: Any) -> dict:
    response = await client.post(f"{PREFIX}/threads{path}", json=body)
    assert response.status_code == 200, response.status_code
    return response.json()


async def compose(client: Any, first: str = "first", **extra: Any) -> str:
    return (await post(client, "", subject="private", recipients=[LEAD],
                       body_markdown=first, **extra))["thread_id"]


def rights(parent: str) -> Rights:
    return Rights("alpha", parent, "founder", 1, LEAD, ("keeper", "other"), ("keeper", "other"))


def read_all(owner: Any) -> list[tuple[int, str, str]]:
    cursor = None
    rows: dict[int, tuple[str, bytes]] = {}
    for _ in range(128):
        data = owner.page(cursor)
        assert len(data) <= 65536
        page = json.loads(data)
        assert 0 < len(page["rows"]) <= 200
        for part in page["rows"]:
            seq, speaker = part["seq"], part["speaker"]
            previous, body = rows.get(seq, (speaker, b""))
            assert previous == speaker and part["offset"] == len(body)
            assert seq >= max(rows, default=0) and part["text"]
            rows[seq] = speaker, body + part["text"].encode()
        cursor = page["next"]
        if cursor is None:
            assert page["end"] is True
            return [(seq, name, text.decode()) for seq, (name, text) in rows.items()]
        assert not page["end"]
    raise AssertionError("no end")


def attempt(history: SubthreadHistory, **changes: Any) -> SubthreadAttempt:
    grant = Admission(history.digest, "child", "try1", ("keeper",), QUESTION,
                      "opening", "keeper", 2, ())
    return SubthreadAttempt(history, lambda: replace(grant, **changes))


def state(org: Any) -> tuple:
    return (org.thread_queue.size, *(tuple(map(tuple, org.db.execute("SELECT * FROM " + table)))
            for table in ("thread_participants", "thread_invocations", "thread_messages",
                          "thread_reply_delivery_state", "tasks", "session_token_usage", "audit_log")))


async def parent_run(org: Any, client: Any, parent: str, seq: int, *, dispatch: bool = False) -> dict:
    job = await asyncio.wait_for(org.thread_queue.get(), 2)
    token = job.invocation_token
    loop = asyncio.get_running_loop()
    calls = []

    class Provider:
        def run(self, **kwargs: Any) -> ExecutorResult:
            calls.append(kwargs)
            owner = current_thread_preparation()
            assert owner and owner.claim
            owner.retry_schedule("provider", ())
            owner.before_selflaunch()
            kwargs["on_started"](424242)
            if dispatch:
                request = post(client, f"/{parent}/dispatch", thread_id=parent, dispatcher=LEAD,
                               invocation_token=token, brief="task-only brief")
                task = asyncio.run_coroutine_threadsafe(request, loop).result(5)
                assert task["system_message_seq"] == 2
                assert org.db.get_invocation_any_status(token).dispatched_task_id == task["task_id"]
            action = "reply" if seq == 1 else "decline"
            body = {"body_markdown": "internal"} if seq == 1 else {}
            callback = post(client, f"/{parent}/{action}", thread_id=parent, speaker=LEAD,
                            invocation_token=token, in_response_to_seq=seq, **body)
            result = asyncio.run_coroutine_threadsafe(callback, loop).result(5)
            if seq != 1:
                assert result["status"] == "declined"
            status = "consumed" if seq == 1 else "declined"
            assert org.db.get_invocation_any_status(token).status == status
            return ExecutorResult(success=True, duration_seconds=0, session_id="runtime-only",
                                  returncode=0, agent_session_id=SID, provider_launched=True)

    with patch.object(thread_runner, "_build_executor_for_provider", return_value=Provider()), \
         patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
        await asyncio.wait_for(thread_runner.run_invocation(
            org_state=org, invocation_token=token, settings=Settings()), 15)
    org.thread_queue.acknowledge_once(job)
    assert org.db.get_thread_session(parent, LEAD) == (SID, seq)
    assert org.db.get_thread_max_message_seq(parent) == (3 if dispatch else max(2, seq))
    assert org.db.get_reply_delivery_state(parent, LEAD).acknowledged_through_seq == seq
    call, = calls
    return call


async def seed(org: Any, client: Any, excluded: int) -> tuple:
    parent = await compose(client, "oldest")
    await parent_run(org, client, parent, 1)
    return parent, await through_eighteen(org, client, parent, excluded)


async def through_eighteen(org: Any, client: Any, parent: str, excluded: int) -> list:
    expected = [(1, "founder", "oldest"), (2, LEAD, "internal")]
    org.db.insert_task(TaskRecord(id="TASK-003", assigned_agent=LEAD, brief="Private task",
                                  status=TaskStatus.IN_PROGRESS))
    org.sessions.set_active("TASK-003", LEAD, "task-only", org_slug=org.slug)
    for i in range(3, 19):
        if i == excluded:
            await post(client, f"/{parent}/send", composer=LEAD, task_id="TASK-003",
                       session_id="task-only", body_markdown="from-task")
        else:
            text = f" section {i} @worker\n"
            await post(client, f"/{parent}/send", body_markdown=text)
            expected.append((i, "founder", text))
    return expected


@pytest.mark.parametrize("excluded", [12, 4])
async def test_parent_and_children(venue: Any, excluded: int) -> None:
    org, client = venue
    parent, expected = await seed(org, client, excluded)
    old = SubthreadHistory(org, lambda: rights(parent))
    assert old.cutoff == 18 and read_all(old) == expected
    await post(client, f"/{parent}/send", body_markdown=LATE)
    call = await parent_run(org, client, parent, 19)
    assert LATE in call["prompt"] and call["resume_session_id"] == SID
    verify_private_reads(org, parent, expected, old, SID)
    await post(client, f"/{parent}/send", body_markdown="next")
    assert (await parent_run(org, client, parent, 20))["resume_session_id"] == SID


def verify_private_reads(org: Any, parent: str, expected: list, old: SubthreadHistory, sid: str) -> int:
    before = state(org)
    fresh = SubthreadHistory(org, lambda: rights(parent))
    new = expected + [(19, "founder", LATE)]
    observed = read_all(fresh)
    assert fresh.cutoff == 19 and observed == new
    a = Reply("child", "r1", "keeper", "oldest")
    lead = Reply("child", "r2", LEAD, "section 18")
    peer = Reply("peer", "p1", "keeper", "peer-only")

    def verify(turn: SubthreadAttempt, rows: list, phase: str, speaker: str, replies: list) -> bytes:
        data = turn.render()
        assert json.loads(data) == dict(
            question=QUESTION, discussion=replies[0].discussion if replies else "child",
            lead=LEAD, invitees=["keeper"], speaker=speaker, phase=phase,
            remaining=2 if phase == "opening" else 1,
            replies=[dict(id=r.id, speaker=r.speaker, text=r.text) for r in replies],
            history=[dict(seq=i, speaker=s, text=t) for i, s, t in rows], omitted=0)
        if rows == expected:
            assert all(marker.encode() not in data for marker in (LATE, "from-task", "peer-only", sid))
        assert read_all(turn) == rows
        return data

    first = verify(attempt(old), expected, "opening", "keeper", [])
    with pytest.raises(ValueError, match="pre-accept"):
        assert verify(attempt(old, attempt="reject"), expected, "opening", "keeper", []) == first
        raise ValueError("pre-accept")
    assert verify(attempt(old, attempt="retry"), expected, "opening", "keeper", []) == first
    for history, rows, child, prefix in ((old, expected, "child", (a,)),
                                         (fresh, new, "peer", (peer,))):
        turn = attempt(history, discussion=child, phase="follow_up", speaker=LEAD,
                       remaining=1, replies=prefix, nominating_reply_id=prefix[0].id)
        verify(turn, rows, "follow_up", LEAD, list(prefix))
    verify(attempt(old, phase="summary", speaker=LEAD, remaining=1, replies=(a, lead)),
           expected, "summary", LEAD, [a, lead])
    with pytest.raises(AssertionError):
        verify(attempt(fresh), expected, "opening", "keeper", [])
    with pytest.raises(Unavailable):
        attempt(old, phase="summary", speaker=LEAD, replies=(peer,)).render()
    assert state(org) == before
    return len(observed)


@pytest.mark.parametrize("start,decline", [
    ("original", False), ("talk", True), ("original", True), ("five", False), ("dream", False),
])
async def test_upgraded_history(venue: Any, tmp_path: Path, start: str, decline: bool) -> None:
    import sqlite3
    from contextlib import closing
    from types import SimpleNamespace

    from runtime.infrastructure.database import Database

    org, _ = venue
    path = tmp_path / "historical.db"
    parent = "THR-001"
    live = rights(parent)
    payload = dict(subject="original", initial_recipients=[LEAD], forwarded_from_id=None)
    if start != "original":
        payload.update(composed_by="founder", composed_from_task_id=None)
    if start in ("talk", "dream"):
        payload[f"composed_from_{start}_id"] = None
    # Retained columns before the additive composer and task-send migrations.
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            CREATE TABLE threads(id TEXT PRIMARY KEY, subject TEXT, started_at TEXT, archived_at TEXT,
                status TEXT, forwarded_from_id TEXT, forwarded_from_kind TEXT, turn_cap INTEGER,
                turns_used INTEGER, summary TEXT, transcript_path TEXT);
            CREATE TABLE thread_messages(id INTEGER PRIMARY KEY, thread_id TEXT, seq INTEGER, speaker TEXT,
                kind TEXT, body_markdown TEXT, addressed_to_json TEXT, decline_reason TEXT,
                system_payload_json TEXT, created_at TEXT);
            CREATE TABLE audit_log(id INTEGER PRIMARY KEY, task_id TEXT, agent TEXT, action TEXT,
                payload TEXT, timestamp TEXT);
            INSERT INTO threads VALUES('THR-001','original','2026-01-01',NULL,'open',NULL,NULL,500,0,NULL,NULL);
        """)
        conn.execute("INSERT INTO audit_log VALUES(NULL,?,'founder','thread_started',?,'2026-01-01')",
                     (parent, json.dumps(payload)))
        records = [(1, "founder", "message", "first", None, [LEAD])]
        if decline:
            records.extend([(2, LEAD, "decline", None, "private reason", None),
                            (3, "founder", "message", "third 漢", None, ["@all"])])
        for seq, actor, kind, text, reason, address in records:
            conn.execute("INSERT INTO thread_messages VALUES(NULL,?,?,?,?,?,?,?,NULL,'2026-01-01')",
                         (parent, seq, actor, kind, text, json.dumps(address) if address else None, reason))
            conn.execute("INSERT INTO audit_log VALUES(NULL,?,?,'thread_message_sent',?,'2026-01-01')",
                         (parent, actor, json.dumps(dict(seq=seq, kind=kind, addressed_to=address))))
        conn.commit()

    with closing(Database(path)) as db:
        db.add_thread_participant(parent, LEAD, added_by="founder")
        source = SimpleNamespace(db=db, root=org.root, slug=org.slug)
        expected = [(1, "founder", "first")]
        if decline:
            expected.append((3, "founder", "third 漢"))
        old = SubthreadHistory(source, lambda: live)
        assert old.cutoff == expected[-1][0]
        assert db.rename_thread_with_audit(parent, subject="renamed")
        later = db.append_thread_message(thread_id=parent, speaker="founder",
                                         kind=ThreadMessageKind.MESSAGE, body_markdown="later")
        db.insert_audit_log(task_id=parent, agent="founder", action="thread_message_sent",
                            payload=dict(seq=later, kind="message"))
        assert read_all(old) == expected
        envelope = dict(question=QUESTION, discussion="child", lead=LEAD, invitees=["keeper"],
                        speaker="keeper", phase="opening", remaining=2, replies=[],
                        history=[dict(seq=i, speaker=s, text=t) for i, s, t in expected], omitted=0)
        for name in ("first", "retry"):
            turn = attempt(old, attempt=name)
            assert turn.render() == json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()
            assert read_all(turn) == expected
        assert read_all(SubthreadHistory(source, lambda: live)) == expected + [(later, "founder", "later")]
        live = replace(live, generation=2)
        with pytest.raises(Unavailable):
            attempt(old).render()


async def test_history_conflicts(venue: Any) -> None:
    org, client = venue
    db = org.db
    parent = await compose(client)
    db.append_thread_message(thread_id=parent, speaker=LEAD, kind=ThreadMessageKind.DECLINE,
                             decline_reason="private reason")
    db.insert_audit_log(task_id=parent, agent=LEAD, action="thread_message_sent",
                        payload=dict(seq=2, kind="decline", addressed_to=None))
    await post(client, f"/{parent}/send", body_markdown="third")
    start = dict(subject="private", initial_recipients=[LEAD], forwarded_from_id=None)
    modern = dict(start, composed_by="founder", composed_from_task_id=None)

    def change_start(data: dict) -> None:
        db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND action='thread_started'",
                   (json.dumps(data), parent))
        db.commit()

    change_start(start)
    old = SubthreadHistory(org, lambda: rights(parent))
    ready = attempt(old)
    ready.render()

    def refused() -> None:
        with pytest.raises(Unavailable):
            SubthreadHistory(org, lambda: rights(parent))
        with pytest.raises(Unavailable):
            old.page()
        with pytest.raises(Unavailable):
            ready.page()
        with pytest.raises(Unavailable):
            attempt(old).render()
        assert not db.in_transaction

    for bad in (dict(start, composed_by="founder"), dict(start, composed_from_task_id=None),
                dict(start, composed_from_talk_id=None), dict(start, forwarded_from_id="THR-009"),
                dict(start, initial_recipients=[]), dict(start, initial_recipients=[None]),
                dict(modern, composed_by=LEAD), dict(modern, composed_from_task_id="TASK-009"),
                dict(modern, composed_from_talk_id="TALK-001"), dict(modern, composed_from_dream_id="DRM-001"),
                dict(modern, composed_from_talk_id=None, composed_from_dream_id=None)):
        change_start(bad)
        refused()
    change_start(start)
    third = "action='thread_message_sent' AND json_extract(payload,'$.seq')=3"
    original_send = db.execute(f"SELECT payload FROM audit_log WHERE {third}").fetchone()[0]
    for table, column, where, wrong, original in (
        ("threads", "composed_by", "1", LEAD, "founder"),
        ("threads", "composed_from_task_id", "1", "TASK-001", None),
        ("threads", "forwarded_from_id", "1", "THR-009", None),
        ("thread_messages", "speaker", "seq=1", LEAD, "founder"),
        ("thread_messages", "body_markdown", "seq=1", " ", "first"),
        ("thread_messages", "sent_from_task_id", "seq=1", "TASK-001", None),
        ("thread_messages", "kind", "seq=2", "message", "decline"),
        ("thread_messages", "speaker", "seq=2", "other", LEAD),
        ("thread_messages", "decline_reason", "seq=2", None, "private reason"),
        ("audit_log", "agent", "action='thread_started'", LEAD, "founder"),
        ("audit_log", "payload", third, json.dumps(dict(seq=3, kind="decline")), original_send),
        ("audit_log", "action", "action='thread_started'", "missing", "thread_started"),
        ("audit_log", "action", "action='thread_message_sent' AND agent='founder'", "missing", "thread_message_sent"),
        ("audit_log", "action", "action='thread_message_sent' AND agent='worker'", "missing", "thread_message_sent"),
    ):
        target = db.execute(f"SELECT rowid FROM {table} WHERE {where} ORDER BY rowid LIMIT 1").fetchone()[0]
        sql = f"UPDATE {table} SET {column}=? WHERE rowid=?"
        db.execute(sql, (wrong, target))
        db.commit()
        refused()
        db.execute(sql, (original, target))
        db.commit()
    for seq, kind, actor in ((2, "message", LEAD), (2, "decline", "other"), (4, "decline", LEAD),
                             (3, "decline", LEAD), (2, "system", LEAD)):
        db.execute("UPDATE audit_log SET agent=?,payload=? WHERE task_id=? AND action='thread_message_sent' "
                   "AND agent!='founder'", (actor, json.dumps(dict(seq=seq, kind=kind, addressed_to=None)), parent))
        db.commit()
        refused()
    db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND agent=? AND action='thread_message_sent'",
               (json.dumps(dict(seq=2, kind="decline", addressed_to=None)), parent, LEAD))
    db.commit()
    for actor, action, payload in (("founder", "thread_started", start),
                                   (LEAD, "thread_message_sent", dict(seq=2, kind="decline", addressed_to=None))):
        db.insert_audit_log(task_id=parent, agent=actor, action=action, payload=payload)
        refused()
        db.execute("DELETE FROM audit_log WHERE id=(SELECT max(id) FROM audit_log WHERE task_id=?)", (parent,))
        db.commit()
    assert read_all(old) == [(1, "founder", "first"), (3, "founder", "third")]


async def test_retired_addressing(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    await post(client, f"/{parent}/send", body_markdown="second")
    history = SubthreadHistory(org, lambda: rights(parent))
    org.db.execute("UPDATE thread_messages SET addressed_to_json=? WHERE thread_id=?",
                   ('["worker"]', parent))
    org.db.commit()
    expected = [(1, "founder", "first"), (2, "founder", "second")]
    assert read_all(history) == expected
    assert read_all(SubthreadHistory(org, lambda: rights(parent))) == expected


@pytest.mark.parametrize("fresh", [False, True])
async def test_audited_parent_rename(venue: Any, fresh: bool) -> None:
    org, client = venue
    parent = await compose(client)
    old = SubthreadHistory(org, lambda: rights(parent))
    await post(client, f"/{parent}/rename", subject="中間")
    await post(client, f"/{parent}/send", body_markdown="later")
    await post(client, f"/{parent}/rename", subject="final")
    before = state(org)
    expected = [(1, "founder", "first"), (2, "founder", "later")]
    if fresh:
        assert read_all(SubthreadHistory(org, lambda: rights(parent))) == expected
    else:
        assert read_all(old) == expected[:1]
    assert state(org) == before


async def test_broken_parent_rename(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    # A matching original and current title must not mask a broken chain.
    await post(client, f"/{parent}/rename", subject="middle")
    await post(client, f"/{parent}/rename", subject="private")
    intact = SubthreadHistory(org, lambda: rights(parent))
    assert read_all(intact) == [(1, "founder", "first")]
    db = org.db
    last = db.execute("SELECT max(id) FROM audit_log WHERE task_id=? AND action='thread_renamed'",
                      (parent,)).fetchone()[0]
    for actor, previous, current in (
        ("other", "middle", "private"),
        ("founder", "wrong", "private"),
        ("founder", "middle", "wrong"),
    ):
        db.execute("UPDATE audit_log SET agent=?, payload=? WHERE id=?",
                   (actor, json.dumps(dict(old_subject=previous, new_subject=current)), last))
        db.commit()
        with pytest.raises(Unavailable):
            SubthreadHistory(org, lambda: rights(parent))
        with pytest.raises(Unavailable):
            attempt(intact).render()


async def test_reply_after_dispatch(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    await parent_run(org, client, parent, 1, dispatch=True)
    before = state(org)
    history = SubthreadHistory(org, lambda: rights(parent))
    assert read_all(history) == [(1, "founder", "first"), (3, LEAD, "internal")]
    assert state(org) == before


async def test_content_deadline(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    history = SubthreadHistory(org, lambda: rights(parent))
    # A timeout on the outer future must fail the test, then release and join.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store_for(org.root)._mutex:
            pending = pool.submit(history.page)
            with pytest.raises(Unavailable):
                pending.result(timeout=5)
    assert read_all(history) == [(1, "founder", "first")]


@pytest.mark.parametrize(("target", "source", "allowed"), [
    ("other", "a", True), ("keeper", "a", False), (LEAD, "missing", False), (LEAD, None, False),
])
async def test_opening_nomination(venue: Any, target: str, source: str | None, allowed: bool) -> None:
    org, client = venue
    parent = await compose(client)
    history = SubthreadHistory(org, lambda: rights(parent))
    replies = (Reply("child", "a", "keeper", "first answer"), Reply("child", "b", "other", "second answer"))

    def render() -> bytes:
        return attempt(history, invitees=("keeper", "other"), phase="follow_up", speaker=target,
                       remaining=1, replies=replies, nominating_reply_id=source).render()

    if allowed:
        data = json.loads(render())
        assert data["speaker"] == target and [r["id"] for r in data["replies"]] == ["a", "b"]
    else:
        with pytest.raises(Unavailable):
            render()


async def test_second_nomination(venue: Any) -> None:
    org, client = venue
    parent = await compose(client)
    history = SubthreadHistory(org, lambda: rights(parent))
    prefix = (Reply("child", "a", "keeper", "first"), Reply("child", "l", LEAD, "follow-up"))
    with pytest.raises(Unavailable):
        attempt(history, phase="follow_up", speaker="other", invitees=("keeper", "other"),
                remaining=0, replies=prefix, nominating_reply_id="a").render()
    turn = attempt(history, phase="follow_up", speaker="keeper", remaining=0,
                   replies=prefix, nominating_reply_id="l")
    assert json.loads(turn.render())["speaker"] == "keeper"


async def test_scale_and_limits(venue: Any) -> None:
    from runtime.infrastructure.subthread_history import _AUDIT, _MESSAGES

    org, client = venue
    db = org.db
    parent = await compose(client)
    expected = [(1, "founder", "first")]

    def history() -> SubthreadHistory:
        return SubthreadHistory(org, lambda: rights(parent))

    def add(text: str) -> None:
        i = len(expected) + 1
        # Large pre-existing DB image, same native sender and sequence audit.
        db.execute("""INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
                      VALUES(?,?,'founder','message',?,'2026-10-01')""", (parent, i, text))
        db.insert_audit_log_uncommitted(task_id=parent, agent="founder", action="thread_message_sent",
                                        payload={"seq": i, "kind": "message"})
        expected.append((i, "founder", text))

    for count in (199, 200, 201, 999, 1000, 1001, 1002):
        while len(expected) < count:
            add(f"  #{len(expected)} **@keeper** 中 e\u0301 👋\n")
        db.commit()
        assert read_all(history()) == expected
    for query, args, indexes in (
        (_AUDIT, (parent, 16385), ["idx_audit_log_task_id"]),
        (_MESSAGES, (98305, parent, 1002, 4097),
         ["idx_thread_messages_thread_seq", "idx_thread_invocations_reply_message"]),
    ):
        plan = " ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + query, args))
        assert all(i in plan for i in indexes) and "SCAN " not in plan and "TEMP B-TREE" not in plan
    for size in (65535, 65536, 65537, 98303, 98304):
        add("a" * (size - 4) + "😀")
        db.commit()
        assert read_all(history()) == expected
    add("😀" * 24576)
    add('\\"\n\x01' * 20000)
    remaining = 1048575 - sum(len(t.encode()) for _, _, t in expected)
    while remaining:
        length = min(98304, remaining)
        add("x" * length)
        remaining -= length
    db.commit()
    assert read_all(history()) == expected
    add("z")
    db.commit()
    full = history()
    frozen = expected.copy()
    child = attempt(full)
    rendered = json.loads(child.render())
    assert rendered["omitted"] > 0
    assert rendered["history"] == [dict(seq=i, speaker=s, text=t)
                                   for i, s, t in expected[rendered["omitted"]:]]
    assert read_all(child) == expected
    add("z")
    db.commit()
    with pytest.raises(Unavailable):
        history()
    assert read_all(full) == frozen
    # An oversized row alone also refuses. The still-live exception must
    # not pin a read transaction or prevent the next writer.
    parent = await compose(client)
    expected = [(1, "founder", "first")]
    add("x" * 98305)
    db.commit()
    with pytest.raises(Unavailable) as error:
        history()
    assert error.value and not db.in_transaction
    await post(client, f"/{parent}/send", body_markdown="writer progress")
    assert db.get_thread_max_message_seq(parent) == 3


async def test_continuations_and_assembly(venue: Any) -> None:
    org, client = venue
    parent = await compose(client, "😀" * 22000)
    live = rights(parent)
    history = SubthreadHistory(org, lambda: live)
    grant = Admission(history.digest, "child", "first", ("keeper",), QUESTION,
                      "opening", "keeper", 2, ())
    turn = SubthreadAttempt(history, lambda: grant)
    with pytest.raises(Unavailable):
        turn.page()
    turn.render()
    first = json.loads(turn.page())
    cursor = first["next"]
    assert cursor and first["rows"][0]["offset"] == 0 and not first["end"]
    other = attempt(history, attempt="different")
    other.render()
    for malformed in (cursor, b"wrong", 1, {}, "1:1", "z" * 100000):
        with pytest.raises(Unavailable):
            other.page(malformed)
    with pytest.raises(Unavailable):
        history.page(cursor)
    grant = replace(grant, attempt="revoked")
    with pytest.raises(Unavailable):
        turn.page(cursor)
    second = json.loads(other.page())["next"]
    assert second and json.loads(other.page(second))["end"]
    with pytest.raises(Unavailable):
        other.page(second)
    with patch("runtime.infrastructure.subthread_history.monotonic", return_value=float("inf")):
        with pytest.raises(Unavailable):
            history.page()
    for tries in (126, 127, 128):
        budget = SubthreadHistory(org, lambda: live)
        for _ in range(tries):
            with pytest.raises(Unavailable):
                budget.page("misaligned:1")
        if tries == 128:
            with pytest.raises(Unavailable):
                budget.page()
        else:
            assert json.loads(budget.page())["next"]
    for change in (dict(question=" "), dict(invitees=()), dict(invitees=(LEAD,)),
                   dict(invitees=("keeper", "keeper")), dict(invitees=("guest:G-1",)),
                   dict(speaker="other"), dict(phase="summary"), dict(phase="follow_up"),
                   dict(digest="foreign"), dict(remaining=3), dict(remaining=-1)):
        with pytest.raises(Unavailable):
            attempt(history, **change).render()
    # Independently account for the complete serialized mandatory envelope.
    for phase in ("opening", "follow_up", "summary"):
        prefix = [] if phase == "opening" else [dict(id="r", speaker="keeper", text="answer")]
        speaker = "keeper" if not prefix else LEAD
        remaining = 1 if phase == "follow_up" else 0
        mandatory = dict(question="", discussion="child", lead=LEAD, invitees=["keeper"],
                         speaker=speaker, phase=phase, remaining=remaining, replies=prefix, history=[], omitted=1)
        size = len(json.dumps(mandatory, separators=(",", ":")).encode())
        for delta in (-1, 0, 1):
            question = '"\n' * 50000 + "z" * (524288 - size - 200000 + delta)
            child = attempt(history, phase=phase, speaker=speaker, remaining=remaining, question=question,
                            nominating_reply_id="r" if phase == "follow_up" else None,
                            replies=tuple(Reply("child", **r) for r in prefix))
            if delta > 0:
                with pytest.raises(ValueError, match="prompt_too_large"):
                    child.render()
            else:
                data = child.render()
                assert len(data) == 524288 + delta
                assert json.loads(data) == {**mandatory, "question": question}
    for change in (dict(org="beta"), dict(viewer="keeper"), dict(parent="THR-002"),
                   dict(lead="other"), dict(generation=2), dict(common=())):
        live = replace(rights(parent), **change)
        with pytest.raises(Unavailable):
            attempt(history).render()
    live = replace(rights(parent), common=())
    narrowed = SubthreadHistory(org, lambda: live)
    assert read_all(narrowed) == [(1, "founder", "😀" * 22000)]
    with pytest.raises(Unavailable):
        attempt(narrowed).render()
    live = rights(parent)
    protected = attempt(history)
    protected.render()
    store_for(org.root).mutate("replace", "TEST_ONLY", "Q?", str(uuid4()))
    with pytest.raises(Unavailable):
        protected.page()
    store_for(org.root).mutate("replace", "TEST_ONLY", "😀😀", str(uuid4()))
    with pytest.raises(Unavailable):
        history.page()
    with pytest.raises(Unavailable):
        SubthreadHistory(org, lambda: live)


async def test_reply_consumption_evidence(venue: Any) -> None:
    import sqlite3
    from contextlib import closing
    from types import SimpleNamespace

    from runtime.infrastructure.database import Database

    org, client = venue
    db = org.db
    parent = await compose(client)
    await parent_run(org, client, parent, 1)
    # Force a continuation on the same prefix as the consumed reply.
    tail = "x" * 70000
    await post(client, f"/{parent}/send", body_markdown=tail)
    expected = [(1, "founder", "first"), (2, LEAD, "internal"), (3, "founder", tail)]
    target, = db.execute("""SELECT id, consumed_at FROM thread_invocations WHERE thread_id=?
                            AND purpose='reply' AND status='consumed' AND reply_message_seq=2""", (parent,))
    key, original = target
    assert isinstance(original, str) and 0 < len(original.encode()) <= 128

    def review(source: Any = org) -> SubthreadHistory:
        return SubthreadHistory(source, lambda: rights(parent))

    def store(value: str | bytes | None, storage: str) -> None:
        assert db.execute("UPDATE thread_invocations SET consumed_at=? WHERE id=?", (value, key)).rowcount == 1
        db.commit()
        row = db.execute("SELECT typeof(consumed_at), consumed_at FROM thread_invocations WHERE id=?",
                         (key,)).fetchone()
        assert tuple(row) == (storage, value) and not db.in_transaction

    boundary = "2026-01-01T00:00:00.".ljust(128, "1")
    baseline = review()
    for stamp in (original, "2026-01-01", "2026-01-01 01:02:03.456-05:30", boundary):
        store(stamp, "text")
        linked, = [i for i in db.list_thread_invocations(parent) if i.id == key]
        assert linked.consumed_at is not None
        current = review()
        assert current.digest == baseline.digest and read_all(current) == expected
    store(original, "text")
    intact = state(org)

    for storage, fault in (("text", ""), ("null", None), ("text", "invalid"),
                           ("blob", original.encode()), ("text", boundary + "1"),
                           ("text", boundary + "!" * 100000)):
        prior = review()
        ready = attempt(prior)
        ready.render()
        ongoing = attempt(prior)
        ongoing.render()
        first = json.loads(ongoing.page())
        cursor = first["next"]
        assert cursor and not first["end"] and first["rows"][-1]["seq"] == 3
        split = len(first["rows"][-1]["text"])
        store(fault, storage)
        before = state(org)
        with closing(Database(db.path)) as reopened:
            source = SimpleNamespace(db=reopened, root=org.root, slug=org.slug)
            for access in (review, lambda: review(source), prior.page, ready.page,
                           lambda: attempt(prior).render(), lambda: ongoing.page(cursor)):
                with pytest.raises(Unavailable, match="^history_unavailable$"):
                    access()
                assert not db.in_transaction and not reopened.in_transaction
        assert state(org) == before
        with closing(sqlite3.connect(db.path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            assert writer.execute("UPDATE thread_invocations SET consumed_at=? WHERE id=?",
                                  (original, key)).rowcount == 1
            writer.commit()
        assert state(org) == intact and read_all(review()) == expected
        assert json.loads(ongoing.page(cursor)) == dict(
            rows=[dict(seq=3, speaker="founder", offset=split, text=tail[split:])], next=None, end=True)
    await post(client, f"/{parent}/send", body_markdown="later")
    assert read_all(baseline) == expected
    assert read_all(review()) == expected + [(4, "founder", "later")]


async def test_origin_and_restrictions(venue: Any) -> None:
    from runtime.daemon.routes.artifacts import artifact_service

    org, client = venue
    db = org.db
    parent, expected = await seed(org, client, 12)

    def review() -> SubthreadHistory:
        return SubthreadHistory(org, lambda: rights(parent))

    old = review()
    for purpose in ("bootstrap", "task_followup"):
        db.execute("UPDATE thread_invocations SET purpose=? WHERE thread_id=? AND reply_message_seq=2",
                   (purpose, parent))
        db.commit()
        assert read_all(review()) == expected[:1] + expected[2:]
    db.execute("UPDATE thread_invocations SET purpose='reply' WHERE thread_id=? AND reply_message_seq=2",
               (parent,))
    db.commit()
    assert read_all(review()) == expected
    for patch_sql, restore_sql in (
        ("UPDATE thread_invocations SET agent_name='other'", "UPDATE thread_invocations SET agent_name='worker'"),
        ("UPDATE thread_invocations SET reply_message_seq=NULL WHERE status='consumed'",
         "UPDATE thread_invocations SET reply_message_seq=2 WHERE status='consumed'"),
        ("UPDATE thread_messages SET sent_from_task_id='TASK-003' WHERE seq=2",
         "UPDATE thread_messages SET sent_from_task_id=NULL WHERE seq=2"),
        ("UPDATE audit_log SET agent='other' WHERE action='thread_started'",
         "UPDATE audit_log SET agent='founder' WHERE action='thread_started'"),
        ("UPDATE audit_log SET agent='other' WHERE action='thread_message_sent' AND agent='founder'",
         "UPDATE audit_log SET agent='founder' WHERE action='thread_message_sent' AND agent='other'"),
    ):
        db.execute(patch_sql)
        db.commit()
        with pytest.raises(Unavailable):
            review()
        assert not db.in_transaction
        db.execute(restore_sql)
        db.commit()
        assert read_all(review()) == expected
    db.execute("UPDATE thread_messages SET body_markdown='changed' WHERE seq=18")
    with pytest.raises(Unavailable):
        review()
    db.commit()
    with pytest.raises(Unavailable):
        old.page()
    db.insert_audit_log(task_id=parent, agent="founder", action="thread_message_sent",
                        payload={"seq": 18, "kind": "message"})
    with pytest.raises(Unavailable):
        review()

    for extra in ({}, {"forwarded_from_id": parent}):
        result = await post(client, "/compose-as-agent", composer=LEAD, recipients=["keeper"],
                            task_id="TASK-003", session_id="task-only", subject="task",
                            body_markdown="task opener", **extra)
        opened = result["thread_id"]
        assert db.get_thread(opened).forwarded_from_id is None
        assert db.execute("SELECT sent_from_task_id FROM thread_messages WHERE thread_id=?",
                          (opened,)).fetchone()[0] is None
        with pytest.raises(Unavailable):
            SubthreadHistory(org, lambda: rights(opened))
    parent = await compose(client, forwarded_from_id=parent, forwarded_from_kind="thread")
    with pytest.raises(Unavailable):
        review()
    parent = await compose(client)
    for kind, text in (("system", "card"), ("decline", "declined"), ("message", "  ")):
        db.append_thread_message(thread_id=parent, speaker="founder",
                                 kind=ThreadMessageKind(kind), body_markdown=text)
    db.append_thread_message(thread_id=parent, speaker="founder", kind=ThreadMessageKind.MESSAGE,
                             body_markdown="restricted", system_payload={"kind_tag": "task_discussion_result"})
    artifact_service(org).store.path_for("shared.txt").write_bytes(b"file contents")
    uploaded = await client.post(f"{PREFIX}/threads/{parent}/attachments?agent=founder",
                                 files={"file": ("private.txt", b"other contents", "text/plain")})
    assert uploaded.status_code == 200
    files = [dict(attachment_id=uploaded.json()["attachment_id"]), dict(artifact_name="shared.txt")]
    await post(client, f"/{parent}/send", attachments=files)
    await post(client, f"/{parent}/send", attachments=files, body_markdown=" exact mixed @worker\n")
    with patch.object(db, "_attachments_for_messages", side_effect=AssertionError("hydration")):
        assert read_all(review()) == [(1, "founder", "first"), (7, "founder", " exact mixed @worker\n")]
    db.append_thread_message(thread_id=parent, speaker="founder", kind=ThreadMessageKind.MESSAGE,
                             body_markdown="missing evidence")
    with pytest.raises(Unavailable):
        review()


async def test_links_and_guests(venue: Any) -> None:
    from runtime.daemon.thread_breaker_scheduler import deliver_task_discussion
    from runtime.infrastructure.db.thread_guests import ThreadGuestError

    org, client = venue
    db = org.db
    parent = await compose(client)
    before = SubthreadHistory(org, lambda: rights(parent))
    tasks = ["TASK-101", "TASK-102"]
    for task in tasks:
        db.insert_task(TaskRecord(id=task, assigned_agent=LEAD, brief="Decision", status=TaskStatus.IN_PROGRESS))
        path = f"{PREFIX}/tasks/{task}/discussion"
        draft = {"question": "Thoughts?", "existing": {"thread_id": parent}}
        preview = (await client.post(path + "/preview", json=draft)).json()
        result = await client.post(path, json={**draft, "preview_digest": preview["preview_digest"],
                                              "request_key": f"{preview['expires_at']}.synthetic-request-{task}"})
        assert result.status_code == 200
    assert db.execute("SELECT count(*) FROM task_thread_links WHERE thread_id=?", (parent,)).fetchone()[0] == 2
    with pytest.raises(Unavailable):
        before.page()
    with pytest.raises(Unavailable):
        SubthreadHistory(org, lambda: rights(parent))
    forwarded = await client.post(f"{PREFIX}/threads", json=dict(
        subject="linked", body_markdown="copy", forwarded_from_id=parent,
        forwarded_from_kind="thread", recipients=[LEAD]))
    assert forwarded.status_code == 409
    with pytest.raises(ThreadGuestError, match="task_thread_history_refused"):
        db.invite_thread_guest(parent, app_id="codex_desktop")
    floor = db.get_thread_max_message_seq(parent) + 1
    db.invite_thread_guest(parent, app_id="codex_desktop", from_now=True)
    guest, start = db.execute("SELECT guest_id, read_from_seq FROM thread_guests").fetchone()
    db.replace_thread_guest_code(parent, guest)
    assert start == floor == db.execute("SELECT read_from_seq FROM thread_guests").fetchone()[0]
    db.revoke_thread_guest(parent, guest)
    for task in tasks:
        db.update_task(task, status=TaskStatus.COMPLETED)
        await deliver_task_discussion(org, task)
    assert [r[0] for r in db.execute("SELECT state FROM task_thread_links")] == ["withheld"] * 2
    parent = await compose(client)
    before = SubthreadHistory(org, lambda: rights(parent))
    db.invite_thread_guest(parent, app_id="codex_desktop", from_now=True)
    with pytest.raises(Unavailable):
        before.page()
    parent = await compose(client)
    before = SubthreadHistory(org, lambda: rights(parent))
    db.remove_thread_participant(parent, LEAD)
    db.add_thread_participant(parent, LEAD, added_by="founder")
    with pytest.raises(Unavailable):
        before.page()
    db.archive_thread_and_reset_sessions(parent, summary="closed", audit_scope_id=parent, audit_agent="founder")
    with pytest.raises(Unavailable):
        SubthreadHistory(org, lambda: rights(parent))


async def test_scan_exhaustion(venue: Any) -> None:
    org, client = venue
    db = org.db
    parent = await compose(client)

    def review() -> SubthreadHistory:
        return SubthreadHistory(org, lambda: rights(parent))

    # Between two permitted rows leave a long stretch of filtered cards.
    db.execute("""WITH RECURSIVE n(i) AS (VALUES(2) UNION ALL SELECT i+1 FROM n WHERE i<4094)
        INSERT INTO thread_messages(thread_id,seq,speaker,kind,body_markdown,created_at)
        SELECT ?,i,'founder','system','inert','2026-12-01' FROM n""", (parent,))
    db.commit()
    expected = [(1, "founder", "first")]
    for seq in (4095, 4096):
        await post(client, f"/{parent}/send", body_markdown=str(seq))
        expected.append((seq, "founder", str(seq)))
        assert read_all(review()) == expected
    await post(client, f"/{parent}/send", body_markdown="over")
    with pytest.raises(Unavailable):
        review()
    parent = await compose(client)
    count = db.execute("SELECT count(*) FROM audit_log WHERE task_id=?", (parent,)).fetchone()[0]
    db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<?)
        INSERT INTO audit_log(task_id,agent,action,timestamp)
        SELECT ?,'founder','unrelated','2026-12-01' FROM n""", (16383 - count, parent))
    db.commit()
    for _ in range(2):
        assert read_all(review()) == [(1, "founder", "first")]
        db.insert_audit_log(task_id=parent, agent="founder", action="unrelated")
    with pytest.raises(Unavailable):
        review()
    assert not db.in_transaction
    parent = await compose(client)
    for n in range(1, 129):
        db.add_thread_participant(parent, f"reader{n}", added_by="founder")
        if n in (126, 127):
            assert read_all(review()) == [(1, "founder", "first")]
    with pytest.raises(Unavailable):
        review()
    parent = await compose(client)
    for count in (127, 128, 129):
        live = replace(rights(parent), eligible=tuple(f"eligible{i}" for i in range(count)), common=())
        if count > 128:
            with pytest.raises(Unavailable):
                SubthreadHistory(org, lambda: live)
        else:
            assert read_all(SubthreadHistory(org, lambda: live)) == [(1, "founder", "first")]

    # Legal JSON whitespace lets us hit exact payload budgets without
    # changing any author, sequence or kind.
    def padded(seq: int, size: int) -> str:
        return json.dumps(dict(seq=seq, kind="message")).ljust(size)

    for size in (65535, 65536, 65537):
        db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND action='thread_message_sent'",
                   (padded(1, size), parent))
        db.commit()
        if size > 65536:
            with pytest.raises(Unavailable):
                review()
        else:
            assert read_all(review()) == [(1, "founder", "first")]
    db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND action='thread_message_sent'",
               (padded(1, 65536), parent))
    db.commit()
    for i in range(2, 65):
        await post(client, f"/{parent}/send", body_markdown=str(i))
    for i in range(2, 64):
        db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND action='thread_message_sent' "
                   "AND json_extract(payload,'$.seq')=?", (padded(i, 65536), parent, i))
    start = db.execute("SELECT length(payload) FROM audit_log WHERE task_id=? AND action='thread_started'",
                       (parent,)).fetchone()[0]
    for delta in (-1, 0, 1):
        db.execute("UPDATE audit_log SET payload=? WHERE task_id=? AND action='thread_message_sent' "
                   "AND json_extract(payload,'$.seq')=64", (padded(64, 65536 - start + delta), parent))
        db.commit()
        if delta > 0:
            with pytest.raises(Unavailable):
                review()
        else:
            assert read_all(review()) == [(1, "founder", "first")] + [
                (i, "founder", str(i)) for i in range(2, 65)]
