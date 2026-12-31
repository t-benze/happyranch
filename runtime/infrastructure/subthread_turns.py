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
from typing import TYPE_CHECKING, Literal, overload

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


def _load(c: sqlite3.Connection, key: str, proof: Authority, end: float, child: str,
          valid: Callable[[], None]) -> tuple[_Discussion, tuple[str, str]]:
    valid()
    neighbors = _neighbors(c, key)
    valid()
    receipt, projection, question, _, ledger = _existing(c, key, proof, end, None)
    require(receipt.status == "started" and ledger is not None and receipt.child == child
            and projection is not None and ledger.generation == proof.rights.generation
            and ledger.deadline == proof.deadline)
    return _Discussion(child, question, projection, _digest(proof.rights, projection), ledger), neighbors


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
        self._control: _Control | None = None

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
        limit = sql_end = float("inf")
        publish = winner = None
        work = kind not in ("read", "stop")

        def validate(proof: Authority) -> None:
            require(self.store is store and store.org.db is store.db and store.current() == proof)
            _authorized(proof, self.scope)
            end = min(limit, sql_end, proof.expires)
            if delivery is not None:
                delivery._identity(proof)
                prepared = delivery._prepared
                transport = delivery._transport
                require(prepared is not None and prepared.owner is delivery and transport is not None
                        and transport.lock is store.gate and prepared._receipt is None)
                if winner is None:
                    prepared._live()
                else:
                    # This call consumed the receipt and cut its own sender
                    # under uninterrupted writer exclusion. No general bypass.
                    require(winner is delivery and winner.cell.cut and winner.cell.deciding)
                    prepared._validate(transport)
                end = min(end, prepared.deadline, prepared.evidence.deadline)
            if publish is not None:
                publish._owner()
                require(proof is publish.original.proof and not publish.cell.published and not publish.cell.cut)
            if work:
                require(time() < proof.deadline)
            require(monotonic() < end)

        def owner_check(proof: Authority) -> None:
            validate(proof)
            if publish is not None:
                # Last operation under the gate. No other invocation can arm it.
                publish.cell.published = True

        if delivery is not None:
            require(kind == "final" and delivery.turns is self and claim is delivery.claim)
        try:
            with store._owner(self.scope, selected=owner_check) as proof:
                require(type(self.key) is str and re.fullmatch("[0-9a-f]{128}", self.key)
                        and self.key == _correlation(self.scope, self.key[:64]) and identifier(self.child))
                key = hashlib.sha256(self.key.encode()).hexdigest()

                def valid() -> None:
                    validate(proof)

                with store._transaction(proof, selected=valid) as (c, sql_end, anchors):
                    discussion, neighbors = _load(c, key, proof, sql_end, self.child, valid)
                valid()
                sql_end = float("inf")
                ledger = discussion.ledger
                state = discussion.replay()
                valid()
                values = None
                prep = sid = attempt = reply = ""
                if kind in ("reserve", "stop"):
                    require(type(version) is int and version == state.version)
                    if kind == "reserve":
                        # A miss cannot release an unconfirmed earlier attempt.
                        require(state.pending is None and state.phase not in _TERMINAL
                                and (self._pending is None or _matches(self._pending.claim, state.custody))
                                and (state.custody is None or _matches(self.closed(), state.custody)))
                        prep, sid, attempt = (secrets.token_hex(32) for _ in range(3))
                        prior = {field for row in ledger.steps for field in row[4:7]}
                        require(len({prep, sid, attempt} - prior) == 3)
                elif kind != "read":
                    require(state.pending is not None and _matches(claim, state.pending))
                    valid()
                    current = discussion.reading(store, state)
                    require(current.overflow == (kind == "prompt_too_large"))
                    if delivery is not None:
                        valid()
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

                def rolled_back() -> None:
                    # A separate logical action needs new proof and two new
                    # sealed views. Never undo a sender veto, even on abort.
                    if winner is not None and not winner.cell.published:
                        valid()
                        winner.cell.deciding = False

                valid()
                with store._transaction(proof, selected=valid, on_rollback=rolled_back) as (c, sql_end, again):
                    require(again == anchors and _load(c, key, proof, sql_end, self.child, valid)
                            == (discussion, neighbors))
                    valid()
                    if kind == "reserve":
                        if self._control is None:
                            self._control = _Control(key)
                        require(self._control.assignment == key)
                        record = _TurnBinding(self, proof, key, discussion.projection.cutoff, reading)
                        self._pending = record
                        self._control.current = record.cell
                        valid()
                    elif kind != "read" and state.pending is not None:
                        pending = self._pending
                        require(type(pending) is _TurnBinding and pending.turns is self)
                        pending._match(store, key, discussion, state)
                        if delivery is not None:
                            require(delivery is pending and pending.cell.published and not pending.cell.cut)
                        if work:
                            limit = min(limit, pending.original.proof.expires)
                        valid()
                        pending.cell.veto()
                        winner = pending
                    if kind != "read":
                        _commit(c, key, ledger, step, raw, after)
                    valid()
                committed = kind != "read"
                valid()
                if kind == "reserve" and not reading.overflow:
                    reading = replace(reading, _binding=record)
                    publish = record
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
    org: object
    key: str
    child: str
    assignment: str
    cutoff: int
    reserved: Reading


@dataclass(frozen=True, slots=True, repr=False)
class _Coordinates:
    identity: object
    assignment: str
    scope: Scope
    child: str
    cutoff: int
    claim: Reservation
    generation: int
    deadline: int
    expires: float
    gate: object
    org: int
    db: int


@dataclass(slots=True, eq=False, repr=False)
class _Cell:
    """Control sees only the original coordinates, veto and publication history."""
    coordinates: _Coordinates
    cut: bool = False
    deciding: bool = False
    published: bool = False

    def veto(self) -> None:
        require(not self.deciding)
        self.cut = self.deciding = True


@dataclass(slots=True, eq=False, repr=False)
class _Control:
    assignment: str
    identity: object = field(default_factory=object)
    current: _Cell | None = None

    def coordinates(self, cell: _Cell, store: IntentStore, scope: Scope) -> _Coordinates:
        require(type(cell) is _Cell and cell is self.current)
        c = cell.coordinates
        require(c.identity is self.identity and c.assignment == self.assignment and c.scope == scope
                and c.gate is store.gate and c.org == id(store.org) and c.db == id(store.db)
                and store.org.db is store.db)
        return c

    def match(self, cell: _Cell, store: IntentStore, scope: Scope, key: str,
              discussion: _Discussion, state: Progress) -> None:
        c, ledger = self.coordinates(cell, store, scope), discussion.ledger
        require(c.assignment == key and c.child == discussion.child
                and c.cutoff == discussion.projection.cutoff and c.generation == ledger.generation
                and c.deadline == ledger.deadline and c.claim.original == ledger.original
                and _matches(c.claim, state.pending))


class _TurnBinding:
    """One disconnected exchange for the committed reservation that produced this binding."""

    def __init__(self, turns: Turns, proof: Authority, assignment: str, cutoff: int,
                 reserved: Reading) -> None:
        require(reserved.progress.pending is not None)
        self.turns, self.lock = turns, turns.store.gate
        self.original = _BoundReservation(proof, turns.store, turns.scope, turns.store.db, turns.store.org,
                                          turns.key, turns.child, assignment, cutoff, reserved)
        self.claim = reserved.progress.pending
        self.cell = _Cell(_Coordinates(turns._control.identity, assignment, turns.scope, turns.child,
                                       cutoff, self.claim, proof.rights.generation, proof.deadline,
                                       proof.expires, self.lock, id(turns.store.org), id(turns.store.db)))
        self._transport: Owner | None = None
        self._prepared: Prepared | None = None

    def _owner(self) -> None:
        original = self.original
        control = self.turns._control
        require(self.turns._pending is self and control is not None and control.current is self.cell
                and control.identity is self.cell.coordinates.identity
                and control.assignment == original.assignment == self.cell.coordinates.assignment
                and self.claim is self.cell.coordinates.claim
                and self.turns.store is original.store and original.store.db is original.db
                and original.store.org is original.org and original.org.db is original.db
                and original.store.gate is self.lock and self.turns.scope == original.scope
                and self.turns.key == original.key and self.turns.child == original.child)

    def _match(self, store: IntentStore, key: str, discussion: _Discussion, state: Progress) -> None:
        self._owner()
        original = self.original
        require(store is original.store and original.assignment == key
                and self.claim is self.cell.coordinates.claim and original.cutoff == discussion.projection.cutoff
                and original.proof.expires == self.cell.coordinates.expires)
        self.turns._control.match(self.cell, store, original.scope, key, discussion, state)

    def _identity(self, proof: Authority) -> None:
        self._owner()
        require(proof is self.original.proof and self.original.store.current() is proof)
        _authorized(proof, self.original.scope)
        require(time() < proof.deadline and monotonic() < proof.expires)

    def _check(self, proof: Authority) -> None:
        require(self.cell.published and not self.cell.cut)
        self._identity(proof)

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
        self._check(self.original.proof)
        return grant

    def reserve(self, identity: str) -> bool:
        self._check(self.original.proof)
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
        prepared = Prepared(history, self, work_deadline=original.proof.deadline,
                            grant_expires=original.proof.expires)
        with prepared._gate():
            prepared._live()
            require(prepared.prompt == original.reserved.prompt)
            self._prepared = prepared

    def exchange(self, process: object) -> tuple[Outcome, _FinalReceipt | None]:
        prompt = self.original.reserved.prompt
        require(self._prepared is not None and prompt is not None)
        return self._prepared._exchange(process, expected_prompt=prompt)

    def deliver(self, receipt: _FinalReceipt) -> Reading:
        require(self._prepared is not None)
        raw = self._prepared._consume(receipt)
        # The writer reacquires the same owner gate. It independently reloads
        # the original destination and checks it before using the receipt.
        return self.turns._apply("final", claim=self.claim, raw=raw, delivery=self)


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
    pending_owner: _Cell | None = None


@dataclass(frozen=True, repr=False)
class _SelectedReading:
    child: str
    phase: str
    version: int


@dataclass(frozen=True, slots=True, repr=False)
class _Inspection:
    """Detached facts only. No Start, sender or settlement capability."""
    child: str
    phase: str
    version: int
    question: str
    lead: str
    invitees: tuple[str, ...]
    replies: tuple[tuple[str, str, str], ...]  # ID, permanent speaker, text
    count: int
    summary: tuple[str, str, tuple[str, ...], tuple[str, ...]] | None  # disposition, takeaway, support, issues
    reason: str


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
    """Read, inspect or deliberately Stop one independently bound assignment."""

    def __init__(self, store: IntentStore, scope: Scope, current: Callable[[], _Selection],
                 control: _Control) -> None:
        self.store, self.scope, self.current = store, scope, current
        self.control = control

    def read(self, child: str) -> _SelectedReading:
        return self._apply("read", child, None)

    def inspect(self, child: str) -> _Inspection:
        return self._apply("inspect", child, None)

    def stop(self, child: str, version: int) -> _SelectedReading:
        return self._apply("stop", child, version)

    @overload
    def _apply(self, action: Literal["inspect"], child: str, version: None) -> _Inspection: ...

    @overload
    def _apply(self, action: Literal["read", "stop"], child: str, version: int | None) -> _SelectedReading: ...

    def _apply(self, action: str, child: str, version: int | None) -> _SelectedReading | _Inspection:
        store = self.store
        control = self.control
        binding = None
        committed = False
        limit = float("inf")
        acceptance_end = float("inf")

        def checked(proof: Authority) -> None:
            nonlocal binding
            current = self.current()
            if binding is None:
                binding = current
            require(type(binding) is _Selection and current is binding and self.store is store
                    and binding.store is store and store.org.db is store.db
                    and binding.authority is proof and store.current() is proof
                    and type(binding.action) is str and binding.action == action
                    and type(child) is str and type(binding.child) is str
                    and child == binding.child and re.fullmatch("[0-9a-f]{64}", child)
                    and type(binding.assignment) is str and re.fullmatch("[0-9a-f]{64}", binding.assignment)
                    and type(binding.original_seal) is str and re.fullmatch("[0-9a-f]{64}", binding.original_seal)
                    and self.control is control and binding.assignment == control.assignment)
            _authorized(proof, self.scope)
            if action == "stop":
                require(type(version) is int and type(binding.version) is int
                        and version == binding.version)
                if binding.pending_owner is not None:
                    coordinates = control.coordinates(binding.pending_owner, store, self.scope)
                    require(coordinates.child == child and coordinates.claim.original == binding.original_seal
                            and coordinates.generation == proof.rights.generation
                            and coordinates.deadline == proof.deadline and coordinates.claim.version == version)
            elif action == "inspect":
                require(version is None and binding.version is None and binding.pending_owner is None)
            else:
                require(action == "read" and version is None and binding.version is None)
            require(monotonic() < min(limit, acceptance_end, proof.expires))

        try:
            with store._owner(self.scope, selected=checked) as proof:
                def valid() -> None:
                    checked(proof)

                valid()
                with store._transaction(proof, selected=valid) as (c, read_end, anchors):
                    acceptance_end = read_end
                    first = _selected_family(c, read_end, binding, child, valid)
                valid()
                acceptance_end = float("inf")
                discussion, _, _ = first
                state = discussion.replay()
                if action == "stop":
                    require(version == state.version)
                step = (state.version + 1, action, state.slot, state.speaker, "", "", "", "")
                after = discussion.advance(state, step, None) if action == "stop" else state
                limit = _content(store.org, discussion.projection,
                                 (discussion.question, discussion.ledger.content(), None, step, None))

                winner: _Cell | None = None

                def rolled_back() -> None:
                    # A rejected veto must never release a previous decision.
                    if winner is not None and not winner.published:
                        valid()
                        winner.deciding = False

                valid()
                with store._transaction(proof, selected=valid, on_rollback=rolled_back) as (c, write_end, latest_anchors):
                    acceptance_end = write_end
                    second = _selected_family(c, write_end, binding, child, valid)
                    require(second == first and latest_anchors == anchors)
                    confirmed, key, _ = second
                    valid()
                    if action == "stop":
                        if state.pending is not None:
                            self.control.match(binding.pending_owner, store, self.scope, key, confirmed, state)
                            valid()
                            binding.pending_owner.veto()
                            winner = binding.pending_owner
                        _commit(c, key, confirmed.ledger, step, None, after)
                committed = action == "stop"
                valid()
                # The replay belongs to the complete view confirmed above. Keep
                # construction inside _owner so its final check covers the copy.
                reading: _SelectedReading | _Inspection
                if action == "inspect":
                    agents = confirmed.ledger.agents
                    replies = tuple((r.id, r.speaker, r.text) for r in state.replies)
                    result = state.summary
                    summary = None if result is None else (
                        result.disposition, result.takeaway, result.supporting, result.unresolved)
                    reading = _Inspection(confirmed.child, state.phase, state.version, confirmed.question,
                                          agents[0], agents[1:], replies, len(replies), summary, state.reason)
                else:
                    reading = _SelectedReading(confirmed.child, after.phase, after.version)
            return reading
        except Unavailable:
            if committed:
                raise Lost() from None
            raise
