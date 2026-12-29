"""Loopback-only forwarding abstraction/harness (contract §6.1 step 8, §6.3).

The forwarder can target ONLY literal loopback 127.0.0.1: the target
constructor refuses every other host, and every forward/open re-verifies the
host. The daemon bearer is injected only on this final hop, and no outbound
request carrying credential-shaped material is ever transmitted.
"""
from __future__ import annotations

import errno
import http.client
import logging
import re
import socket
import threading

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from runtime.remote_access.thread_uploads import UploadBody, UploadExchange, UploadSlot

from runtime.remote_access.release_verifier import VerificationRefused
from runtime.remote_access.audit import scan_secret_shapes
from runtime.remote_access.models import (
    ForwardedResponse,
    Header,
    LoopbackViolation,
)
from runtime.remote_access.streams import StreamClosed, StreamHandle
from runtime.remote_access.attachment_reads import AttachmentTooLarge, BODY_LIMIT

LOOPBACK_HOST = "127.0.0.1"
ATTACHMENT_HEAD_LIMIT = 65_536


class _AttachmentHeadReader:
    """Bound bytes before http.client retains or parses response-head lines."""

    def __init__(self, raw) -> None:
        self.raw = raw
        self.remaining = ATTACHMENT_HEAD_LIMIT

    def readline(self, size: int = -1) -> bytes:
        # Read at most one byte beyond the inclusive budget to detect overflow.
        # BufferedReader may prefetch body bytes, but they stay in the same raw
        # reader and are neither counted here nor discarded when begin ends.
        limit = self.remaining + 1
        line = self.raw.readline(limit if size < 0 else min(size, limit))
        self.remaining -= len(line)
        if self.remaining < 0:
            raise http.client.HTTPException("attachment response head too large")
        return line

    def close(self) -> None:
        self.raw.close()


class _AttachmentResponse(http.client.HTTPResponse):
    """Use the ordinary parser behind one cumulative, header-phase budget."""

    def begin(self) -> None:
        if self.headers is not None:
            return
        reader = _AttachmentHeadReader(self.fp)
        self.fp = reader
        try:
            super().begin()
        finally:
            if self.fp is reader:
                self.fp = reader.raw

    def _read_status(self):
        while True:
            version, status, reason = super()._read_status()
            if not 100 <= status < 200 or status == 101:
                return version, status, reason
            # http.client normally skips only 100. Consume other interim heads
            # too, without resetting the shared counter or retaining them.
            http.client._read_headers(self.fp)


class OutboundLeakError(Exception):
    """Raised when an outbound request would carry credential-shaped material."""


@dataclass(frozen=True)
class LoopbackTarget:
    """The only network target the connector core may use: literal 127.0.0.1."""

    host: str
    port: int

    def __post_init__(self) -> None:
        if self.host != LOOPBACK_HOST:
            raise LoopbackViolation(f"forward target must be 127.0.0.1, got {self.host!r}")
        if not isinstance(self.port, int) or not (0 <= self.port <= 65535):
            raise ValueError(f"invalid loopback port {self.port!r}")


def assert_no_credential_leak(
    method: str,
    path: str,
    query: str | None,
    headers: tuple[Header, ...],
    body: bytes | None,
    bearer: str,
) -> None:
    """Refuse to transmit any outbound request containing the daemon bearer or
    bearer-shaped material outside the single injected Authorization header."""
    expected_auth = f"Bearer {bearer}"
    seen_injected_auth = False
    for header in headers:
        if header.name == "authorization":
            if header.value != expected_auth:
                raise OutboundLeakError("remote authorization header survived stripping")
            if seen_injected_auth:
                raise OutboundLeakError("duplicate authorization header on outbound request")
            seen_injected_auth = True
            continue
        if scan_secret_shapes(header.value, bearer=bearer):
            raise OutboundLeakError("credential-shaped header on outbound request")
    for text in (path, query or ""):
        if scan_secret_shapes(text, bearer=bearer):
            raise OutboundLeakError("credential-shaped material in outbound target")
    if body and scan_secret_shapes(body.decode("utf-8", errors="replace"), bearer=bearer):
        raise OutboundLeakError("credential-shaped material in outbound body")


class LoopbackForwarder(Protocol):
    target: LoopbackTarget

    def open_upload(
        self, method: str, path: str, query: str | None, headers: tuple[Header, ...],
        bearer: str, stream_id: str, source: UploadBody, slot: UploadSlot,
    ) -> UploadExchange: ...

    def forward_once(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
    ) -> ForwardedResponse: ...

    def open_stream(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
        stream_id: str,
        *, attachment: bool = False,
    ) -> StreamHandle: ...


class ForwardingHarness:
    """Record-only forwarding harness (no network) for unit gateway tests.

    It enforces the same no-bearer-leak invariant as the real forwarder.
    """

    def __init__(self, response: ForwardedResponse | None = None) -> None:
        self.target = LoopbackTarget(LOOPBACK_HOST, 0)
        self._response = response
        self.forwarded: list[dict] = []
        self.streams: list[str] = []

    def forward_once(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
    ) -> ForwardedResponse:
        assert_no_credential_leak(method, path, query, headers, body, bearer)
        self.forwarded.append({"method": method, "path": path, "query": query, "headers": headers})
        if self._response is not None:
            return self._response
        return ForwardedResponse(status=200, headers=(), body=b'{"ok": true}')

    def open_stream(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
        stream_id: str,
    ) -> StreamHandle:
        assert_no_credential_leak(method, path, query, headers, body, bearer)
        self.streams.append(stream_id)
        return _HarnessStreamHandle(stream_id)


class _HarnessStreamHandle:
    """A trivial in-memory stream handle for the record-only harness."""

    status = 200
    headers: tuple = ()

    def __init__(self, stream_id: str) -> None:
        self.stream_id = stream_id
        self._closed = False
        self._events: list[bytes] = [b"data: hello\n\n"]

    def receive(self) -> bytes | None:
        if self._closed:
            raise StreamClosed(self.stream_id)
        if not self._events:
            return None
        return self._events.pop(0)

    def close(self) -> None:
        self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed


class HttpStreamHandle:
    """A live loopback stream (HTTP/SSE/WebSocket) backed by http.client."""

    def __init__(self, stream_id: str, response: http.client.HTTPResponse, connection: http.client.HTTPConnection,
                 *, close_on_end: bool = True) -> None:
        self.stream_id = stream_id
        self._response = response
        self._connection = connection
        self._close_on_end = close_on_end
        self._closed = False

    @property
    def status(self) -> int:
        return self._response.status

    @property
    def headers(self) -> tuple:
        return tuple(Header(k, v) for k, v in self._response.getheaders())

    def receive(self) -> bytes | None:
        if self._closed:
            raise StreamClosed(self.stream_id)
        try:
            line = self._response.readline()
        except (OSError, http.client.HTTPException) as exc:
            if self._close_on_end:
                self.close()
            raise StreamClosed(self.stream_id) from exc
        if not line:
            if self._close_on_end:
                self.close()
            return None
        return line

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._response.close()
        finally:
            self._connection.close()

    @property
    def closed(self) -> bool:
        return self._closed


class ManagedSSE:
    """One attributed Unix request worker, from before dial through delivery."""

    managed_sse = True

    def __init__(self, stream_id: str, client: socket.socket) -> None:
        self.stream_id = stream_id
        self._client = client
        self.worker = threading.current_thread()
        self.registered = False
        self._lock = threading.Lock()
        self._transport: socket.socket | None = None
        self.opening: http.client.HTTPConnection | None = None
        self.reader: StreamHandle | None = None
        self.closed = False

    def attach(self, transport: socket.socket) -> None:
        # Publish before request/getresponse. A close-delimited response can
        # detach HTTPConnection.sock while its buffered file still owns it.
        with self._lock:
            if self.closed:
                raise StreamClosed(self.stream_id)
            self._transport = transport

    def receive(self) -> bytes | None:
        if self.closed or self.reader is None:
            raise StreamClosed(self.stream_id)
        return self.reader.receive()

    def close(self) -> None:
        # A rejected registration has no upstream and still owes the client
        # an ordinary denial. A registered worker may close both endpoints
        # itself, but only an independent caller can observe its exit.
        with self._lock:
            self.closed = True
            transport = self._transport
        on_worker = self.worker is threading.current_thread()
        if on_worker and not self.registered:
            return
        failure = None
        for peer in (self._client, transport):
            if peer is not None:
                try:
                    peer.shutdown(socket.SHUT_RDWR)
                except OSError as exc:
                    if peer.fileno() >= 0 and exc.errno != errno.ENOTCONN:
                        failure = exc  # still settle the other end and report incomplete
        if not on_worker:
            self.worker.join()
        if self.reader is not None:
            self.reader.close()
        elif self.opening is not None:
            self.opening.close()
        if failure is not None:
            raise failure


class HttpAttachmentHandle(HttpStreamHandle):
    """Strict bounded body reader, used only after guarded GET admission.

    The final hop requests Connection: close, allowing declared-length checks
    against actual EOF even for a lying short length. Keep the socket reference
    captured before getresponse (http.client detaches close-delimited sockets).
    No payload read uses readline or waits to fill a large read(n).
    """

    def __init__(self, stream_id: str, connection: http.client.HTTPConnection,
                 transport: socket.socket) -> None:
        self.stream_id = stream_id
        self._response = None
        self._connection = connection
        self._closed = False
        self._transport = transport
        self._input = None
        self._declared: int | None = None
        self._count = 0
        self._chunked = False
        self._chunk_left = 0
        self._chunk_end = False
        self._done = False

    def validate_attachment(self) -> None:
        # Headers are read only after registry admission, so revocation and
        # disconnect can interrupt a stalled header read as well as the body.
        self._response = self._connection.getresponse()
        self._input = self._response.fp
        if 100 <= self.status < 200 or self.status in {204, 205, 304}:
            self._done = True
            return  # representation length is not a body length
        lengths = [h.value.strip() for h in self.headers if h.name == "content-length"]
        encodings = [h.value.lower().strip() for h in self.headers if h.name == "transfer-encoding"]
        if lengths:
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
                raise http.client.HTTPException("invalid attachment length")
            # Avoid unbounded integer parsing of hostile header text.
            length = lengths[0].lstrip("0") or "0"
            if len(length) > 8 or int(length) > BODY_LIMIT:
                raise AttachmentTooLarge
            self._declared = int(length)
        if encodings:
            if encodings != ["chunked"] or lengths:
                raise http.client.HTTPException("ambiguous attachment framing")
            self._chunked = True

    def _read(self, size: int) -> bytes:
        if self._closed:
            raise StreamClosed(self.stream_id)
        return self._input.read1(size)

    def _exact(self, size: int) -> bytes:
        value = bytearray()
        while len(value) < size:
            fragment = self._read(size - len(value))
            if not fragment:
                raise http.client.IncompleteRead(bytes(value), size - len(value))
            value.extend(fragment)
        return bytes(value)

    def _framing_line(self, remaining: int = 65536) -> bytes:
        value = bytearray()
        while len(value) < remaining:
            value.extend(self._exact(1))
            if value[-1] == 10:
                if len(value) < 2 or value[-2] != 13:
                    break
                return bytes(value[:-2])
        raise http.client.HTTPException("invalid attachment chunk framing")

    def receive_bytes(self, size: int) -> bytes:
        if self._done:
            return b""
        if self._chunked:
            if not self._chunk_left:
                if self._chunk_end and self._exact(2) != b"\r\n":
                    raise http.client.HTTPException("invalid attachment chunk end")
                line = self._framing_line()
                digits = line.split(b";", 1)[0]
                if not re.fullmatch(rb"[0-9a-fA-F]{1,16}", digits):
                    raise http.client.HTTPException("invalid attachment chunk size")
                self._chunk_left = int(digits, 16)
                if not self._chunk_left:
                    remaining = 65536
                    while True:
                        trailer = self._framing_line(remaining)
                        remaining -= len(trailer) + 2
                        if not trailer:
                            if self._read(1):
                                raise http.client.HTTPException("extra attachment chunk framing")
                            self._done = True
                            return b""
                        if b":" not in trailer:
                            raise http.client.HTTPException("invalid attachment trailer")
            fragment = self._read(min(size, self._chunk_left))
            if not fragment:
                raise http.client.HTTPException("short attachment chunk")
            self._chunk_left -= len(fragment)
            self._chunk_end = self._chunk_left == 0
        else:
            fragment = self._read(size)
            if not fragment:
                if self._declared is not None and self._count != self._declared:
                    raise http.client.HTTPException("attachment length mismatch")
                self._done = True
        self._count += len(fragment)
        return fragment

    def interrupt(self) -> None:
        try:
            self._transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self.interrupt()
        self._closed = True
        try:
            if self._response is not None:
                self._response.close()
        finally:
            self._connection.close()


class SocketVerifier(Protocol):
    def resolve(self) -> int: ...
    def confirm(self, local_port: int, daemon_port: int) -> None: ...


class HttpLoopbackForwarder:
    """The real loopback forwarder: connects to 127.0.0.1 only, injects the
    daemon bearer on the final hop, and refuses credential-bearing outbound
    requests."""

    def __init__(self, target: LoopbackTarget, *, verifier: SocketVerifier | None = None) -> None:
        if target.host != LOOPBACK_HOST:
            raise LoopbackViolation("forwarder requires a literal 127.0.0.1 target")
        self.target = target
        self._verifier = verifier

    def _require_loopback_host(self, host: str) -> None:
        if host != LOOPBACK_HOST:
            raise AssertionError(f"non-loopback host refused: {host!r}")

    def _connect(self) -> http.client.HTTPConnection:
        self._require_loopback_host(self.target.host)
        if self._verifier is None:
            return http.client.HTTPConnection(LOOPBACK_HOST, self.target.port, timeout=10)
        conn = None
        try:
            port = self._verifier.resolve()
            conn = http.client.HTTPConnection(LOOPBACK_HOST, port, timeout=10)
            conn.connect()
            conn.auto_open = 0  # never transparently reconnect after confirmation
            if (conn.sock.getpeername() != (LOOPBACK_HOST, port)
                    or conn.sock.getsockname()[0] != LOOPBACK_HOST):
                raise LoopbackViolation("unexpected managed socket")
            self._verifier.confirm(conn.sock.getsockname()[1], port)
            return conn
        except VerificationRefused as exc:
            logging.getLogger(__name__).warning('release verification refused: %s', exc.reason)
            if conn is not None:
                conn.close()
            raise
        except BaseException:
            if conn is not None:
                conn.close()
            raise

    def forward_once(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
    ) -> ForwardedResponse:
        assert_no_credential_leak(method, path, query, headers, body, bearer)
        target = path if query is None else f"{path}?{query}"
        outbound = tuple(headers) + (Header("Authorization", f"Bearer {bearer}"),)
        conn = self._connect()
        try:
            conn.request(method, target, body=body, headers={h.name: h.value for h in outbound})
            response = conn.getresponse()
            payload = response.read()
            return ForwardedResponse(
                status=response.status,
                headers=tuple(Header(k, v) for k, v in response.getheaders()),
                body=payload,
            )
        finally:
            conn.close()

    def open_upload(
        self, method: str, path: str, query: str | None, headers: tuple[Header, ...],
        bearer: str, stream_id: str, source: UploadBody, slot: UploadSlot,
    ) -> UploadExchange:
        """Open only the bounded upload exchange; send headers before ingress."""
        from runtime.remote_access.thread_uploads import UploadExchange

        assert_no_credential_leak(method, path, query, headers, None, bearer)
        target = path if query is None else f"{path}?{query}"
        conn = self._connect()
        try:
            if conn.sock is None:
                if self._verifier is not None:
                    raise ConnectionError("confirmed connection lost")
                conn.connect()
            conn.auto_open = 0  # a refused exchange must never reconnect
            # The exchange watchdog applies byte inactivity across ingress,
            # writes and response, rather than getresponse's total wait.
            conn.sock.settimeout(None)
            conn.response_class = _AttachmentResponse
            conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
            for header in headers:
                if header.name not in {"content-length", "transfer-encoding", "expect"}:
                    conn.putheader(header.name, header.value)
            conn.putheader("Host", "127.0.0.1")
            conn.putheader("Authorization", f"Bearer {bearer}")
            if source.kind == "capability":
                conn.putheader("Content-Length", "0")
            else:
                conn.putheader("Transfer-Encoding", "chunked")
            conn.putheader("Connection", "close")
            conn.endheaders()
            return UploadExchange(stream_id, conn, source, slot, bearer)
        except BaseException:
            conn.close()
            raise

    def open_stream(
        self,
        method: str,
        path: str,
        query: str | None,
        headers: tuple[Header, ...],
        body: bytes | None,
        bearer: str,
        stream_id: str,
        *, attachment: bool = False, sse: ManagedSSE | None = None,
    ) -> StreamHandle:
        assert_no_credential_leak(method, path, query, headers, body, bearer)
        target = path if query is None else f"{path}?{query}"
        outbound = tuple(headers) + (Header("Authorization", f"Bearer {bearer}"),)
        if attachment:
            outbound += (Header("Connection", "close"),)
        conn = self._connect()
        try:
            if sse is not None:
                sse.opening = conn
                if conn.sock is None:
                    if self._verifier is not None:
                        raise ConnectionError("confirmed connection lost")
                    conn.connect()
                conn.auto_open = 0
                sse.attach(conn.sock)
            if attachment:
                conn.response_class = _AttachmentResponse
            conn.request(method, target, body=body, headers={h.name: h.value for h in outbound})
            if attachment:
                return HttpAttachmentHandle(stream_id, conn, conn.sock)
            response = conn.getresponse()
        except Exception:
            # The registered SSE owner closes even a partial open on the
            # acknowledgement barrier, retaining any physical close failure.
            if sse is None:
                conn.close()
            raise
        # Managed SSE closes on the registry's acknowledgement barrier even
        # on EOF, so a failing close cannot disappear inside the pump.
        return HttpStreamHandle(stream_id, response, conn, close_on_end=sse is None)
