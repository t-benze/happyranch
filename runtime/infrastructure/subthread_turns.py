"""Logical turns on a disposable IntentStore. No process or delivery authority."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field, replace
from time import monotonic, time
from typing import TYPE_CHECKING

from runtime.infrastructure.subthread_history import (
    SubthreadHistory, Unavailable, _Projection, _content, encode, identifier, require,
)
from runtime.infrastructure.subthread_intent import (
    Authority, IntentStore, Ledger, Lost, Scope, _authorized, _correlation, _digest,
    _existing, _neighbors, _sql,
)

if TYPE_CHECKING:
    from runtime.daemon.subthread_exchange import Evidence, Outcome, Owner, Prepared, _FinalReceipt
    from runtime.daemon.subthread_input import Admission, Reply
    from runtime.daemon.subthread_protocol import Summary


@dataclass(frozen=True, repr=False)
class Reservation:
    # The immutable Start seal includes intent, child, scope, original
    # rights, review digest, policy, deadline, attempt limit and roles.
    original: str
    version: int
    slot: int
    phase: str
    speaker: str
    preparation: str
    session: str
    attempt: str


@dataclass(frozen=True, repr=False)
class Progress:
    version: int
    phase: str
    slot: int
    speaker: str
    remaining: int = 2
    replies: tuple[Reply, ...] = ()
    nomination: tuple[str, str] | None = None
    pending: Reservation | None = None
    custody: Reservation | None = None
    summary: Summary | None = None
    reason: str = ""

    def row(self) -> tuple:
        return self.version, self.phase, self.slot, self.speaker, self.remaining, len(self.replies)


@dataclass(frozen=True, repr=False)
class Reading:
    progress: Progress
    admission: Admission | None = None
    prompt: bytes | None = None
    overflow: bool = False
    _binding: _TurnBinding | None = field(default=None, compare=False, repr=False)


class _ReviewedHistory(SubthreadHistory):
    """Start the ordinary reader at the verified stored cutoff, even after reopen."""

    def __init__(self, store: IntentStore, cutoff: int) -> None:
        self._through = cutoff
        super().__init__(store.org, lambda: store.current().rights)

    def _capture(self, cutoff: int | None) -> _Projection:
        require(cutoff is None or cutoff == self._through)
        return super()._capture(self._through)


_FAILURES = ("timeout", "missing", "failed", "invalid", "prompt_too_large")
_TERMINAL = ("finished", "unresolved", "stopped")


@dataclass(frozen=True, repr=False)
class _Discussion:
    child: str
    question: str
    projection: _Projection
    digest: str
    ledger: Ledger

    def admission(self, state: Progress) -> Admission:
        from runtime.daemon.subthread_input import Admission

        require(state.pending is not None)
        nominated = state.nomination[1] if state.phase == "follow_up" else None
        return Admission(self.digest, self.child, state.pending.attempt, self.ledger.agents[1:],
                         self.question, state.phase, state.speaker, state.remaining, state.replies, nominated)

    def advance(self, state: Progress, step: tuple, raw: bytes | None) -> Progress:
        from runtime.daemon.subthread_input import Reply
        from runtime.daemon.subthread_protocol import Answer, Decline, Summary, candidate, decode

        v, kind, slot, speaker, prep, sid, attempt, reply = step
        require(state.phase not in _TERMINAL and v == state.version + 1
                and slot == state.slot and speaker == state.speaker)
        state = replace(state, version=v)
        if kind == "stop":
            return replace(state, phase="stopped", speaker="", pending=None, nomination=None)
        if kind == "reserve":
            require(state.pending is None and all(identifier(x) for x in (prep, sid, attempt)))
            claim = Reservation(self.ledger.original, v, slot, state.phase, speaker, prep, sid, attempt)
            remaining = state.remaining - int(state.phase == "follow_up")
            require(remaining >= 0)
            return replace(state, pending=claim, custody=claim, remaining=remaining)

        require(state.pending is not None)
        lead, *invitees = self.ledger.agents
        value = None
        if kind == "final":
            require(type(raw) is bytes and 0 < len(raw) <= 131072)
            value = candidate(decode(raw), self.admission(state), lead)
        else:
            require(kind in _FAILURES and raw is None)
        state = replace(state, pending=None)
        if state.phase == "summary":
            require(not reply and (value is None or type(value) is Summary))
            unresolved = value is None or value.disposition == "unresolved"
            return replace(state, phase="unresolved" if unresolved else "finished", speaker="",
                           summary=value, reason=kind if value is None else "")
        # Later openings cannot replace the winning nomination. A directed
        # answer consumes the old route even on decline or final failure.
        route = state.nomination if state.phase == "opening" else None
        if type(value) is Answer:
            require(identifier(reply) and all(r.id != reply for r in state.replies))
            state = replace(state, replies=(*state.replies, Reply(self.child, reply, speaker, value.answer)))
            if route is None and value.target is not None:
                route = value.target, reply
        else:
            require(not reply and (value is None or type(value) is Decline))
        if slot < len(invitees):
            return replace(state, slot=slot + 1, speaker=invitees[slot], nomination=route)
        return replace(state, slot=slot + 1, phase="follow_up" if route else "summary",
                       speaker=route[0] if route else lead, nomination=route)

    def replay(self) -> Progress:
        state = Progress(1, "opening", 1, self.ledger.agents[1])
        finals = dict(self.ledger.finals)
        for step in self.ledger.steps:
            state = self.advance(state, step, finals.pop(step[0], None))
        require(not finals and state.row() == self.ledger.current)
        return state

    def reading(self, store: IntentStore, state: Progress) -> Reading:
        from runtime.daemon.subthread_input import SubthreadAttempt

        if state.pending is None:
            return Reading(state)
        history = _ReviewedHistory(store, self.projection.cutoff)
        require(history.digest == self.digest)
        grant = self.admission(state)
        try:
            prompt = SubthreadAttempt(history, lambda: grant).render()
        except ValueError as exc:
            if exc.args != ("prompt_too_large",):
                raise
            return Reading(state, overflow=True)
        return Reading(state, grant, prompt)


def _load(c: sqlite3.Connection, key: str, proof: Authority, end: float, child: str) -> _Discussion:
    _neighbors(c, key)
    receipt, projection, question, _, ledger = _existing(c, key, proof, end, None)
    require(ledger is not None and receipt.child == child and projection is not None
            and ledger.generation == proof.rights.generation and ledger.deadline == proof.deadline)
    return _Discussion(child, question, projection, _digest(proof.rights, projection), ledger)


def _commit(c: sqlite3.Connection, key: str, ledger: Ledger, step: tuple,
            raw: bytes | None, after: Progress) -> None:
    _sql(c, "INSERT INTO st_step VALUES(?,?,?,?,?,?,?,?,?)", key, *step)
    finals = ledger.finals
    if raw is not None:
        _sql(c, "INSERT INTO st_final VALUES(?,?,?)", key, step[0], raw)
        finals = (*finals, (step[0], raw))
    updated = replace(ledger, current=after.row(), steps=(*ledger.steps, step), finals=finals)
    with closing(c.cursor()) as cursor:
        cursor.execute("""UPDATE st_progress SET version=?,phase=?,slot=?,speaker=?,remaining=?,answers=?,seal=?
            WHERE intent=? AND version=? AND seal=?""",
            (*updated.current, updated.seal(), key, ledger.current[0], ledger.seal()))
        require(cursor.rowcount == 1)


def _matches(value: Reservation | None, expected: Reservation | None) -> bool:
    if expected is None:
        return value is None
    return (type(value) is Reservation and type(value.version) is int and type(value.slot) is int
            and value == expected)


class Turns:
    """Private, synchronous owner operations. Closure is supplied independently
    by the synthetic owner. A matching callback alone never clears custody.
    """

    def __init__(self, store: IntentStore, scope: Scope, key: str, child: str,
                 closed: Callable[[], Reservation | None]) -> None:
        self.store, self.scope, self.key, self.child = store, scope, key, child
        self.closed = closed
        self._pending: _TurnBinding | None = None

    def read(self) -> Reading:
        return self._apply("read")

    def reserve(self, version: int) -> Reading:
        return self._apply("reserve", version)

    def stop(self, version: int) -> Reading:
        return self._apply("stop", version)

    def result(self, claim: Reservation, raw: bytes) -> Reading:
        return self._apply("final", claim=claim, raw=raw)

    def fail(self, claim: Reservation, reason: str) -> Reading:
        require(type(reason) is str and reason in _FAILURES)
        return self._apply(reason, claim=claim)

    def _apply(self, kind: str, version: int | None = None,
               claim: Reservation | None = None, raw: bytes | None = None,
               delivery: _TurnBinding | None = None) -> Reading:
        from runtime.daemon.subthread_protocol import Answer, candidate, decode

        store = self.store
        committed = False
        acceptance_end = float("inf")

        def checked(proof: Authority) -> None:
            require(monotonic() < acceptance_end)
            delivery._check_delivery(proof)

        if delivery is not None:
            require(kind == "final" and delivery.turns is self and claim is delivery.claim)
        try:
            with store._owner(self.scope, selected=checked if delivery is not None else None) as proof:
                require(type(self.key) is str and re.fullmatch("[0-9a-f]{128}", self.key)
                        and self.key == _correlation(self.scope, self.key[:64]) and identifier(self.child))
                key = hashlib.sha256(self.key.encode()).hexdigest()
                def original() -> None:
                    if delivery is not None:
                        checked(proof)
                        require(time() < proof.deadline)

                def family(c, end):
                    original()
                    require(delivery is not None and key == delivery.original.assignment)
                    neighbors = _neighbors(c, key)
                    original()
                    receipt, projection, question, _, ledger = _existing(c, key, proof, end, None)
                    require(receipt.status == "started" and ledger is not None
                            and receipt.child == self.child and projection is not None
                            and ledger.original == delivery.claim.original and projection.cutoff == delivery.original.cutoff
                            and ledger.generation == proof.rights.generation and ledger.deadline == proof.deadline)
                    original()
                    return neighbors, _Discussion(self.child, question, projection,
                                                   _digest(proof.rights, projection), ledger)

                if delivery is None:
                    with store._transaction(proof) as (c, end):
                        discussion = _load(c, key, proof, end, self.child)
                else:
                    with store._transaction(proof, selected=original) as (c, read_end, anchors):
                        neighbors, discussion = family(c, read_end)
                    require(monotonic() < read_end)
                    original()
                ledger = discussion.ledger
                state = discussion.replay()
                original()
                require(store.current() == proof)
                _authorized(proof, self.scope)
                values = None
                prep = sid = attempt = reply = ""
                if kind in ("reserve", "stop"):
                    require(type(version) is int and version == state.version)
                    if kind == "reserve":
                        require(state.pending is None and state.phase not in _TERMINAL
                                and (state.custody is None or _matches(self.closed(), state.custody)))
                        prep, sid, attempt = (secrets.token_hex(32) for _ in range(3))
                        prior = {field for row in ledger.steps for field in row[4:7]}
                        require(len({prep, sid, attempt} - prior) == 3)
                elif kind != "read":
                    require(state.pending is not None and _matches(claim, state.pending))
                    original()
                    current = discussion.reading(store, state)
                    require(current.overflow == (kind == "prompt_too_large"))
                    if delivery is not None:
                        original()
                        require(current == delivery.original.reserved)
                    if kind == "final":
                        require(type(raw) is bytes and 0 < len(raw) <= 131072)
                        data = decode(raw)
                        parsed = candidate(data, current.admission, proof.rights.lead)
                        values = raw, data, encode(data)
                        if type(parsed) is Answer:
                            reply = secrets.token_hex(32)
                step = (state.version + 1, kind, state.slot, state.speaker, prep, sid, attempt, reply)
                after = state if kind == "read" else discussion.advance(state, step, raw)
                reading = discussion.reading(store, after)
                limit = _content(store.org, discussion.projection,
                                 (discussion.question, ledger.content(), values, step, reading.prompt))

                # Preflight can touch files. Reprove every stored fact on the
                # one-use writer after it, without crossing another owner.
                def valid() -> None:
                    original()
                    require(store.current() == proof and monotonic() < limit)
                    _authorized(proof, self.scope)
                    if kind not in ("read", "stop"):
                        require(time() < ledger.deadline)

                valid()
                if delivery is None:
                    with store._transaction(proof) as (c, end):
                        valid()
                        require(_load(c, key, proof, end, self.child) == discussion)
                        if kind != "read":
                            if kind == "stop":
                                valid()
                                require(monotonic() < end)
                                if state.pending is not None:
                                    _revoke_pending(self._pending, store, self.scope, key, discussion, state)
                            _commit(c, key, ledger, step, raw, after)
                        valid()
                else:
                    with store._transaction(proof, selected=valid) as (c, write_end, again):
                        require(again == anchors and family(c, write_end) == (neighbors, discussion))
                        valid()
                        require(monotonic() < write_end)
                        _commit(c, key, ledger, step, raw, after)
                        valid()
                    acceptance_end = write_end
                committed = kind != "read"
                valid()
                if kind == "reserve":
                    self._pending = _TurnBinding(self, proof, key, discussion.projection.cutoff, reading)
                    if not reading.overflow:
                        reading = replace(reading, _binding=self._pending)
                return reading
        except Unavailable:
            if committed:
                raise Lost() from None
            raise


@dataclass(frozen=True, slots=True, repr=False)
class _BoundReservation:
    proof: Authority
    store: IntentStore
    scope: Scope
    db: object
    key: str
    child: str
    assignment: str
    cutoff: int
    reserved: Reading


class _TurnBinding:
    """One disconnected exchange for the committed reservation that produced this binding."""

    def __init__(self, turns: Turns, proof: Authority, assignment: str, cutoff: int,
                 reserved: Reading) -> None:
        require(reserved.progress.pending is not None)
        self.turns, self.lock = turns, turns.store.gate
        self.original = _BoundReservation(proof, turns.store, turns.scope, turns.store.db,
                                          turns.key, turns.child, assignment, cutoff, reserved)
        self.claim = reserved.progress.pending
        self._eligible = True
        self._transport: Owner | None = None
        self._prepared: Prepared | None = None

    def _check(self, proof: Authority) -> None:
        original = self.original
        require(self._eligible and self.turns._pending is self
                and self.turns.store is original.store and original.store.db is original.db
                and original.store.org.db is original.db and original.store.gate is self.lock
                and proof is original.proof and original.store.current() is proof
                and self.turns.scope == original.scope and self.turns.key == original.key
                and self.turns.child == original.child and time() < proof.deadline)
        _authorized(proof, original.scope)

    def current(self, process: object | None) -> Evidence | None:
        proof = self.original.proof
        self._check(proof)
        require(self._transport is not None and self._transport.lock is self.lock)
        evidence = self._transport.current(process)
        require(evidence is not None and evidence.generation == proof.rights.generation
                and evidence.attempt == self.claim.attempt)
        return evidence

    def admission(self) -> Admission:
        grant = self.original.reserved.admission
        require(self._transport is not None and self._transport.admission() == grant)
        return grant

    def reserve(self, identity: str) -> bool:
        require(self._transport is not None)
        # Prepared independently binds the attempt before reserving it.
        # Its conversation also reserves the matching thread and turn IDs.
        return self._transport.reserve(identity) is True

    def prepare(self, owner: Owner) -> None:
        from runtime.daemon.subthread_exchange import Prepared

        require(self.lock.acquire(timeout=1))
        try:
            original = self.original
            self._check(original.proof)
            require(original.reserved.admission is not None and original.reserved.prompt is not None)
            require(self._transport is None and owner.lock is self.lock)
            self._transport = owner
            history = _ReviewedHistory(original.store, original.cutoff)
            require(history.digest == original.reserved.admission.digest)
        finally:
            self.lock.release()
        prepared = Prepared(history, self)
        with prepared._gate():
            prepared._live()
            require(prepared.prompt == original.reserved.prompt)
            self._prepared = prepared

    def exchange(self, process: object) -> tuple[Outcome, _FinalReceipt | None]:
        prompt = self.original.reserved.prompt
        require(self._prepared is not None and prompt is not None)
        return self._prepared._exchange(process, expected_prompt=prompt)

    def _check_delivery(self, proof: Authority) -> None:
        self._check(proof)
        require(self._prepared is not None)
        self._prepared._live()

    def deliver(self, receipt: _FinalReceipt) -> Reading:
        require(self._prepared is not None)
        raw = self._prepared._consume(receipt)
        # The writer reacquires the same owner gate. It independently reloads
        # the original destination and checks it before using the receipt.
        return self.turns._apply("final", claim=self.claim, raw=raw, delivery=self)


def _revoke_pending(owner: _TurnBinding | None, store: IntentStore, scope: Scope, key: str,
                    discussion: _Discussion, state: Progress) -> None:
    """Called under the controlling writer's gate, immediately before a possible Stop effect."""
    require(type(owner) is _TurnBinding and owner.turns._pending is owner and owner._eligible)
    original = owner.original
    ledger = discussion.ledger
    require(owner.lock is store.gate and original.store.gate is store.gate
            and owner.turns.store is original.store and owner.turns.scope == original.scope
            and owner.turns.key == original.key and owner.turns.child == original.child
            and original.db is store.db and original.store.db is store.db and original.store.org.db is store.db
            and original.scope == scope and original.assignment == key and original.child == discussion.child
            and original.cutoff == discussion.projection.cutoff and original.proof.rights.generation == ledger.generation
            and original.proof.deadline == ledger.deadline and owner.claim.original == ledger.original
            and _matches(state.pending, owner.claim))
    # A possible effect latches the veto. Transaction failure alone cannot
    # prove a safe rollback and independent disposition of the original owner.
    owner._eligible = False


@dataclass(frozen=True, repr=False)
class _Selection:
    """Independent, in-memory admission held by the synthetic owner."""
    store: IntentStore
    authority: Authority
    assignment: str
    child: str
    original_seal: str
    action: str
    version: int | None = None
    pending_owner: _TurnBinding | None = None


@dataclass(frozen=True, repr=False)
class _SelectedReading:
    child: str
    phase: str
    version: int


def _selected_family(c: sqlite3.Connection, end: float, binding: _Selection,
                     requested: str, valid: Callable[[], None]
                     ) -> tuple[_Discussion, str, tuple[str, str]]:
    valid()
    matches = _sql(c, "SELECT intent FROM st_child INDEXED BY st_identity WHERE child=? LIMIT 2", requested)
    require(matches == [(binding.assignment,)])
    key = matches[0][0]
    valid()
    bounds = _neighbors(c, key)
    valid()
    proof = binding.authority
    receipt, projection, question, _, ledger = _existing(c, key, proof, end, None)
    require(receipt.status == "started" and receipt.child == binding.child
            and projection is not None and ledger is not None
            and ledger.original == binding.original_seal
            and ledger.generation == proof.rights.generation and ledger.deadline == proof.deadline)
    return _Discussion(receipt.child, question, projection, _digest(proof.rights, projection), ledger), key, bounds


class _SelectedTurns:
    """Read or deliberately Stop one assignment through the private owner."""

    def __init__(self, store: IntentStore, scope: Scope, current: Callable[[], _Selection]) -> None:
        self.store, self.scope, self.current = store, scope, current

    def read(self, child: str) -> _SelectedReading:
        return self._apply("read", child, None)

    def stop(self, child: str, version: int) -> _SelectedReading:
        return self._apply("stop", child, version)

    def _apply(self, action: str, child: str, version: int | None) -> _SelectedReading:
        store = self.store
        binding = None
        committed = False
        limit = float("inf")
        acceptance_end = float("inf")

        def checked(proof: Authority) -> None:
            nonlocal binding
            current = self.current()
            if binding is None:
                binding = current
            require(type(binding) is _Selection and current is binding
                    and binding.store is store and store.org.db is store.db
                    and binding.authority is proof and store.current() is proof
                    and type(binding.action) is str and binding.action == action
                    and type(child) is str and type(binding.child) is str
                    and child == binding.child and re.fullmatch("[0-9a-f]{64}", child)
                    and type(binding.assignment) is str and re.fullmatch("[0-9a-f]{64}", binding.assignment)
                    and type(binding.original_seal) is str and re.fullmatch("[0-9a-f]{64}", binding.original_seal)
                    and monotonic() < min(limit, acceptance_end))
            _authorized(proof, self.scope)
            if action == "stop":
                require(type(version) is int and type(binding.version) is int
                        and version == binding.version)
            else:
                require(action == "read" and version is None and binding.version is None)

        try:
            with store._owner(self.scope, selected=checked) as proof:
                def valid() -> None:
                    checked(proof)

                valid()
                with store._transaction(proof, selected=valid) as (c, read_end, anchors):
                    first = _selected_family(c, read_end, binding, child, valid)
                require(monotonic() < read_end)
                valid()
                discussion, _, _ = first
                state = discussion.replay()
                if action == "stop":
                    require(version == state.version)
                step = (state.version + 1, action, state.slot, state.speaker, "", "", "", "")
                after = discussion.advance(state, step, None) if action == "stop" else state
                limit = _content(store.org, discussion.projection,
                                 (discussion.question, discussion.ledger.content(), None, step, None))

                valid()
                with store._transaction(proof, selected=valid) as (c, write_end, latest_anchors):
                    second = _selected_family(c, write_end, binding, child, valid)
                    require(second == first and latest_anchors == anchors)
                    confirmed, key, _ = second
                    valid()
                    require(monotonic() < write_end)
                    if action == "stop":
                        if state.pending is not None:
                            _revoke_pending(binding.pending_owner, store, self.scope, key, confirmed, state)
                        _commit(c, key, confirmed.ledger, step, None, after)
                acceptance_end = write_end
                committed = action == "stop"
                valid()
                reading = _SelectedReading(confirmed.child, after.phase, after.version)
            return reading
        except Unavailable:
            if committed:
                raise Lost() from None
            raise
