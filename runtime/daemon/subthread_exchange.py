"""Single-use private exchange. Run off the event loop under supervisor ownership."""
from __future__ import annotations

import math
import os
import re
import select
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from time import monotonic, time
from typing import Any, Protocol

from runtime.daemon.subthread_input import Admission, SubthreadAttempt
from runtime.daemon.subthread_protocol import (
    Answer, Conversation, Decline, Summary, candidate, decode, initialize, start, turn_request,
)
from runtime.infrastructure.subthread_history import SubthreadHistory, encode, require

FRAME = 1048576 + 4096
WIRE = 24 * 1048576


@dataclass(frozen=True, repr=False)
class Evidence:
    """Owner attestations, never values learned from the peer. Policies are immutable JSON."""
    attempt: str
    generation: int
    build: str
    config: str
    dependencies: str
    inputs: str
    hooks: str
    mandatory_passed: bool
    isolated: bool
    injection_free: bool
    deadline: float
    model: str
    provider: str
    effort: str
    cwd: str
    roots: tuple[str, ...]
    approval: str
    reviewer: str
    sandbox: bytes
    profile: bytes

    def check(self) -> None:
        require(type(self.generation) is int and self.generation >= 0 and math.isfinite(self.deadline))
        require(self.mandatory_passed is True and self.isolated is True and self.injection_free is True)
        require(type(self.roots) is tuple and self.cwd.startswith("/") and all(r.startswith("/") for r in self.roots))
        for value in (self.build, self.config, self.dependencies, self.inputs, self.hooks, self.model,
                      self.provider, self.cwd, self.approval, self.reviewer, *self.roots):
            require(type(value) is str and value.strip())
        require(type(self.effort) is str and re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,31}", self.effort)
                and type(self.sandbox) is bytes and type(self.profile) is bytes)
        profile, sandbox = decode(self.profile), decode(self.sandbox)
        require(type(profile["id"]) is str and profile["id"].strip()
                and sandbox["type"] in ("readOnly", "workspaceWrite")
                and type(sandbox.get("networkAccess", False)) is bool)


class Owner(Protocol):
    """One shared gate with revocation. None from current means any loss of custody or proof."""
    lock: Any

    def current(self, process: object | None) -> Evidence | None: ...
    def admission(self) -> Admission: ...
    def reserve(self, identity: str) -> bool: ...


@dataclass(frozen=True, repr=False)
class Outcome:
    candidate: Answer | Decline | Summary | None
    usage: int | None
    uncertain: bool


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _FinalReceipt:
    raw: bytes
    thread: str
    turn: str
    pipes: tuple[tuple[int, int], ...]


class Prepared:
    """Preflight before launch. The caller binds a fresh process before exchange."""

    def __init__(self, history: SubthreadHistory, owner: Owner, *,
                 work_deadline: float = math.inf, grant_expires: float = math.inf) -> None:
        self.history, self.owner = history, owner
        self.work_deadline, self.grant_expires = work_deadline, grant_expires
        self.deadline = monotonic() + 300
        self._transfer = Lock()
        self.process = None
        self._streams = ()
        self._receipt: _FinalReceipt | None = None
        with self._gate():
            evidence = owner.current(None)
            require(type(evidence) is Evidence)
            evidence.check()
            self.evidence = evidence
            self.deadline = min(self.deadline, evidence.deadline)
            self.grant = owner.admission()
            require(self.grant.attempt == evidence.attempt)
            self.attempt = SubthreadAttempt(history, owner.admission)
            self.prompt = self.attempt.render()
            self.dialog = Conversation(evidence, self._reserve, self.prompt)
            self._reserve(self.grant.attempt)
            require(len(encode(self._turn("x" * 128))) + 1 <= FRAME)
            self._verify()

    def _turn(self, thread: str) -> dict:
        return turn_request(thread, self.prompt, self.evidence.effort, self.grant.phase == "summary")

    @contextmanager
    def _gate(self):
        require(self.owner.lock.acquire(timeout=max(0, min(1, self.deadline - monotonic()))))
        try:
            require(monotonic() < self.deadline)
            yield
        finally:
            self.owner.lock.release()

    def _reserve(self, key: str) -> None:
        require(self.owner.reserve(key) is True)

    def _live(self) -> None:
        self._validate(self.owner)

    def _validate(self, owner: Owner) -> None:
        """Validate transport even when the writer has retired its own sender."""
        current = owner.current(self.process)
        require(type(current) is Evidence)
        current.check()
        if self._streams:
            require(all(getattr(self.process, name) is stream for name, stream in
                        zip(("stdin", "stdout", "stderr"), self._streams, strict=True)))
        grant = owner.admission()
        require(current == self.evidence and type(grant) is Admission and type(grant.remaining) is int
                and grant == self.grant and monotonic() < self.deadline)

    def _verify(self, *extra: object) -> None:
        self._live()
        self.history.verify((self.grant.question, [r.text for r in self.grant.replies], self.prompt, extra))
        self._live()

    def exchange(self, process: Any) -> Outcome:
        """Take exclusive unused Popen streams. Always hand process settlement back to the caller."""
        outcome, _ = self._exchange(process)
        return outcome

    def _consume(self, receipt: _FinalReceipt) -> bytes:
        """Called by the prebound owner. Release the gate before entering the writer."""
        with self._gate():
            self._live()
            require(receipt is not None and receipt is self._receipt)
            self._receipt = None
            return receipt.raw

    def _exchange(self, process: Any, *, expected_prompt: bytes | None = None
                  ) -> tuple[Outcome, _FinalReceipt | None]:
        streams = ()
        attempted = False
        try:
            # Only the first caller can take custody. Arm its cleanup before
            # the owner gate can refuse admission, and never wait with both locks.
            with self._transfer:
                if self.process is not None or process is None:
                    return Outcome(None, None, False), None
                streams = tuple(getattr(process, name, None) for name in ("stdin", "stdout", "stderr"))
                self.process = process
            with self._gate():
                if expected_prompt is not None:
                    require(self.prompt == expected_prompt)
                    self._streams = streams
                    info = [os.fstat(stream.fileno()) for stream in streams]
                    pipes = tuple((entry.st_dev, entry.st_ino) for entry in info)
                    require(len(set(pipes)) == 3 and all(stat.S_ISFIFO(entry.st_mode) for entry in info))
                self._verify()
                io = _Pipes(self, *streams)
            io.request(initialize())
            io.send({"method": "initialized"})
            io.request(start())
            io.request(dict(method="hooks/list", id="hooks", params=dict(threadId=self.dialog.thread)))
            attempted = True
            io.request(self._turn(self.dialog.thread))
            while not self.dialog.done:
                frame = io.receive()
                if frame.get("method") != "item/tool/call":
                    io.notify(frame, None)
                    continue
                with self._gate():
                    self._live()
                    cursor = self.dialog.tool(frame)
                with io.release():
                    page = self.attempt._read_page(cursor)
                    self._verify(page)
                    self.dialog.more = not decode(page)["end"]
                io.send(dict(id=frame["id"], result=dict(
                    success=True, contentItems=[dict(type="inputText", text=page.decode())])))
                # send processes notifications between fragments. Only the
                # complete line makes this RPC and call eligible for closure.
                with self._gate():
                    self._live()
                    self.dialog.pending = None
            with self._gate():
                self._live()
                streams[0].close()
            while (frame := io.receive(draining=True)) is not None:
                io.notify(frame, None)
            for stream in streams:
                stream.close()
            streams = ()
            with self._gate():
                self._live()
                raw = self.dialog.final["text"]
                received = raw.encode("utf-8")
                data = decode(received)
                value = candidate(data, self.grant, self.history.scope.lead)
                self._verify(raw, data, encode(data))
                io._check_deadlines()
                if expected_prompt is not None:
                    self._receipt = _FinalReceipt(received, self.dialog.thread, self.dialog.turn, pipes)
                return Outcome(value, self.dialog.usage, False), self._receipt
        except Exception:
            # Never propagate transport, parser, evidence or peer diagnostics.
            pass
        finally:
            for stream in streams:
                try:
                    stream.close()
                except Exception:
                    pass
        return Outcome(None, self.dialog.usage, attempted), None


class _Pipes:
    """One synchronous POSIX pump. Never wait for readiness while holding the gate."""

    def __init__(self, prepared: Prepared, stdin, stdout, stderr):
        self.prepared = prepared
        self.dialog = prepared.dialog
        self.writer, self.out, self.err = (s.fileno() for s in (stdin, stdout, stderr))
        require(len({self.writer, self.out, self.err}) == 3)
        for fd in (self.writer, self.out, self.err):
            require(stat.S_ISFIFO(os.fstat(fd).st_mode))
            os.set_blocking(fd, False)
        self.readers = {self.out, self.err}
        self.buffer = bytearray()
        self.frames = self.total = self.diagnostics = 0
        self.idle = monotonic() + 10

    def _charge(self, size: int) -> None:
        self.total += size
        require(self.total <= WIRE)

    def _check_deadlines(self) -> float:
        """Only clock reads here. Owner and admission checks may take time."""
        require(time() < self.prepared.work_deadline)
        now = monotonic()
        require(now < min(self.idle, self.prepared.deadline, self.prepared.grant_expires))
        return now

    def _renew(self) -> None:
        # A buffered line or a completed write cannot revive expired idle.
        self.idle = self._check_deadlines() + 10

    def _wait(self, writing: bool = False) -> bool:
        with self.prepared._gate():
            self.prepared._live()
        self._check_deadlines()
        poll = select.poll()
        for fd in self.readers:
            poll.register(fd, select.POLLIN)
        if writing:
            poll.register(self.writer, select.POLLOUT)
        ready = dict(poll.poll(50))
        self._check_deadlines()
        with self.prepared._gate():
            self.prepared._live()
            for fd in self.readers.intersection(ready):
                self.prepared._live()
                self._check_deadlines()
                chunk = os.read(fd, 65536)
                if not chunk:
                    self.readers.remove(fd)
                    require(fd != self.out or self.dialog.done)
                    continue
                self._charge(len(chunk))
                if fd == self.err:
                    self.diagnostics += len(chunk)
                    require(self.diagnostics <= 262144)
                else:
                    self.buffer.extend(chunk)
                    require(len(self.buffer) <= FRAME + 65536)
            return self.writer in ready

    def _line(self) -> dict | None:
        end = self.buffer.find(b"\n")
        if end < 0:
            require(len(self.buffer) < FRAME)
            return None
        self.frames += 1
        require(self.frames <= 4096 and end < FRAME)
        raw = bytes(self.buffer[:end])
        del self.buffer[:end + 1]
        self._renew()
        return decode(raw)

    def notify(self, frame: dict, request: str | None) -> None:
        with self.prepared._gate():
            self.prepared._live()
            self.dialog.notify(frame, request)

    def receive(self, draining: bool = False) -> dict | None:
        while True:
            with self.prepared._gate():
                self.prepared._live()
                if (frame := self._line()) is not None:
                    return frame
                if not self.readers:
                    require(draining and not self.buffer)
                    self._check_deadlines()
                    return None
            self._wait()

    @contextmanager
    def release(self, *extra: object, writing: bool = False):
        """Classify queued events before a page read or a single write fragment."""
        poll = select.poll()
        poll.register(self.out, select.POLLIN)
        while True:
            with self.prepared._gate():
                self.prepared._live()
                while (event := self._line()) is not None:
                    self.prepared._live()
                    self.dialog.notify(event, None)
                    require(not self.dialog.final)
            if self.buffer:
                self._wait()
                continue
            if writing and (not self._wait(writing=True) or self.buffer):
                continue
            with self.prepared._gate():
                self.prepared._verify(*extra)
                if not writing:
                    self.prepared.attempt._check_page()
                # No more callbacks between the clear poll and the read or write.
                if not poll.poll(0):
                    self._check_deadlines()
                    yield
                    return
            # Input arrived during verification. Never wait inside the gate.
            self._wait()

    def send(self, frame: dict) -> None:
        data = encode(frame) + b"\n"
        require(len(data) <= FRAME)
        self._charge(len(data))
        view = memoryview(data)
        while view:
            with self.release(frame, data, writing=True):
                try:
                    written = os.write(self.writer, view)
                except BlockingIOError:
                    continue
                require(written > 0)
                view = view[written:]
                self._renew()

    def request(self, frame: dict) -> None:
        self.send(frame)
        if frame["method"] == "turn/start":
            with self.prepared._gate():
                self.prepared._live()
                self.dialog.submitted = True
        while True:
            reply = self.receive()
            if "id" in reply:
                with self.prepared._gate():
                    self.prepared._live()
                    self.dialog.acknowledge(reply, frame["id"])
                return
            self.notify(reply, frame["id"])
