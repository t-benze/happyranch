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


@pytest.mark.parametrize("case", [
    "release", "commit", "duplicate", "miss", "nested", "standalone", "abort", "orders", "guards",
    "page0", "page1", "page2", "page3", "below", "full", "exhaust",
    "first", "debt", "identity", "seal", "index", "proof", "owner", "cursor", "ceiling", "disconnected", "content",
])
def test_received_final_membership(monkeypatch: Any, case: str) -> None:
    """One native membership order on a new guarded alpha store."""
    import asyncio
    asyncio.run(_compare_membership(monkeypatch, case))


async def _compare_membership(monkeypatch: Any, case: str) -> None:
    import threading
    from datetime import timezone
    from runtime.infrastructure.db import lock_diagnostics as diagnostic
    from runtime.infrastructure.subthread_intent import (
        MembershipLayout, MembershipOwner, MembershipLoss, RefusedAddition, Discovery, _SCHEMA,
        _MEMBERSHIP, _CHANGES_AFTER, _FAMILIES_AFTER, _EARLIEST,
    )
    from runtime.infrastructure.subthread_intent import Conflict, _write, _neighbors
    from runtime.models import TaskRecord, ThreadInvocationPurpose
    from runtime.orchestrator.agent_def import parse_agent_file
    from scripts.test_subthread_exchange import Owner as Transport

    def sha(value: Any) -> str:
        return hashlib.sha256(compact(value)).hexdigest()

    def bag(*rows: tuple) -> Counter:
        return Counter(map(typed, rows))

    def equal(actual: tuple, expected: tuple) -> None:
        assert actual[0] == expected[0] and actual[1].keys() == expected[1].keys()
        for table, want in expected[1].items():
            got = actual[1][table]
            assert got == want, (table, len(got), len(want), sha(sorted(map(repr, got.items()))),
                                 sha(sorted(map(repr, want.items()))))

    def stamp(text: str, low: float, high: float) -> str:
        value = datetime.fromisoformat(text)
        assert value.utcoffset().total_seconds() == 0 and low <= value.timestamp() <= high
        return text

    def fds() -> dict:
        handles = {}
        for name in os.listdir("/proc/self/fd"):
            number = int(name)
            try:
                info = os.fstat(number)
            except OSError as exc:
                assert exc.errno == errno.EBADF and not os.path.lexists("/proc/self/fd/" + name)
                continue
            assert number < 3 or not os.get_inheritable(number)
            handles[number] = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        return handles

    assert os.umask(0o077) == 0o077
    temp = Path(os.environ["TMPDIR"])
    assert temp == Path(gettempdir()) == temp.resolve(strict=True)
    zone = Path(mkdtemp(prefix="first-change-", dir=temp))
    print("private", zone, os.getpid(), flush=True)
    identities = {}

    def private(path: Path) -> Path:
        info = path.lstat()
        assert path.is_relative_to(zone) and path.resolve(strict=True) == path
        assert stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700
        assert os.path.samestat(info, identities.setdefault(path, info))
        return path

    def directory(parent: Path, name: str) -> Path:
        p = private(parent) / name
        p.mkdir(mode=0o700)
        return private(p)

    outside = directory(zone, "observations")
    home = directory(zone, "home")
    monkeypatch.setenv("HAPPYRANCH_DAEMON_HOME", str(home))
    home_ex = acquire_daemon_lock(home)
    assert home_ex.proof.previous_pid is None
    live = directory(zone, "runtime")
    orgs = directory(live, "orgs")
    runtime = RuntimeDir.init(live)
    assert runtime.root == live and runtime.orgs_dir == orgs and not outside.is_relative_to(live)
    root = directory(orgs, "alpha")
    work = directory(root, "workspaces")
    cfg = directory(root, "org")
    agents = directory(cfg, "agents")
    artifacts = directory(root, "artifacts")
    secret_dir = directory(root, "secrets")
    assert (L, A, B) == ("worker", "other", "keeper")
    team = ("default_team: fixture\ntask_default_team: fixture\nteams:\n  fixture:\n"
            "    manager: {kind: human, principal: founder}\n    workers: [worker, other, keeper]\n")
    with (cfg / "teams.yaml").open("x") as stream:
        stream.write(team)
    definitions = {}
    for agent in (L, A, B):
        directory(work, agent)
        record = agents / f"{agent}.md"
        with record.open("x") as stream:
            stream.write(f"---\nname: {agent}\nteam: fixture\nrole: worker\nexecutor: synthetic\n---\nLocal only\n")
        parsed = parse_agent_file(record)
        assert (parsed.name, parsed.team, parsed.role) == (agent, "fixture", "worker")
        definitions[record] = parsed
    gate = _InspectionGate()
    queue = ThreadQueue()
    main = root / "happyranch.db"
    files = [Path(str(main) + ext) for ext in ("", "-wal", "-shm")]
    assert not any(os.path.lexists(p) for p in files)
    assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
    initial = fds()
    print("inherited", initial, "home", home_ex.fd, flush=True)
    import asyncio
    loop = asyncio.get_running_loop()
    assert {n for n, (_, _, mode) in initial.items() if stat.S_ISSOCK(mode)} == {
        loop._csock.fileno(), loop._ssock.fileno()}
    for n, (_, _, mode) in initial.items():
        if n > 2 and n != home_ex.fd and not stat.S_ISSOCK(mode):
            target = os.readlink(f"/proc/self/fd/{n}")
            assert (target in ("/dev/null", "anon_inode:[eventpoll]") or
                    stat.S_ISREG(mode) and not target.startswith(str(zone)))
    assert threading.current_thread() is threading.main_thread()
    actors = {threading.main_thread()}
    lease = None
    main_id = None
    sides = {}
    images = 0
    cutoff = float("inf")

    def check() -> None:
        assert monotonic() < cutoff and set(threading.enumerate()) == actors and all(t.is_alive() for t in actors)
        current = fds()
        assert all(current.get(n) == info for n, info in initial.items())
        assert not any(stat.S_ISSOCK(mode) and n not in initial for n, (_, _, mode) in current.items())
        assert os.path.samestat((home / "daemon.lock").lstat(), os.fstat(home_ex.fd))
        assert fence.exclusive and not os.get_inheritable(fence.fd)
        fence.assert_held()
        for path in identities:
            private(path)
        assert tuple(runtime.iter_org_roots()) == (("alpha", root),)
        assert (cfg / "teams.yaml").read_text() == team
        assert all(parse_agent_file(path) == item for path, item in definitions.items())
        assert queue.size == 0 and not queue._q._unfinished_tasks and not queue._published_once_tokens
        if main_id is not None:
            assert os.path.samestat(main_id, main.lstat())
            assert diagnostic._watchdog is watchdog and watchdog in actors
        if lease is not None:
            assert os.path.samestat(lease, (secret_dir / "store.lock").lstat())
            assert list(secret_dir.iterdir()) == [secret_dir / "store.lock"] and secrets._key is None
        assert os.statvfs(outside).f_bavail * os.statvfs(outside).f_frsize > 2**32

    def image(handle: Database | None = None) -> tuple:
        nonlocal images
        with gate:
            check()
            if handle is not None:
                assert handle._lock in diagnostic._locks and not handle.in_transaction
                for path in files:
                    info = path.lstat()
                    assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                    assert os.path.samestat(sides.setdefault(path, info), info)
            else:
                _retired_pipes(tuple((st.st_dev, st.st_ino) for st in sides.values()))
                assert not any(os.path.lexists(path) for path in files[1:])
                sides.clear()
            images += 1
            assert images <= 64
            pair = selected_image(main, outside)
            check()
        print("compare", images, sha(pair[0]), sha(sorted(
            (k, sorted(map(repr, rows.items()))) for k, rows in pair[1].items())), flush=True)
        return pair

    def finish(handle: Database, expected: tuple) -> None:
        check()
        with gate:
            start = monotonic()
            assert not handle.in_transaction
            handle.close()
            assert monotonic() - start < 1 and monotonic() < cutoff
        equal(image(), expected)
        print("retired", id(handle), "images", images, flush=True)

    def working(expected: tuple) -> Database:
        check()
        with gate:
            start = monotonic()
            handle = Database(main, acquisition_timeout=.25)
            duration = monotonic() - start
            assert duration < 1 and monotonic() < cutoff and not handle.in_transaction
        print("working", id(handle), "timeout .25", duration, flush=True)
        equal(image(handle), expected)
        return handle

    # Declare the complete seed before opening the virgin store.
    now = datetime.now(timezone.utc)
    task_id = f"TASK-{100000000 + uuid4().int % 900000000}"
    task = TaskRecord(id=task_id, assigned_agent=L, team="fixture", brief="Synthetic attribution",
                      created_at=now, updated_at=now)
    task_row = (task_id, "pending", L, "fixture", "Synthetic attribution", "task", 0,
                now.isoformat(), now.isoformat(), None, None, None, None, None,
                None, None, 0, *((None,) * 13))
    legacy = (task_id, "alpha", 1, "legacy", None)
    print("planned task", task_row, legacy, flush=True)
    async def exercise() -> None:
        nonlocal main_id, lease, cutoff, watchdog, secrets
        check()
        with gate:
            low, began = time(), monotonic()
            creator = initialize_fresh_org_database(main, expected_org_slug="alpha")
            elapsed, high = monotonic() - began, time()
            watchdog = diagnostic._watchdog
            assert watchdog is not None and watchdog.is_alive() and watchdog.daemon
            assert watchdog.name == "database-lock-watchdog" and creator._lock in diagnostic._locks
            actors.add(watchdog)
            main_id = main.lstat()
            assert not creator.in_transaction
        print("virgin default 5", elapsed, "watchdog", watchdog.ident, watchdog.native_id, "org", fence.fd,
              "creator", id(creator), flush=True)
        native, pristine = image(creator)
        # Predict the untouched catalog independently of this creator.
        assert sha(native) == "e73eb59ad103d5eeebeaaa32a6c779a385277fee166e440e044c04dcfb8892ee"
        assert not pristine["tasks"] and not pristine["workflow_task_ownership"]
        ((cookie,),) = _untyped(pristine["schema_version"])
        assert type(cookie) is int and cookie == 537
        virgin = {name: Counter() for kind, name, _, _ in native if kind == "table"}
        virgin["schema_version"] = bag((cookie,))
        virgin["shared_artifact_org_state"] = bag((1, 0, 0, "incomplete", None, None, None, None, 0))
        markers = dict((name, t) for name, _, t in _untyped(pristine["remote_runner_schema_migrations"]))
        for name in ("generic_remote_jobs_s2_v1", "generic_remote_runner_identity_enrollment_v1"):
            t = stamp(markers[name], low - .001, high + .001)
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", t)
            virgin["remote_runner_schema_migrations"] += bag((name, "complete", t))
        for table in ("workflow_adapter_versions", "workflow_draft_adapter_versions",
                      "workflow_submission_schema_versions", "workflow_seq_schema_versions"):
            virgin[table] = bag((2 if table == "workflow_seq_schema_versions" else 1,))
        state = "installed_legacy_only"
        installed = stamp(_untyped(pristine["workflow_cutover_state"])[0][-1], low, high)
        install_digest = sha(dict(event="adapter_installed", schema_version=1, state_after=state, state_before=None))
        virgin["workflow_cutover_state"] = bag((1, 1, state, "workflow_cutover_reconciler", 1, None, None, installed))
        virgin["workflow_cutover_events"] = bag(("cutover-event-1", 1, None, state, None, install_digest, installed))
        equal((native, pristine), (native, virgin))
        seeded = dict(virgin, tasks=bag(task_row), workflow_task_ownership=bag(legacy))
        print("virgin complete", len(virgin), "cookie", cookie, flush=True)
        check()
        with gate:
            assert not creator.in_transaction
            began = monotonic()
            inserted = creator.insert_task(task)
            spent = monotonic() - began
            assert inserted is task and spent < 1 and not creator.in_transaction
        print("creator seed only", spent, "ended", flush=True)
        equal(image(creator), (native, seeded))
        finish(creator, (native, seeded))

        secrets = OrgSecrets(root, probe=False)
        with _STORES_LOCK:
            assert root not in _STORES
            _STORES[root] = secrets
        ready = monotonic() + 3
        assert store_for(root, deadline=ready) is secrets and secrets.current_values(deadline=ready) == {}
        view = published_snapshot(root)
        assert (view.revision, view.availability, view.values) == (0, "available", ())
        lease = (secret_dir / "store.lock").lstat()
        assert stat.S_ISREG(lease.st_mode) and lease.st_nlink == 1 and monotonic() < ready
        db = working((native, seeded))
        org = SimpleNamespace(db=db, slug="alpha", root=root)
        service = SharedArtifactService(db, ArtifactStore(artifacts), known_agents={L, A, B})
        target = "local-" + uuid4().hex
        cutoff, deadline = monotonic() + 45, int(time()) + (7 if case == "guards" else 120)
        print("target", target, "ends", cutoff, deadline, flush=True)
        owner = MembershipOwner(org, gate, cutoff)

        def mark(label: str) -> None:
            print(label, "remaining", deadline - time(), cutoff - monotonic(), flush=True)
            assert time() < deadline and monotonic() < cutoff

        # All row IDs are file-wide. Preserve a separate per-parent sequence.
        history = []
        parents = {}
        tokens = set()
        logger = AuditLogger(db)
        reason = "private_fixture"

        async def accept(jobs: Any, entry: SimpleNamespace) -> ThreadJob:
            arrival, = jobs
            assert arrival.agent_name == L and arrival.from_seq == entry.first and arrival.through_seq == entry.n
            token = arrival.invocation_token
            assert re.fullmatch("[a-f0-9]{32}", token) and token not in tokens
            tokens.add(token)
            entry.token = token
            job = ThreadJob("alpha", token)
            await queue.put(job)
            assert await queue.get() == job and queue.size == 0
            return job

        def done(job: ThreadJob, settlement: Any, n: int) -> None:
            assert settlement.outcome == ("reply" if n == 1 else "decline")
            assert not settlement.retry_required and settlement.follow_on_token is None
            assert settlement.acknowledged_through_seq == settlement.required_through_seq == n
            queue.acknowledge_once(job)
            queue._q.task_done()

        async def append(seed: SimpleNamespace, n: int) -> None:
            entry = SimpleNamespace(seed=seed, n=n, low=time(), first=seed.ack + 1)
            history.append(entry)
            body = seed.texts[n-1]
            if n == 1:
                with gate:
                    parent, seq, jobs = db.compose_shared_thread(
                        thread=seed.thread, speaker="founder", participants=[L], recipients=[L],
                        initial_recipients=[L], body_markdown=body, attachments=[], service=service)
                assert (parent, seq) == (seed.name, 1)
                job = await accept(jobs, entry)
                with gate:
                    claim = db.claim_conversational_reply(entry.token)
                    assert (claim.thread_id, claim.agent_name, claim.running_from_seq,
                            claim.running_through_seq) == (parent, L, 1, 1)
                entry.job = job
                seed.opening = entry
            else:
                addresses = db.prepare_thread_message(body)
                if n == 2:
                    with gate, db._lock:
                        seq, result, jobs = db.reply_conversational(
                            thread_id=seed.name, speaker=L, body_markdown=body, attachments=[],
                            token=seed.opening.token, token_purpose=ThreadInvocationPurpose.REPLY,
                            _addresses=addresses)
                    assert not jobs
                else:
                    with gate, db._lock:
                        seq, jobs = db.record_conversational_arrival(
                            thread_id=seed.name, speaker=L if n == 12 else "founder",
                            kind=ThreadMessageKind.MESSAGE, body_markdown=body, _addresses=addresses,
                            sent_from_task_id=task_id if n == 12 else None, recipients=[] if n == 12 else [L])
                assert seq == n
                with gate:
                    db.increment_thread_turns_used(seed.name, by=1)
                    logger.log_thread_message_sent(seed.name, seq=n, speaker=L if n in (2, 12) else "founder",
                                                   kind="message")
                if n == 2:
                    done(seed.opening.job, result, 1)
                    seed.ack = 1
                elif n == 12:
                    assert not jobs
                else:
                    job = await accept(jobs, entry)
                    with gate:
                        result = db.settle_conversational_reply(token=entry.token, outcome="decline",
                                                                decline_reason=reason)
                    done(job, result, n)
                    seed.ack = n
            entry.high = time()
            assert entry.high - entry.low < 1 and not db.in_transaction
            seed.last = n

        def ordinary(actual: dict) -> dict:
            result = dict(seeded)
            names = ("thread_messages", "thread_invocations", "audit_log")
            generated = {k: sorted(_untyped(actual[k])) for k in names}
            rows = {k: [] for k in (*names, "threads", "thread_participants", "thread_reply_delivery_state")}

            def audit(actor: str, action: str, **payload: Any) -> None:
                i = len(rows["audit_log"])
                at = stamp(generated["audit_log"][i][-1], event.low, event.high)
                rows["audit_log"].append((i+1, parent, actor, action, json.dumps(payload), at))

            def settled(first: int, through: int, minted: str, claimed: str | None) -> None:
                audit(L, "thread_reply_wake_settled", agent_name=L, outcome="reply" if claimed else "decline",
                      acknowledged_through_seq=through, required_through_seq=through, covered_from_seq=first,
                      covered_through_seq=through, claimed_at=claimed, minted_at=minted, exchange_held=False,
                      catchup_minted=False, retry_required=False, follow_on_token_prefix=None,
                      decline_reason=None if claimed else reason)

            for j, event in enumerate(history):
                seed, n = event.seed, event.n
                parent = seed.name
                speaker = L if n in (2, 12) else "founder"
                at = stamp(generated["thread_messages"][j][11], event.low, event.high)
                rows["thread_messages"].append((j+1, parent, n, speaker, "message", seed.texts[n-1],
                    None, None, None, task_id if n == 12 else None, "[]", at, 0))
                if n not in (2, 12):
                    index = len(rows["thread_invocations"])
                    inv = generated["thread_invocations"][index]
                    minted = stamp(inv[7], event.low, event.high)
                    claimed = stamp(inv[8], event.low, event.high) if n == 1 else None
                    terminal = history[j+1] if n == 1 else event
                    consumed = stamp(inv[9], terminal.low, terminal.high)
                    seed.terminal = consumed
                    rows["thread_invocations"].append((index+1, parent, L, event.token, event.first, "reply",
                        "consumed" if claimed else "declined", minted, claimed, consumed, None, None, None,
                        2 if claimed else None, None, None if claimed else reason))
                    wake = dict(agent_name=L, from_seq=event.first, through_seq=n, token_prefix=event.token[:8])
                    audit(L, "thread_reply_wake_created", **wake)
                if n == 1:
                    seed.replies = compact([[2, index+1, consumed.encode().hex().upper()]]).decode()
                    match, = [r for r in _untyped(actual["thread_participants"]) if r[0] == parent]
                    added = stamp(match[2], event.low, event.high)
                    seed.members = ((L, added),)
                    rows["thread_participants"].append((parent, L, added, "founder", None, 0))
                    audit("founder", "thread_started", subject=seed.thread.subject, initial_recipients=[L],
                          forwarded_from_id=None, composed_by="founder", composed_from_task_id=None,
                          composed_from_dream_id=None)
                    audit("founder", "thread_message_sent", seq=1, kind="message", attachment_count=0,
                          attachment_names=[])
                    audit(L, "thread_reply_wake_claimed", **wake)
                else:
                    if n == 2:
                        settled(1, 1, minted, claimed)
                    audit(speaker, "thread_message_sent", seq=n, kind="message")
                    if n not in (2, 12):
                        settled(event.first, n, minted, None)
            for parent, seed in parents.items():
                rows["threads"].append((parent, seed.thread.subject, seed.born, None, "open", None, None, 500,
                    seed.last, None, None, None, 1, "founder", None, None, None, None, None, None, None))
                rows["thread_reply_delivery_state"].append((parent, L, seed.last, seed.last,
                    None, None, None, None, None, seed.terminal, seed.terminal))
            for k, values in rows.items():
                result[k] = bag(*values)
            result["sqlite_sequence"] = bag(*((k, len(rows[k])) for k in names))
            for name, want in result.items():
                if name != "schema_version":
                    assert actual[name] == want, (name, len(actual[name]), len(want))
            return result

        def proof_for(parent: str, epoch: int) -> Authority:
            evidence = replace(rights(parent), eligible=(A, B), common=(A,), generation=epoch)
            return Authority(Scope(target, "alpha", "founder", parent), evidence, "policy", deadline, 1, cutoff)

        for number, letter in enumerate(("P", "U"), 1):
            name = f"THR-{number:03}"
            subject = f"{letter}-{target}"
            thread = ThreadRecord(id="", subject=subject)
            seed = SimpleNamespace(name=name, thread=thread, born=thread.started_at.isoformat(), ack=0,
                texts=tuple(f" {subject} {i:02} 雪 e\u0301 " for i in range(1, 20)), proof=proof_for(name, 0))
            parents[name] = seed
            for n in range(1, 19):
                await append(seed, n)
            snap = image(db)
            equal(snap, (native, ordinary(snap[1])))
            print(letter, name, "ordinary #18", seed.members, seed.replies, flush=True)
        p, u = parents.values()
        mark("two parents")
        assert sha(_SCHEMA) == "386cc381d114f81b87689f4489df817d4720704e6b5e4bb49e1f80dd21147b70"
        assert sha(_MEMBERSHIP) == "d751837aee793b2e875aca76c8105beb3496650f0a82301c8de1d06a24e5e375"
        additions = []
        definitions = _SCHEMA if case == "disconnected" else (*_SCHEMA, *_MEMBERSHIP)
        for ddl in definitions:
            words = ddl.split()
            if words[1] == "TABLE":
                key = words[2].partition("(")[0]
                additions.append(("table", key, key, ddl))
            elif words[1] == "TRIGGER":
                assert words[6] == "thread_participants" and words[4] in ("INSERT", "DELETE")
                additions.append(("trigger", words[2], "thread_participants", ddl))
            else:
                additions.append(("index", words[3], words[5].partition("(")[0], ddl))
        assert len(additions) == (13 if case == "disconnected" else 17)
        catalog = tuple(sorted((*native, *additions), key=lambda row: row[1]))
        extensions = {k: Counter() for kind, k, _, _ in additions if kind == "table"}
        extensions["schema_version"] = bag((cookie + len(additions),))
        extensions["st_version"] = bag((1, target, "alpha"))
        references = set()

        def occupancy() -> Counter:
            edges = []
            for anchor in "0123456789abcdef":
                chain = [anchor] + sorted(ref for ref in references if ref[0] == anchor)
                edges.extend((a, b, sha(("st-edge-v1", anchor, a, b))) for a, b in zip(chain, chain[1:]+[""]))
            return bag(*edges)

        extensions["st_occupancy"] = occupancy()
        layout = MembershipLayout(main, native, True, cookie, owner)
        if case == "disconnected":
            original = Scratch(main, native, True, cookie)
            IntentStore(org, original, gate, lambda: p.proof).initialize()
            expected = catalog, ordinary(snap[1]) | extensions
            finish(db, expected)
            handle = working(expected)
            reopened = SimpleNamespace(db=handle, slug="alpha", root=root)
            plain = IntentStore(reopened, replace(original, fresh=False), gate, lambda: p.proof)
            plain.initialize()
            assert plain.review().projection.cutoff == 18
            witness = MembershipOwner(reopened, gate, cutoff)
            tracked = IntentStore(reopened, replace(layout, owner=witness, fresh=False), gate, lambda: p.proof)
            empty = bytes.fromhex(sha((astuple(p.proof.scope), (), ())))
            denied(tracked.discover, Discovery(witness, p.proof.scope, cutoff, empty))
            assert witness.target is None
            finish(handle, expected)
            return
        IntentStore(org, layout, gate, lambda: p.proof).initialize()
        layout = replace(layout, fresh=False)
        equal(image(db), (catalog, snap[1] | extensions))
        mark("catalog")
        observed = []

        def attach(seed: SimpleNamespace) -> IntentStore:
            def supply() -> Authority:
                if challenged is not None:
                    cell, prepared = challenged.cell, challenged._prepared
                    observed.append((gate.lock.locked(), cell, cell.published, cell.cut, cell.deciding,
                                     challenged._transport, prepared, prepared._receipt if prepared else None))
                return seed.proof
            return IntentStore(org, layout, gate, supply)

        def projection(seed: SimpleNamespace, review: Any, n: int, proof: Authority) -> None:
            rows = tuple((i, L if i == 2 else "founder", seed.texts[i-1]) for i in range(1, n+1) if i != 12)
            assert review.proof is proof and len(rows) == n-1
            expected = (n, seed.members, rows)
            assert astuple(review.projection) == expected and review.replies == seed.replies
            assert review.digest == sha((astuple(proof.rights), expected))
            print(seed.name, "review", n, len(rows), review.digest, flush=True)

        challenged = None
        for seed in (p, u):
            seed.store = attach(seed)
            seed.review = seed.store.review()
            projection(seed, seed.review, 18, seed.proof)
            await append(seed, 19)
            after_append = image(db)
            equal(after_append, (catalog, ordinary(after_append[1]) | extensions))
            projection(seed, seed.store.review(), 19, seed.proof)
        baseline = after_append
        denied(IntentStore(org, Scratch(main, native, False, cookie), gate, lambda: p.proof).initialize)
        equal(image(db), baseline)

        unique_ids = set()

        def unique(identity: str) -> None:
            assert re.fullmatch("[0-9a-f]{64}", identity) and identity not in unique_ids
            unique_ids.add(identity)

        def start_and_reserve(name: str, table: IntentStore, review: Any, *,
                              reserve: bool = True, lose: bool = False) -> SimpleNamespace:
            nonlocal baseline
            proof, prefix = review.proof, review.projection
            scope = proof.scope
            key = new_key(scope)
            assert re.fullmatch("[0-9a-f]{128}", key) and key[64:] == sha([key[:64], astuple(scope)])
            ref = hashlib.sha256(key.encode()).hexdigest()
            unique(ref)
            references.add(ref)
            result = table.start(review, key, QUESTION, (A,))
            assert result.status == "started"
            # The independent observer retains the returned ID only for comparison.
            # The client in the lost-return order gets no result or reservation.
            child = result.child
            if lose:
                assert not reserve
                del result
            unique(child)
            family = (child, scope.parent, QUESTION, prefix.cutoff, proof.rights.generation,
                      "policy", deadline, compact(astuple(proof.rights)).decode(), compact(prefix.members).decode(),
                      review.digest, review.replies, "discussing", 1)
            budget = (A, 1, 2, L, 1)
            seal = sha([ref, astuple(scope), ["started", child], family, budget, [L, A]])
            first = (1, "opening", 1, A, 2, 0)
            expected = baseline[1].copy()
            for kind, groups in (
                ("receipt", [(compact(astuple(scope)), "started")]), ("child", [family]),
                ("budget", [budget]), ("role", [(0, L), (1, A)]), ("text", prefix.rows),
                ("event", [("started", seal)]), ("progress", [(*first, sha([seal, first, [], []]))]),
            ):
                k = "st_" + kind
                expected[k] = expected[k] + bag(*((ref, *values) for values in groups))
            expected["st_occupancy"] = occupancy()
            equal(image(table.db), (catalog, expected))
            print(name, "v1", scope.parent, ref, child, seal, prefix.cutoff, flush=True)

            turn = Turns(table, scope, key, child, lambda: None)
            if not reserve:
                baseline = (catalog, expected)
                return SimpleNamespace(ref=ref, seal=seal, child=child, turn=turn, proof=proof, key=key,
                                       progress=sha([seal, first, [], []]))
            published = turn.reserve(1)
            binding = published._binding
            pending = published.progress.pending
            for value in (pending.preparation, pending.session, pending.attempt):
                unique(value)
            assert pending == Reservation(seal, 2, 1, "opening", A, pending.preparation,
                                          pending.session, pending.attempt)
            assert published.progress.custody is pending and not published.overflow
            assert published.progress.replies == () and published.progress.summary is published.progress.nomination is None
            second = (2, "opening", 1, A, 2, 0)
            assert published.progress.row() == second and binding.claim is pending
            assert published.prompt == compact(dict(question=QUESTION, discussion=child, lead=L, invitees=[A],
                speaker=A, phase="opening", remaining=2, replies=[],
                history=[dict(seq=i, speaker=user, text=body) for i, user, body in prefix.rows], omitted=0))
            current = turn.read()
            assert current == binding.original.reserved == published
            assert current._binding is binding.original.reserved._binding is None
            assert binding.original.reserved is not published and binding.original.proof is proof
            assert binding.original.key == key and binding.original.assignment == ref
            assert binding.original.store is table and binding.original.scope is scope
            assert binding.original.db is table.db and binding.original.org is table.org
            assert binding.turns is turn and turn._pending is binding
            cell = binding.cell
            assert cell is turn._control.current and cell.published and not cell.cut and not cell.deciding
            c = cell.coordinates
            assert c.identity is turn._control.identity and c.assignment == turn._control.assignment == ref
            assert c.gate is gate is binding.lock and (c.org, c.db) == (id(table.org), id(table.db))
            assert c.scope is scope and c.claim is pending and c.child == child
            assert (c.cutoff, c.generation, c.deadline, c.expires) == (
                prefix.cutoff, proof.rights.generation, deadline, cutoff)
            baseline = image(table.db)
            _received_effect((catalog, expected), baseline, turn, second,
                             (2, "reserve", 1, A, pending.preparation, pending.session, pending.attempt, ""))
            print(name, "v2", sha(astuple(pending)), sha(json.loads(published.prompt)), c.generation, flush=True)
            entry = (2, "reserve", 1, A, pending.preparation, pending.session, pending.attempt, "")
            return SimpleNamespace(progress=sha([seal, second, [entry], []]), name=name, saved=published, binding=binding, cell=cell, coordinates=c,
                claim=pending, turn=turn, ref=ref, seal=seal, key=key, child=child, proof=proof, rows=prefix.rows)

        def select_bound(context: Any, layout: MembershipLayout, gate: _InspectionGate, authority: Authority,
                         control: _Control, child: str, seal: str, action: str,
                         version: int | None = None) -> _SelectedTurns:
            selected_store = IntentStore(context, layout, gate, lambda: authority)
            binding = _Selection(selected_store, authority, control.assignment, child, seal, action, version,
                                 control.current if action == "stop" else None)
            return _SelectedTurns(selected_store, authority.scope, lambda: binding, control)

        def native_cases() -> None:
            # Reach the private counter constraint only through real, successful
            # membership changes. The parent FK and participant PK remain valid.
            before = baseline
            if case in ("standalone", "nested"):
                times = []
                for index in range(64):
                    low = time()
                    assert owner.change(p.name, B, "remove" if index % 2 else "add") is True
                    times.append((low, time()))
                    assert not db.in_transaction
                actual = image(db)
                rows = sorted(_untyped(actual[1]["st_loss"]))
                changes = []
                for i in range(64):
                    if i % 2 == 0:
                        added_at = stamp(rows[i][5], *times[i])
                    changes.append((p.name, i, i+1, "remove" if i % 2 else "add", B, added_at,
                                    "founder", None, 0, i, -1, ""))
                before = catalog, dict(baseline[1], st_loss=bag(*changes))
                equal(actual, before)
                print("64 committed native changes, next prior outside CHECK", flush=True)
                assert owner.epochs == {p.name: 64}
            pairs = ((u.name, B), (p.name, B))
            check()
            assert not db.in_transaction
            print("native", case, "clean", pairs, "epochs", owner.epochs, flush=True)
            began = monotonic()
            if case == "commit":
                low = time()
                assert owner.add_together(pairs)
                assert monotonic() - began < 1 and not db.in_transaction
                high = time()
                actual = image(db)
                joined = sorted(_untyped(actual[1]["thread_participants"] - before[1]["thread_participants"]))
                assert len(joined) == 2
                expected = [(parent, B, stamp(row[2], low, high), "founder", None, 0)
                            for parent, row in zip((p.name, u.name), joined, strict=True)]
                owed = [(parent, 0, 1, "add", *rest, 0, -1, "") for parent, *rest in expected]
                before = catalog, dict(before[1], st_loss=bag(*owed),
                                       thread_participants=before[1]["thread_participants"] + bag(*expected))
                equal(actual, before)
                assert owner.epochs == {u.name: 1, p.name: 1}
                denied(u.store.review)
                denied(p.store.review)
            elif case == "miss":
                assert owner.change(p.name, B, "remove") is False
                assert monotonic() - began < 1 and not db.in_transaction
                assert not owner.pending and not owner.epochs
                equal(image(db), before)
            elif case == "abort":
                class Cancel(Exception):
                    pass

                with gate, pytest.raises(Cancel):
                    with db.shared_artifact_transaction():
                        for parent, agent in pairs:
                            assert db._add_thread_participant_uncommitted(parent, agent, added_by="founder")
                            assert db.in_transaction
                        raise Cancel()
                assert monotonic() - began < 1 and not db.in_transaction
                equal(image(db), before)
                assert p.store.review().proof is p.proof and not owner.epochs
            else:
                with pytest.raises(RefusedAddition) as failure:
                    if case == "nested":
                        owner.add_together(pairs)
                    else:
                        owner.change(p.name, L if case == "duplicate" else B, "add")
                assert monotonic() - began < 1 and monotonic() < cutoff
                assert failure.value.provisional == int(case == "nested")
                assert owner.pending and not db.in_transaction
                denied(p.store.review)
                equal(image(db), before)
                print(case, "False while active", failure.value.provisional, "earlier successes, reversed", flush=True)
                # Only the original storage owner after a proven active reversal
                # and exact preimage may exercise this unrelated commit.
                check()
                with gate:
                    low, began = time(), monotonic()
                    assert not db.in_transaction and monotonic() < cutoff
                    assert db.rename_thread_with_audit(u.name, subject="Independent")
                    high = time()
                    assert monotonic() - began < 1 and not db.in_transaction
                actual = image(db)
                old, = [r for r in _untyped(before[1]["threads"]) if r[0] == u.name]
                changed = (u.name, "Independent", *old[2:])
                audit, = _untyped(actual[1]["audit_log"] - before[1]["audit_log"])
                n = 111
                update = (n, u.name, "founder", "thread_renamed",
                          json.dumps(dict(old_subject=u.thread.subject, new_subject="Independent")),
                          stamp(audit[-1], low, high))
                before = catalog, dict(before[1], threads=before[1]["threads"] - bag(old) + bag(changed),
                    audit_log=before[1]["audit_log"] + bag(update),
                    sqlite_sequence=bag(("thread_messages", 38), ("thread_invocations", 34), ("audit_log", n)))
                equal(actual, before)
            assert not db.in_transaction
            finish(db, before)
            finish(working(before), before)
            mark("native " + case)

        def rediscover(expected: tuple, changes: list, families: list) -> None:
            pairs = []
            generations = {}
            for row in sorted(changes):
                parent, previous, successor = row[:3]
                generations[parent] = successor
                for item in sorted(families, key=lambda x: (x.proof.rights.generation, x.ref)):
                    epoch = item.proof.rights.generation
                    if item.proof.scope.parent == parent and epoch <= previous:
                        pairs.append((parent, previous, epoch, item.ref, epoch, item.child, item.seal, item.progress))
            if case in ("below", "full", "exhaust"):
                assert len(pairs) == {"below": 127, "full": 128, "exhaust": 129}[case]
                print("expected pairs", len(pairs), flush=True)
            scope = Scope(target, "alpha", "founder", p.name)
            commitment = bytes.fromhex(sha((astuple(scope), sorted(changes), pairs)))
            handle = working(expected)
            reopened = SimpleNamespace(db=handle, root=root, slug="alpha")
            fresh_layout = replace(layout, owner=MembershipOwner(reopened, gate, cutoff))
            evidence = Discovery(fresh_layout.owner, scope, cutoff, commitment)
            tab = IntentStore(reopened, fresh_layout, gate, lambda: p.proof)
            began = monotonic()
            if case in ("orders", "cursor", "ceiling", "below", "full") or case.startswith("page"):
                found = tab.discover(evidence)
                elapsed = monotonic() - began
                print("reopened", len(found[0]), len(found[1]), found[2], "seconds", elapsed,
                      "bytes", len(compact(found)), "digest", sha(found), flush=True)
                assert elapsed < 1 and not handle.in_transaction
                equal(image(handle), expected)
                assert found == (tuple(sorted(changes)), tuple(pairs), generations)
                assert fresh_layout.owner.epochs == generations
            else:
                if case == "proof":
                    evidence = replace(evidence, expected=b"")
                if case == "owner":
                    evidence = replace(evidence, owner=MembershipOwner(reopened, gate, cutoff))
                denied(tab.discover, evidence)
                assert monotonic() - began < 1 and not handle.in_transaction
                assert fresh_layout.owner.target is None
                denied(tab.review)
                print(case, "withheld", flush=True)
            assert not handle.in_transaction
            finish(handle, expected)

        def growth() -> None:
            nonlocal baseline
            total = int(case[-1]) if case.startswith("page") else (2 if case in ("below", "full") else 3)
            related = [start_and_reserve(str(i), p.store, p.review, reserve=False) for i in range(total)]
            for i in range(4 * total):
                start_and_reserve("sibling", u.store, u.review, reserve=False)
            count = {"below": 63, "full": 64, "exhaust": 43}.get(case, total)
            intervals = []
            duration = 0.0
            original = baseline[1]["thread_participants"]

            def verify_changes() -> list:
                nonlocal baseline
                actual = image(db)
                rows = sorted(_untyped(actual[1]["st_loss"]))
                assert len(rows) == len(intervals)
                losses = []
                for i, row in enumerate(rows):
                    if i % 2 == 0:
                        added = stamp(row[5], *intervals[i])
                    losses.append((p.name, i, i+1, "remove" if i % 2 else "add", B, added,
                                   "founder", None, 0, i, -1, ""))
                participants = original
                if len(rows) % 2:
                    participants = original + bag((p.name, B, added, "founder", None, 0))
                expected = catalog, dict(baseline[1], st_loss=bag(*losses), thread_participants=participants)
                equal(actual, expected)
                baseline = expected
                print("verified changes", len(losses), "families", len(related), flush=True)
                return losses

            for i in range(count):
                if case == "below" and i == 62:
                    # Two registrations across 63 changes, one across the last.
                    verify_changes()
                    assert owner.epochs == {p.name: 62}
                    bound = proof_for(p.name, owner.epochs[p.name])
                    table = IntentStore(org, layout, gate, lambda: bound)
                    related.append(start_and_reserve("at edge", table, table.review(), reserve=False))
                low, began = time(), monotonic()
                assert owner.change(p.name, B, "remove" if i % 2 else "add")
                duration += monotonic() - began
                intervals.append((low, time()))
            prior = set(outside.iterdir())
            losses = verify_changes()
            directory, = set(outside.iterdir()) - prior
            print("population", total, "unrelated", total*4, "native statements", len(losses), duration, flush=True)
            # Count the strict range visits on the quiescent external image.
            # Query output is not an instruction count on the native handle.
            if case.startswith("page"):
                plan_start = monotonic()
                with closing(sqlite3.connect((private(directory)/main.name).as_uri()+"?mode=rw",
                                             uri=True, timeout=.25)) as snapshot:
                    with closing(snapshot.execute("PRAGMA query_only=ON")):
                        pass
                    for sql, arguments in (
                        (_CHANGES_AFTER, ("", -1)),
                        (_EARLIEST, (p.name, 0)),
                        ("SELECT ifnull(max(prior)+1,0) FROM st_loss WHERE parent=?", (p.name,)),
                    ):
                        with closing(snapshot.execute("EXPLAIN QUERY PLAN " + sql, arguments)) as cursor:
                            plan, = cursor.fetchall()
                        assert "SEARCH" in plan[3] and "PRIMARY KEY" in plan[3]
                        print("order plan", plan[3])
                    position = ("", -1)
                    pending = []
                    for page in range(3):
                        with closing(snapshot.execute(_CHANGES_AFTER, position)) as cursor:
                            batch = cursor.fetchall()
                        print("pending", page, len(batch), len(compact(batch)), flush=True)
                        if not batch:
                            break
                        assert position < batch[0][:2] and len(batch) <= 2
                        pending.extend(batch)
                        position = batch[-1][:2]
                    assert not batch and pending == losses
                    position = (-1, "")
                    visits = []
                    for page in range(3):
                        args = (p.name, *position, 0)
                        with closing(snapshot.execute("EXPLAIN QUERY PLAN " + _FAMILIES_AFTER, args)) as cursor:
                            plan, = cursor.fetchall()
                            assert "SEARCH" in plan[3] and "st_dependency" in plan[3]
                        with closing(snapshot.execute(_FAMILIES_AFTER, args)) as cursor:
                            batch = cursor.fetchall()
                        print("dependency", page, len(batch), len(compact(batch)), plan[3], flush=True)
                        if not batch:
                            break
                        assert position < batch[0] and len(batch) <= 2
                        visits.extend(batch)
                        position = batch[-1]
                    assert not batch and visits == sorted((0, item.ref) for item in related)
                print("external visits", len(pending), len(visits), "through disposal", monotonic()-plan_start)
            finish(db, baseline)
            rediscover(baseline, losses, related)

        def boundaries() -> None:
            nonlocal baseline
            # Genuine provisional Start writes followed by an escaping abort in
            # the existing owner transaction. No fault hook or artificial trigger.
            if case == "orders":
                unused_key = new_key(p.proof.scope)
                intent = digest(unused_key)
                submit = QUESTION, (A,), p.review.projection, p.review.digest, p.review.replies
                with p.store._owner() as proof:
                    with pytest.raises(Conflict):
                        with p.store._transaction(proof) as (connection, until):
                            assert _write(connection, intent, proof, submit, uuid4().hex + uuid4().hex,
                                          _neighbors(connection, intent)).status == "started"
                            assert connection.in_transaction and monotonic() < until
                            raise Conflict()
                equal(image(db), baseline)
                lost = start_and_reserve("lost return", u.store, u.review, reserve=False, lose=True)
                families = [lost]
            else:
                families = [start_and_reserve("first", p.store, p.review, reserve=False),
                            start_and_reserve("second", p.store, p.review, reserve=False)]
            changes = []
            original = baseline
            for i, op in enumerate(("add", "remove")):
                low = time()
                assert owner.change(p.name, B, op)
                high = time()
                actual = image(db)
                participants = baseline[1]["thread_participants"]
                if i == 0:
                    added, = _untyped(actual[1]["thread_participants"] - participants)
                    member = (p.name, B, stamp(added[2], low, high), "founder", None, 0)
                    participants = participants + bag(member)
                else:
                    participants = participants - bag(member)
                changes.append((p.name, i, i+1, op, *member[1:], i, -1, ""))
                baseline = catalog, dict(original[1], st_loss=bag(*changes), thread_participants=participants)
                equal(actual, baseline)
                if case == "orders" and i == 0:
                    # Interleave another parent. Its deletion is its own first loss.
                    old, = [r for r in _untyped(participants) if r[0] == u.name]
                    assert owner.change(u.name, L, "remove")
                    changes.append((u.name, 0, 1, "remove", *old[1:], 0, -1, ""))
                    baseline = catalog, dict(baseline[1], st_loss=bag(*changes),
                                             thread_participants=participants - bag(old))
                    equal(image(db), baseline)
            if case == "orders":
                replacement = proof_for(p.name, owner.epochs[p.name])
                latest = IntentStore(org, layout, gate, lambda: replacement)
                denied(latest.start, p.review, new_key(replacement.scope), QUESTION, (A,))
                equal(image(db), baseline)
                reviewed = latest.review()
                projection(p, reviewed, 19, replacement)
                later = start_and_reserve("post-loss", latest, reviewed, reserve=False)
                families.append(later)
                without = baseline[1]["thread_participants"]
                low = time()
                assert owner.change(u.name, L, "add")
                high = time()
                actual = image(db)
                joined, = _untyped(actual[1]["thread_participants"] - without)
                assert joined[2] != old[2]
                member = (u.name, L, stamp(joined[2], low, high), "founder", None, 0)
                changes.append((u.name, 1, 2, "add", *member[1:], 1, -1, ""))
                baseline = catalog, dict(baseline[1], st_loss=bag(*changes), thread_participants=without + bag(member))
                equal(actual, baseline)
                proof = proof_for(u.name, owner.epochs[u.name])
                current = IntentStore(org, layout, gate, lambda: proof)
                new_review = current.review()
                assert new_review.projection.members == ((L, member[2]),)
                assert new_review.replies == u.review.replies
                assert new_review.projection.rows == (*u.review.projection.rows, (19, "founder", u.texts[18]))
                denied(current.lookup, proof.scope, lost.key)
                denied(current.reconcile, proof.scope, lost.key)
                assert owner.committed[u.name, 0] == (u.name, 0, "remove", L)
                print("changed required stamp refused both ID operations", flush=True)
            elif case in ("cursor", "ceiling"):
                # Neither invalid start nor a wrong ceiling is representable.
                column = "after_generation" if case == "cursor" else "ceiling"
                with gate, pytest.raises(sqlite3.IntegrityError) as refused:
                    with db.shared_artifact_transaction():
                        db.execute(f"UPDATE st_loss SET {column}=7 WHERE prior=0")
                assert refused.value.sqlite_errorname == "SQLITE_CONSTRAINT_CHECK" and not db.in_transaction
                print(column, "CHECK rejected and reversed", flush=True)
                equal(image(db), baseline)
            elif case not in ("proof", "owner"):
                # Dedicated isolated damage fixture. The original application
                # owners never act again. No repair or adoption of the result.
                first, second = families
                damaged = dict(baseline[1])
                schema = catalog
                with gate, db.shared_artifact_transaction():
                    if case in ("first", "debt"):
                        pos = int(case == "debt")
                        assert db.execute("DELETE FROM st_loss WHERE prior=?", (pos,)).rowcount == 1
                        damaged["st_loss"] = bag(changes[1-pos])
                    elif case == "index":
                        db.execute("DROP INDEX st_dependency")
                        schema = tuple(row for row in catalog if row[1] != "st_dependency")
                        damaged["schema_version"] = bag((cookie+18,))
                    elif case == "seal":
                        assert db.execute("DELETE FROM st_event WHERE intent=?", (first.ref,)).rowcount == 1
                        damaged["st_event"] = bag((second.ref, "started", second.seal))
                    else:
                        assert case == "identity"
                        for ref, value in ((first.ref, "0"*64), (second.ref, first.child), (first.ref, second.child)):
                            assert db.execute("UPDATE st_child SET child=? WHERE intent=?", (value, ref)).rowcount == 1
                        damaged["st_child"] = bag(*((key, second.child if key == first.ref else first.child, *tail)
                                                     for key, _, *tail in _untyped(baseline[1]["st_child"])))
                baseline = schema, damaged
                equal(image(db), baseline)
            finish(db, baseline)
            rediscover(baseline, changes, families)
            mark(case)

        def content() -> None:
            # A bounded content check may not probe a cold store. Only the
            # disposable registration changes, never a credential or provider.
            item = start_and_reserve("winner", p.store, p.review, reserve=False)
            scope = p.proof.scope
            selected = select_bound(org, layout, gate, p.proof, _Control(item.ref),
                                    item.child, item.seal, "inspect")
            assert selected.inspect(item.child).version == 1
            assert p.store.lookup(scope, item.key).child == item.child
            with _STORES_LOCK:
                assert _STORES.pop(root) is secrets
            denied(selected.inspect, item.child)
            denied(p.store.lookup, scope, item.key)
            denied(p.store.reconcile, scope, item.key)
            with _STORES_LOCK:
                assert root not in _STORES
            finish(db, baseline)
            print("cold content withheld, no probe", flush=True)

        def guards() -> None:
            nonlocal baseline
            first = start_and_reserve("winner", p.store, p.review)
            free = start_and_reserve("available", p.store, p.review, reserve=False)
            scope = p.proof.scope
            assert first.turn.read() == first.saved and free.turn.read().progress.version == 1
            assert p.store.start(p.review, first.key, QUESTION, (A,)).child == first.child
            for hit in (p.store.lookup, p.store.reconcile):
                assert hit(scope, first.key).child == first.child
                assert hit(scope, free.key).child == free.child
            # A miss still requires proof of the opener. Only a separate,
            # authorized reconciliation closes it, without a child or debt.
            absent = new_key(scope)
            ref = digest(absent)
            unique(ref)
            missing = replace(p.proof, rights=replace(p.proof.rights, lead="absent"))
            unproved = IntentStore(org, layout, gate, lambda: missing)
            denied(unproved.lookup, scope, absent)
            denied(unproved.reconcile, scope, absent)
            assert astuple(p.store.lookup(scope, absent)) == ("unknown", None)
            equal(image(db), baseline)
            references.add(ref)
            receipt = (ref, compact(astuple(scope)), "closed")
            event = (ref, "closed", sha((ref, astuple(scope), ("closed", None), (), (), ())))
            before = baseline[1]
            expected = dict(before, st_receipt=before["st_receipt"] + bag(receipt),
                            st_event=before["st_event"] + bag(event), st_occupancy=occupancy())
            assert astuple(p.store.reconcile(scope, absent)) == ("closed", None)
            assert astuple(p.store.lookup(scope, absent)) == ("closed", None)
            equal(image(db), (catalog, expected))
            baseline = catalog, expected
            print("unproved opener refused, passive miss unchanged, explicit closure only", flush=True)
            denied(p.store.lookup, u.proof.scope, first.key)
            denied(p.store.lookup, scope, first.key[:64] + "g"*64)
            denied(p.store.lookup, scope, new_key(u.proof.scope))
            denied(p.store.start, p.review, first.key, "x"*98305, (A,))
            for size in (98303, 98304):
                with pytest.raises(Conflict):
                    p.store.start(p.review, first.key, "x"*size, (A,))
            for proof in (replace(p.proof, policy="different"), replace(p.proof, attempts=2),
                          replace(p.proof, allowed=False), replace(p.proof, expires=monotonic()-.01)):
                tab = IntentStore(org, layout, gate, lambda: proof)
                denied(tab.lookup, scope, first.key)
                denied(tab.reconcile, scope, first.key)
            for offset in (-1, 1):
                changed = replace(p.proof, deadline=deadline+offset)
                tab = IntentStore(org, layout, gate, lambda: changed)
                assert tab.lookup(scope, first.key).child == tab.reconcile(scope, first.key).child == first.child
                with pytest.raises(Conflict):
                    tab.start(replace(p.review, proof=changed), first.key, QUESTION, (A,))
                denied(Turns(tab, scope, free.key, free.child, lambda: None).reserve, 1)
                denied(Turns(tab, scope, first.key, first.child, lambda: None).read)
                for action in ("read", "inspect"):
                    bound = select_bound(org, layout, gate, changed, _Control(first.ref),
                                         first.child, first.seal, action)
                    denied(getattr(bound, action), first.child)
                original = p.proof
                p.proof = changed
                denied(first.turn.fail, first.claim, "failed")
                denied(first.turn.result, first.claim, answer(SAVE))
                p.proof = original
                assert not first.cell.cut and first.turn.read() == first.saved
            fresh = select_bound(org, layout, gate, p.proof, _Control(first.ref), first.child, first.seal, "inspect")
            assert fresh.inspect(first.child).version == 2
            denied(fresh.inspect, free.child)
            denied(fresh.read, first.child)
            for assignment, seal in ((free.ref, first.seal), (first.ref, free.seal)):
                selected = select_bound(org, layout, gate, p.proof, _Control(assignment),
                                        first.child, seal, "inspect")
                denied(selected.inspect, first.child)
            held = fresh.current()
            fresh.current = lambda: replace(held)
            denied(fresh.inspect, first.child)
            other = select_bound(org, layout, gate, p.proof, first.turn._control, first.child, first.seal, "stop", 2)
            denied(other.stop, first.child, True)
            denied(other.stop, first.child, 3)
            expired = select_bound(org, layout, gate, replace(p.proof, expires=monotonic()-.1),
                                   first.turn._control, first.child, first.seal, "stop", 2)
            denied(expired.stop, first.child, 2)
            assert not first.cell.cut and time() < deadline
            equal(image(db), baseline)
            sleep(max(0, deadline-time())+.01)
            assert time() >= deadline and monotonic() < cutoff
            denied(first.turn.result, first.claim, answer(SAVE))
            denied(free.turn.reserve, 1)
            readable = select_bound(org, layout, gate, p.proof, _Control(first.ref), first.child, first.seal, "read")
            assert astuple(readable.read(first.child)) == (first.child, "opening", 2)
            assert first.turn.read() == first.saved and not first.cell.cut
            equal(image(db), baseline)
            stopped = other.stop(first.child, 2)
            assert astuple(stopped) == (first.child, "stopped", 3) and first.cell.cut
            after = image(db)
            _received_effect(baseline, after, first.turn, (3, "stopped", 1, "", 2, 0),
                             (3, "stop", 1, A, "", "", "", ""))
            finish(db, after)
            print("work expired, control live, selected Stop only", flush=True)

        def releases() -> None:
            nonlocal baseline, challenged
            q = start_and_reserve("Q", p.store, p.review)
            f = start_and_reserve("F", p.store, p.review)
            control = start_and_reserve("U", u.store, u.review)
            assert len({id(v.coordinates.identity) for v in (q, f, control)}) == 3
            cwd = work / A
            unused = Transport(SimpleNamespace(digest=q.saved.admission.digest), q.claim.attempt)
            unused.lock, unused.grant = gate, q.saved.admission
            unused.evidence = replace(unused.evidence, generation=q.proof.rights.generation,
                                      deadline=cutoff, cwd=str(cwd), roots=(str(cwd),))
            ids = {SID, "previous"}
            assert unused.ids == ids and unused.process is None
            unused.evidence.check()
            assert q.binding._transport is q.binding._prepared is None
            packet, wire, pipes = _received_packet(f.saved, p.store, cwd, f.child, f.rows)
            prepared, transport = f.binding._prepared, f.binding._transport
            process, streams, evidence = prepared.process, prepared._streams, prepared.evidence
            assert len(set(pipes)) == 3 and packet.pipes == pipes and packet.raw == wire
            assert transport.ids == ids | {f.claim.attempt, packet.thread, packet.turn}
            assert transport.grant is f.saved.admission is prepared.grant and prepared.owner is f.binding
            assert prepared._receipt is packet and prepared.dialog.usage == 13
            assert streams == (process.stdin, process.stdout, process.stderr) and all(s.closed for s in streams)
            equal(image(db), baseline)
            mark("F checked, Q and U queued")

            changes = []
            clean = baseline
            for prior, op in enumerate(["add", "remove"]):
                check()
                assert not db.in_transaction and not owner.pending and not gate.lock.locked()
                start, wall = monotonic(), time()
                result = owner.change(p.name, B, op)
                high, spent = time(), monotonic() - start
                print(op, "result", result, "in_transaction", db.in_transaction, "time", wall, high, spent,
                      "owner", owner.committed, flush=True)
                assert result is True and not db.in_transaction and not owner.pending
                snap = image(db)
                before = baseline[1]["thread_participants"]
                after = snap[1]["thread_participants"]
                if op == "add":
                    changed, = _untyped(after - before)
                    joined = (p.name, B, stamp(changed[2], wall, high), "founder", None, 0)
                    roster = before + bag(joined)
                else:
                    assert before - after == bag(joined)
                    roster = clean[1]["thread_participants"]
                changes.append((p.name, prior, prior+1, op, *joined[1:], prior, -1, ""))
                baseline = catalog, dict(baseline[1], thread_participants=roster, st_loss=bag(*changes))
                equal(snap, baseline)
                assert owner.epochs == {p.name: prior+1}
                assert owner.committed == {(p.name, i): (p.name, i, row[3], B) for i, row in enumerate(changes)}
                with gate:
                    assert owner.evidence(u.proof) is u.proof
                    for item in (q, f):
                        with pytest.raises(MembershipLoss) as blocked:
                            owner.evidence(item.proof)
                        assert blocked.value.change is owner.committed[p.name, 0]
                print("committed", changes[-1], "effective first", blocked.value.change, flush=True)
                mark(op)
                if prior == 0:
                    between = proof_for(p.name, owner.epochs[p.name])
                    interim = IntentStore(org, layout, gate, lambda: between)
                    review = interim.review()
                    assert review.projection.members == tuple(sorted((*p.members, (B, joined[2]))))
                    assert review.projection.rows == (*p.review.projection.rows, (19, "founder", p.texts[18]))
                    assert review.digest == sha((astuple(between.rights), astuple(review.projection)))
                    extra = start_and_reserve("between", interim, review, reserve=False)
            with gate, pytest.raises(MembershipLoss) as later:
                owner.evidence(between)
            assert later.value.change == (p.name, 1, "remove", B)
            denied(extra.turn.reserve, 1)

            def ready_to_challenge(item: SimpleNamespace) -> None:
                check()
                b, cell = item.binding, item.cell
                assert not gate.lock.locked() and not owner.pending and not db.in_transaction
                assert item.saved._binding is item.turn._pending is b and b.turns is item.turn
                assert cell is b.cell is item.turn._control.current and cell.coordinates is item.coordinates
                assert cell.published and not cell.deciding and not cell.cut and b.lock is gate
                assert b.original.proof is item.proof is p.proof and b.original.store is p.store
                assert b.original.org is org and org.db is db is b.original.db and b.original.key == item.key
                assert b.original.child == item.child and b.original.reserved == item.saved
                assert b.original.assignment == item.ref and b.original.cutoff == 18
                assert item.coordinates.identity is item.turn._control.identity
                assert item.claim is item.coordinates.claim is b.claim and item.claim.original == item.seal
                assert q.binding._transport is q.binding._prepared is unused.process is None and unused.ids == ids
                assert unused.current(None) is unused.evidence and unused.admission() is q.saved.admission
                assert unused.lock is transport.lock is gate and unused.evidence.attempt == q.claim.attempt
                assert f.binding._prepared is prepared and f.binding._transport is transport
                assert prepared._streams is streams and prepared.process is process and prepared._receipt is packet
                assert transport.current(process) is evidence is prepared.evidence
                assert evidence.attempt == f.claim.attempt and transport.admission() is f.saved.admission
                assert transport.ids == ids | {f.claim.attempt, packet.thread, packet.turn}
                assert packet.raw == wire and prepared.dialog.usage == 13 and all(s.closed for s in streams)
                _retired_pipes(pipes)
                evidence.check()
                unused.evidence.check()
                assert time() < deadline and monotonic() < min(cutoff, prepared.deadline, evidence.deadline,
                                                              unused.evidence.deadline)

            for item, operation, argument in ((q, q.binding.prepare, unused), (f, f.binding.deliver, packet)):
                ready_to_challenge(item)
                challenged = item.binding
                mark("before " + operation.__name__)
                with pytest.raises(MembershipLoss) as refused:
                    operation(argument)
                challenged = None
                ready_to_challenge(item)
                sample, = observed
                observed.clear()
                assert refused.value.change is owner.committed[p.name, 0]
                assert refused.value.change == (p.name, 0, "add", B)
                assert sample[:5] == (True, item.cell, True, False, False)
                expected = (None, None, None) if item is q else (transport, prepared, packet)
                assert all(actual is want for actual, want in zip(sample[5:], expected, strict=True))
                equal(image(db), baseline)
                print(operation.__name__, "first", refused.value.change, "unused Q, identical F", flush=True)
                mark("after " + operation.__name__)

            received, raw, more = _received_packet(control.saved, u.store, cwd, control.child, control.rows)
            assert received.raw == raw and received.thread != packet.thread and received.turn != packet.turn
            assert not set(more).intersection(pipes)
            assert control.binding._transport.ids == ids | {control.claim.attempt, received.thread, received.turn}
            equal(image(db), baseline)
            reply = control.binding.deliver(received)
            answer_row, = reply.progress.replies
            unique(answer_row.id)
            assert astuple(answer_row) == (control.child, answer_row.id, A, _RECEIVED_ANSWER)
            state = (3, "summary", 2, L, 2, 1)
            assert reply.progress.row() == state and reply.progress.pending is None
            assert reply.progress.nomination is reply.progress.summary is None and reply.progress.custody == control.claim
            assert control.binding._prepared._receipt is None and control.cell.cut
            advanced = image(db)
            _received_effect(baseline, advanced, control.turn, state, (3, "final", 1, A, "", "", "", answer_row.id), raw)
            denied(control.binding.deliver, received)
            assert control.turn.read() == reply
            equal(image(db), advanced)
            ready_to_challenge(f)
            _retired_pipes(pipes + more)
            print("U once v3", answer_row.id, "duplicate denied", flush=True)
            mark("original owners")
            for old in (q, f):
                denied(old.turn.result, old.claim, wire)
                denied(old.turn.fail, old.claim, "failed")
                denied(old.turn.stop, 2)
            finish(db, advanced)
            baseline = advanced

            # Only a scope and an opaque independent commitment enter discovery.
            order = sorted((old.ref, old.child, old.seal, old.progress) for old in (q, f))
            predicted = tuple((p.name, prior, 0, key, 0, child, seal, progress)
                              for prior in range(2) for key, child, seal, progress in order)
            predicted += ((p.name, 1, 1, extra.ref, 1, extra.child, extra.seal, extra.progress),)
            scope = Scope(target, "alpha", "founder", p.name)
            commitment = bytes.fromhex(sha((astuple(scope), changes, predicted)))

            def unavailable() -> Authority:
                raise Unavailable()

            def plans(path: Path) -> None:
                with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=.25)) as connection:
                    def rows(sql: str, values: tuple = ()) -> list:
                        with closing(connection.cursor()) as cursor:
                            cursor.execute(sql, values)
                            return cursor.fetchall()
                    rows("PRAGMA query_only=ON")
                    assert rows("PRAGMA integrity_check") == [("ok",)] and not rows("PRAGMA foreign_key_check")
                    assert [(r[2], r[3]) for r in rows("PRAGMA index_xinfo(st_dependency)") if r[5]] == [
                        ("parent", 0), ("generation", 0), ("intent", 0)]
                    for query_text, values in (
                        (_CHANGES_AFTER, ("", -1)), (_CHANGES_AFTER, (p.name, 1)),
                        (_FAMILIES_AFTER, (p.name, -1, "", 0)), (_FAMILIES_AFTER, (p.name, 0, order[0][0], 1)),
                        (_EARLIEST, (p.name, 0)),
                    ):
                        detail = rows("EXPLAIN QUERY PLAN " + query_text, values)
                        print("plan", detail, flush=True)
                        assert len(detail) == 1 and "SEARCH" in detail[0][3] and "SCAN" not in detail[0][3]
                        if query_text == _FAMILIES_AFTER:
                            assert "st_dependency" in detail[0][3]

            for number in (1, 2):
                handle = working(baseline)
                context = SimpleNamespace(db=handle, root=root, slug="alpha")
                opened = replace(layout, owner=MembershipOwner(context, gate, cutoff))
                authorized = Discovery(opened.owner, scope, cutoff, commitment)
                tab = IntentStore(context, opened, gate, unavailable)
                check()
                begin_time = monotonic()
                facts = tab.discover(authorized)
                assert monotonic() - begin_time < 1 and not handle.in_transaction and not gate.lock.locked()
                print("discovery", number, monotonic()-begin_time, "ended", facts, flush=True)
                prior_images = set(outside.iterdir())
                equal(image(handle), baseline)
                assert facts == (tuple(changes), predicted, {p.name: 2})
                copy, = set(outside.iterdir()) - prior_images
                plans(private(copy) / main.name)
                mark("discovery")
                if number == 1:
                    finish(handle, baseline)
            authority = proof_for(p.name, facts[2][p.name])
            current = IntentStore(context, opened, gate, lambda: authority)
            for old in (q, f):
                stale = IntentStore(context, opened, gate, lambda: old.proof)
                denied(stale.lookup, authority.scope, old.key)
                denied(stale.reconcile, authority.scope, old.key)
                for method in (current.lookup, current.reconcile):
                    hit = method(authority.scope, old.key)
                    assert astuple(hit) == ("started", old.child)
                    equal(image(handle), baseline)
                    print(method.__name__, hit.status, hit.child, flush=True)
            denied(current.start, p.review, q.key, QUESTION, (A,))
            review = current.review()
            denied(current.start, review, q.key, QUESTION, (A,))
            for old in (q, f):
                reader = Turns(current, authority.scope, old.key, old.child, lambda: None)
                denied(reader.read)
                denied(reader.stop, 2)
                for action in ("read", "inspect"):
                    selected = select_bound(context, opened, gate, authority, _Control(old.ref),
                                            old.child, old.seal, action)
                    denied(getattr(selected, action), old.child)
            equal(image(handle), baseline)
            projection(p, review, 19, authority)
            fresh = start_and_reserve("new", current, review)
            assert fresh.coordinates.generation > max(row[9] for row in changes)
            assert fresh.turn.read() == fresh.saved
            assert fresh.coordinates.cutoff == 19 and json.loads(fresh.saved.prompt)["history"][-1] == dict(
                seq=19, speaker="founder", text=p.texts[-1])
            assert baseline[1]["st_loss"] == bag(*changes) and prepared._receipt is packet and packet.raw == wire
            assert q.binding._transport is q.binding._prepared is None and unused.ids == ids
            for old in (q, f, control):
                assert old.binding.cell is old.cell and old.binding.claim is old.claim
            new_packet, sent, ends = _received_packet(fresh.saved, current, cwd, fresh.child, fresh.rows)
            assert not set(ends).intersection(pipes + more)
            assert new_packet.raw == sent == wire
            final = fresh.binding.deliver(new_packet)
            reply, = final.progress.replies
            unique(reply.id)
            assert astuple(reply) == (fresh.child, reply.id, A, _RECEIVED_ANSWER)
            assert final.progress.row() == state and final.progress.custody == fresh.claim
            assert final.progress.pending is final.progress.nomination is final.progress.summary is None
            assert fresh.binding._prepared._receipt is None and fresh.cell.cut
            last = image(handle)
            _received_effect(baseline, last, fresh.turn, state, (3, "final", 1, A, "", "", "", reply.id), sent)
            denied(fresh.binding.deliver, new_packet)
            selected = select_bound(context, opened, gate, authority, _Control(fresh.ref), fresh.child, fresh.seal, "inspect")
            assert selected.current().pending_owner is None and selected.current().version is None
            result = selected.inspect(fresh.child)
            assert astuple(result) == (fresh.child, "summary", 3, QUESTION, L, (A,),
                                       ((reply.id, A, _RECEIVED_ANSWER),), 1, None, "")
            assert prepared._receipt is packet and q.binding._transport is None and q.cell.published and f.cell.published
            assert not q.cell.cut and not f.cell.cut
            assert final == fresh.turn.read() and last[1]["st_loss"] == bag(*changes)
            equal(image(handle), last)
            mark("fresh P #19 delivered and inspected, both debts pending")
            finish(handle, last)
            _retired_pipes(pipes + more + ends)

        if case == "release":
            releases()
        elif case.startswith("page") or case in ("below", "full", "exhaust"):
            growth()
        elif case == "guards":
            guards()
        elif case == "content":
            content()
        elif case in ("commit", "miss", "abort", "duplicate", "standalone", "nested"):
            native_cases()
        else:
            boundaries()

    watchdog = secrets = None
    with org_access(root, exclusive=True) as fence:
        await exercise()
        check()
        org_id = os.fstat(fence.fd)
        if case != "content":
            with _STORES_LOCK:
                assert _STORES.pop(root) is secrets
    _retired_pipes(((org_id.st_dev, org_id.st_ino), (main_id.st_dev, main_id.st_ino)))
    assert fds() == initial and os.path.samestat(os.fstat(home_ex.fd), (home / "daemon.lock").lstat())
    print("final", images, "images, org and DB retired, home retained until exit", flush=True)
