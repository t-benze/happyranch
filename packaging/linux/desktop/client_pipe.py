"""HRP1 inherited-pipe transport. No address, listener, or target dial API."""
from __future__ import annotations

import os
import queue
import re
import select
import socket
import struct
import threading
import time
from typing import Callable


MAGIC = b"HRP1"
LAUNCH, READY, STATE, OPEN, DATA, CREDIT, CLOSE = range(1, 8)
WINDOW, CHUNK, STREAMS = 65536, 16384, 32
HEADER = struct.Struct("!4sB3xII")


class PipeMux:
    """Exactly one reader and serialized writer for an entire helper lifetime."""

    def __init__(self, process: object, state: Callable[[bytes, str], None], failed: Callable[[], None], expected_node: str | None = None) -> None:
        self.process, self.state, self.failed = process, state, failed
        self.expected_node = expected_node
        self.condition = threading.Condition(threading.RLock())
        self.streams: dict[int, LogicalStream] = {}
        self.last = 0
        self.open_lock = threading.Lock()
        self.node: str | None = None
        self.snapshot = False
        self.error: str | None = None
        self.outgoing: queue.Queue = queue.Queue(256)
        os.set_blocking(process.stdin.fileno(), False)
        os.set_blocking(process.stdout.fileno(), False)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.writer = threading.Thread(target=self._write, daemon=True)

    def start(self) -> None:
        self.writer.start()
        self.reader.start()

    def fail(self, category: str = "unavailable") -> None:
        with self.condition:
            if self.error is not None:
                return
            self.error = category
            for stream in self.streams.values():
                stream.closed = True
            self.condition.notify_all()
        self.failed()

    def send(self, kind: int, sid: int, payload: bytes, deadline: float | None = None, *, wait: bool = True) -> None:
        deadline = min(deadline or time.monotonic() + 10, time.monotonic() + 10)
        event = threading.Event()
        with self.condition:
            if self.error:
                raise OSError("helper unavailable")
            try:
                self.outgoing.put_nowait((HEADER.pack(MAGIC, kind, sid, len(payload)) + payload, deadline, event))
            except queue.Full:
                self.fail()
                raise OSError("helper backpressure") from None
        if wait:
            if not event.wait(max(0, deadline - time.monotonic())):
                self.fail()
                raise TimeoutError("helper deadline")
            with self.condition:
                if self.error:
                    raise OSError("helper unavailable")

    def _write(self) -> None:
        current_event = None
        try:
            while self.error is None:
                try:
                    data, deadline, event = self.outgoing.get(timeout=0.1)
                except queue.Empty:
                    continue
                current_event = event
                while data:
                    if self.error or time.monotonic() >= deadline:
                        raise OSError("helper deadline")
                    if select.select([], [self.process.stdin], [], 0.1)[1]:
                        try:
                            data = data[os.write(self.process.stdin.fileno(), data):]
                        except BlockingIOError:
                            continue
                event.set()
                current_event = None
        except (OSError, ValueError):
            self.fail()
        finally:
            if current_event is not None:
                current_event.set()
            while True:
                try:
                    self.outgoing.get_nowait()[2].set()
                except queue.Empty:
                    break

    def _exact(self, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            if self.error:
                raise OSError("helper closed")
            if select.select([self.process.stdout], [], [], 0.1)[0]:
                try:
                    part = os.read(self.process.stdout.fileno(), size - len(data))
                except BlockingIOError:
                    continue
                if not part:
                    raise OSError("helper EOF")
                data.extend(part)
        return bytes(data)

    def _read(self) -> None:
        try:
            while self.error is None:
                header = self._exact(16)
                magic, kind, sid, size = HEADER.unpack(header)
                limits = {READY: 260, STATE: WINDOW, OPEN: 4, DATA: CHUNK, CREDIT: 4, CLOSE: 4}
                if (magic != MAGIC or header[5:8] != b"\0\0\0" or kind not in limits
                        or size == 0 or size > limits[kind]
                        or kind in (OPEN, CREDIT, CLOSE) and size != 4
                        or (sid == 0) != (kind in (READY, STATE))):
                    raise ValueError()
                body = self._exact(size)
                with self.condition:
                    if kind == READY:
                        if self.node is not None or len(body) < 4:
                            raise ValueError()
                        code = struct.unpack("!i", body[:4])[0]
                        if code:
                            self.fail("identityMismatch" if code == -22 else "joinUnavailable")
                            return
                        if not re.fullmatch(rb"[!-~]{1,256}", body[4:]):
                            raise ValueError()
                        self.node = body[4:].decode("ascii")
                        if self.expected_node is not None and self.node != self.expected_node:
                            self.fail("identityMismatch")
                            return
                    elif kind == STATE:
                        if self.node is None:
                            raise ValueError()
                        self.state(body, self.node)
                        self.snapshot = True
                    else:
                        if self.node is None or sid % 2 != 1 or sid > self.last:
                            raise ValueError()
                        stream = self.streams.get(sid)
                        if stream is None or stream.closed:
                            continue  # crossed frames for an already retired ID
                        if kind == OPEN:
                            if stream.opened is not None:
                                raise ValueError()
                            stream.opened = struct.unpack("!i", body)[0] == 0
                            stream.closed = not stream.opened
                        elif kind == CLOSE:
                            stream.close_code = struct.unpack("!i", body)[0]
                            stream.closed = True  # queued bytes precede normal EOF
                        elif kind == DATA:
                            if stream.opened is not True or len(body) > stream.receive_credit:
                                raise ValueError()
                            stream.receive_credit -= len(body)
                            stream.buffer.extend(body)
                        else:
                            credit = struct.unpack("!I", body)[0]
                            if stream.opened is not True or not 0 < credit <= WINDOW - stream.send_credit:
                                raise ValueError()
                            stream.send_credit += credit
                    self.condition.notify_all()
        except (OSError, ValueError, UnicodeError):
            self.fail()

    def ready(self, deadline: float, snapshot: bool) -> str:
        with self.condition:
            while self.node is None or snapshot and not self.snapshot:
                if self.error:
                    raise OSError(self.error)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("helper deadline")
                self.condition.wait(remaining)
            if self.error:
                raise OSError(self.error)
            return self.node

    def allocate(self) -> LogicalStream:
        with self.condition:
            if self.error or self.node is None or len(self.streams) >= STREAMS or self.last >= 0x7ffffffd:
                raise OSError("helper unavailable")
            self.last += 2 if self.last else 1
            stream = LogicalStream(self, self.last)
            self.streams[self.last] = stream
            return stream


class LogicalStream:
    """Socket-like HTTP/SSE bytes with bounded receive and send credit."""

    def __init__(self, mux: PipeMux, sid: int) -> None:
        self.mux, self.sid = mux, sid
        self.buffer = bytearray()
        self.send_credit = self.receive_credit = WINDOW
        self.timeout: float | None = 10
        self.opened: bool | None = None
        self.started = False
        self.closed = False
        self.close_code = 0
        self.released = False
        self.send_lock = threading.Lock()

    def start(self, deadline: float) -> None:
        milliseconds = max(1, min(10000, int((deadline - time.monotonic()) * 1000)))
        with self.mux.condition:
            if self.closed:
                raise OSError("stream closed")
            self.started = True
            self.mux.send(OPEN, self.sid, struct.pack("!I", milliseconds), deadline, wait=False)

    def wait_open(self, deadline: float) -> None:
        with self.mux.condition:
            while self.opened is None and not self.closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("stream deadline")
                self.mux.condition.wait(remaining)
            if self.closed or not self.opened:
                raise OSError("peer unavailable")

    def settimeout(self, timeout: float | None) -> None:
        self.timeout = timeout

    def _deadline(self) -> float:
        return time.monotonic() + (self.timeout if self.timeout is not None else 3600)

    def recv(self, count: int) -> bytes:
        deadline = self._deadline()
        with self.mux.condition:
            while not self.buffer and not self.closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("stream deadline")
                self.mux.condition.wait(remaining)
            if not self.buffer and not self.released and (self.close_code or self.mux.error):
                raise OSError("remote stream failed")
            count = min(max(0, count), len(self.buffer))
            data = bytes(self.buffer[:count])
            del self.buffer[:count]
            self.receive_credit += count
            if count and not self.closed:
                self.mux.send(CREDIT, self.sid, struct.pack("!I", count), wait=False)
            return data

    def sendall(self, data: bytes) -> None:
        deadline = self._deadline()
        with self.send_lock:
            while data:
                with self.mux.condition:
                    while self.send_credit == 0 and not self.closed:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("stream backpressure")
                        self.mux.condition.wait(remaining)
                    if self.closed:
                        raise OSError("stream closed")
                    count = min(len(data), CHUNK, self.send_credit)
                    self.send_credit -= count
                self.mux.send(DATA, self.sid, data[:count], deadline)
                data = data[count:]

    def shutdown(self, _how: int = socket.SHUT_RDWR) -> None:
        self.close()

    def close(self) -> None:
        with self.mux.condition:
            if self.released:
                return
            self.closed = self.released = True
            self.buffer.clear()
            self.mux.streams.pop(self.sid, None)
            self.mux.condition.notify_all()
            try:
                if self.started:
                    self.mux.send(CLOSE, self.sid, struct.pack("!i", 0), wait=False)
            except OSError:
                pass

    def fileno(self) -> int:
        return -1  # logical streams never expose a connectable descriptor

    def __enter__(self) -> LogicalStream:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
