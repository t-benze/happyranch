"""Native runtime HTTP over owned streams. No command bridge, persistence, or bearer export."""
from __future__ import annotations

import io
import re
import socket
import threading
import time
from typing import Callable
from urllib.parse import unquote, urlsplit


ATTACHMENT_PATH = r"/api/v1/orgs/[^/]+/threads/[^/]+/attachments/[^/]+"


def attachment_headers(method: str, target: str) -> frozenset[str]:
    """Additional headers on complete attachment routes only; never authority."""
    path = unquote(urlsplit(target).path)
    if ("%" in path or "\\" in path or "//" in path
            or any(p in (".", "..") for p in path.split("/"))):
        return frozenset()
    if method == "GET" and re.fullmatch(ATTACHMENT_PATH, path):
        return frozenset({"if-range", "x-happyranch-file-proof"})
    if (method == "GET" and re.fullmatch(r"/api/v1/orgs/[^/]+/thread-file-capabilities", path)
            or method == "PUT" and re.fullmatch(
                r"/api/v1/orgs/[^/]+/thread-file-operations/[^/]+/(check|store)/[0-9]+", path)):
        return frozenset({"x-happyranch-file-proof"})
    return frozenset()


class ClientError(Exception):
    """Only closed native categories may leave this transport."""


def close_socket(stream: socket.socket) -> None:
    try:
        stream.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    stream.close()


class Wire:
    """Fragment-safe bounded framing; one original deadline for native requests."""

    def __init__(self, stream: socket.socket, deadline: float) -> None:
        self.stream, self.deadline = stream, deadline
        self.buffer = bytearray()
        self.idle_timeout: float | None = None

    def receive(self) -> bytes:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ClientError("deadline")
        self.stream.settimeout(min(remaining, self.idle_timeout) if self.idle_timeout else remaining)
        return self.stream.recv(65536)

    def until(self, delimiter: bytes, limit: int) -> bytes:
        while True:
            end = self.buffer.find(delimiter)
            if end >= 0:
                end += len(delimiter)
                if end > limit:
                    break
                result = bytes(self.buffer[:end])
                del self.buffer[:end]
                return result
            if len(self.buffer) >= limit:
                break
            data = self.receive()
            if not data:
                break
            self.buffer.extend(data)
        raise ClientError("protocol")

    def exact(self, count: int) -> bytes:
        while len(self.buffer) < count:
            data = self.receive()
            if not data:
                raise ClientError("protocol")
            self.buffer.extend(data)
        result = bytes(self.buffer[:count])
        del self.buffer[:count]
        return result

    def send(self, data: bytes) -> None:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ClientError("deadline")
        self.stream.settimeout(remaining)
        self.stream.sendall(data)

    def head(self, *, repeated: bool = False, attachment: bool = False) -> tuple[str, dict[str, str]]:
        raw = self.until(b"\r\n\r\n", 32768)
        self.raw_head = raw
        try:
            lines = raw[:-4].decode("ascii").split("\r\n")
        except UnicodeError:
            raise ClientError("protocol") from None
        headers: dict[str, str] = {}
        if any(ord(c) < 32 or ord(c) == 127 for c in lines[0]):
            raise ClientError("protocol")
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            # The shipping connector adds close after retaining upstream close.
            # Permit only that identical combination on attachment GETs. Framing
            # and representation identity must never be silently overwritten.
            close = (attachment and name.lower() == "connection"
                     and headers.get("connection", "").lower() == value.strip().lower() == "close")
            unique = {"content-length", "transfer-encoding", "content-type", "connection", "upgrade"}
            if attachment:
                unique |= {"etag", "content-range", "content-encoding"}
            if (not sep or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name)
                    or any(ord(c) < 32 or ord(c) == 127 for c in value)
                    or name.lower() in headers and not close and (not repeated or name.lower() in unique)):
                raise ClientError("protocol")
            headers[name.lower()] = value.strip()
        if ("content-length" in headers and not re.fullmatch(r"[0-9]{1,12}", headers["content-length"])
                or "transfer-encoding" in headers and headers["transfer-encoding"].lower() != "chunked"
                or "content-length" in headers and "transfer-encoding" in headers):
            raise ClientError("protocol")
        return lines[0], headers

    def body(self, headers: dict[str, str], emit: Callable[[bytes], None], limit: int, *, raw_chunks: bool = True) -> None:
        """Stream exactly one framed body; never tunnel a following HTTP request."""
        if "transfer-encoding" in headers:
            total = 0
            while True:
                line = self.until(b"\r\n", 128)
                if not re.fullmatch(rb"[0-9a-fA-F]{1,8}\r\n", line):
                    raise ClientError("protocol")
                size = int(line, 16)
                total += size
                if total > limit:
                    raise ClientError("protocol")
                if raw_chunks:
                    emit(line)
                if size == 0:
                    if self.exact(2) != b"\r\n":  # no trailer authority/headers
                        raise ClientError("protocol")
                    if raw_chunks:
                        emit(b"\r\n")
                    return
                while size:
                    data = self.exact(min(size, 65536))
                    emit(data)
                    size -= len(data)
                if self.exact(2) != b"\r\n":
                    raise ClientError("protocol")
                if raw_chunks:
                    emit(b"\r\n")
        else:
            size = int(headers.get("content-length", "0"))
            if size > limit:
                raise ClientError("protocol")
            while size:
                data = self.exact(min(size, 65536))
                emit(data)
                size -= len(data)


def remote_headers(headers: dict[str, str], credential: str, *, upgrade: bool = False,
                   method: str = "", target: str = "") -> dict[str, str]:
    """Native authority/framing policy for the in-process transport."""
    connection = {item.strip().lower() for item in headers.get("connection", "").split(",")}
    stripped = {"authorization", "cookie", "proxy-authorization", "host", "connection",
                "keep-alive", "upgrade", "te", "trailer", "expect", "forwarded", "via", "x-real-ip"} | connection
    kept = {key: value for key, value in headers.items() if key not in stripped
            and not key.startswith(("x-happyranch-", "x-tailscale-", "tailscale-", "x-tailnet-", "x-forwarded-", "proxy-"))}
    extras = attachment_headers(method, target)
    kept.pop("if-range", None)
    for key in extras:
        if key in headers and key not in stripped:
            kept[key] = headers[key]
    # Framing cannot be nominated away by a Connection header.
    for key in ("content-length", "transfer-encoding"):
        if key in headers:
            kept[key] = headers[key]
    kept.update({"host": "home:443", "connection": "Upgrade" if upgrade else "close",
                 "x-happyranch-device-credential": credential})
    if upgrade:
        kept["upgrade"] = "websocket"
    return kept


MAX_BODY = 64 * 1024 * 1024
MAX_RESPONSE = 128 * 1024 * 1024


class RemoteCall:
    """Listener-free single HTTP exchange over an existing pinned-session dial.

    Native owns the three callbacks. close is independently callable, including
    during dial/upload/headers, and releases each acquired dial exactly once.
    """

    def __init__(self, dial: Callable[[float, Callable[[socket.socket], bool]], socket.socket],
                 release: Callable[[socket.socket], None], credential: Callable[[], str]) -> None:
        self._dial, self._release, self._credential = dial, release, credential
        self._lock = threading.Lock()
        self._closed = False
        self.sock: socket.socket | None = None

    def _acquire(self, stream: socket.socket) -> bool:
        with self._lock:
            if self._closed:
                return False
            self.sock = stream
            return True

    def close(self) -> None:
        with self._lock:
            self._closed = True
            stream, self.sock = self.sock, None
        if stream is not None:
            # Wake blocked readers before transferring final custody to session.
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._release(stream)

    cancel = close

    def send(self, method: str, target: str, headers: dict[str, str],
             body: bytes | io.BufferedIOBase, *, deadline: float | None = None,
             header_timeout: float = 10) -> RemoteResponse:
        bounded = deadline is not None
        # Only native attachment reads can extend the first-hash header wait.
        timeout = min(120, max(0.001, header_timeout)) if "if-range" in attachment_headers(method, target) else 10
        deadline = min(deadline, time.monotonic() + timeout) if bounded else time.monotonic() + timeout
        if (not re.fullmatch(r"[A-Z]+", method) or not target.startswith("/")
                or target.startswith("//") or "#" in target
                or any(ord(c) < 33 or ord(c) > 126 for c in target)):
            raise ClientError("protocol")
        headers = {k.lower(): v for k, v in headers.items()}
        if (sum(len(k) + len(v) + 4 for k, v in headers.items()) > 32768
                or any(not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k)
                       or any(ord(c) < 32 or ord(c) > 126 for c in v) for k, v in headers.items())):
            raise ClientError("protocol")
        if not isinstance(body, bytes):
            data = bytearray()
            while True:
                with self._lock:
                    if self._closed:
                        raise ClientError("cancelled")
                if time.monotonic() >= deadline:
                    raise ClientError("deadline")
                chunk = body.read(min(65536, MAX_BODY + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_BODY:
                    raise ClientError("bodyTooLarge")
            body = bytes(data)
        if len(body) > MAX_BODY:
            raise ClientError("bodyTooLarge")
        if time.monotonic() >= deadline:
            raise ClientError("deadline")
        with self._lock:
            if self._closed:
                raise ClientError("cancelled")
        try:
            credential = self._credential()
        except Exception:
            raise ClientError("unavailable") from None
        kept = remote_headers(headers, credential, method=method, target=target)
        # Structured bodies are payload bytes, never caller-supplied HTTP framing.
        kept.pop("transfer-encoding", None)
        kept["content-length"] = str(len(body))
        kept["accept-encoding"] = "identity"
        if time.monotonic() >= deadline:
            raise ClientError("deadline")
        with self._lock:
            if self._closed:
                raise ClientError("cancelled")
        try:
            stream = self._dial(deadline, self._acquire)
        except Exception:
            self.close()
            raise ClientError("unavailable") from None
        with self._lock:
            if self._closed:
                raise ClientError("cancelled")
        try:
            wire = Wire(stream, deadline)
            wire.send((f"{method} {target} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in kept.items())
                       + "\r\n").encode("ascii"))
            for offset in range(0, len(body), 65536):
                wire.send(body[offset:offset + 65536])
            # Ignore bounded informational responses, never an unsolicited upgrade.
            for _ in range(8):
                line, response_headers = wire.head(repeated=True,
                    attachment="if-range" in attachment_headers(method, target))
                if not re.fullmatch(r"HTTP/1\.[01] [1-5][0-9]{2}( [ -~]*)?", line):
                    raise ClientError("protocol")
                status = int(line.split(" ")[1])
                if status == 101:
                    raise ClientError("protocol")
                if status >= 200:
                    break
            else:
                raise ClientError("protocol")
            wire.deadline = deadline if bounded else time.monotonic() + 3600
            events = response_headers.get("content-type", "").split(";", 1)[0].strip().lower() == "text/event-stream"
            wire.idle_timeout = None if events else 30
            return RemoteResponse(self, wire, status, response_headers, method)
        except BaseException:
            self.close()
            raise


class RemoteResponse:
    """Decode one framed response incrementally; malformed/short bodies error."""

    def __init__(self, call: RemoteCall, wire: Wire, status: int,
                 headers: dict[str, str], method: str) -> None:
        self.call, self.wire, self.status, self.headers = call, wire, status, headers
        self.socket = wire.stream
        empty = method == "HEAD" or status in (204, 304)
        self.length = 0 if empty else int(headers["content-length"]) if "content-length" in headers else None
        self.remaining = self.length
        self.chunked = not empty and "transfer-encoding" in headers
        self.chunk_remaining = 0
        self.ended = empty
        self.events = headers.get("content-type", "").split(";", 1)[0].strip().lower() == "text/event-stream"
        self.total = 0
        if not self.events and self.length is not None and self.length > MAX_RESPONSE:
            raise ClientError("protocol")

    def getheaders(self) -> list[tuple[str, str]]:
        return list(self.headers.items())

    def read1(self, size: int = 65536) -> bytes:
        try:
            data = self._read1(size)
            if not data and size > 0:
                self.close()
            return data
        except BaseException:
            self.close()
            raise

    def _read1(self, size: int) -> bytes:
        if size <= 0:
            return b""
        if self.ended or self.remaining == 0:
            if self.wire.buffer:
                raise ClientError("protocol")
            return b""
        if self.chunked and not self.chunk_remaining:
            line = self.wire.until(b"\r\n", 128)
            if not re.fullmatch(rb"[0-9a-fA-F]{1,8}\r\n", line):
                raise ClientError("protocol")
            self.chunk_remaining = int(line, 16)
            if not self.events and self.chunk_remaining > MAX_RESPONSE - self.total:
                raise ClientError("protocol")
            if not self.chunk_remaining:
                if self.wire.exact(2) != b"\r\n":
                    raise ClientError("protocol")
                self.ended = True
                if self.wire.buffer:
                    raise ClientError("protocol")
                return b""
        if not self.wire.buffer:
            data = self.wire.receive()
            if not data:
                if self.chunked or self.remaining is not None:
                    raise ClientError("protocol")
                self.ended = True
                return b""
            self.wire.buffer.extend(data)
        count = min(size, 65536, len(self.wire.buffer))
        if self.chunked:
            count = min(count, self.chunk_remaining)
        elif self.remaining is not None:
            count = min(count, self.remaining)
        if not self.events and count > MAX_RESPONSE - self.total:
            raise ClientError("protocol")
        self.total += count
        data = bytes(self.wire.buffer[:count])
        del self.wire.buffer[:count]
        if self.chunked:
            self.chunk_remaining -= count
            if not self.chunk_remaining and self.wire.exact(2) != b"\r\n":
                raise ClientError("protocol")
        elif self.remaining is not None:
            self.remaining -= count
        return data

    def close(self) -> None:
        self.call.close()

    def verify_attachment_end(self) -> None:
        """Connection: close is required by native; detect extra framed bytes."""
        if self.wire.buffer or self.wire.receive():
            raise ClientError("protocol")

    def __enter__(self) -> RemoteResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
