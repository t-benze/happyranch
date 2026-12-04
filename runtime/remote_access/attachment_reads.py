"""Attachment-only collection/delivery ownership (THR-413 P1R).

The registry owns closing this exchange. Its close callback first shuts down
the sockets, then waits for the active reader/writer to drop every body view,
and only then releases the process-wide slot. No callback runs under a registry
lock. Ordinary HTTP, SSE and WebSocket transports do not use this module.
"""
from __future__ import annotations

import select
import socket
import threading
import time
from contextvars import ContextVar
from typing import TYPE_CHECKING, Callable

from runtime.remote_access.streams import StreamClosed

if TYPE_CHECKING:
    from http.server import BaseHTTPRequestHandler
    from runtime.remote_access.forwarding import HttpAttachmentHandle
    from runtime.remote_access.models import NormalizedTarget
    from runtime.remote_access.streams import StreamRegistry

BODY_LIMIT = 10_485_760
READ_SIZE = 65_536
SLOT_WAIT_SECONDS = 10
WRITE_IDLE_SECONDS = 10
_POLL_SECONDS = 0.1
_slots = threading.BoundedSemaphore(4)
client_socket: ContextVar[socket.socket | None] = ContextVar("attachment_client_socket", default=None)


class AttachmentTooLarge(Exception):
    """The fixed attachment response bound was exceeded."""


class AttachmentReadsBusy(Exception):
    """All process-wide slots remained occupied for the bounded wait."""


def guards_attachment(target: NormalizedTarget, stream_type: str) -> bool:
    """Match only normalized ordinary GET byte routes; grant no admission."""
    if stream_type != "http" or target.method != "GET":
        return False
    parts = target.path.split("/")
    if len(parts) < 7 or parts[:4] != ["", "api", "v1", "orgs"] or not parts[4]:
        return False
    if parts[5] == "artifacts":
        return all(parts[6:])
    return (len(parts) == 9 and parts[5] == "threads" and bool(parts[6])
            and parts[7] == "attachments" and bool(parts[8]))


def disconnected(connection: socket.socket | None) -> bool:
    if connection is None:
        return False
    try:
        if hasattr(select, "POLLRDHUP"):
            poll = select.poll()
            flags = select.POLLRDHUP | select.POLLHUP | select.POLLERR
            poll.register(connection, flags)
            if any(event & flags for _, event in poll.poll(0)):
                return True
        elif hasattr(select, "kqueue"):
            # macOS EV_EOF also detects FIN behind queued/pipelined bytes.
            with select.kqueue() as queue:
                event = select.kevent(connection.fileno(), filter=select.KQ_FILTER_READ,
                                     flags=select.KQ_EV_ADD | select.KQ_EV_ENABLE)
                if any(item.flags & select.KQ_EV_EOF for item in queue.control([event], 1, 0)):
                    return True
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except (OSError, ValueError):
        return True


class AttachmentSlot:
    """A one-shot lease, acquired before any upstream body can be collected."""

    def __init__(self, registry: StreamRegistry, stream_id: str) -> None:
        self._released = False
        self._lock = threading.Lock()
        deadline = time.monotonic() + SLOT_WAIT_SECONDS
        while True:
            if registry.sealed or disconnected(client_socket.get()):
                raise StreamClosed(stream_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AttachmentReadsBusy
            if _slots.acquire(timeout=min(_POLL_SECONDS, remaining)):
                return

    def release(self) -> None:
        with self._lock:
            if not self._released:
                self._released = True
                _slots.release()


class AttachmentExchange:
    """A registry-owned response whose body survives only until delivery/drop."""

    guarded_attachment = True

    def __init__(self, upstream: HttpAttachmentHandle, slot: AttachmentSlot) -> None:
        self.stream_id = upstream.stream_id
        self._upstream = upstream
        self._slot = slot
        self._client = client_socket.get()
        self._cancelled = threading.Event()
        self._active = threading.Lock()
        self._close_lock = threading.Lock()
        self._body = b""
        self._delivering = False

    @property
    def status(self) -> int:
        return self._upstream.status

    @property
    def headers(self) -> tuple:
        return self._upstream.headers

    @property
    def closed(self) -> bool:
        return self._cancelled.is_set()

    def receive(self) -> bytes | None:
        raise StreamClosed(self.stream_id)  # never enter the generic/SSE pump

    def watch_client(self, close: Callable[[], None]) -> None:
        if self._client is None:
            return

        def watch() -> None:
            while not self._cancelled.wait(_POLL_SECONDS):
                if disconnected(self._client):
                    close()  # registry membership+seal precedes physical close
                    return

        threading.Thread(target=watch, name="attachment-disconnect", daemon=True).start()

    def _check_open(self) -> None:
        if self.closed:
            raise StreamClosed(self.stream_id)

    def collect_response(self) -> None:
        with self._active:
            body = bytearray()
            try:
                self._check_open()
                self._upstream.validate_attachment()
                while True:
                    self._check_open()
                    fragment = self._upstream.receive_bytes(min(READ_SIZE, BODY_LIMIT + 1 - len(body)))
                    self._check_open()
                    if not fragment:
                        break
                    body.extend(fragment)  # coalesce tiny fragments, never a per-line list
                    if len(body) > BODY_LIMIT:
                        raise AttachmentTooLarge
                self._body = body  # keep the coalesced allocation; no full join copy
                body = None
            except Exception:
                if self.closed:
                    raise StreamClosed(self.stream_id) from None
                raise
            finally:
                if body is not None:
                    body.clear()

    def serve_response(self, handler: BaseHTTPRequestHandler) -> None:
        with self._active:
            view = None
            try:
                self._delivering = True
                self._check_open()
                handler.connection.setblocking(False)
                deadline = time.monotonic() + WRITE_IDLE_SECONDS

                def write(payload: bytes | memoryview) -> None:
                    nonlocal deadline
                    offset = 0
                    while offset < len(payload):
                        self._check_open()
                        if time.monotonic() >= deadline:
                            raise TimeoutError("attachment write stalled")
                        _, writable, _ = select.select([], [handler.connection], [], _POLL_SECONDS)
                        if not writable:
                            continue
                        try:
                            sent = handler.connection.send(payload[offset:offset + READ_SIZE])
                        except BlockingIOError:
                            continue
                        if not sent:
                            raise ConnectionError("attachment client closed")
                        offset += sent
                        deadline = time.monotonic() + WRITE_IDLE_SECONDS

                def flush_headers() -> None:
                    # Use the standard handler's exact header serialization, one
                    # field at a time. Avoid another header-sized join/copy and
                    # apply the same progress deadline to headers and body.
                    for line in handler._headers_buffer:
                        write(line)
                    handler._headers_buffer.clear()

                handler.send_response(self.status)
                flush_headers()
                for header in self.headers:
                    if header.name not in {"content-length", "transfer-encoding"}:
                        handler.send_header(header.name, header.value)
                        flush_headers()
                handler.send_header("Content-Length", str(len(self._body)))
                handler.send_header("Connection", "close")
                flush_headers()
                write(b"\r\n")
                view = memoryview(self._body)
                write(view)
            finally:
                if view is not None:
                    view.release()
                self._body = b""
                self._delivering = False
                handler.close_connection = True

    def close(self) -> None:
        with self._close_lock:
            if self.closed:
                return
            self._cancelled.set()
            # shutdown does not wait for BufferedReader's lock. close() alone
            # can deadlock behind a blocked read; interrupt before taking _active.
            self._upstream.interrupt()
            if self._delivering and self._client is not None:
                try:
                    self._client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            with self._active:
                try:
                    self._upstream.close()
                finally:
                    self._body = b""
                    self._slot.release()
