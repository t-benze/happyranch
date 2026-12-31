"""Real disconnected Starts and logical turns. No process or execution permit."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import astuple, replace
from datetime import datetime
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
from runtime.infrastructure.subthread_turns import Reservation, Turns, _Control, _SelectedTurns, _Selection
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
        assert rows("PRAGMA integrity_check") == (("ok",),) and not rows("PRAGMA foreign_key_check")
        catalog = rows("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name")
        tables = {"schema_version": Counter(map(typed, rows("PRAGMA schema_version")))}
        for kind, name, _, _ in catalog:
            if kind == "table":
                quoted = '"' + name.replace('"', '""') + '"'
                tables[name] = Counter(map(typed, rows(f"SELECT * FROM {quoted}")))
    assert inputs() == before
    for source, (facts, data) in before.items():
        print(f"snapshot source {source.name}: stat={facts} sha256={hashlib.sha256(data).hexdigest()}", flush=True)
    return catalog, tables


def _selected(org: Any, layout: Scratch, gate: Any, control: Authority, association: _Control,
              child: str, seal: str, action: str, version: int | None = None) -> _SelectedTurns:
    """Construct the independent control context without any keyed inputs."""
    tab = IntentStore(org, layout, gate, lambda: control)
    cell = association.current
    pending = cell if action == "stop" and cell is not None and cell.coordinates.claim.version == version else None
    selection = _Selection(tab, control, association.assignment, child, seal, action, version, pending)
    selected = _SelectedTurns(tab, control.scope, lambda: selection, association)
    assert vars(tab) == dict(org=org, db=org.db, scratch=layout, gate=gate, current=tab.current)
    assert vars(selected) == dict(store=tab, scope=control.scope, current=selected.current, control=association)
    for provider, expected in ((tab.current, control), (selected.current, selection)):
        captured, = provider.__closure__
        assert captured.cell_contents is expected and provider() is expected
        assert provider.__defaults__ is provider.__kwdefaults__ is None
    return selected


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
    assert scratch.parent == Path(gettempdir()).resolve(strict=True)
    assert not any(outside.is_relative_to(protected) for protected in (home, runtime.root, root))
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
        fence.assert_held()
        assert os.path.samestat(os.fstat(home_lock.fd), (home / "daemon.lock").lstat())
        assert not os.get_inheritable(home_lock.fd) and not os.get_inheritable(fence.fd)
        assert home_lock.proof.previous_pid is None
        assert scratch.parent == Path(gettempdir()) and scratch.stat().st_uid == os.getuid()
        assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
        for path in (home, root, outside, root / "workspaces" / L, root / "workspaces" / A):
            assert path.resolve(strict=True) == path and path.is_relative_to(scratch)
            assert path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o700
        assert not outside.is_relative_to(runtime.root) and not outside.is_relative_to(home)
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
        admitted_control = replace(live)

        def selection(db: Database, action: str, version: int | None = None) -> _SelectedTurns:
            proof = replace(admitted_control, expires=monotonic() + 10)
            return _selected(reopen(org, db), layout, gate, proof, _Control(ref),
                             selected_child, events[ref], action, version)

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


_RECEIVED_ANSWER = "  答え — e\u0301  "
_RECEIVED_SUMMARY = "Résolu — réponse vérifiée 雪"


class _InspectionGate:
    """Signal contention only after a failed acquisition of the common lock."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.waiting = Event()

    def acquire(self, timeout: float) -> bool:
        end = monotonic() + timeout
        if self.lock.acquire(False):
            return True
        self.waiting.set()
        return self.lock.acquire(timeout=max(0, end - monotonic()))

    def release(self) -> None:
        self.lock.release()

    def __enter__(self) -> None:
        assert self.acquire(1)

    def __exit__(self, *args: Any) -> None:
        self.release()


@pytest.mark.parametrize("case", ["siblings", "outcomes", "controls", "damage", "expiry"])
async def test_inspection(monkeypatch: Any, case: str) -> None:
    import threading

    # The launcher sets 0077 before making the first temporary directory.
    assert os.umask(0o077) == 0o077
    temporary = Path(gettempdir())
    assert temporary == Path(os.environ["TMPDIR"]) == temporary.resolve(strict=True)
    scratch = Path(mkdtemp(dir=temporary, prefix="inspect-"))
    assert scratch.parent == temporary
    directories = {}

    def check(path: Path) -> None:
        info = path.lstat()
        assert path.resolve(strict=True) == path and path.is_relative_to(scratch)
        assert stat.S_ISDIR(info.st_mode)
        assert path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o700
        assert os.path.samestat(directories.setdefault(path, info), info)

    def create(path: Path) -> Path:
        check(path.parent)
        path.mkdir(mode=0o700)
        check(path)
        return path

    check(scratch)
    home = create(scratch / "daemon")
    outside = create(scratch / "outside")
    assert not list(home.iterdir())
    monkeypatch.setenv("HAPPYRANCH_DAEMON_HOME", str(home))
    home_lock = acquire_daemon_lock(home)
    runtime_path = create(scratch / "runtime")
    orgs = create(runtime_path / "orgs")
    runtime = RuntimeDir.init(runtime_path)
    assert runtime.root == runtime_path and runtime.orgs_dir == orgs
    root = create(orgs / "alpha")
    assert not any(outside.is_relative_to(p) for p in (home, runtime.root, root))
    create(root / "org")
    (root / "org" / "teams.yaml").write_text(
        "default_team: fixture\ntask_default_team: fixture\nteams:\n  fixture:\n"
        "    manager: {kind: human, principal: founder}\n"
        f"    workers: [{L}, {A}, {B}]\n")
    work = create(root / "workspaces")
    for name in (L, A, B):
        create(work / name)
    create(root / "artifacts")
    create(root / "secrets")
    gate = _InspectionGate()
    main = root / "happyranch.db"
    queue = ThreadQueue()
    texts = ("First ordinary message", "Second ordinary message", "Later append")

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

    def custody() -> None:
        for path in directories:
            check(path)
        fence.assert_held()
        assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
        assert os.path.samestat(os.fstat(home_lock.fd), (home / "daemon.lock").lstat())
        assert not os.get_inheritable(home_lock.fd) and not os.get_inheritable(fence.fd)
        assert home_lock.proof.previous_pid is None
        assert not queue.size and not queue._q._unfinished_tasks and not queue._published_once_tokens

    def observe(handle: Database | None = None) -> tuple:
        with gate:
            custody()
            assert stat.S_ISREG(main.lstat().st_mode) and main.lstat().st_nlink == 1
            assert os.path.samestat(main_info, main.lstat())
            assert os.path.samestat(lease_info, lease.lstat()) and set(lease.parent.iterdir()) == {lease}
            assert empty_store._key is None
            if handle is None:
                _retired_pipes(((main_info.st_dev, main_info.st_ino),))
                assert all(not Path(str(main) + suffix).exists() for suffix in ("-wal", "-shm"))
                snapshot = selected_image(main, outside)
            else:
                with handle._lock:
                    assert not handle.in_transaction
                    snapshot = selected_image(main, outside)
            custody()
            return snapshot

    assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
    with org_access(root, exclusive=True) as fence:
        custody()
        with closing(initialize_fresh_org_database(main, expected_org_slug="alpha")):
            pass
        main_info = main.lstat()
        empty_store = OrgSecrets(root, probe=False)
        with _STORES_LOCK:
            assert root not in _STORES
            _STORES[root] = empty_store
        ready_by = monotonic() + 3
        assert store_for(root, deadline=ready_by) is empty_store
        assert empty_store.current_values(deadline=ready_by) == {}
        snapshot = published_snapshot(root)
        assert (snapshot.revision, snapshot.availability, snapshot.values) == (0, "available", ())
        lease = root / "secrets" / "store.lock"
        lease_info = lease.lstat()
        assert monotonic() < ready_by and lease.resolve(strict=True) == lease
        assert stat.S_ISREG(lease_info.st_mode) and lease_info.st_nlink == 1
        schema, tables = observe()
        layout = Scratch(main, schema, True, _untyped(tables["schema_version"])[0][0])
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
                             int(time()) + (6 if case == "expiry" else 120), 1, monotonic() + 30)
            IntentStore(org, layout, gate, lambda: live).initialize()
            layout = replace(layout, fresh=False)
            store = IntentStore(org, layout, gate, lambda: live)
            review = store.review()
            frozen_rows = tuple((i, "founder", body) for i, body in enumerate(texts[:2], 1))
            assert review.projection.cutoff == 2 and review.projection.rows == frozen_rows
            assert monotonic() < _content(org, review.projection, QUESTION)
            assert live.rights.common == live.rights.eligible == ("keeper", "other")
            assert PAIR == ("other", "keeper") and L == "worker"
            assert QUESTION == "  Q?\n漢字 e\u0301 "
            baseline = observe(db)
        assert observe() == baseline
        participant, = _untyped(baseline[1]["thread_participants"])
        assert participant[:2] == (parent, L) and participant[3] == "founder"
        members = ((L, participant[2]),)
        assert review.projection.members == members and review.replies == "[]"
        fingerprint = digest(compact([astuple(live.rights), [2, members, frozen_rows]]).decode())
        assert review.digest == fingerprint
        actors, pending, origin, saved = [], {}, [], []
        references, children, answer_ids, correlations, pipes = set(), set(), set(), set(), set()
        threads = set(threading.enumerate())

        def disposition(label: str, facts: tuple) -> None:
            custody()
            assert live.allowed and time() < live.deadline and monotonic() < live.expires
            with (outside / label).open("x") as out:
                out.write(hashlib.sha256(compact(facts)).hexdigest())
            assert time() < live.deadline and monotonic() < live.expires

        def complement() -> tuple:
            custody()
            assert set(threading.enumerate()) == threads
            _retired_pipes(tuple(pipes))
            records = tuple(sorted((p.name, p.read_bytes()) for p in outside.iterdir() if p.is_file()))
            owners = tuple((a.key, a.child, a.closed(), a._pending, a._control, a._control.current,
                            a._pending.cell, astuple(a._pending.claim), a._pending._transport, a._pending._prepared,
                            a._pending.cell.published, a._pending.cell.deciding, a._pending.cell.cut) for a in actors)
            return records, owners, tuple(pending.items()), tuple(origin)

        def exact(actual: Any, expected: Any, field: str) -> None:
            assert type(actual) is type(expected) and actual == expected, field
            if type(expected) is tuple:
                for value, wanted in zip(actual, expected, strict=True):
                    exact(value, wanted, field)

        def compare(result: Any, expected: tuple) -> None:
            fields = ("child", "phase", "version", "question", "lead", "invitees", "replies", "count",
                      "summary", "reason")
            assert type(result).__slots__ == fields and type(result).__dataclass_params__.frozen
            assert type(result).__repr__ is object.__repr__ and not hasattr(result, "__dict__")
            for name, value in zip(fields, expected, strict=True):
                exact(getattr(result, name), value, name)

        def check_result(item: Any, handle: Database, *, operation: str = "inspect", bound: str = "inspect",
                         request: str | None = None, assignment: str | None = None, seal: str | None = None,
                         proof: Authority | None = None, challenge: str = "", refuse: bool = False) -> None:
            # Only the independently selected facts and a new control enter the
            # reader. Origins, pending receipts and expectations stay outside.
            nonlocal live
            assert observe(handle) == baseline
            before = complement()
            authority = proof or live
            control = _Control(assignment or item.ref)
            selected = _selected(reopen(org, handle), layout, gate, authority, control, item.child,
                                 seal or item.seal, bound, item.version if bound == "stop" else None)
            binding = selected.current()
            assert binding.pending_owner is control.current is None
            calls = 0
            if challenge in ("stable", "replace"):
                later = replace(binding) if challenge == "replace" else binding

                def supply() -> _Selection:
                    nonlocal calls
                    calls += 1
                    return binding if calls == 1 else later

                selected.current = supply
            if challenge in ("wait", "lose", "stale"):
                selected.store.current = lambda: live
            call = selected.inspect if operation == "inspect" else selected.read
            requested = request or item.child
            print(case, item.label, item.version, operation, bound, challenge, "expect",
                  "opaque" if refuse else "exact", flush=True)
            if challenge in ("wait", "lose"):
                with ThreadPoolExecutor(1) as pool:
                    with gate:
                        gate.waiting.clear()
                        future = pool.submit(call, requested)
                        assert gate.waiting.wait(.5) and not future.done()
                        if challenge == "lose":
                            live = replace(live, allowed=False)
                    if refuse:
                        with pytest.raises(Unavailable) as error:
                            future.result(2)
                    else:
                        result = future.result(2)
            elif refuse:
                with pytest.raises(Unavailable) as error:
                    call(requested)
            else:
                result = call(requested)
            assert not gate.lock.locked() and control.current is None
            if challenge in ("stable", "replace"):
                assert calls >= 2
            if refuse:
                failure = error.value
                assert type(failure) is Unavailable and not vars(failure)
                assert failure.args == ("history_unavailable",) and str(failure) == "history_unavailable"
                assert repr(failure) == "Unavailable('history_unavailable')"
            else:
                assert monotonic() < authority.expires
                if operation == "read":
                    assert set(vars(result)) == {"child", "phase", "version"}
                    exact(astuple(result), (item.child, item.phase, item.version), "read header")
                else:
                    expected = (item.child, item.phase, item.version, item.question, L, item.invitees,
                                tuple(item.replies), len(item.replies), item.summary, item.reason)
                    compare(result, expected)
                    saved.append((result, expected))
            # Independent fixture custody, never the expired or refused grant.
            assert complement() == before and observe(handle) == baseline

        def fresh(item: Any, **options: Any) -> None:
            assert observe() == baseline
            with closing(Database(main, acquisition_timeout=.25)) as handle:
                check_result(item, handle, **options)
            assert observe() == baseline

        def start(label: str, question: str, invitees: tuple, *, reader_first: bool = False) -> Any:
            nonlocal baseline
            key = new_key(scope)
            ref = digest(key)
            assert ref not in references and key[64:] == hashlib.sha256(compact([key[:64], astuple(scope)])).hexdigest()
            references.add(ref)
            pending[label] = key
            with closing(Database(main, acquisition_timeout=.25)) as handle:
                store = IntentStore(reopen(org, handle), layout, gate, lambda: live)
                # The outer owner holds the first actual return. The origin
                # does not consume it until the explicit boundary below.
                held = store.start(review, key, question, invitees)
                assert not gate.lock.locked() and monotonic() < live.expires
                committed = observe(handle)
            assert observe() == committed
            child, = [r[1] for r in _untyped(committed[1]["st_child"]) if r[0] == ref]
            assert re.fullmatch("[0-9a-f]{64}", child) and child not in children
            children.add(child)
            assert (held.status, held.child) == ("started", child)
            family = (child, parent, question, 2, live.rights.generation, "policy", live.deadline,
                      compact(astuple(live.rights)).decode(), compact(members).decode(), fingerprint,
                      "[]", "discussing", 1)
            budget, roles = (invitees[0], len(invitees), 2, L, 1), (L, *invitees)
            seal = hashlib.sha256(compact([ref, astuple(scope), ["started", child], family, budget, roles])).hexdigest()
            first = (1, "opening", 1, invitees[0], 2, 0)
            progress = hashlib.sha256(compact([seal, first, [], []])).hexdigest()
            rows = dict(baseline[1])
            additions = dict(st_event=[("started", seal)], st_receipt=[(compact(astuple(scope)), "started")],
                             st_child=[family], st_budget=[budget], st_role=enumerate(roles), st_text=frozen_rows,
                             st_progress=[(*first, progress)])
            for table, changes in additions.items():
                rows[table] = rows[table] + Counter(typed((ref, *row)) for row in changes)
            edges = Counter()
            for head in "0123456789abcdef":
                chain = [head] + sorted(x for x in references if x.startswith(head))
                for left, right in zip(chain, chain[1:] + [""], strict=True):
                    edge = hashlib.sha256(compact(("st-edge-v1", head, left, right))).hexdigest()
                    edges[typed((left, right, edge))] += 1
            rows["st_occupancy"] = edges
            assert committed == (baseline[0], rows)
            baseline = committed
            disposition(label, (ref, child, seal))
            item = SimpleNamespace(label=label, child=child, ref=ref, seal=seal, question=question, invitees=invitees,
                                   version=1, phase="opening", slot=1, speaker=invitees[0], remaining=2,
                                   replies=[], summary=None, reason="", closed=None)
            if reader_first:
                fresh(item)
            origin.append((pending[label], held))
            assert origin[-1][0] == key and origin[-1][1].child == child
            if not reader_first:
                fresh(item)
            return item

        def step(item: Any, phase: str, speaker: str, *, text: str | None = None, target: str | None = None,
                 result: tuple | None = None, checked: bool = False, timeout: bool = False, hold: bool = False) -> None:
            nonlocal baseline
            v, slot, author = item.version + 1, item.slot, item.speaker
            assert live.allowed and monotonic() < live.expires and time() < live.deadline
            with closing(Database(main, acquisition_timeout=.25)) as handle:
                store = IntentStore(reopen(org, handle), layout, gate, lambda: live)
                actor = Turns(store, scope, pending[item.label], item.child, lambda closed=item.closed: closed)
                reserved = actor.reserve(v - 1)
                actors.append(actor)
                assert not gate.lock.locked() and monotonic() < live.expires and time() < live.deadline
                held = observe(handle)
                row, = [r for r in _untyped(held[1]["st_step"]) if r[:2] == (item.ref, v)]
                tokens = row[5:8]
                assert all(re.fullmatch("[0-9a-f]{64}", s) for s in tokens)
                assert len(set(tokens) - correlations) == 3
                correlations.update(tokens)
                claim = Reservation(item.seal, v, slot, item.phase, author, *tokens)
                assert reserved.progress.pending == reserved.progress.custody == claim
                item.version = v
                if item.phase == "follow_up":
                    item.remaining -= 1
                _received_effect(baseline, held, actor, (v, item.phase, slot, author, item.remaining, len(item.replies)),
                                 (v, "reserve", slot, author, *tokens, ""))
                baseline = held
                sender = reserved._binding
                assert actor._pending is sender and actor._control.current is sender.cell
                assert sender.cell.published and not sender.cell.cut and not sender.cell.deciding
                prefix = [dict(id=i, speaker=a, text=t) for i, a, t in item.replies]
                assert reserved.prompt == compact(dict(question=item.question, discussion=item.child, lead=L,
                    invitees=item.invitees, speaker=author, phase=item.phase, remaining=item.remaining, replies=prefix,
                    history=[dict(seq=n, speaker=a, text=b) for n, a, b in frozen_rows], omitted=0))
                disposition(f"{item.label}-{v}", astuple(claim))
                check_result(item, handle)
                if hold:
                    return
                assert time() < live.deadline and monotonic() < live.expires
                retired = ()
                if timeout:
                    assert item.phase == "summary"
                    denied(actor.result, claim, b"{}")
                    check_result(item, handle)
                    raw = None
                    returned = actor.fail(claim, "timeout")
                    item.reason = "timeout"
                elif checked:
                    sent = ('{ "target":null, "reason" : null, "answer": "  答え — e\u0301  " }' if slot == 1 else
                            '{ "unresolved":[], "supporting" : ["' + item.replies[0][0] +
                            '"], "takeaway": "Résolu — réponse vérifiée 雪", "disposition":"resolved" }').encode()
                    packet, raw, retired = _received_packet(reserved, store, work / author, item.child, frozen_rows, prefix)
                    assert raw == sent and pipes.isdisjoint(retired) and set(threading.enumerate()) == threads
                    pipes.update(retired)
                    returned = sender.deliver(packet)
                else:
                    if result is None:
                        raw = answer(text, target)
                        assert json.loads(raw) == dict(answer=text, target=target, reason="Check" if target else None)
                    else:
                        status, takeaway, support, issues = result
                        raw = summary(list(support), takeaway, status, issues)
                        assert json.loads(raw) == dict(disposition=status, takeaway=takeaway,
                                                       supporting=list(support), unresolved=list(issues))
                    returned = actor.result(claim, raw)
                assert not gate.lock.locked() and monotonic() < live.expires and time() < live.deadline
                assert sender.cell.cut and sender.cell.deciding and sender.cell.published
                assert returned.progress.custody == claim and returned.progress.pending is None
                committed = observe(handle)
            assert observe() == committed and set(threading.enumerate()) == threads
            _retired_pipes(tuple(pipes))
            event, = [r for r in _untyped(committed[1]["st_step"]) if r[:2] == (item.ref, v + 1)]
            reply = event[-1]
            if text is not None:
                assert re.fullmatch("[0-9a-f]{64}", reply) and reply not in answer_ids
                answer_ids.add(reply)
                item.replies.append((reply, author, text))
            else:
                assert not reply
            if item.phase != "summary":
                item.slot += 1
            item.phase, item.version, item.speaker, item.summary = phase, v + 1, speaker, result
            kind = "timeout" if timeout else "final"
            _received_effect(baseline, committed, actor, (v + 1, phase, item.slot, speaker, item.remaining,
                             len(item.replies)), (v + 1, kind, slot, author, "", "", "", reply), raw)
            disposition(f"{item.label}-{v + 1}", (astuple(claim), retired, digest(raw.decode()) if raw else kind, reply))
            item.closed = claim
            baseline = committed
            fresh(item)

        def resolve(item: Any, takeaway: str, *, checked: bool = False) -> None:
            step(item, "finished", "", result=("resolved", takeaway, (item.replies[0][0],), ()), checked=checked)

        issues = ("Which version?", "Who confirms?")
        if case == "outcomes":
            opposed = start("opposed", QUESTION, PAIR)
            step(opposed, "opening", B, text=SAVE)
            step(opposed, "summary", L, text=OPPOSED)
            support = tuple(r[0] for r in reversed(opposed.replies))
            step(opposed, "finished", "", result=("disagreement", "Save is contested.", support, issues))
            one = start("single", QUESTION, PAIR)
            step(one, "opening", B, text=SAVE)
            step(one, "summary", L)
            resolve(one, SAVE)
            none = start("none", QUESTION, PAIR)
            step(none, "opening", B)
            step(none, "summary", L)
            step(none, "unresolved", "", result=("unresolved", "No answer.", (), issues))
            directed = start("directed", QUESTION, (A,))
            step(directed, "follow_up", L, text=SAVE, target=L)
            step(directed, "summary", L, text="I confirmed Save.")
            resolve(directed, "Confirmed.")
            failed = start("failed", QUESTION, (A,))
            step(failed, "summary", L, text=SAVE)
            step(failed, "unresolved", "", timeout=True)
            partial = start("partial", QUESTION, (A,))
            step(partial, "summary", L, text=SAVE)
            step(partial, "unresolved", "", result=("unresolved", "Still open.", (partial.replies[0][0],), issues))
        else:
            x = start("X", QUESTION, (A,), reader_first=True)
            y = start("Y", "What does Cancel do?", (B,))
            assert x.seal != y.seal
            if case == "siblings":
                with closing(Database(main, acquisition_timeout=.25)) as db:
                    org = reopen(org, db)
                    assert db.rename_thread_with_audit(parent, subject="After")
                    await arrive(3)
                    preview = IntentStore(org, layout, gate, lambda: live).review().projection
                    assert preview.cutoff == 3 and preview.rows == (*frozen_rows, (3, "founder", texts[2]))
                    later = observe(db)
                assert observe() == later and baseline[0] == later[0]
                for table in baseline[1]:
                    if table.startswith("st_"):
                        assert baseline[1][table] == later[1][table]
                baseline = later
                step(x, "summary", L, text="  答え — e\u0301  ", checked=True)
                step(y, "summary", L, text=CANCEL)
                resolve(x, "Résolu — réponse vérifiée 雪", checked=True)
                resolve(y, "Cancel restores the original value.")
                with closing(Database(main, acquisition_timeout=.25)) as handle:
                    check_result(x, handle)
                    check_result(y, handle)
                fresh(x, proof=replace(live, expires=monotonic() + 10))
            elif case == "expiry":
                step(y, "summary", L, text=CANCEL)
                step(y, "", "", hold=True)
                step(x, "", "", hold=True)
                assert (x.version, y.version) == (2, 4)
                assert observe() == baseline
                expired = replace(live, expires=monotonic() + .05)
                sleep(max(0, expired.expires - monotonic()) + .01)
                assert expired.expires <= monotonic() and time() < live.deadline
                fresh(x, proof=expired, refuse=True)
                fresh(x, proof=replace(live, expires=monotonic() + 10))
                assert time() < live.deadline
                sleep(max(0, live.deadline - time()) + .01)
                assert time() >= live.deadline and monotonic() < live.expires
                fresh(x)
                fresh(y)
                assert all(not a._pending.cell.cut for a in actors[-2:])
            elif case == "damage":
                step(x, "summary", L, text=SAVE)
                step(y, "summary", L, text=CANCEL)
                fresh(y)
                # Change a valid answer, preserving syntax, size and its old seal.
                before = answer(CANCEL)
                damaged = before.replace(b"Cancel", b"cancel")
                assert before != damaged and len(before) == len(damaged)
                with gate, closing(sqlite3.connect(main.as_uri() + "?mode=rw", uri=True, timeout=.25)) as conn:
                    with closing(conn.cursor()) as cursor:
                        cursor.execute("UPDATE st_final SET body=? WHERE intent=? AND version=3 AND body=?",
                                       (damaged, y.ref, before))
                        assert cursor.rowcount == 1
                    conn.commit()
                baseline[1]["st_final"].subtract([typed((y.ref, 3, before))])
                baseline[1]["st_final"].update([typed((y.ref, 3, damaged))])
                assert observe() == baseline
                fresh(y, refuse=True)
                fresh(x)
            else:
                assert case == "controls"
                fresh(x, request=y.child, refuse=True)
                fresh(x)
                fresh(y)
                fresh(x, operation="read", refuse=True)
                fresh(x, bound="read", refuse=True)
                fresh(x, bound="stop", refuse=True)
                fresh(x, operation="read", bound="read")
                fresh(x, assignment=y.ref, refuse=True)
                fresh(x, seal=y.seal, refuse=True)
                fresh(x, challenge="replace", refuse=True)
                fresh(x, challenge="stable")
                fresh(x, proof=replace(live, deadline=live.deadline + 1), refuse=True)
                fresh(x, proof=replace(live, policy="other_policy"), refuse=True)
                fresh(x)
                fresh(y)
                original = live
                fresh(x, challenge="wait")
                fresh(x, challenge="lose", refuse=True)
                assert not live.allowed
                fresh(x, proof=original, challenge="stale", refuse=True)
                live = replace(live, rights=replace(live.rights, generation=18), allowed=True)
                fresh(x, proof=original, challenge="stale", refuse=True)
                fresh(x, refuse=True)
                fresh(y, refuse=True)
                with closing(Database(main, acquisition_timeout=.25)) as handle:
                    review = IntentStore(reopen(org, handle), layout, gate, lambda: live).review()
                fingerprint = digest(compact([astuple(live.rights), [2, members, frozen_rows]]).decode())
                assert review.digest == fingerprint and observe() == baseline
                start("regranted", QUESTION, (A,))
        for result, expected in saved:
            compare(result, expected)
        assert observe() == baseline
        complement()


def _retired_pipes(identities: tuple) -> None:
    for entry in Path("/proc/self/fd").iterdir():
        try:
            info = os.fstat(int(entry.name))
        except OSError as error:
            # Enumerating /proc/self/fd includes the directory descriptor
            # itself, which can already be closed when fstat is attempted.
            assert error.errno == errno.EBADF and not entry.is_symlink()
        else:
            assert (info.st_dev, info.st_ino) not in identities


def _received_packet(reserved, store, cwd, child, rows, prefix=(), *, cut=None, pressure=None,
                     before_admission=None, duplicate=False, buffered=None, longer_transport=False):
    from select import select

    from scripts.test_subthread_exchange import Owner as PipeOwner, Peer, wire

    samples = []

    class TimedOwner(PipeOwner):
        def current(self, process: object | None) -> Any:
            if buffered and process is not None and not samples and binding._prepared.dialog.pending == (0, "call_0"):
                import array
                import fcntl
                import termios

                # The RPC was accepted. Record whether the trailing event has
                # already left the pipe before adding bounded owner latency.
                queued = array.array("i", [0])
                fcntl.ioctl(process.stdout.fileno(), termios.FIONREAD, queued, True)
                start = monotonic()
                sleep(10.1 if buffered == "late" else .01)
                samples.append((queued[0], monotonic() - start))
            return super().current(process)

    class RecordingPeer(Peer):
        wire_in = 0

        def launch(self):
            self.event(id=self.negotiate(), result=self.start)
            self.event(method="thread/started", params=dict(thread=self.thread))
            ack = self.hooks()
            self.quiet()
            self.event(id=ack, result={"data": [self.inventory]})

        def send(self, data, target=None):
            frame = json.loads(data) if target is None else {}
            if buffered and frame.get("method") == "item/tool/call" and frame["id"] == 0:
                event = dict(method="account/rateLimits/updated", params={})
                self.sent.append(event)
                data += wire(event) + b"\n"
                fd = self.out.fileno()
                assert len(data) <= os.fpathconf(fd, "PC_PIPE_BUF")
                assert os.write(fd, data) == len(data)
            else:
                super().send(data, target)
            self.wire_in += len(data)
            if target is None:
                if frame.get("method") == "item/completed":
                    item = frame["params"]["item"]
                    if item.get("phase") == "final_answer":
                        info = os.fstat(self.out.fileno())
                        sent.append((frame["params"]["threadId"], frame["params"]["turnId"],
                                     (info.st_dev, info.st_ino), item["text"].encode()))

    claim = reserved.progress.pending
    binding = reserved._binding
    owner = TimedOwner(SimpleNamespace(digest=reserved.admission.digest), claim.attempt)
    owner.grant = reserved.admission
    owner.lock = store.gate
    proof = store.current()
    deadline = min(proof.expires, monotonic() + .75) if before_admission == "expired" else proof.expires
    if longer_transport:
        deadline = monotonic() + 45
    owner.evidence = replace(owner.evidence, generation=proof.rights.generation,
                             deadline=deadline, cwd=str(cwd), roots=(str(cwd),))
    peer = RecordingPeer(owner)
    peer.thread["cwd"] = peer.start["cwd"] = peer.inventory["cwd"] = str(cwd)
    peer.start["runtimeWorkspaceRoots"] = [str(cwd)]
    if before_admission != "caller":
        binding.prepare(owner)
    if before_admission == "expired":
        sleep(max(0, deadline - monotonic()) + .01)
        assert deadline <= monotonic() < proof.expires and time() < proof.deadline
    sent, pipes = [], []

    def obsolete(process):
        owner.process = None
        try:
            binding.prepare(owner)
        finally:
            owner.process = process
        pytest.fail("Obsolete saved reading reached preparation before transfer")

    def reply(p):
        for stream in (p.reader, p.out, p.err):
            info = os.fstat(stream.fileno())
            pipes.append((info.st_dev, info.st_ino))
        assert len(set(pipes)) == 3
        if before_admission is not None:
            fd = p.reader.fileno()
            assert select([fd], [], [], 3)[0]
            observed = os.read(fd, 1)
            assert observed == b"", "Pre-admission refusal sent bytes"
            return observed
        prompt = p.begin()
        if duplicate:
            process = owner.process
            original = process.stdin, process.stdout, process.stderr
            refused, receipt = binding.exchange(process)
            assert refused.candidate is None and refused.usage is None and not refused.uncertain and receipt is None
            assert all(not stream.closed for stream in original), "Duplicate retired the first owner's pipes"
        opening = claim.phase == "opening"
        assert prompt == wire(dict(question=QUESTION, discussion=child, lead=L, invitees=[A],
                   speaker=A if opening else L, phase=claim.phase, remaining=2, replies=list(prefix),
                   history=[dict(seq=seq, speaker=speaker, text=text) for seq, speaker, text in rows],
                   omitted=0))
        assert not any(marker.encode() in wire(p.trace[:4]) for marker in (QUESTION, child, rows[0][2]))
        if buffered == "late":
            p.announce(cursor=None)
            p.call(namespace=None)
            assert select([p.reader], [], [], 14)[0]
            return  # Peer.run reads all subsequent bytes through raw EOF.
        if cut is not None:
            _cut_buffered_page(p, rows, lambda: cut(binding, owner, p), pressure)
            return
        cursor = None
        found = {}
        for index in range(128):
            if index == 0 and pressure is not None:
                page = _cut_buffered_page(p, rows, None, pressure)
            else:
                argument = dict(cursor=cursor)
                namespace = {"namespace": None} if opening else {}
                call = dict(type="dynamicToolCall", id=f"call_{index}", tool="history_page", arguments=argument,
                            **namespace)
                p.notify("item/started", item=dict(call, status="inProgress"))
                p.call(index, arguments=argument, **namespace)
                page = json.loads(p.response(index))
                p.notify("item/completed", item=dict(call, status="completed", success=True))
            for part in page["rows"]:
                seq, speaker = part["seq"], part["speaker"]
                known, previous = found.get(seq, (speaker, b""))
                assert seq >= max(found, default=0) and speaker == known and part["offset"] == len(previous), (
                    "Received history fragments out of order")
                found[seq] = (speaker, previous + part["text"].encode())
            cursor = page["next"]
            if page["end"]:
                assert cursor is None
                break
        else:
            pytest.fail("No end to the received history")
        assert tuple((seq, speaker, data.decode()) for seq, (speaker, data) in found.items()) == rows
        total = 13 if opening else 14
        usage = dict(inputTokens=10, outputTokens=total - 10, totalTokens=total,
                     cachedInputTokens=0, reasoningOutputTokens=0)
        p.notify("thread/tokenUsage/updated", tokenUsage=dict(last=usage, total=usage))
        raw = '{ "target":null, "reason" : null, "answer": ' + wire(_RECEIVED_ANSWER).decode() + ' }'
        if not opening:
            received, = json.loads(prompt)["replies"]
            raw = '{ "unresolved":[], "supporting" : ' + wire([received["id"]]).decode()
            raw += ', "takeaway": ' + wire(_RECEIVED_SUMMARY).decode() + ', "disposition":"resolved" }'
        p.final(raw)
        p.complete(items=[])

    result = peer.run(reply, exchange=obsolete if before_admission == "caller" else binding.exchange,
                      before_admission=before_admission)
    if before_admission is not None:
        assert not peer.sent and not peer.trace and not sent and not peer.wire_in
        if before_admission != "caller":
            outcome, packet = result
            assert outcome.candidate is None and outcome.usage is None and not outcome.uncertain and packet is None
        _retired_pipes(tuple(pipes))
        return tuple(pipes)
    outcome, packet = result
    if buffered:
        (queued, elapsed), = samples
        assert queued == 0 and (elapsed >= 10) == (buffered == "late")
        assert time() < proof.deadline and monotonic() < min(proof.expires, deadline)
        print(f"coalesced {buffered}: unread={queued}, validation={elapsed:.3f}s, response={len(peer.extra)}")
        if buffered == "late":
            assert not peer.extra, "Buffered notification revived idle and released page bytes"
            assert binding._prepared.attempt._pages._calls == 0
            assert binding._prepared._receipt is None
            assert outcome.candidate is None and outcome.uncertain and packet is None and not sent
            _retired_pipes(tuple(pipes))
            return tuple(pipes)
    if cut is not None:
        assert outcome.candidate is None and outcome.uncertain and packet is None and not peer.extra
        assert not sent
        _retired_pipes(tuple(pipes))
        return tuple(pipes)
    assert outcome.candidate is not None and not outcome.uncertain and not peer.extra and packet is not None
    assert outcome.usage == (13 if claim.phase == "opening" else 14)
    thread, turn, sender, raw = sent.pop()
    assert not sent and (thread, turn, sender) == (peer.sid, peer.turn, pipes[1])
    _retired_pipes(tuple(pipes))
    with store.gate:
        prepared = binding._prepared
        assert packet is prepared._receipt and packet.raw == raw and packet.pipes == tuple(pipes)
        assert (packet.thread, packet.turn) == (thread, turn)
        assert prepared.process is owner.process and all(stream.closed for stream in prepared._streams)
        assert prepared.evidence.attempt == claim.attempt and prepared.grant is reserved.admission
        prepared._live()
    print(f"received {claim.phase}: frames={len(peer.trace) + len(peer.sent)} "
          f"calls={sum(frame.get('method') == 'item/tool/call' for frame in peer.sent)} "
          f"wire={sum(len(wire(frame)) + 1 for frame in peer.trace + peer.sent)} "
          f"usage={outcome.usage} final={hashlib.sha256(raw).hexdigest()}")
    return packet, raw, tuple(pipes)


def _cut_buffered_page(peer, rows, cut, pressure):
    import array
    import fcntl
    import select
    import termios

    from scripts.test_subthread_exchange import wire

    announcement = peer.announce(cursor=None)
    peer.call(namespace=None)
    fd = peer.reader.fileno()
    capacity = fcntl.fcntl(fd, fcntl.F_GETPIPE_SZ)
    filled = array.array("i", [0])
    until = monotonic() + 2
    while monotonic() < until:
        fcntl.ioctl(fd, termios.FIONREAD, filled, True)
        if filled[0] == capacity:
            break
        sleep(.005)
    assert filled[0] == capacity
    # The first two complete rows and part of the long third row fill the
    # pipe. Neither its continuation token nor the frame trailer fits.
    parts = [wire(dict(seq=seq, speaker=speaker, offset=0, text=text)) for seq, speaker, text in rows[:3]]
    page_start = b'{"rows":[' + b",".join(parts)[:-2]
    expected = wire(dict(id=0, result=dict(success=True, contentItems=[
        dict(type="inputText", text=page_start.decode())])))
    assert len(expected) > capacity * 2
    earlier = b"".join(wire(frame) + b"\n" for frame in peer.trace)
    if pressure is not None:
        pressure.update(capacity=capacity, prefix=expected[:capacity], inbound=peer.wire_in, earlier=len(earlier))
    if cut is None:
        page = json.loads(peer.response(0))
        frame = wire(peer.trace[-1]) + b"\n"
        assert frame.startswith(expected[:capacity]) and len(frame) > capacity
        pressure["frame"] = len(frame)
        peer.notify("item/completed", item=dict(announcement, status="completed", success=True))
        return page
    cut()
    observed = bytearray()
    until = monotonic() + 3
    while monotonic() < until:
        assert select.select([fd], [], [], max(0, until - monotonic()))[0]
        more = os.read(fd, 131072)
        if not more:
            break
        observed.extend(more)
        assert len(observed) <= capacity, "Private bytes reached the pipe after the authority cut"
    else:
        pytest.fail("Pipe did not retire after the authority cut")
    assert observed == expected[:capacity] and b"\n" not in observed
    print(f"authority cut: {capacity} already-buffered disclosure bytes, zero later bytes, no complete page")
    if pressure is not None:
        pressure["disclosed"] = len(earlier) + len(observed)
        print(f"earlier={len(earlier)} buffered={len(observed)} inbound_written={peer.wire_in} "
              f"disclosed_sha256={hashlib.sha256(earlier + observed).hexdigest()}")


def _untyped(rows):
    return [tuple(value for _, value in row) for row in rows.elements()]


def _received_effect(before, after, turn, state, step, raw=None):
    catalog, old = before
    assert after[0] == catalog and set(after[1]) == set(old)
    ref = digest(turn.key)
    (intent, _, original_seal), = [row for row in _untyped(old["st_event"]) if row[0] == ref]
    assert intent == ref
    expected = dict(old)
    expected["st_step"] = old["st_step"] + Counter([typed((ref, *step))])
    if raw is not None:
        expected["st_final"] = old["st_final"] + Counter([typed((ref, step[0], raw))])
        assert after[1]["st_final"] == expected["st_final"], "Received final BLOB differs from the send buffer"
    steps = sorted(row[1:] for row in _untyped(expected["st_step"]) if row[0] == ref)
    finals = sorted((v, hashlib.sha256(body).hexdigest())
                    for key, v, body in _untyped(expected["st_final"]) if key == ref)
    (previous,) = [row for row in _untyped(old["st_progress"]) if row[0] == ref]
    seal = hashlib.sha256(compact([original_seal, state, steps, finals])).hexdigest()
    expected["st_progress"] = (old["st_progress"] - Counter([typed(previous)])
                               + Counter([typed((ref, *state, seal))]))
    assert after == (catalog, expected)


@pytest.mark.parametrize(("excluded", "case"), [
    (12, "dormant"), (12, "release-loss"), (12, "withheld"), (12, "overflow"),
    (12, "alternate-store"), (12, "alternate-reopen"),
    (12, "saved-invalid"), (12, "saved-supplied"), (12, "saved-keyed"),
    (12, "buffer-idle"), (12, "buffer-input"), (12, "buffer-grant"),
    (12, "coalesced-late"), (12, "coalesced-live"),
    (12, "buffer-invalid"), (12, "buffer-supplied"),
    (12, "direct-invalid"), (12, "direct-supplied"), (12, "direct-keyed"), (12, "direct-selected"),
    (12, "whole-invalid"), (12, "whole-supplied"), (12, "whole-keyed"), (12, "whole-selected"),
    (4, "roundtrip"), (12, "roundtrip"), (12, "sibling"),
    (12, "stop"), (12, "buffer-live"), (12, "buffer-loss"), (12, "buffer-expiry"),
    (12, "buffer-selected"), (12, "buffer-keyed"), (12, "saved-reading"),
    (12, "first-occupied"), (12, "first-expired"), (12, "duplicate"),
    (12, "expired-receipt"), (12, "control-expiry"), (12, "busy-abort")])
async def test_received_final(monkeypatch, excluded, case):
    """Observe actual guarded receipt delivery against independently captured pipe and SQLite data."""
    from runtime.models import TaskRecord, ThreadInvocationPurpose

    scratch = Path(mkdtemp(prefix="received-final-", dir=gettempdir())).resolve()
    home, outside = scratch / "daemon", scratch / "outside"
    home.mkdir(mode=0o700)
    outside.mkdir(mode=0o700)
    outside_identity = outside.stat()
    monkeypatch.setenv("HAPPYRANCH_DAEMON_HOME", str(home))
    assert home.resolve(strict=True) == home and not list(home.iterdir())
    home_lock = acquire_daemon_lock(home)
    runtime = RuntimeDir.init(scratch / "runtime")
    root = runtime.orgs_dir / "alpha"
    (root / "org").mkdir(mode=0o700, parents=True)
    (root / "org" / "teams.yaml").write_text(
        "default_team: fixture\ntask_default_team: fixture\nteams:\n  fixture:\n"
        f"    manager: {{kind: human, principal: founder}}\n    workers: [{L}, {A}]\n")
    for agent in (L, A):
        (root / "workspaces" / agent).mkdir(mode=0o700, parents=True)
    main = root / "happyranch.db"
    gate, queue = Lock(), ThreadQueue()
    task = TaskRecord(id=f"TASK-{uuid4().int % 900000000 + 100000000}", assigned_agent=L, team="fixture",
                      brief="Synthetic attribution")
    texts = tuple('雪"' * 23000 if case.startswith("buffer-") and i == 3 else
                  f" Private {case} message {i:02} — 雪 e\u0301 " for i in range(1, 20))
    rows = tuple((i, L if i == 2 else "founder", texts[i - 1])
                 for i in range(1, 19) if i != excluded)

    async def take(jobs):
        arrival, = jobs
        assert arrival.agent_name == L
        job = ThreadJob("alpha", arrival.invocation_token)
        await queue.put(job)
        assert await queue.get() == job and queue.size == 0
        return job

    def settle(job, result, outcome, seq):
        assert result.outcome == outcome and not result.retry_required and result.follow_on_token is None
        assert result.required_through_seq == result.acknowledged_through_seq == seq
        queue.acknowledge_once(job)
        queue._q.task_done()

    with org_access(root, exclusive=True) as fence:
        fence.assert_held()
        assert os.path.samestat(os.fstat(home_lock.fd), (home / "daemon.lock").lstat())
        assert not os.get_inheritable(home_lock.fd) and not os.get_inheritable(fence.fd)
        assert home_lock.proof.previous_pid is None
        assert scratch.parent == Path(gettempdir()) and scratch.stat().st_uid == os.getuid()
        assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
        for path in (home, root, outside, root / "workspaces" / L, root / "workspaces" / A):
            assert path.resolve(strict=True) == path and path.is_relative_to(scratch)
            assert path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o700
        assert not outside.is_relative_to(runtime.root) and not outside.is_relative_to(home)
        with closing(initialize_fresh_org_database(main, expected_org_slug="alpha")) as db:
            with gate, db._lock:
                fence.assert_held()
                schema, pristine = selected_image(main, outside)
                assert not pristine["tasks"] and not pristine["workflow_task_ownership"]
            db.insert_task(task)
        main_identity, root_identity = main.lstat(), root.lstat()
        secret_store = OrgSecrets(root, probe=False)
        with _STORES_LOCK:
            assert root not in _STORES
            _STORES[root] = secret_store
        bound = monotonic() + 3
        assert store_for(root, deadline=bound) is secret_store and secret_store.current_values(deadline=bound) == {}
        secret_view = published_snapshot(root)
        assert (secret_view.revision, secret_view.availability, secret_view.values) == (0, "available", ())
        lease = root / "secrets" / "store.lock"
        lease_identity = lease.lstat()

        def verify_custody():
            fence.assert_held()
            assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
            assert os.path.samestat(main_identity, main.lstat()) and main.lstat().st_nlink == 1
            assert stat.S_ISREG(main.lstat().st_mode) and os.path.samestat(root_identity, root.lstat())
            assert os.path.samestat(os.fstat(home_lock.fd), (home / "daemon.lock").lstat())
            assert outside == outside.resolve(strict=True) and os.path.samestat(outside_identity, outside.lstat())
            assert stat.S_IMODE(outside.lstat().st_mode) == 0o700 and outside.lstat().st_uid == os.getuid()
            assert os.path.samestat(lease_identity, lease.lstat()) and set(lease.parent.iterdir()) == {lease}

        def observe(db=None):
            with gate:
                verify_custody()
                assert queue.size == 0 and not queue._published_once_tokens and not queue._q._unfinished_tasks
                if db is None:
                    names = [main.with_name(main.name + suffix) for suffix in ("", "-wal", "-shm")]
                    assert not names[1].exists() and not names[2].exists()
                    _retired_pipes(((main_identity.st_dev, main_identity.st_ino),))
                    image = selected_image(main, outside)
                else:
                    with db._lock:
                        assert not db.in_transaction
                        image = selected_image(main, outside)
                verify_custody()
                return image

        seeded_schema, seeded = observe()
        assert seeded_schema == schema and set(seeded) == set(pristine)
        assert {table for table in seeded if seeded[table] != pristine[table]} == {"tasks", "workflow_task_ownership"}
        assert _untyped(seeded["workflow_task_ownership"]) == [(task.id, "alpha", 1, "legacy", None)]
        ((cookie,),) = _untyped(seeded["schema_version"])
        layout = Scratch(main, schema, True, cookie)
        with closing(Database(main, acquisition_timeout=.25)) as db:
            org = SimpleNamespace(root=root, slug="alpha", db=db)
            service = SharedArtifactService(db, ArtifactStore(root / "artifacts"), known_agents={L, A})
            parent, seq, jobs = db.compose_shared_thread(thread=ThreadRecord(id="", subject="Received"),
                speaker="founder", participants=[L], recipients=[L], initial_recipients=[L],
                body_markdown=texts[0], attachments=[], service=service)
            assert seq == 1
            opening = await take(jobs)
            claim = db.claim_conversational_reply(opening.invocation_token)
            assert (claim.thread_id, claim.agent_name, claim.running_from_seq, claim.running_through_seq) == (
                parent, L, 1, 1)
            addresses = db.prepare_thread_message(texts[1])
            with db._lock:
                seq, result, follow = db.reply_conversational(thread_id=parent, speaker=L, body_markdown=texts[1],
                    attachments=[], token=opening.invocation_token, token_purpose=ThreadInvocationPurpose.REPLY,
                    _addresses=addresses)
            assert seq == 2 and not follow
            db.increment_thread_turns_used(parent, by=1)
            AuditLogger(db).log_thread_message_sent(parent, seq=2, speaker=L, kind="message")
            settle(opening, result, "reply", 1)

            async def add(seq):
                sender, task_id = (L, task.id) if seq == excluded else ("founder", None)
                prior = observe(db)[1] if task_id else None
                addresses = db.prepare_thread_message(texts[seq - 1])
                with db._lock:
                    actual, jobs = db.record_conversational_arrival(thread_id=parent, speaker=sender,
                        kind=ThreadMessageKind.MESSAGE, body_markdown=texts[seq - 1], sent_from_task_id=task_id,
                        recipients=[] if task_id else [L], _addresses=addresses)
                assert actual == seq
                db.increment_thread_turns_used(parent, by=1)
                AuditLogger(db).log_thread_message_sent(parent, seq=seq, speaker=sender, kind="message")
                if task_id:
                    assert not jobs
                    after = observe(db)[1]
                    for name in ("thread_reply_delivery_state", "thread_invocations"):
                        assert after[name] == prior[name]
                    assert all(row[3] == "thread_message_sent"
                               for row in _untyped(after["audit_log"] - prior["audit_log"]))
                else:
                    job = await take(jobs)
                    result = db.settle_conversational_reply(token=job.invocation_token, outcome="decline",
                                                            decline_reason="private_fixture")
                    settle(job, result, "decline", seq)

            for seq in range(3, 19):
                await add(seq)
            scope = Scope("local", "alpha", "founder", parent)
            short_work = case in ("buffer-expiry", "expired-receipt")
            proof = Authority(scope, replace(rights(parent), common=(A,), eligible=(A,), generation=17),
                              "policy", int(time()) + (6 if short_work else 120), 1,
                              monotonic() + (6 if case in ("control-expiry", "buffer-grant") else 45))
            live = [proof]
            IntentStore(org, layout, gate, lambda: proof).initialize()
            layout = replace(layout, fresh=False)
            samples = []
            tracking = None
            # Synthetic owner attestations only. Never inspect frames, call
            # SQL or assert in the supplier. Check the snapshots after unwind.
            def sample(turn: Turns) -> tuple:
                record = turn._pending
                if record is None:
                    return gate.locked(), None
                cell = record.cell
                c = cell.coordinates
                return (gate.locked(), record, cell, turn._control.current, record.turns is turn,
                        record.cell.published, cell.cut, cell.deciding, record._transport, record._prepared,
                        record.original.reserved._binding, c.identity, c.assignment, astuple(c.scope),
                        c.child, c.cutoff, astuple(c.claim), c.generation, c.deadline, c.expires,
                        c.gate, c.org, c.db)

            # Matched direct-invalid also exercises the successful path.
            # Initial owner (2), first SQL (6), disposal and replay (2),
            # history (4), preflight (1), writer through reload (6), then
            # attached, tentative, precommit, disposed and two release checks.
            def current() -> Authority:
                if tracking is not None:
                    samples.append(sample(tracking))
                    if len(samples) == {"dormant": 25, "release-loss": 27}.get(case):
                        live[0] = None
                if live[0] is None:
                    raise Unavailable()
                return live[0]

            store = IntentStore(org, layout, gate, current)
            review = store.review()
            assert review.projection.cutoff == 18 and review.projection.rows == rows
            original_seed = observe(db)[1]
            await add(19)
            fresh = store.review()
            assert fresh.projection.cutoff == 19 and fresh.projection.rows == (*rows, (19, "founder", texts[18]))
            baseline = observe(db)
            committed = baseline[1]
            assert committed["tasks"] == seeded["tasks"] and committed["workflow_task_ownership"] == seeded["workflow_task_ownership"]
            messages = sorted(_untyped(committed["thread_messages"]), key=lambda row: row[2])
            assert [(r[1], r[2], r[3], r[4], r[5], r[9]) for r in messages] == [
                (parent, n, L if n in (2, excluded) else "founder", "message", texts[n - 1],
                 task.id if n == excluded else None) for n in range(1, 20)]
            def check_seed(image, through, reviewed):
                threads = _untyped(image["threads"])
                assert len(threads) == 1 and threads[0][0] == parent and threads[0][8] == through
                delivery, = _untyped(image["thread_reply_delivery_state"])
                assert delivery[:8] == (parent, L, through, through, None, None, None, None)
                invocations = sorted(_untyped(image["thread_invocations"]))
                mint_ends = [n for n in range(1, through + 1) if n not in (2, excluded)]
                assert len(invocations) == len(mint_ends)
                assert Counter(row[6] for row in invocations) == {"consumed": 1, "declined": through - 3}
                consumed, *declines = invocations
                assert consumed[3] == opening.invocation_token and consumed[13] == 2 and consumed[8] is not None
                assert all(row[8] is None and row[13] is None for row in declines)
                stamp = consumed[9].encode()
                datetime.fromisoformat(stamp.decode())
                assert json.loads(reviewed.replies) == [[2, consumed[0], stamp.hex().upper()]]
                audits = sorted(_untyped(image["audit_log"]))
                sends = [(json.loads(r[4])["seq"], r[2], r[1]) for r in audits if r[3] == "thread_message_sent"]
                assert sends == [(n, L if n in (2, excluded) else "founder", parent) for n in range(1, through + 1)]
                started, = [r for r in audits if r[3] == "thread_started" and r[1] == parent]
                assert started[2] == "founder"
                wakes = [(r[3], json.loads(r[4])) for r in audits
                         if r[3].startswith("thread_reply_wake_") and r[1] == parent and r[2] == L]
                expected = []
                for invocation, preceding, end in zip(invocations, [0, *mint_ends[:-1]], mint_ends, strict=True):
                    start = preceding + 1
                    assert invocation[1:3] == (parent, L) and invocation[4:6] == (start, "reply")
                    expected.append(("thread_reply_wake_created", dict(from_seq=start, through_seq=end,
                                                                     token_prefix=invocation[3][:8])))
                    if end == 1:
                        expected.append(("thread_reply_wake_claimed", dict(from_seq=1, through_seq=1,
                                                                         token_prefix=invocation[3][:8])))
                    expected.append(("thread_reply_wake_settled", dict(covered_from_seq=start,
                        covered_through_seq=end, acknowledged_through_seq=end, required_through_seq=end,
                        outcome="reply" if end == 1 else "decline", claimed_at=invocation[8], minted_at=invocation[7])))
                for (event, payload), (action, fields) in zip(wakes, expected, strict=True):
                    assert event == action and all(payload[name] == value for name, value in fields.items())
                return threads[0][7]

            assert check_seed(original_seed, 18, review) == check_seed(committed, 19, fresh)

            question = "\x01" * 90000 if case == "overflow" else QUESTION

            def reserve():
                nonlocal tracking
                _, ordinary = observe(db)
                key = new_key(scope)
                started = store.start(review, key, question, (A,))
                assert started.status == "started"
                turn = Turns(store, scope, key, started.child, lambda: None)
                v1 = observe(db)
                image = v1[1]
                added = {name: image[name] - ordinary[name] for name in image}
                assert {name for name in image if image[name] != ordinary[name]} == {
                    "st_receipt", "st_child", "st_event", "st_role", "st_budget", "st_text", "st_progress",
                    "st_occupancy",
                }
                ref = digest(key)
                assert _untyped(added["st_receipt"]) == [(ref, compact(astuple(scope)), "started")]
                assert _untyped(added["st_budget"]) == [(ref, A, 1, 2, L, 1)]
                assert added["st_text"] == Counter(typed((ref, *row)) for row in rows)
                assert added["st_role"] == Counter([typed((ref, 0, L)), typed((ref, 1, A))])
                (family,) = _untyped(added["st_child"])
                assert family[:8] == (ref, started.child, parent, question, 18, 17, "policy", proof.deadline)
                identifier_seal = hashlib.sha256(compact([ref, astuple(scope), ["started", started.child],
                                                           family[1:], [A, 1, 2, L, 1], [L, A]])).hexdigest()
                assert _untyped(added["st_event"]) == [(ref, "started", identifier_seal)]
                initial = (1, "opening", 1, A, 2, 0)
                seal = hashlib.sha256(compact([identifier_seal, initial, [], []])).hexdigest()
                assert _untyped(added["st_progress"]) == [(ref, *initial, seal)]
                assert family[8:] == (compact(astuple(proof.rights)).decode(),
                    compact(review.projection.members).decode(), review.digest, review.replies, "discussing", 1)
                existing = [r[0] for r in _untyped(ordinary["st_receipt"]) if r[0][0] == ref[0]]
                previous = max((k for k in existing if k < ref), default=ref[0])
                following = min((k for k in existing if k > ref), default="")

                def edge(source: str, target: str) -> tuple:
                    stamp = hashlib.sha256(compact(("st-edge-v1", source[0], source, target))).hexdigest()
                    return typed((source, target, stamp))

                assert ordinary["st_occupancy"] - image["st_occupancy"] == Counter([edge(previous, following)])
                assert added["st_occupancy"] == Counter([edge(previous, ref), edge(ref, following)])
                assert all(not (ordinary[n] - image[n]) for n in image if n != "st_occupancy")
                assert v1[0] == baseline[0] and sum(added["st_child"].values()) == 1
                if case in ("dormant", "release-loss", "direct-invalid"):
                    denied(turn.reserve, 2)
                    assert turn._pending is None and observe(db) == v1
                    tracking = turn
                try:
                    pending = turn.reserve(1)
                except Lost:
                    with gate:
                        caught = sample(turn)
                    assert case in ("dormant", "release-loss") and live[0] is None
                    assert caught == samples[-1]
                    pending = None
                else:
                    assert case not in ("dormant", "release-loss")
                finally:
                    tracking = None
                v2 = observe(db)
                event, = [r for r in _untyped(v2[1]["st_step"]) if r[0] == ref]
                prep, sid, attempt = event[5:8]
                assert len({prep, sid, attempt}) == 3 and all(re.fullmatch("[0-9a-f]{64}", v)
                                                            for v in (prep, sid, attempt))
                claim = Reservation(identifier_seal, 2, 1, "opening", A, prep, sid, attempt)
                _received_effect(v1, v2, turn, (2, "opening", 1, A, 2, 0),
                                 (2, "reserve", 1, A, prep, sid, attempt, ""))
                if samples:
                    assert len(samples) == (25 if case == "dormant" else 27)
                    assert samples[:21] == [(True, None)] * 21
                    record = turn._pending
                    cell = record.cell
                    expected = (True, record, cell, cell, True, False, False, False, None, None, None,
                                turn._control.identity, ref, astuple(scope), started.child, 18, astuple(claim),
                                17, proof.deadline, proof.expires, gate, id(org), id(db))
                    assert samples[21:] == [expected] * (len(samples) - 21)
                    assert record.original.proof is proof and record.claim == claim
                    assert record.cell.published is (pending is not None)
                    print(case, "exact dormant record before INSERT through supplier", len(samples), flush=True)
                if pending is None:
                    with gate:
                        verify_custody()
                        live[0] = replace(proof, expires=monotonic() + 10)
                        reopened = Database(main, acquisition_timeout=.25)
                    with closing(reopened):
                        tab = IntentStore(reopen(org, reopened), layout, gate, lambda: live[0])
                        pending = Turns(tab, scope, key, started.child, lambda: None).read()
                    assert pending._binding is None and live[0] is not proof
                elif case == "withheld":
                    assert pending._binding is turn._pending and turn._pending.cell.published
                    del pending
                    pending = turn.read()
                    assert pending._binding is None and not turn._pending.cell.cut
                assert pending.progress.pending == pending.progress.custody == claim
                assert pending.progress.row() == (2, "opening", 1, A, 2, 0)
                replay = turn.read()
                assert replay == pending and replay._binding is None and observe(db) == v2
                return turn, pending

            first, opening = reserve()
            if case in ("sibling", "stop", "buffer-selected", "buffer-keyed", "buffer-invalid", "buffer-supplied"):
                sibling, other = reserve()
            before = observe(db)
            cwd = root / "workspaces" / A

            def selected_stop(turn, reservation, *, counterpart=None):
                control = replace(proof, expires=monotonic() + 10)
                association = turn._control
                select = _selected(org, layout, gate, control, association, turn.child,
                                   reservation.progress.pending.original, "stop", 2)
                selection, tab = select.current(), select.store
                cell = selection.pending_owner
                assert cell is not reservation._binding, "Selected control carries keyed binding"
                assert cell is association.current is reservation._binding.cell
                assert selection.assignment == digest(turn.key) and cell.coordinates.identity is association.identity
                assert tab is not store and tab.gate is store.gate and control is not proof
                assert set(vars(selection)) == {"store", "authority", "assignment", "child", "original_seal",
                                                "action", "version", "pending_owner"}
                assert selection.authority is control and selection.store is tab
                c = cell.coordinates
                assert c.gate is gate and c.org == id(org) and c.db == id(db)
                assert c.assignment == association.assignment and c.scope == scope and c.child == turn.child
                assert c.claim is reservation.progress.pending and (c.cutoff, c.generation) == (18, 17)
                assert (c.deadline, c.expires) == (proof.deadline, proof.expires)
                assert set(association.__slots__) == {"assignment", "identity", "current"}
                assert type(association.identity) is object
                assert set(cell.__slots__) == {"coordinates", "cut", "deciding", "published"}
                assert cell.published is True
                assert set(cell.coordinates.__slots__) == {"identity", "assignment", "scope", "child", "cutoff",
                                                           "claim", "generation", "deadline", "expires", "gate",
                                                           "org", "db"}
                denied(select.stop, turn.child, 1)
                if counterpart is not None:
                    denied(select.stop, counterpart.child, 2)
                def reject(wrong: _Selection) -> None:
                    denied(_SelectedTurns(tab, scope, lambda: wrong, association).stop, turn.child, 2)
                    assert not cell.cut and not cell.deciding

                reject(replace(selection, pending_owner=None))
                reject(replace(selection, pending_owner=replace(cell)))
                reject(replace(selection, original_seal="0" * 64))
                reject(replace(selection, version=True))
                if counterpart is not None:
                    reject(replace(selection, pending_owner=counterpart._control.current))
                assert select.current() is selection and tab.current() is control
                result = select.stop(turn.child, 2)
                assert (result.child, result.phase, result.version) == (turn.child, "stopped", 3)

            def stopped_image():
                current = observe(db)
                _received_effect(before, current, first, (3, "stopped", 1, "", 2, 0),
                                 (3, "stop", 1, A, "", "", "", ""))
                return current

            def reopen_stopped():
                with gate:
                    verify_custody()
                    reopened = Database(main, acquisition_timeout=.25)
                with closing(reopened):
                    fresh = IntentStore(reopen(org, reopened), layout, gate, lambda: proof)
                    restored = Turns(fresh, scope, first.key, first.child, lambda: None).read().progress
                    assert restored.row() == (3, "stopped", 1, "", 2, 0)
                    assert restored.custody == opening.progress.pending and restored.pending is None
                    assert restored.replies == () and restored.summary is None

            def advance(turn, reserved, previous, *, pressure=None, duplicate=False, buffered=None):
                packet, raw, pipes = _received_packet(reserved, store, cwd, turn.child, rows,
                                                      pressure=pressure, duplicate=duplicate, buffered=buffered)
                advanced = reserved._binding.deliver(packet)
                reply, = advanced.progress.replies
                assert advanced.progress.pending is None and re.fullmatch("[0-9a-f]{64}", reply.id)
                assert reserved._binding._prepared._receipt is None
                denied(reserved._binding.deliver, packet)
                assert turn.read().progress == advanced.progress
                _received_effect(previous, observe(db), turn, (3, "summary", 2, L, 2, 1),
                                 (3, "final", 1, A, "", "", "", reply.id), raw)
                assert reply.text == _RECEIVED_ANSWER and advanced.progress.custody == reserved.progress.pending
                return pipes

            supplied = b'{ "answer" : "distinct supplied answer", "reason" : null, "target": null }'
            winner = "selected" if case == "saved-reading" else case.split("-")[-1]

            def win() -> tuple:
                claim = opening.progress.pending
                assert first.read().progress == opening.progress and observe(db) == before
                if winner in ("selected", "keyed"):
                    if winner == "selected":
                        selected_stop(first, opening, counterpart=sibling if case == "buffer-selected" else None)
                    else:
                        denied(first.stop, 1)
                        assert first.stop(2).progress.row() == (3, "stopped", 1, "", 2, 0)
                    won = stopped_image()
                    progress = first.read().progress
                    assert progress.row() == (3, "stopped", 1, "", 2, 0) and progress.replies == ()
                else:
                    assert winner in ("invalid", "supplied")
                    invalid = winner == "invalid"
                    progress = (first.fail(claim, "invalid") if invalid else first.result(claim, supplied)).progress
                    won = observe(db)
                    assert progress.row() == (3, "summary", 2, L, 2, int(not invalid))
                    rid = ""
                    if not invalid:
                        reply, = progress.replies
                        rid = reply.id
                        assert re.fullmatch("[0-9a-f]{64}", rid)
                        assert (reply.text, reply.speaker) == ("distinct supplied answer", A)
                    _received_effect(before, won, first, progress.row(),
                                     (3, "invalid" if invalid else "final", 1, A, "", "", "", rid),
                                     None if invalid else supplied)
                assert progress.pending is None and progress.custody == claim and progress.summary is None
                assert first.read().progress == progress and observe(db) == won
                assert time() < proof.deadline and monotonic() < proof.expires
                print(case, "confirmed winner", progress.row(), flush=True)
                return won

            if case == "overflow":
                assert opening.overflow and opening._binding is opening.prompt is opening.admission is None
                assert not first._pending.cell.published
                claim = opening.progress.pending
                denied(first.fail, claim, "invalid")
                denied(first.result, claim, supplied)
                assert observe(db) == before
                failed = first.fail(claim, "prompt_too_large")
                assert failed.progress.custody == claim and failed.progress.pending is None
                resolved = observe(db)
                _received_effect(before, resolved, first, (3, "summary", 2, L, 2, 0),
                                 (3, "prompt_too_large", 1, A, "", "", "", ""))
                # The original owner still holds custody, but v3 has no pending sender.
                association = first._control
                retained = association.current
                assert retained.coordinates.claim is claim and retained.cut and retained.deciding
                control = replace(proof, expires=monotonic() + 10)
                select = _selected(org, layout, gate, control, association, first.child,
                                   claim.original, "stop", 3)
                stale = replace(select.current(), pending_owner=retained)
                denied(_SelectedTurns(select.store, scope, lambda: stale, association).stop, first.child, 3)
                assert observe(db) == resolved
                assert select.current().pending_owner is None, "Retained v2 custody supplied as pending v3 work"
                stopped = select.stop(first.child, 3)
                assert (stopped.child, stopped.phase, stopped.version) == (first.child, "stopped", 4)
                progress = first.read().progress
                assert progress.custody == claim and progress.pending is None
                assert association.current is retained and retained.cut and retained.deciding
                _received_effect(resolved, observe(db), first, (4, "stopped", 2, "", 2, 0),
                                 (4, "stop", 2, L, "", "", "", ""))
            elif case in ("dormant", "release-loss", "withheld"):
                assert opening._binding is None and (live[0] is proof) == (case == "withheld")
                denied(first.reserve, 1)
                denied(first.reserve, 2)
                denied(first.stop, 1)
                denied(Turns(store, scope, first.key, first.child, lambda: None).stop, 2)
                assert observe(db) == before
                print(case, "sealed v2 and original custody confirmed before Stop", flush=True)
                assert first._pending.cell.published is (case == "withheld"), "Sender armed before failed release"
                progress = first.stop(2).progress
                assert first._pending.cell.cut
                stopped = stopped_image()
                assert progress.pending is None and progress.custody == opening.progress.pending
                assert progress.replies == () and progress.summary is None and progress.row() == (3, "stopped", 1, "", 2, 0)
                assert first.read().progress == progress and observe(db) == stopped
            elif case.startswith("alternate-"):
                def challenge(tab: IntentStore) -> None:
                    other_turn = Turns(tab, scope, first.key, first.child, lambda: None)
                    claim = opening.progress.pending
                    assert other_turn.read().progress == opening.progress
                    denied(other_turn.fail, claim, "invalid")
                    denied(other_turn.result, claim, supplied)
                    denied(other_turn.stop, 2)

                denied(first.fail, replace(opening.progress.pending, slot=True), "invalid")
                denied(first.result, opening.progress.pending, b"{}")
                denied(first.stop, 1)

                def reject_control(target: Any, lock: Any, grant: Authority) -> None:
                    request = _selected(target, layout, lock, grant, first._control, first.child,
                                        opening.progress.pending.original, "stop", 2)
                    denied(request.stop, first.child, 2)
                    assert not first._pending.cell.cut and observe(db) == before

                control = replace(proof, expires=monotonic() + 10)
                if case == "alternate-store":
                    challenge(store)
                    reject_control(org, Lock(), control)
                    reject_control(org, gate, replace(control, scope=replace(scope, parent="wrong")))
                    reject_control(org, gate, replace(control, rights=replace(proof.rights, generation=18)))
                    reject_control(org, gate, replace(control, deadline=control.deadline + 1))
                    reject_control(org, gate, replace(control, expires=monotonic()))
                    admitted = _selected(org, layout, gate, control, first._control, first.child,
                                         opening.progress.pending.original, "stop", 2)
                    stale = admitted.current()
                    changed = replace(stale)
                    grants = [stale]

                    def stale_selection() -> _Selection:
                        return grants.pop() if grants else changed

                    denied(_SelectedTurns(admitted.store, scope, stale_selection, first._control).stop, first.child, 2)
                else:
                    with gate:
                        verify_custody()
                        reopened = Database(main, acquisition_timeout=.25)
                    with closing(reopened):
                        challenge(IntentStore(reopen(org, reopened), layout, gate, lambda: proof))
                        reject_control(reopen(org, reopened), gate, control)
                assert observe(db) == before
                advance(first, opening, before)
            elif case.startswith(("direct-", "whole-")):
                packet, raw, pipes = _received_packet(opening, store, cwd, first.child, rows)
                assert raw != supplied
                binding = opening._binding
                prepared = binding._prepared

                def outstanding() -> None:
                    with gate:
                        verify_custody()
                        assert binding is first._pending and store.current() is proof
                        owner = binding._transport
                        assert owner.lock is gate and prepared.owner is binding and prepared.process is owner.process
                        assert packet is prepared._receipt and packet.raw == raw and packet.pipes == pipes
                        assert prepared.grant is opening.admission and owner.admission() == opening.admission
                        assert owner.current(prepared.process) is prepared.evidence
                        assert prepared.evidence.attempt == binding.claim.attempt
                        assert prepared.evidence.generation == proof.rights.generation == 17
                        prepared.evidence.check()
                        assert time() < proof.deadline and monotonic() < min(prepared.deadline, proof.expires)
                    _retired_pipes(pipes)

                outstanding()
                won = win()
                outstanding()
                if case.startswith("direct-"):
                    denied(prepared._consume, packet)
                else:
                    denied(binding.deliver, packet)
                outstanding()
                assert observe(db) == won
                print(case, "receipt still outstanding, no second effect", flush=True)
            elif case in ("buffer-selected", "buffer-keyed", "buffer-invalid", "buffer-supplied"):
                from runtime.daemon.subthread_exchange import FRAME, WIRE

                stopped_facts, live_facts = {}, {}

                def win_at_pressure(binding: Any, transport: Any, peer: Any) -> None:
                    prepared = binding._prepared
                    with gate:
                        prepared._live()
                        assert store.current() is proof and prepared.grant is opening.admission
                        assert prepared.evidence.generation == proof.rights.generation == 17
                        assert transport.current(transport.process) is prepared.evidence
                    outcomes.append(win())
                    assert store.current() is proof and time() < proof.deadline
                    assert monotonic() < min(proof.expires, prepared.deadline)
                    assert sibling.read().progress == other.progress
                    assert observe(db) == outcomes[0] and prepared._receipt is None
                    assert transport.current(transport.process) is prepared.evidence

                outcomes = []
                pipes = _received_packet(opening, store, cwd, first.child, rows, cut=win_at_pressure,
                                         pressure=stopped_facts)
                stopped, = outcomes
                assert opening._binding._prepared._receipt is None
                if winner in ("selected", "keyed"):
                    reopen_stopped()
                assert sibling.read().progress == other.progress and observe(db) == stopped
                sibling_pipes = advance(sibling, other, stopped)
                match, live_opening = reserve()
                live_pipes = advance(match, live_opening, observe(db), pressure=live_facts)
                assert len(set((*pipes, *live_pipes, *sibling_pipes))) == 9
                assert (live_facts["capacity"], live_facts["prefix"]) == (stopped_facts["capacity"],
                                                                         stopped_facts["prefix"])
                frame, buffered = live_facts["frame"], stopped_facts["capacity"]
                prior = stopped_facts["earlier"] + stopped_facts["inbound"]
                assert stopped_facts["disclosed"] == stopped_facts["earlier"] + buffered
                assert buffered < frame <= FRAME and prior + FRAME <= WIRE
                print(f"matched full frame={frame}, inferred charge={prior + frame}, inferred withheld={frame-buffered}")
            elif case.startswith("saved-"):
                stopped = win()
                unused = _received_packet(opening, store, cwd, first.child, rows, before_admission="caller")
                assert opening._binding._transport is opening._binding._prepared is None
                assert time() < proof.deadline and monotonic() < proof.expires
                if winner in ("selected", "keyed"):
                    reopen_stopped()
                assert observe(db) == stopped
                live_turn, live_opening = reserve()
                live_pipes = advance(live_turn, live_opening, observe(db))
                assert len(set((*unused, *live_pipes))) == 6
            elif case in ("first-occupied", "first-expired"):
                _received_packet(opening, store, cwd, first.child, rows, before_admission=case.removeprefix("first-"))
                assert observe(db) == before and first.read().progress == opening.progress
                assert store.current() is proof and time() < proof.deadline and monotonic() < proof.expires
                assert observe(db) == before
            elif case == "duplicate":
                advance(first, opening, before, duplicate=True)
                after = observe(db)
                denied(first.stop, 2)
                assert observe(db) == after
            elif case == "coalesced-live":
                advance(first, opening, before, buffered="live")
            elif case == "coalesced-late":
                _received_packet(opening, store, cwd, first.child, rows, buffered="late")
                assert first.read().progress == opening.progress and observe(db) == before
            elif case in ("buffer-idle", "buffer-input"):
                facts = {}

                def stall(binding: Any, owner: Any, peer: Any) -> None:
                    prepared = binding._prepared
                    with gate:
                        prepared._live()
                        assert owner.current(owner.process) is prepared.evidence
                        if case == "buffer-input":
                            # Queue an unsolicited response before making space.
                            peer.event(id="unexpected", result={})
                    if case == "buffer-idle":
                        # Keep the full pipe undrained past its original idle end.
                        sleep(10.1)
                    assert store.current() is proof and time() < proof.deadline
                    assert monotonic() < min(proof.expires, prepared.deadline)

                _received_packet(opening, store, cwd, first.child, rows, cut=stall, pressure=facts)
                assert facts["disclosed"] == facts["earlier"] + facts["capacity"]
                assert opening._binding._prepared._receipt is None
                assert first.read().progress == opening.progress and observe(db) == before
            elif case in ("buffer-loss", "buffer-expiry", "buffer-grant"):
                def cut(binding: Any, owner: Any, peer: Any) -> None:
                    if case == "buffer-loss":
                        with gate:
                            live[0] = replace(proof, allowed=False)
                            live[0] = replace(proof, rights=replace(proof.rights, generation=18))
                    elif case == "buffer-grant":
                        sleep(max(0, proof.expires - monotonic()) + .01)
                        assert proof.expires <= monotonic() < owner.evidence.deadline and time() < proof.deadline
                    else:
                        sleep(max(0, proof.deadline - time()) + .01)
                        assert time() >= proof.deadline and monotonic() < proof.expires

                _received_packet(opening, store, cwd, first.child, rows, cut=cut,
                                 longer_transport=case == "buffer-grant")
                assert opening._binding._prepared._receipt is None and observe(db) == before
                if case == "buffer-loss":
                    denied(first.read)
                else:
                    control = replace(proof, expires=monotonic() + 10)
                    current = _selected(org, layout, gate, control, first._control, first.child,
                                        opening.progress.pending.original, "read").read(first.child)
                    assert (current.phase, current.version) == ("opening", 2)
                    assert observe(db) == before
            elif case == "busy-abort":
                packet, _, retired = _received_packet(opening, store, root / "workspaces" / A, first.child, rows)
                with closing(sqlite3.connect(main.as_uri() + "?mode=rw", uri=True, timeout=.25,
                                             isolation_level=None)) as holder:
                    with gate:
                        verify_custody()
                        with closing(holder.execute("BEGIN IMMEDIATE")):
                            pass
                    denied(opening._binding.deliver, packet)
                    with gate:
                        assert holder.in_transaction and store.current() is proof and monotonic() < proof.expires
                        verify_custody()
                        holder.rollback()
                _retired_pipes(retired)
                assert observe(db) == before and first.read().progress == opening.progress
            else:
                packet, body, first_pipes = _received_packet(opening, store, root / "workspaces" / A, first.child, rows)
                if case == "sibling":
                    foreign, _, other_pipes = _received_packet(other, store, root / "workspaces" / A, sibling.child, rows)
                    assert not set(first_pipes) & set(other_pipes)
                    refused = False
                    try:
                        opening._binding.deliver(foreign)
                    except Unavailable:
                        refused = True
                    assert observe(db) == before, "Foreign receipt changed the committed image"
                    assert refused and first.read().progress == opening.progress
                    assert sibling.read().progress == other.progress
                    assert first._pending._prepared._receipt is packet
                    assert sibling._pending._prepared._receipt is foreign
                if case == "control-expiry":
                    sleep(max(0, proof.expires - monotonic()) + .01)
                    assert time() < proof.deadline
                    denied(opening._binding.deliver, packet)
                    seal = opening.progress.pending.original
                    expired = _selected(org, layout, gate, replace(proof), first._control, first.child, seal, "read")
                    denied(expired.read, first.child)
                    control = replace(proof, expires=monotonic() + 10)
                    visible = _selected(org, layout, gate, control, first._control, first.child,
                                        seal, "read").read(first.child)
                    assert (visible.child, visible.phase, visible.version) == (first.child, "opening", 2)
                    assert observe(db) == before
                elif case in ("stop", "expired-receipt"):
                    if case == "expired-receipt":
                        sleep(max(0, proof.deadline - time()) + .01)
                        assert monotonic() < proof.expires
                        denied(opening._binding.deliver, packet)
                        assert observe(db) == before
                    selected_stop(first, opening)
                    cut = stopped_image()
                    if case == "stop":
                        denied(opening._binding.deliver, packet)
                        assert sibling.read().progress == other.progress
                    assert observe(db) == cut
                    saved = first.read().progress
                    assert saved.custody == opening.progress.pending and saved.replies == () and saved.summary is None
                else:
                    accepted = opening._binding.deliver(packet)
                    accepted_image = observe(db)
                    fields, = [row for row in _untyped(accepted_image[1]["st_step"])
                               if row[:2] == (digest(first.key), 3)]
                    reply_id = fields[-1]
                    assert re.fullmatch("[0-9a-f]{64}", reply_id)
                    _received_effect(before, accepted_image, first, (3, "summary", 2, L, 2, 1),
                                     (3, "final", 1, A, "", "", "", reply_id), body)
                    answer, = accepted.progress.replies
                    assert (answer.id, answer.speaker, answer.text) == (reply_id, A, _RECEIVED_ANSWER)
                    assert accepted.progress.custody == opening.progress.pending and accepted.progress.pending is None
                    denied(opening._binding.deliver, packet)
                    denied(first.fail, opening.progress.pending, "invalid")
                    denied(first.result, opening.progress.pending, supplied)
                    denied(first.stop, 2)
                    denied(first.reserve, 3)
                    assert observe(db) == accepted_image
                    if case == "sibling":
                        assert sibling.read().progress == other.progress
                        fresh_sibling, control = reserve()
                        matching, raw, _ = _received_packet(control, store, root / "workspaces" / A, fresh_sibling.child, rows)
                        control_before = observe(db)
                        applied = control._binding.deliver(matching)
                        rid = applied.progress.replies[0].id
                        _received_effect(control_before, observe(db), fresh_sibling, (3, "summary", 2, L, 2, 1),
                                         (3, "final", 1, A, "", "", "", rid), raw)
                        assert sibling.read().progress == other.progress
            closed_prefix = observe(db)

        assert observe() == closed_prefix
        if case == "roundtrip":
            _retired_pipes(first_pipes)
            ref = digest(first.key)
            original = opening.progress.pending.original
            retired, = [row for row in _untyped(closed_prefix[1]["st_step"]) if row[:3] == (ref, 2, "reserve")]
            assert monotonic() < proof.expires and time() < proof.deadline
            with (outside / "opening-disposition").open("x") as disposition:
                disposition.write(hashlib.sha256(compact((retired, first_pipes, reply_id))).hexdigest())
            closure = Reservation(original, 2, retired[3], "opening", *retired[4:8])
            with closing(Database(main, acquisition_timeout=.25)) as db:
                owner_store = IntentStore(reopen(org, db), layout, gate, lambda: proof)
                wrong = replace(closure, attempt=closure.session)
                denied(Turns(owner_store, scope, first.key, first.child, lambda: wrong).reserve, 3)
                assert observe(db) == closed_prefix
                successor = Turns(owner_store, scope, first.key, first.child, lambda: closure)
                reserved = successor.reserve(3)
                claim = reserved.progress.pending
                assert len({closure.preparation, closure.session, closure.attempt,
                            claim.preparation, claim.session, claim.attempt}) == 6
                v4 = observe(db)
                _received_effect(closed_prefix, v4, first, (4, "summary", 2, L, 2, 1),
                                 (4, "reserve", 2, L, claim.preparation, claim.session, claim.attempt, ""))
                lead_input = (dict(id=reply_id, speaker=A, text=_RECEIVED_ANSWER),)
                received, raw, summary_pipes = _received_packet(reserved, owner_store, root / "workspaces" / L,
                                                               first.child, rows, lead_input)
                assert not set(first_pipes) & set(summary_pipes)
                outer = reserved._binding.deliver(received)
                finished = observe(db)
                _received_effect(v4, finished, first, (5, "finished", 2, "", 2, 1),
                                 (5, "final", 2, L, "", "", "", ""), raw)
                assert outer.progress.replies == (answer,) and outer.progress.custody == claim
                assert outer.progress.summary.supporting == (reply_id,)
                assert outer.progress.summary.takeaway == _RECEIVED_SUMMARY
            assert observe() == finished
            _retired_pipes(summary_pipes)
            assert monotonic() < proof.expires and time() < proof.deadline
            with (outside / "summary-disposition").open("x") as disposition:
                event = astuple(claim), summary_pipes, hashlib.sha256(raw).hexdigest()
                disposition.write(hashlib.sha256(compact(event)).hexdigest())
            del outer
            for _ in range(2):
                with closing(Database(main, acquisition_timeout=.25)) as db:
                    fresh_control = replace(proof, expires=monotonic() + 10)
                    tab = IntentStore(reopen(org, db), layout, gate, lambda: fresh_control)
                    readback = Turns(tab, scope, first.key, first.child, lambda: None).read()
                    assert readback.progress.row() == (5, "finished", 2, "", 2, 1)
                    assert readback.progress.replies == (answer,) and readback.progress.custody == claim
                    assert readback.progress.summary.supporting == (reply_id,)
                    assert readback.progress.summary.takeaway == _RECEIVED_SUMMARY
                assert observe() == finished
            assert len(_untyped(finished[1]["st_step"])) == 4 and len(_untyped(finished[1]["st_final"])) == 2
        if case in ("stop", "expired-receipt"):
            with closing(Database(main, acquisition_timeout=.25)) as db:
                fresh_control = replace(proof, expires=monotonic() + 10)
                tab = IntentStore(reopen(org, db), layout, gate, lambda: fresh_control)
                assert Turns(tab, scope, first.key, first.child, lambda: None).read().progress == saved
                if case == "stop":
                    assert Turns(tab, scope, sibling.key, sibling.child, lambda: None).read().progress == other.progress
            assert observe() == closed_prefix
        verify_custody()
        with _STORES_LOCK:
            assert _STORES.pop(root) is secret_store
        lockstat = os.fstat(fence.fd)
        assert not os.get_inheritable(home_lock.fd) and not os.get_inheritable(fence.fd)
        assert home_lock.proof.previous_pid is None
    _retired_pipes(((lockstat.st_dev, lockstat.st_ino), (main_identity.st_dev, main_identity.st_ino)))
    print(case, "closed image identical, org and DB descriptors retired, home EX to process exit", flush=True)
