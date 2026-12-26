"""Real disconnected Starts and logical turns. No process or execution permit."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import astuple, replace
from pathlib import Path
from tempfile import gettempdir, mkdtemp
from threading import Barrier, Event, Lock, local
from time import monotonic, sleep, time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest

from runtime.daemon.lifetime_lock import acquire_daemon_lock
from runtime.daemon.thread_queue import ThreadJob, ThreadQueue
from runtime.infrastructure.artifact_store import ArtifactStore
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.database import Database
from runtime.infrastructure.org_access_fence import org_access
from runtime.infrastructure.shared_artifact_service import SharedArtifactService
from runtime.infrastructure.subthread_history import _content
from runtime.infrastructure.subthread_intent import Authority, IntentStore, Lost, Scope, Scratch, Unavailable, new_key
from runtime.infrastructure.subthread_turns import Turns, _SelectedTurns, _Selection
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.models import ThreadMessageKind, ThreadRecord
from runtime.org_secrets.output import published_snapshot
from runtime.org_secrets.store import OrgSecrets, _STORES, _STORES_LOCK, store_for
from runtime.runtime import RuntimeDir
from scripts.test_subthread_input import LATE, QUESTION, SID, compose, parent_run, post, rights, seed, venue
from scripts.test_subthread_intent import (
    PAIR, Owner, compact, decisions, denied, digest, links, original, query, reopen,
)

A, B = PAIR
L = "worker"
SAVE = "Save persists the edit."
CANCEL = "Cancel restores the original."
OPPOSED = "Save does not persist the edit."


def answer(text: str | None, target: str | None = None) -> bytes:
    return compact(dict(answer=text, target=target, reason="Check" if target else None))


def summary(ids: list, text: str = SAVE, status: str = "resolved", issues: tuple = ()) -> bytes:
    return compact(dict(disposition=status, takeaway=text, supporting=ids, unresolved=issues))


def begin(owner: Owner, store: IntentStore, review: Any, pair: tuple = PAIR,
          question: str = QUESTION) -> Turns:
    key = new_key(owner.scope)
    result = store.start(review, key, question, pair)
    assert result.status == "started" and result.child
    return Turns(store, owner.scope, key, result.child, lambda: None)


def image(org: Any, turn: Turns, current: tuple, events: list, payloads: list) -> None:
    k = digest(turn.key)
    (seal,), = query(org, "SELECT seal FROM st_event WHERE intent=?", k)
    expected = hashlib.sha256(compact([seal, current, events,
        [(v, hashlib.sha256(b).hexdigest()) for v, b in payloads]])).hexdigest()
    assert query(org, "SELECT * FROM st_progress WHERE intent=?", k) == [(k, *current, expected)]
    for table, rows in (("step", events), ("final", payloads)):
        assert query(org, f"SELECT * FROM st_{table} WHERE intent=? ORDER BY version", k) == [
            (k, *row) for row in rows]


def boots(owner: Owner, turn: Turns, expected: Any) -> None:
    org = owner.org
    frozen = decisions(org), original(org)
    for _ in range(2):
        with closing(Database(org.db.path)) as db:
            tab = owner.open(reopen(org, db))
            tab.initialize()
            restored = Turns(tab, owner.scope, turn.key, turn.child, turn.closed)
            assert restored.read() == expected
            assert tab.lookup(owner.scope, turn.key).child == turn.child
        assert (decisions(org), original(org)) == frozen


@pytest.mark.parametrize("excluded", [12, 4])
async def test_order(venue: Any, excluded: int) -> None:
    org, client = venue
    parent, rows = await seed(org, client, excluded)
    assert len(rows) == 17 and [n for n, _, _ in rows] == [i for i in range(1, 19) if i != excluded]
    owner = Owner(org, parent)
    store = owner.install()
    old = store.review()
    await post(client, f"/{parent}/send", body_markdown=LATE)
    call = await parent_run(org, client, parent, 19)
    assert LATE in call["prompt"] and call["resume_session_id"] == SID
    ordinary = original(org)
    turn, peer = [begin(owner, store, old) for _ in range(2)]
    fresh = begin(owner, store, store.review())
    assert len({turn.child, peer.child, fresh.child}) == 3
    assert json.loads(fresh.reserve(1).prompt)["history"][-1] == dict(seq=19, speaker="founder", text=LATE)
    assert peer.stop(1).progress.phase == "stopped"
    frozen = decisions(org)
    events, payloads, prefix, ids = [], [], [], []
    previous = None
    names = set()
    image(org, turn, (1, "opening", 1, A, 2, 0), [], [])
    for slot, (speaker, phase, remaining, text, target) in enumerate((
        (A, "opening", 2, SAVE, L), (B, "opening", 2, OPPOSED, A),
        (L, "follow_up", 1, "Compare the two Save accounts", B),
        (B, "follow_up", 0, "Save behavior remains disputed", None),
        (L, "summary", 0, None, None),
    ), 1):
        v = slot * 2
        if previous:
            turn.closed = lambda: None
            denied(turn.reserve, v - 1)
            turn.closed = lambda: replace(previous, session="foreign")
            denied(turn.reserve, v - 1)
            turn.closed = lambda: previous
        reading = turn.reserve(v - 1)
        claim = reading.progress.pending
        assert (claim.version, claim.slot, claim.phase, claim.speaker) == (v, slot, phase, speaker)
        names.update((claim.preparation, claim.session, claim.attempt))
        assert len(names) == 3 * slot
        events.append((v, "reserve", slot, speaker, claim.preparation, claim.session, claim.attempt, ""))
        image(org, turn, (v, phase, slot, speaker, remaining, len(ids)), events, payloads)
        assert reading.admission.nominating_reply_id == {3: ids[0] if ids else None,
            4: ids[2] if len(ids) >= 3 else None}.get(slot)
        assert json.loads(reading.prompt) == dict(question=QUESTION, discussion=turn.child,
            lead=L, invitees=list(PAIR), speaker=speaker, phase=phase, remaining=remaining, replies=prefix,
            history=[dict(seq=n, speaker=s, text=t) for n, s, t in rows], omitted=0)
        if slot == 4:
            boots(owner, turn, reading)
            denied(turn.result, claim, answer(text, L))
            image(org, turn, (v, phase, slot, speaker, remaining, 3), events, payloads)
        if text:
            raw = answer(text, target)
        else:
            for support in ([], ids[:1], [ids[0]] * 2, [ids[0], "foreign"]):
                denied(turn.result, claim, summary(support, "Opposed", "disagreement", ("Save?",)))
            raw = summary(ids[:2], "Opposed Save accounts", "disagreement", ("Does Save persist?",))
        result = turn.result(claim, raw)
        progress = result.progress
        reply = ""
        if text:
            reply = progress.replies[-1].id
            assert reply and reply not in ids
            ids.append(reply)
            prefix.append(dict(id=reply, speaker=speaker, text=text))
        events.append((v + 1, "final", slot, speaker, "", "", "", reply))
        payloads.append((v + 1, raw))
        next_phase, who = [("opening", B), ("follow_up", L), ("follow_up", B),
                           ("summary", L), ("finished", "")][slot - 1]
        expected = (v + 1, next_phase, min(slot + 1, 5), who, remaining, len(ids))
        assert progress.row() == expected and progress.pending is None
        denied(turn.result, claim, raw)
        if slot == 4:
            # Separate late proposal after B's successful null-target final.
            denied(turn.result, claim, answer("late", A))
        image(org, turn, expected, events, payloads)
        assert original(org) == ordinary
        previous = claim
    assert len(ids) == 4 and progress.summary.disposition == "disagreement"
    assert progress.summary.supporting == tuple(ids[:2]) and progress.summary.unresolved == ("Does Save persist?",)
    assert decisions(org)[:6] == frozen[:6] and peer.read().progress.phase == "stopped"
    links(org, [turn.key, peer.key, fresh.key])
    boots(owner, turn, result)
    assert store.start(old, turn.key, QUESTION, PAIR).child == turn.child
    assert turn.read() == result and original(org) == ordinary


@pytest.mark.parametrize("pair,actions,expected", [
    ((A,), [(SAVE, None)], [A]), ((B,), [(CANCEL, None)], [B]),
    (PAIR, [(SAVE, None), (CANCEL, None)], [A, B]),
    (PAIR, [(SAVE, None), (None, None)], [A]),
    (PAIR, [(SAVE, B), (CANCEL, A), ("More", None)], [A, B, B]),
    (PAIR, [(SAVE, L), (CANCEL, A), (None, None)], [A, B]),
    (PAIR, [(SAVE, L), (CANCEL, A), ("timeout", None)], [A, B]),
    (PAIR, [(None, None), (None, None)], []),
])
async def test_counts(venue: Any, pair: tuple, actions: list, expected: list) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    turn = begin(owner, store, store.review(), pair)
    before = original(org)
    for i, (text, target) in enumerate(actions):
        claim = turn.reserve(2 * i + 1).progress.pending
        assert claim.speaker == (pair[i] if i < len(pair) else actions[0][1])
        turn.closed = lambda: claim
        if text == "timeout":
            result = turn.fail(claim, "timeout")
        else:
            result = turn.result(claim, answer(text, target))
    assert [r.speaker for r in result.progress.replies] == expected
    ids = [r.id for r in result.progress.replies]
    reading = turn.reserve(2 * len(actions) + 1)
    claim = reading.progress.pending
    assert claim.phase == "summary" and claim.speaker == L
    if ids:
        text = actions[0][0]
        raw = summary(ids, text)
        final = turn.result(claim, raw)
        assert final.progress.summary.takeaway == text and final.progress.summary.supporting == tuple(ids)
        assert final.progress.phase == "finished"
    else:
        denied(turn.result, claim, summary([]))
        raw = summary([], "No answers", "unresolved", ("Unknown",))
        final = turn.result(claim, raw)
        assert final.progress.phase == "unresolved" and not final.progress.summary.supporting
    denied(turn.result, claim, raw)
    denied(turn.reserve, final.progress.version)
    assert query(org, "SELECT phase,answers,slot FROM st_progress") == [
        (final.progress.phase, len(expected), len(actions) + 1)]
    assert query(org, "SELECT count(*) FROM st_step WHERE kind='reserve'") == [(len(actions) + 1,)]
    assert original(org) == before


@pytest.mark.parametrize("reason", ["missing", "failed", "invalid", "timeout"])
async def test_failure(venue: Any, reason: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    turn = begin(owner, store, store.review(), (A,))
    c = turn.reserve(1).progress.pending
    frozen = decisions(org)
    for raw in (answer(" "), answer(SAVE, A), answer(SAVE, "outsider"), answer(SAVE, [L, B]),
                b'{"answer":"x","answer":"y","target":null,"reason":null}',
                compact(dict(answer=SAVE, speaker=B, target=None, reason=None)), answer("private-canary")):
        denied(turn.result, c, raw)
    for name in ("original", "phase", "speaker", "preparation", "session", "attempt", "version", "slot"):
        wrong = replace(c, **{name: 8 if name in ("version", "slot") else "wrong"})
        denied(turn.result, wrong, answer(SAVE))
        denied(turn.fail, wrong, "failed")
    assert decisions(org) == frozen
    first = turn.result(c, answer(SAVE))
    turn.closed = lambda: c
    last = turn.reserve(3).progress.pending
    denied(turn.result, last, summary([first.progress.replies[0].id], " ", "resolved"))
    final = turn.fail(last, reason)
    assert final.progress.phase == "unresolved" and final.progress.reason == reason
    assert final.progress.replies == first.progress.replies and final.progress.summary is None
    assert query(org, "SELECT kind FROM st_step ORDER BY version") == [
        ("reserve",), ("final",), ("reserve",), (reason,)]
    denied(turn.fail, last, reason)
    boots(owner, turn, final)


async def test_limits(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    turn = begin(owner, store, review)
    c = turn.reserve(1).progress.pending
    full = "😀" * 8192
    reason = "界" * 682 + "ab"
    denied(turn.result, c, answer(full + "x"))
    denied(turn.result, c, compact(dict(answer=full, target=L, reason=reason + "x")))
    raw = compact(dict(answer=full, target=L, reason=reason))
    denied(turn.result, c, raw.ljust(131073))
    first = turn.result(c, raw.ljust(131072))
    assert first.progress.replies[0].text == full
    turn.closed = lambda: c
    second = turn.reserve(3).progress.pending
    turn.result(second, answer(None))
    turn.closed = lambda: second
    third = turn.reserve(5).progress.pending
    turn.result(third, answer(None))
    turn.closed = lambda: third
    last = turn.reserve(7).progress.pending
    support = [first.progress.replies[0].id]
    for bad in (summary(support, full + "x"), summary(support, full, "resolved", ("x",)),
                summary(support, full, "unresolved", (reason + "x",)),
                summary(support, full, "unresolved", (reason,) * 33)):
        denied(turn.result, last, bad)
    final = turn.result(last, summary(support, full, "unresolved", (reason,) * 32))
    assert final.progress.summary.unresolved == (reason,) * 32
    assert final.progress.summary.takeaway == full

    # Escaping alone can exhaust the mandatory envelope. Keep the last
    # accepted reply, never shorten it to fit a later slot or summary.
    boundary = len(compact(dict(question="", discussion="x" * 64, lead=L, invitees=list(PAIR),
        speaker=A, phase="opening", remaining=2, replies=[], history=[], omitted=1)))
    for delta in (-1, 0, 1):
        n, rest = divmod(524288 - boundary + delta, 6)
        large = begin(owner, store, review, question="\x01" * n + "x" * rest)
        reading = large.reserve(1)
        assert reading.overflow == (delta == 1)
        if delta == 1:
            assert reading.prompt is None and reading.admission is None
            denied(large.result, reading.progress.pending, answer(SAVE))
            continue
        assert len(reading.prompt) == 524288 + delta
        opening = reading.progress.pending
        accepted = large.result(opening, answer(SAVE))
        large.closed = lambda: opening
        for version in (3, 5):
            blocked = large.reserve(version)
            assert blocked.overflow and blocked.prompt is None
            pending = blocked.progress.pending
            result = large.fail(pending, "prompt_too_large")
            assert result.progress.replies == accepted.progress.replies
            large.closed = lambda: pending
        assert result.progress.phase == "unresolved" and result.progress.reason == "prompt_too_large"
        assert query(org, "SELECT body FROM st_final WHERE intent=?", digest(large.key)) == [(answer(SAVE),)]

    roster = tuple(f"agent{i}" for i in range(128))
    owner.live = replace(owner.live, attempts=128, rights=replace(owner.live.rights, common=roster, eligible=roster))
    widest = begin(owner, store, store.review(), roster, "😀" * 24576)
    assert json.loads(widest.reserve(1).prompt)["invitees"] == list(roster)
    assert query(org, "SELECT openings,attempts FROM st_budget WHERE intent=?", digest(widest.key)) == [(128, 128)]
    owner.live = replace(owner.live, rights=replace(owner.live.rights, eligible=(*roster, "extra")))
    denied(store.review)


async def test_loss(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    turn = begin(owner, store, review, (A,))
    other = begin(owner, store, review, (A,))
    before = original(org)
    connect = sqlite3.connect
    observations = []

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if fault == "cas" and sql.startswith("UPDATE st_progress"):
                parameters = (*parameters[:-1], "wrong")
            result = super().execute(sql, parameters)
            if sql.startswith("UPDATE st_progress"):
                observations.append(("cas", self.rowcount))
            if sql.startswith(fault):
                observations.append(("injected", self.rowcount))
                raise sqlite3.OperationalError()
            return result

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

        def commit(self) -> None:
            changed = self.total_changes
            super().commit()
            if changed:
                observations.append(("committed", changed))
                if fault == "lost":
                    raise sqlite3.OperationalError()
                if fault == "release":
                    owner.live = replace(owner.live, expires=0.0)

        def rollback(self) -> None:
            super().rollback()
            observations.append(("rollback", self.in_transaction))

        def close(self) -> None:
            super().close()
            observations.append(("closed", self))
            if fault == "close" and any(k == "committed" for k, _ in observations):
                raise sqlite3.OperationalError()

    def inject(action: Any, *args: Any) -> None:
        observations.clear()
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            with pytest.raises(Lost if fault in ("lost", "release", "close") else Unavailable):
                action(*args)
        closed = [c for k, c in observations if k == "closed"]
        assert len(set(closed)) == 2
        for c in closed:
            with pytest.raises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")
        assert not owner.gate.locked() and not org.db.in_transaction

    fault = "lost"
    inject(turn.reserve, 1)
    assert ("committed", 2) in observations
    reserved = turn.read()
    assert reserved.progress.version == 2
    claim = reserved.progress.pending
    boots(owner, turn, reserved)
    denied(turn.reserve, 1)
    frozen = decisions(org)
    for fault in ("INSERT INTO st_step", "INSERT INTO st_final", "UPDATE st_progress", "cas"):
        inject(turn.result, claim, answer(SAVE))
        assert (("cas", 0) if fault == "cas" else ("injected", 1)) in observations
        assert ("rollback", False) in observations
        assert decisions(org) == frozen and turn.read() == reserved
    boots(owner, turn, reserved)
    live = owner.live
    fault = "release"
    inject(turn.result, claim, answer(SAVE))
    assert ("committed", 3) in observations
    denied(turn.read)
    owner.live = live
    accepted = turn.read()
    assert accepted.progress.version == 3 and [r.text for r in accepted.progress.replies] == [SAVE]
    denied(turn.result, claim, answer(SAVE))
    boots(owner, turn, accepted)
    fault = "close"
    inject(turn.stop, 3)
    stopped = turn.read()
    assert stopped.progress.phase == "stopped" and stopped.progress.replies == accepted.progress.replies
    assert stopped.progress.custody == claim
    denied(turn.stop, 3)
    boots(owner, turn, stopped)
    assert store.start(review, turn.key, QUESTION, (A,)).child == turn.child
    assert other.reserve(1).progress.pending.slot == 1 and original(org) == before


async def test_authority_and_loss(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    turn = begin(owner, store, review)
    claim = turn.reserve(1).progress.pending
    peer = begin(owner, store, review)
    rightful = peer.reserve(1).progress.pending
    denied(peer.result, claim, answer(SAVE))
    peer.result(rightful, answer("only-peer"))
    live = owner.live
    frozen = decisions(org), original(org)
    for changed in (replace(live, policy="other"), replace(live, deadline=live.deadline + 1),
                    replace(live, attempts=2), replace(live, expires=0.0),
                    replace(live, rights=replace(live.rights, common=(A,)))):
        owner.live = changed
        denied(turn.result, claim, answer(SAVE))
    owner.live = live
    for field in ("org", "parent", "viewer", "target"):
        mixed = Turns(store, replace(owner.scope, **{field: "foreign"}), turn.key, turn.child, lambda: None)
        denied(mixed.stop, 2)
    denied(Turns(store, owner.scope, turn.key, peer.child, lambda: None).read)
    with patch("runtime.infrastructure.subthread_turns.time", return_value=live.deadline):
        denied(turn.result, claim, answer(SAVE))
    # Change policy while the caller is queued at the gate.
    ready = Barrier(2)

    def waited() -> Any:
        ready.wait(3)
        return turn.result(claim, answer(SAVE))

    with ThreadPoolExecutor(1) as pool:
        with owner.gate:
            task = pool.submit(waited)
            ready.wait(3)
            store_for(org.root).mutate("create", "BLOCK_REPLY", SAVE, str(uuid4()))
        denied(task.result, 3)
    store_for(org.root).mutate("delete", "BLOCK_REPLY", None, str(uuid4()))
    store_for(org.root).mutate("create", "BLOCK_PRIOR", "only-peer", str(uuid4()))
    denied(peer.read)
    denied(store.start, review, peer.key, "changed", PAIR)
    store_for(org.root).mutate("delete", "BLOCK_PRIOR", None, str(uuid4()))
    with ThreadPoolExecutor(1) as pool:
        with owner.gate:
            task = pool.submit(waited)
            ready.wait(3)
            owner.live = replace(live, allowed=False)
        denied(task.result, 3)
    owner.live = replace(live, rights=replace(live.rights, generation=3))
    assert store.lookup(owner.scope, turn.key).child == turn.child
    denied(turn.read)
    denied(turn.result, claim, answer(SAVE))
    denied(turn.stop, 2)
    assert (decisions(org), original(org)) == frozen


async def test_damage(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    before = original(org)
    for damage in ("DELETE FROM st_progress", "DELETE FROM st_step", "DELETE FROM st_final",
                   "DELETE FROM st_step WHERE version=3", "DELETE FROM st_step WHERE version>=4",
                   "DELETE FROM st_final WHERE version=5", "UPDATE st_progress SET remaining=1",
                   "UPDATE st_step SET session='wrong' WHERE version=2",
                   "UPDATE st_final SET body=x'7b7d' WHERE version=3", "all"):
        turn = begin(owner, store, review, (A,))
        claim = turn.reserve(1).progress.pending
        first = turn.result(claim, answer(SAVE))
        turn.closed = lambda: claim
        last = turn.reserve(3).progress.pending
        final = summary([first.progress.replies[0].id])
        turn.result(last, final)
        assert turn.read().progress.phase == "finished"
        with closing(sqlite3.connect(org.db.path)) as c:
            c.execute("PRAGMA foreign_keys=ON")
            for sql in ([f"DELETE FROM st_{table}" for table in ("progress", "step", "final")]
                        if damage == "all" else [damage]):
                sql += (" AND " if " WHERE " in sql else " WHERE ") + "intent=?"
                with closing(c.execute(sql, (digest(turn.key),))) as cursor:
                    assert cursor.rowcount > 0
            c.commit()
            assert not c.execute("PRAGMA foreign_key_check").fetchall()
        frozen = decisions(org)
        for _ in range(2):
            with closing(Database(org.db.path)) as db:
                tab = owner.open(reopen(org, db))
                tab.initialize()
                broken = Turns(tab, owner.scope, turn.key, turn.child, lambda: None)
                denied(broken.read)
                denied(broken.reserve, 1)
                denied(broken.result, last, final)
                denied(tab.start, review, turn.key, QUESTION, (A,))
                denied(tab.reconcile, owner.scope, turn.key)
            assert decisions(org) == frozen and original(org) == before
    assert begin(owner, store, review).reserve(1).progress.version == 2


async def test_invalid_last(venue: Any) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    turn = begin(owner, store, store.review(), (A,))
    for v, who, target in ((1, A, L), (3, L, A)):
        claim = turn.reserve(v).progress.pending
        assert claim.speaker == who
        turn.result(claim, answer(SAVE, target))
        turn.closed = lambda: claim
    last = turn.reserve(5)
    assert last.admission.remaining == 0
    frozen = decisions(org)
    denied(turn.result, last.progress.pending, answer("Invalid inline", L))
    assert decisions(org) == frozen
    failed = turn.fail(last.progress.pending, "invalid")
    assert failed.progress.row() == (7, "summary", 4, L, 0, 2)
    assert query(org, "SELECT body FROM st_final ORDER BY version") == [(answer(SAVE, L),), (answer(SAVE, A),)]
    assert query(org, "SELECT kind,reply FROM st_step WHERE version=7") == [("invalid", "")]


@pytest.mark.parametrize("race", ["reserve", "result", "stop", "summary", "stop_summary"])
async def test_races(venue: Any, race: str) -> None:
    org, client = venue
    owner = Owner(org, await compose(client))
    store = owner.install()
    review = store.review()
    before = original(org)
    turn = begin(owner, store, review, (A,))
    k = digest(turn.key)
    if race == "reserve":
        actions = [("reserve", 1), ("reserve", 1)]
        expected = (2, "opening", 1, A, 2, 0)
    else:
        claim = turn.reserve(1).progress.pending
        actions = [("result", claim, answer(SAVE)), ("result", claim, answer(CANCEL))]
        expected = (3, "summary", 2, L, 2, 1)
        if race == "stop":
            actions[0] = ("stop", 2)
            expected = (3, "stopped", 1, "", 2, 0)
        if "summary" in race:
            first = turn.result(claim, answer(SAVE))
            turn.closed = lambda: claim
            last = turn.reserve(3).progress.pending
            actions = [("result", last, summary([first.progress.replies[0].id])), ("stop", 4)]
            expected = (5, "finished", 2, "", 2, 1)
            if race == "stop_summary":
                actions.reverse()
                expected = (5, "stopped", 2, "", 2, 1)
    frozen = decisions(org)
    ready, entered = Barrier(2), Event()
    actor = local()
    timeline, visible, closed = [], [], []
    connect = sqlite3.connect

    class Cursor(sqlite3.Cursor):
        def execute(self, sql: str, parameters: tuple = ()) -> Any:
            if sql != "BEGIN IMMEDIATE":
                return super().execute(sql, parameters)
            actor.n += 1
            who = actor.index, actor.n
            timeline.append((who, "begin"))
            result = super().execute(sql, parameters)
            timeline.append((who, "held"))
            if who == (0, 2):
                entered.set()
                sleep(.08)  # bounded storage latency, never wait on the competitor
            if who == (1, 1):
                with closing(self.connection.execute("SELECT * FROM st_progress WHERE intent=?", (k,))) as rows:
                    visible.extend(rows.fetchall())
            return result

    class Connection(sqlite3.Connection):
        def cursor(self) -> Any:
            return super().cursor(Cursor)

        def commit(self) -> None:
            who = actor.index, actor.n
            timeline.append((who, "commit"))
            super().commit()
            if self.total_changes:
                assert who == (0, 2)
                raise sqlite3.OperationalError("lost")

        def close(self) -> None:
            super().close()
            closed.append(self)

    def run(index: int, api: Turns) -> Any:
        actor.index, actor.n = index, 0
        ready.wait(3)
        if index:
            assert entered.wait(3)
        name, *args = actions[index]
        return getattr(api, name)(*args)

    with closing(Database(org.db.path)) as db, ThreadPoolExecutor(2) as pool:
        tab = IntentStore(reopen(org, db), owner.scratch, Lock(), lambda: owner.live)
        other = Turns(tab, owner.scope, turn.key, turn.child, turn.closed)
        with patch.object(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Connection)):
            winner = pool.submit(run, 0, turn)
            loser = pool.submit(run, 1, other)
            with pytest.raises(Lost):
                winner.result(5)
            denied(loser.result, 5)
    assert timeline[3:8] == [((0, 2), "begin"), ((0, 2), "held"), ((1, 1), "begin"),
                             ((0, 2), "commit"), ((1, 1), "held")]
    assert len(set(closed)) == 3
    assert visible == query(org, "SELECT * FROM st_progress") and visible[0][1:-1] == expected
    assert decisions(org)[:6] == frozen[:6] and decisions(org)[-2:] == frozen[-2:]
    assert query(org, "SELECT version FROM st_step ORDER BY version") == [(i,) for i in range(2, expected[0]+1)]
    finals = [(answer(SAVE),)] if expected[-1] else []
    if race == "summary":
        finals.append((actions[0][-1],))
    assert query(org, "SELECT body FROM st_final ORDER BY version") == finals
    reading = turn.read()
    assert reading.progress.row() == expected
    boots(owner, turn, reading)
    if race == "reserve":
        assert turn.stop(2).progress.custody == reading.progress.pending
    elif race == "result":
        assert turn.stop(3).progress.replies == reading.progress.replies
    else:
        denied(turn.stop, expected[0])
        denied(turn.reserve, expected[0])
        assert turn.read() == reading
    assert store.start(review, turn.key, QUESTION, (A,)).child == turn.child
    assert original(org) == before


def typed(row: tuple) -> tuple:
    return tuple((type(value), value) for value in row)


def selected_image(main: Path, outside: Path) -> tuple[tuple, dict[str, Counter]]:
    """Observe a quiescent store from an external copy under continuous exclusion."""
    assert outside.resolve(strict=True) == outside and not outside.is_relative_to(main.parents[2])
    wal, shm, journal = (main.with_name(main.name + suffix) for suffix in ("-wal", "-shm", "-journal"))

    def inputs() -> dict:
        files = {}
        for source in (main, wal, shm):
            if source == main or source.exists() or source.is_symlink():
                info = source.lstat()
                assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                assert info.st_size < 16 * 1024 * 1024
                files[source] = ((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns), source.read_bytes())
        assert not journal.exists() and not journal.is_symlink()
        assert (wal in files) == (shm in files)
        return files

    before = inputs()
    snapshot = Path(mkdtemp(prefix="image-", dir=outside)) / main.name
    for source in (main, wal):
        if source in before:
            (snapshot.parent / source.name).write_bytes(before[source][1])
    mode = "?mode=rw" if wal in before else "?immutable=1"
    with closing(sqlite3.connect(snapshot.as_uri() + mode, uri=True, timeout=0.25)) as db:
        def rows(sql: str) -> tuple:
            with closing(db.execute(sql)) as cursor:
                return tuple(cursor)
        rows("PRAGMA query_only=ON")
        assert rows("PRAGMA quick_check") == (("ok",),) and not rows("PRAGMA foreign_key_check")
        catalog = rows("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name")
        tables = {"schema_version": Counter(map(typed, rows("PRAGMA schema_version")))}
        for kind, name, _, _ in catalog:
            if kind == "table":
                quoted = '"' + name.replace('"', '""') + '"'
                tables[name] = Counter(map(typed, rows(f"SELECT * FROM {quoted}")))
    assert inputs() == before
    return catalog, tables


async def test_selected_stop(monkeypatch: Any) -> None:
    # Only this disconnected fixture uses the actual empty, unprobed secret store.
    # The daemon lifetime lock is retained through the test process's waited exit.
    scratch = Path(mkdtemp(prefix="selected-stop-", dir=gettempdir())).resolve()
    home, outside = scratch / "daemon", scratch / "outside"
    home.mkdir(mode=0o700)
    outside.mkdir(mode=0o700)
    monkeypatch.setenv("HAPPYRANCH_DAEMON_HOME", str(home))
    home_lock = acquire_daemon_lock(home)
    runtime = RuntimeDir.init(scratch / "runtime")
    root = runtime.orgs_dir / "alpha"
    (root / "org").mkdir(mode=0o700, parents=True)
    (root / "org" / "teams.yaml").write_text(
        "default_team: fixture\ntask_default_team: fixture\nteams:\n  fixture:\n"
        "    manager: {kind: human, principal: founder}\n"
        f"    workers: [{L}, {A}, {B}]\n")
    for agent in (L, A, B):
        (root / "workspaces" / agent).mkdir(mode=0o700, parents=True)
    main = root / "happyranch.db"
    queue = ThreadQueue()
    texts = ("First ordinary message", "Second ordinary message", "Third ordinary message")

    async def settle(jobs: list, seq: int) -> None:
        (arrival,) = jobs
        assert arrival.agent_name == L
        job = ThreadJob("alpha", arrival.invocation_token)
        await queue.put(job)
        assert queue.size == 1 and await queue.get() == job
        settled = org.db.settle_conversational_reply(token=job.invocation_token, outcome="decline",
                                                    decline_reason="disposable_setup")
        assert settled and settled.outcome == "decline"
        assert settled.acknowledged_through_seq == settled.required_through_seq == seq
        assert settled.follow_on_token is None and not settled.retry_required
        queue.acknowledge_once(job)
        queue._q.task_done()

    async def arrive(seq: int) -> None:
        got, jobs = org.db.record_conversational_arrival(thread_id=parent, speaker="founder",
            kind=ThreadMessageKind.MESSAGE, body_markdown=texts[seq - 1], recipients=[L])
        assert got == seq
        org.db.increment_thread_turns_used(parent, by=1)
        AuditLogger(org.db).log_thread_message_sent(parent, seq=seq, speaker="founder", kind="message")
        await settle(jobs, seq)

    def values(rows: Counter) -> list[tuple]:
        return [tuple(value for _, value in row) for row in rows.elements()]

    def observe() -> tuple[tuple, dict[str, Counter]]:
        fence.assert_held()
        assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
        assert not main.is_symlink() and main.stat().st_nlink == 1
        assert (root.stat().st_ino, main.stat().st_ino) == store_inodes
        assert os.path.samestat(os.fstat(home_lock.fd), (home / "daemon.lock").lstat())
        assert os.path.samestat(companion, lease.lstat()) and set(lease.parent.iterdir()) == {lease}
        assert queue.size == 0 and not queue._published_once_tokens and queue._q._unfinished_tasks == 0
        return selected_image(main, outside)

    invitees = (A,)
    with org_access(root, exclusive=True) as fence:
        with closing(initialize_fresh_org_database(main, expected_org_slug="alpha")):
            pass
        store_inodes = root.stat().st_ino, main.stat().st_ino
        secrets = OrgSecrets(root, probe=False)
        with _STORES_LOCK:
            assert root not in _STORES
            _STORES[root] = secrets
        ready_by = monotonic() + 3
        assert store_for(root, deadline=ready_by) is secrets and secrets.current_values(deadline=ready_by) == {}
        empty = published_snapshot(root)
        assert (empty.revision, empty.availability, empty.values) == (0, "available", ())
        lease = root / "secrets" / "store.lock"
        companion = lease.lstat()
        assert stat.S_ISREG(companion.st_mode) and companion.st_nlink == 1

        schema, pristine = observe()
        layout = Scratch(main, schema, True, values(pristine["schema_version"])[0][0])
        with closing(Database(main, acquisition_timeout=.25)) as db:
            org = SimpleNamespace(root=root, slug="alpha", db=db)
            service = SharedArtifactService(db, ArtifactStore(root / "artifacts"), known_agents={L, A, B})
            parent, seq, jobs = db.compose_shared_thread(thread=ThreadRecord(id="", subject="Before"),
                speaker="founder", participants=[L], recipients=[L], initial_recipients=[L],
                body_markdown=texts[0], attachments=[], service=service)
            assert seq == 1
            await settle(jobs, seq)
            await arrive(2)
            scope = Scope("local", "alpha", "founder", parent)
            live = Authority(scope, replace(rights(parent), generation=17), "policy",
                             int(time()) + 120, 1, monotonic() + 30)
            gate = Lock()
            IntentStore(org, layout, gate, lambda: live).initialize()
            layout = replace(layout, fresh=False)
            store = IntentStore(org, layout, gate, lambda: live)
            keys = tuple(new_key(scope) for _ in range(2))
            refs = tuple(map(digest, keys))
            assert refs[0] != refs[1]
            review = store.review()
            frozen_rows = tuple((i, "founder", body) for i, body in enumerate(texts[:2], 1))
            assert review.projection.cutoff == 2 and review.projection.rows == frozen_rows
            assert monotonic() < _content(org, review.projection, QUESTION)
            first = store.start(review, keys[0], QUESTION, invitees)
        _, one = observe()
        assert first.status == "started" and first.child
        (first_event,) = values(one["st_event"])
        assert first_event[:2] == (refs[0], "started")
        assert values(one["st_child"])[0][:3] == (refs[0], first.child, parent)

        with closing(Database(main, acquisition_timeout=.25)) as db:
            org = reopen(org, db)
            store = IntentStore(org, layout, gate, lambda: live)
            second = store.start(review, keys[1], QUESTION, invitees)
            assert second.status == "started" and second.child and second.child != first.child
            assert db.rename_thread_with_audit(parent, subject="After")
            await arrive(3)
            preview = store.review().projection
            assert preview.cutoff == 3 and preview.rows == (*frozen_rows, (3, "founder", texts[2]))
        catalog, baseline = observe()
        events = {ref: seal for ref, kind, seal in values(baseline["st_event"]) if kind == "started"}
        assert events[refs[0]] == first_event[2] and len(set(events.values())) == 2
        roles = (L, A)
        budget = (A, 1, 2, L, 1)
        binding_bytes = compact(astuple(scope))
        members = review.projection.members
        frozen_digest = hashlib.sha256(compact([astuple(live.rights), [2, members, frozen_rows]])).hexdigest()
        for ref, child in zip(refs, (first.child, second.child), strict=True):
            family = (child, parent, QUESTION, 2, 17, "policy", live.deadline,
                      compact(astuple(live.rights)).decode(), compact(members).decode(),
                      frozen_digest, "[]", "discussing", 1)
            assert baseline["st_receipt"][typed((ref, binding_bytes, "started"))] == 1
            assert baseline["st_child"][typed((ref, *family))] == 1
            expected_event = hashlib.sha256(compact([ref, astuple(scope), ["started", child],
                                                     family, budget, roles])).hexdigest()
            assert events[ref] == expected_event
        assert baseline["st_budget"] == Counter(typed((ref, *budget)) for ref in refs)
        assert baseline["st_role"] == Counter(typed((ref, i, agent)) for ref in refs for i, agent in enumerate(roles))
        assert baseline["st_text"] == Counter(typed((ref, *row)) for ref in refs for row in frozen_rows)
        opening = (1, "opening", 1, A, 2, 0)
        ref = refs[0]
        stopped = (2, "stopped", 1, "", 2, 0)
        step = (2, "stop", 1, A, "", "", "", "")
        opening_rows = [(key, *opening, hashlib.sha256(compact([events[key], opening, [], []])).hexdigest())
                        for key in refs]
        assert baseline["st_progress"] == Counter(map(typed, opening_rows))
        assert not baseline["st_step"] and not baseline["st_final"]
        assert sum(baseline["thread_invocations"].values()) == 3
        expected = dict(baseline)
        seal = hashlib.sha256(compact([events[ref], stopped, [step], []])).hexdigest()
        expected["st_progress"] = Counter(map(typed, [opening_rows[1], (ref, *stopped, seal)]))
        expected["st_step"] = Counter([typed((ref, *step))])
        selected_child = first.child

        def selection(db: Database, action: str, version: int | None = None) -> _SelectedTurns:
            proof = replace(live, expires=monotonic() + 10)
            tab = IntentStore(reopen(org, db), layout, gate, lambda: proof)
            binding = _Selection(tab, proof, ref, selected_child, events[ref], action, version)
            return _SelectedTurns(tab, scope, lambda: binding)

        def result(reading: Any) -> tuple:
            return reading.child, reading.phase, reading.version

        with closing(Database(main, acquisition_timeout=.25)) as db:
            reading = selection(db, "read")
            denied(reading.read, second.child)
            assert observe() == (catalog, baseline)
            assert result(reading.read(selected_child)) == (selected_child, "opening", 1)
        assert observe() == (catalog, baseline)

        with (outside / "pending").open("x") as pending:
            pending.write("One Stop of the first assignment at version 1\n")
        with closing(Database(main, acquisition_timeout=.25)) as db:
            stopping = selection(db, "stop", 1)
            returned = stopping.stop(selected_child, 1)
        assert result(returned) == (selected_child, "stopped", 2)
        assert observe() == (catalog, expected)
        stop_binding = stopping.current()
        assert stopping.store.current() is stop_binding.authority
        assert monotonic() < stop_binding.authority.expires
        with (outside / "disposition").open("x") as disposition:
            disposition.write("Committed and independently observed first assignment at stopped version 2\n")
        del returned  # Withhold the real return after outside disposition.
        for _ in range(2):
            with closing(Database(main, acquisition_timeout=.25)) as db:
                assert result(selection(db, "read").read(selected_child)) == (selected_child, "stopped", 2)
            assert observe() == (catalog, expected)
