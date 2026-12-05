"""Upload-only ingress and exchange custody (THR-413 P4 B3).

No body is consumed while parsing headers. The gateway admits authority and a
process-wide lease first. Chunk forwarding counts decoded bytes, with bounded
reads and a concurrent response reader so an upstream refusal can win ingress.
"""
from __future__ import annotations

import base64
import http.client
import json
import re
import select
import socket
import threading
import time
from typing import TYPE_CHECKING, Iterator

from runtime.remote_access.models import ForwardedResponse, Header
from runtime.remote_access.streams import StreamClosed

if TYPE_CHECKING:
    from http.server import BaseHTTPRequestHandler

CHUNK_LIMIT = 2_097_152
CONTROL_LIMIT = 65_536
IDLE_SECONDS = 120
READ_SIZE = 65_536
PROOF_HEADER = "x-happyranch-file-proof"
_BASE = r"/api/v1/orgs/[^/]+/thread-file-operations/[^/]+"
_CHUNK = re.compile(_BASE + r"/(?:check|store)/[^/]+\Z")
_CONTROL = re.compile(_BASE + r"/(?:checked|finalize|status|cancel)\Z")
_BEGIN = re.compile(_BASE + r"\Z")
_SEND_STATUS = re.compile(r"/api/v1/orgs/[^/]+/thread-message-operations/[^/]+/status\Z")
_CAPABILITY = re.compile(r"/api/v1/orgs/[^/]+/thread-file-capabilities\Z")
_body_slots = threading.BoundedSemaphore(2)
_control_slots = threading.BoundedSemaphore(32)


def upload_route(method: str, path: str) -> str | None:
    """Exact raw templates only; normalization/allow-list still grant access."""
    if method == "PUT" and _CHUNK.fullmatch(path):
        return "chunk"
    if (method == "PUT" and _BEGIN.fullmatch(path)) or (method == "POST" and _CONTROL.fullmatch(path)):
        return "control"
    if method == "POST" and _SEND_STATUS.fullmatch(path):
        return "control"
    if method == "GET" and _CAPABILITY.fullmatch(path):
        return "capability"
    return None


class UploadRefused(Exception):
    def __init__(self, status: int, code: str) -> None:
        self.status = status
        self.code = code
        super().__init__(code)


def refusal(status: int, code: str) -> ForwardedResponse:
    headers = (Header("Content-Type", "application/json"), Header("Cache-Control", "no-store"))
    if status == 429:
        headers += (Header("Retry-After", "1"),)
    return ForwardedResponse(status, headers, json.dumps({"detail": {
        "code": code, "max_bytes": 1_000_000_000 if code == "attachment_too_large" else None,
        "retryable": status == 429}}, separators=(",", ":")).encode())


def founder_proof(headers: tuple[Header, ...]) -> None:
    """Remote devices can use founder operations only, never agent proofs."""
    values = [h.value for h in headers if h.name == PROOF_HEADER]
    try:
        if len(values) != 1 or len(values[0]) > 5462 or not re.fullmatch(r"[A-Za-z0-9_-]+", values[0]):
            raise ValueError
        raw = base64.b64decode(values[0] + "=" * (-len(values[0]) % 4), altchars=b"-_", validate=True)
        if len(raw) > 4096:
            raise ValueError

        def closed(pairs: list) -> dict:
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError
                result[key] = value
            return result

        value = json.loads(raw.decode("utf-8"), object_pairs_hook=closed)
        if (type(value) is not dict or set(value) != {"version", "proof"}
                or type(value["version"]) is not int or value["version"] != 1):
            raise ValueError
        if value["proof"] != {"kind": "founder"}:
            raise UploadRefused(403, "operation_owner_mismatch")
    except (ValueError, UnicodeError, RecursionError):
        raise UploadRefused(401, "proof_invalid") from None


class UploadSlot:
    def __init__(self, *, chunk: bool) -> None:
        self._slots = _body_slots if chunk else _control_slots
        self._lock = threading.Lock()
        self._released = False
        if not self._slots.acquire(blocking=False):
            raise UploadRefused(429, "upload_busy")

    def release(self) -> None:
        with self._lock:
            if not self._released:
                self._released = True
                self._slots.release()


class UploadBody:
    """Deferred handler body; strict HTTP framing decoded at a counted bound."""

    def __init__(self, handler: BaseHTTPRequestHandler, kind: str) -> None:
        self.handler = handler
        self.kind = kind
        self.limit = CHUNK_LIMIT if kind == "chunk" else CONTROL_LIMIT
        self.count = 0
        self._deadline = time.monotonic() + IDLE_SECONDS

    def framing(self) -> tuple[int | None, bool]:
        headers = self.handler.headers
        if sum(len(k) + len(v) + 4 for k, v in headers.items()) > 16_384:
            raise UploadRefused(400, "invalid_request")
        lengths = headers.get_all("Content-Length", [])
        encodings = headers.get_all("Transfer-Encoding", [])
        if len(lengths) > 1 or len(encodings) > 1 or (lengths and encodings):
            raise UploadRefused(400, "invalid_request")
        if headers.get("Content-Encoding", "identity").lower() != "identity":
            raise UploadRefused(400, "invalid_request")
        if encodings and encodings[0].lower().strip() != "chunked":
            raise UploadRefused(400, "invalid_request")
        length = None
        if lengths:
            text = lengths[0].strip()
            if not re.fullmatch(r"[0-9]+", text):
                raise UploadRefused(400, "invalid_request")
            text = text.lstrip("0") or "0"
            if len(text) > 7 or int(text) > self.limit:
                raise UploadRefused(413 if self.kind == "chunk" else 400,
                                    "attachment_too_large" if self.kind == "chunk" else "invalid_request")
            length = int(text)
        if self.kind == "capability":
            if encodings or length not in (None, 0):
                raise UploadRefused(400, "invalid_request")
            length = 0
        elif length is None and not encodings:
            # HTTP request bodies require explicit framing; EOF is not a
            # request delimiter. Never reinterpret truncation as empty success.
            raise UploadRefused(400, "invalid_request")
        return length, bool(encodings)

    def _read(self, size: int, stopped: threading.Event) -> bytes:
        while True:
            if stopped.is_set():
                return b""
            if time.monotonic() >= self._deadline:
                raise UploadRefused(400, "invalid_request")
            try:
                data = self.handler.rfile.read1(size)
            except BlockingIOError:
                data = None
            if data:
                return data
            try:
                if self.handler.connection.recv(1, socket.MSG_PEEK) == b"":
                    raise UploadRefused(400, "invalid_request")
            except BlockingIOError:
                pass
            select.select([self.handler.connection], [], [], 0.1)

    def _exact(self, size: int, stopped: threading.Event) -> bytes:
        value = bytearray()
        while len(value) < size and not stopped.is_set():
            value.extend(self._read(size - len(value), stopped))
        return bytes(value)

    def _line(self, stopped: threading.Event, budget: int) -> bytes:
        line = bytearray()
        while len(line) < budget and not stopped.is_set():
            line.extend(self._read(1, stopped))
            if line.endswith(b"\r\n"):
                return bytes(line[:-2])
        if stopped.is_set():
            return b""
        raise UploadRefused(400, "invalid_request")

    def chunks(self, stopped: threading.Event) -> Iterator[bytes]:
        length, chunked = self.framing()
        self.handler.close_connection = True
        self.handler.connection.setblocking(False)
        remaining = length
        try:
            while not stopped.is_set():
                if chunked:
                    line = self._line(stopped, 8192)
                    if stopped.is_set():
                        return
                    # No extensions or trailers are needed by this protocol.
                    if not re.fullmatch(rb"[0-9a-fA-F]{1,16}", line):
                        raise UploadRefused(400, "invalid_request")
                    remaining = int(line, 16)
                    if not remaining:
                        if self._exact(2, stopped) != b"\r\n" and not stopped.is_set():
                            raise UploadRefused(400, "invalid_request")
                        return
                elif remaining == 0:
                    return
                while remaining and not stopped.is_set():
                    data = self._read(min(READ_SIZE, remaining, self.limit + 1 - self.count), stopped)
                    if stopped.is_set():
                        return
                    self.count += len(data)
                    if self.count > self.limit:
                        raise UploadRefused(413 if self.kind == "chunk" else 400,
                                            "attachment_too_large" if self.kind == "chunk" else "invalid_request")
                    self._deadline = time.monotonic() + IDLE_SECONDS
                    remaining -= len(data)
                    yield data
                if not chunked:
                    return
                if self._exact(2, stopped) != b"\r\n" and not stopped.is_set():
                    raise UploadRefused(400, "invalid_request")
        finally:
            self.handler.connection.setblocking(True)


class UploadExchange:
    """Registry-owned chunk relay; close joins all reads before lease return."""

    def __init__(self, stream_id: str, connection: http.client.HTTPConnection,
                 source: UploadBody, slot: UploadSlot, bearer: str) -> None:
        self.stream_id = stream_id
        self.connection = connection
        self.transport = connection.sock
        self.source = source
        self.slot = slot
        self.bearer = bearer
        self._closed = threading.Event()
        self._ready = threading.Event()
        self._active = threading.Lock()
        self._close_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._watcher: threading.Thread | None = None
        self._done = threading.Event()
        self._timed_out = False
        self._response: ForwardedResponse | None = None
        self._failure: BaseException | None = None

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def receive(self) -> bytes | None:
        raise StreamClosed(self.stream_id)

    def _response_reader(self) -> None:
        try:
            # HTTPConnection.getresponse() closes/detaches its socket on an
            # early Connection: close response, racing the still-active sender.
            # Parse on the captured transport; this exchange owns its lifetime.
            response = self.connection.response_class(self.transport, method=self.source.handler.command)
            try:
                response.begin()
                body = bytearray()
                while fragment := response.read1(min(READ_SIZE, CONTROL_LIMIT + 1 - len(body))):
                    body.extend(fragment)
                    self.source._deadline = time.monotonic() + IDLE_SECONDS
                    if len(body) > CONTROL_LIMIT:
                        raise http.client.HTTPException("upload response too large")
                if response.length not in (None, 0):
                    raise http.client.HTTPException("short upload response")
                self._response = ForwardedResponse(response.status, tuple(Header(k, v) for k, v in response.getheaders()), bytes(body))
            finally:
                response.close()
        except BaseException as exc:
            self._failure = exc
        finally:
            self._ready.set()
            # An early daemon refusal must interrupt a blocked upstream write.
            try:
                self.transport.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _watch_inactivity(self) -> None:
        while not self._done.wait(0.1):
            if time.monotonic() >= self.source._deadline:
                self._timed_out = True
                self._ready.set()
                try:
                    self.transport.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return

    def relay(self) -> ForwardedResponse:
        from runtime.remote_access.forwarding import assert_no_credential_leak

        with self._active:
            if self.closed:
                raise StreamClosed(self.stream_id)
            self._reader = threading.Thread(target=self._response_reader, name="upload-response", daemon=True)
            self._watcher = threading.Thread(target=self._watch_inactivity, name="upload-inactivity", daemon=True)
            self._reader.start()
            self._watcher.start()
            try:
                tail = b""
                control = bytearray()
                for data in self.source.chunks(self._ready):
                    if self.closed:
                        raise StreamClosed(self.stream_id)
                    if self.source.kind != "chunk":
                        control.extend(data)
                        continue
                    # Preserve the outbound credential fence across read splits.
                    assert_no_credential_leak("", "", None, (), tail + data, self.bearer)
                    tail = (tail + data)[-max(len(self.bearer), 32):]
                    if self._ready.is_set():
                        break
                    self.connection.send(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                    self.source._deadline = time.monotonic() + IDLE_SECONDS
                if not self._ready.is_set() and not self.closed:
                    if control:
                        assert_no_credential_leak("", "", None, (), control, self.bearer)
                        self.connection.send(f"{len(control):x}\r\n".encode() + control + b"\r\n")
                    if self.source.kind != "capability":
                        self.connection.send(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                # The reader owns the early refusal, including its exact body.
                pass
            self._reader.join()
            self._done.set()
            self._watcher.join()
            if self.closed:
                raise StreamClosed(self.stream_id)
            if self._timed_out:
                raise UploadRefused(400, "invalid_request")
            if self._failure is not None:
                raise self._failure
            if self._response is None:
                raise http.client.HTTPException("upload response missing")
            return self._response

    def close(self) -> None:
        with self._close_lock:
            if self.closed:
                return
            self._closed.set()
            self._ready.set()
            self._done.set()
            try:
                self.transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            with self._active:
                if self._reader is not None:
                    self._reader.join()
                if self._watcher is not None:
                    self._watcher.join()
                self.connection.close()
                self._response = None
                self._failure = None
                self.bearer = ""
                self.slot.release()
