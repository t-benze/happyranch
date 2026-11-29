"""In-memory Linux client owner; called natively after explicit target consent.

No GTK/JS dependency. 3a.2 owns prompts, attempts and the real runtime load gate.
All methods may block and belong on a native worker; stop is independently callable.
"""
from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import threading
import time
from typing import Callable


def _load(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_directory = Path(__file__).parent
_runtime = _load("client_runtime", _directory / "client_runtime.py")
ClientError, Wire = _runtime.ClientError, _runtime.Wire
_pipe = _load("client_pipe", _directory / "client_pipe.py")
# System Python -I cannot import bundled runtime dependencies. The builder copies
# this pure shared codec verbatim; the second path is its source-checkout location.
_codec_path = _directory / "invite_v2.py"
if not _codec_path.exists():
    _codec_path = _directory.parents[2] / "runtime/remote_access/invite_v2.py"
_codec = _load("invite_v2", _codec_path)


def decode_invite(text: str) -> object:
    try:
        return _codec.decode(text, now=int(time.time()))
    except _codec.InviteError:
        raise ClientError("invalidInvite") from None


def _private_runtime() -> Path:
    path = os.environ.get("XDG_RUNTIME_DIR", "")
    if not path.startswith("/") or path == "/" or os.path.normpath(path) != path:
        raise ClientError("runtimeUnavailable")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for component in path[1:].split("/"):
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ClientError("runtimeUnavailable")
    finally:
        os.close(fd)
    return Path(path)


def _fields(body: bytes) -> dict[str, str]:
    def object_pairs(pairs: list[tuple[str, object]]) -> dict[str, str]:
        result: dict[str, str] = {}
        for name, value in pairs:
            if name in result or type(value) is not str:
                raise ClientError("protocol")
            result[name] = value
        return result
    try:
        result = json.loads(body, object_pairs_hook=object_pairs)
        if type(result) is dict:
            return result
    except (ValueError, UnicodeError, RecursionError):
        pass
    raise ClientError("protocol")


_STATE_LIMIT = 64 * 1024


class SavedRecord(_codec._Redacted):
    """Native-only immutable binding; never project credentials or trust to web."""

    __slots__ = ("version", "bearer", "home_id", "control_plane_id", "stable_node_id",
                 "connector_id", "control_url", "ca_der", "fingerprint", "dial_ip",
                 "home_endpoint", "profile_id", "hostname", "network_state")
    _types = (int, str, str, str, str, str, str, bytes, str, str, str, str, str, bytes)


def same_home(record: object, invite: object) -> bool:
    return (record.home_id == invite.home_id and record.control_plane_id == invite.control_plane_id
            and record.connector_id == invite.connector_id and record.ca_der == invite.ca_der
            and record.fingerprint == hashlib.sha256(invite.ca_der).hexdigest())


def recovery_candidate(records: dict, invite: object) -> SavedRecord | None:
    matches = [record for record in records.values() if record.home_id == invite.home_id]
    if len(matches) != 1 or not same_home(matches[0], invite):
        return None
    record = matches[0]
    return record if any(getattr(record, field) != getattr(invite, field)
                         for field in ("control_url", "dial_ip", "home_endpoint")) else None


def _network_state(data: bytes, control: str, node: str) -> bytes:
    def pairs(items: list[tuple[str, object]]) -> dict:
        result = {}
        for name, value in items:
            if name in result:
                raise ClientError("stateUnavailable")
            result[name] = value
        return result
    try:
        if not 0 < len(data) <= _STATE_LIMIT:
            raise ValueError()
        body = json.loads(data, object_pairs_hook=pairs)
        if (type(body) is not dict or body.keys() != {"version", "controlPlaneID", "stableNodeID", "store"}
                or type(body["version"]) is not int or body["version"] != 1
                or body["controlPlaneID"] != control or body["stableNodeID"] != node
                or type(body["store"]) is not dict or not 0 < len(body["store"]) <= 32
                or any(type(value) is not str for value in body["store"].values())):
            raise ValueError()
        return data  # Full tsnet validation belongs to the Go launch boundary.
    except (ValueError, UnicodeError, RecursionError):
        raise ClientError("stateUnavailable") from None


class ClientSession:
    """Single-use owner. stop seals launch/dial/credential admission permanently."""

    def __init__(self, prefix: Path) -> None:
        self._executable = prefix / "bin/happyranch-home-bridge"
        self._lock = threading.RLock()
        self._stop_lock = threading.Lock()
        self._closed = False
        self._cleanup_uncertain = False
        self._process: subprocess.Popen | None = None
        self._streams: set[socket.socket] = set()
        self._pipe = None
        self._bearer = self._pair_secret = self._handle = ""
        self._expiry = 0.0
        self._node = None
        self._binding = None
        self._network = b""

    def __repr__(self) -> str:
        return "ClientSession(<redacted>)"

    @classmethod
    def resume(cls, prefix: Path, record: SavedRecord) -> ClientSession:
        session = cls(prefix)
        session.restore(record)
        return session

    def restore(self, record: SavedRecord) -> None:
        """Use an already-owned session so stop also seals a partial launch."""
        try:
            if (type(record) is not SavedRecord or record.version != 1
                    or not re.fullmatch(r"hrpin_[1-9][0-9]{0,18}_[0-9a-f]{64}", record.bearer)
                    or not re.fullmatch(r"[0-9a-f]{32}", record.profile_id)
                    or record.hostname != "happyranch-linux-" + record.profile_id
                    or record.fingerprint != hashlib.sha256(record.ca_der).hexdigest()):
                raise ClientError("stateUnavailable")
            _network_state(record.network_state, record.control_plane_id, record.stable_node_id)
            self._launch(record, True, record)
        except (OSError, ValueError, ClientError) as error:
            self.stop()
            category = "identityMismatch" if str(error) == "identityMismatch" else "resumeUnavailable"
            raise ClientError(category) from None

    def saved_record(self) -> SavedRecord:
        with self._lock:
            if (self._closed or not self._bearer or not self._binding or not self._network
                    or self._process.poll() is not None):
                raise ClientError("stateUnavailable")
            return SavedRecord(version=1, bearer=self._bearer, stable_node_id=self._node,
                               network_state=self._network, **self._binding)

    def recover_address(self, record: SavedRecord, invite: object) -> None:
        """After native consent: unchanged v3 resume, then live saved-grant proof."""
        try:
            if (type(invite) is not _codec.DecodedInvite or not time.time() < invite.expires_at
                    or type(record) is not SavedRecord or not same_home(record, invite)):
                raise ClientError("identityMismatch")
            values = {field: getattr(record, field) for field in record.__slots__}
            values.update({field: getattr(invite, field)
                           for field in ("control_url", "dial_ip", "home_endpoint")})
            self.restore(SavedRecord(**values))
            self.health()  # No save or pairing before this bearer-authenticated gate.
        except (OSError, ValueError, ClientError):
            self.stop()
            raise

    def join(self, invite: object, *, save_intent: bool = False) -> None:
        try:
            # Re-admit the shared codec's immutable result against the current
            # clock. The Go child independently owns full certificate/peer trust.
            if type(invite) is not _codec.DecodedInvite or not time.time() < invite.expires_at:
                raise ClientError("invalidInvite")
            if type(save_intent) is not bool:
                raise ClientError("invalidInvite")
            self._launch(invite, save_intent)
        except (OSError, ValueError, ClientError):
            self.stop()
            raise ClientError("joinUnavailable") from None

    def _launch(self, trust: object, save_intent: bool, record: SavedRecord | None = None) -> None:
        try:
            with self._lock:
                if self._closed or self._process is not None:
                    raise ClientError("unavailable")
                root = _private_runtime()
                profile_id = record.profile_id if record else os.urandom(16).hex()
                self._binding = dict(home_id=trust.home_id, control_plane_id=trust.control_plane_id,
                                     connector_id=trust.connector_id, control_url=trust.control_url,
                                     ca_der=trust.ca_der, fingerprint=hashlib.sha256(trust.ca_der).hexdigest(),
                                     dial_ip=trust.dial_ip, home_endpoint=trust.home_endpoint,
                                     profile_id=profile_id, hostname="happyranch-linux-" + profile_id)
                fields = {"version": 3 if save_intent else 2, "caDER": base64.b64encode(trust.ca_der).decode(),
                          "dialIP": trust.dial_ip, "homeID": trust.home_id,
                          "controlPlaneID": trust.control_plane_id,
                          "fingerprint": hashlib.sha256(trust.ca_der).hexdigest(),
                          "controlURL": trust.control_url, "hostname": self._binding["hostname"],
                          "target": trust.home_endpoint}
                if save_intent:
                    fields.update(saveIntent=True, stableNodeID=record.stable_node_id if record else "")
                if record:
                    fields["networkState"] = base64.b64encode(record.network_state).decode()
                else:
                    fields["joinKey"] = trust.join_key
                payload = json.dumps(fields, separators=(",", ":")).encode()
                del fields
                if not 0 < len(payload) <= (128 * 1024 if save_intent else 16384):
                    raise ClientError("invalidInvite")
                # No HOME, PATH, credential, proxy, debug, trust or TS_* controls.
                process = subprocess.Popen([str(self._executable), "--home-session-v1"],
                                           env={"XDG_RUNTIME_DIR": str(root)}, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           close_fds=True, bufsize=0)
                self._process = process
            deadline = time.monotonic() + 120
            mux = _pipe.PipeMux(process, self._accept_state, self._pipe_failed, record.stable_node_id if record else None)
            with self._lock:
                if self._closed:
                    raise ClientError("cancelled")
                self._pipe = mux
            mux.start()
            mux.send(_pipe.LAUNCH, 0, payload, deadline)
            del payload
            try:
                node = mux.ready(deadline, save_intent)
            except OSError as error:
                raise ClientError("identityMismatch" if str(error) == "identityMismatch" else "joinUnavailable") from None
            with self._lock:
                if self._closed or process.poll() is not None:
                    raise ClientError("cancelled")
                self._node = node
                if record and self._node != record.stable_node_id:
                    raise ClientError("identityMismatch")
                if record:
                    self._bearer = record.bearer
                else:
                    self._pair_secret, self._expiry = trust.pair_secret, trust.expires_at
        except (OSError, ValueError, ClientError):
            self.stop()
            raise

    def _accept_state(self, data: bytes, node: str) -> None:
        with self._lock:
            if self._closed or self._binding is None:
                raise ValueError()
            try:
                self._network = _network_state(data, self._binding["control_plane_id"], node)
            except ClientError:
                raise ValueError() from None

    def _pipe_failed(self) -> None:
        with self._lock:
            self._bearer = self._pair_secret = self._handle = ""
            self._node = None
            self._network = b""
            process = self._process
        # Revoke the lifetime capability first. A delayed failure callback must
        # not signal an already exiting child after its signal handlers retire.
        if process is not None and process.stdin and not process.stdin.closed:
            process.stdin.close()

    def dial(self, deadline: float, acquire: Callable[[object], bool] | None = None) -> object:
        """Open one logical stream to the immutable admitted home peer:443."""
        stream = None
        owned = False
        try:
            with self._lock:
                if self._closed or not self._node or self._process.poll() is not None:
                    raise ClientError("unavailable")
                mux = self._pipe
            # Allocate and emit OPEN in ID order; waiting for its result never
            # holds this lock, so a pending peer dial cannot stall other opens.
            with mux.open_lock:
                stream = mux.allocate()
                with self._lock:
                    if self._closed:
                        raise ClientError("cancelled")
                    self._streams.add(stream)
                if acquire is not None:
                    owned = acquire(stream)
                    if not owned:
                        raise ClientError("cancelled")
                stream.start(deadline)
            stream.wait_open(deadline)
            return stream
        except (OSError, ValueError, ClientError):
            if stream is not None and not owned:
                self.release(stream)
            raise ClientError("peerUnavailable") from None

    def release(self, stream: socket.socket) -> None:
        with self._lock:
            self._streams.discard(stream)
        _runtime.close_socket(stream)

    def _credential(self) -> str:
        with self._lock:
            if self._closed or not self._bearer:
                raise ClientError("unavailable")
            return self._bearer

    def _request(self, path: str, body: str = "") -> tuple[int, bytes]:
        deadline = time.monotonic() + 10
        stream = self.dial(deadline)
        try:
            method = "GET" if path == "/api/v1/health" else "POST"
            header = f"{method} {path} HTTP/1.1\r\nHost: home:443\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\nConnection: close\r\n"
            if method == "GET":
                header += f"X-HappyRanch-Device-Credential: {self._credential()}\r\n"
            wire = Wire(stream, deadline)
            wire.send((header + "\r\n" + body).encode("ascii"))
            line, headers = wire.head(repeated=True)
            if not re.fullmatch(r"HTTP/1\.[01] [1-5][0-9]{2}( [ -~]*)?", line):
                raise ClientError("protocol")
            result = bytearray()
            if "content-length" in headers or "transfer-encoding" in headers:
                wire.body(headers, result.extend, 8192, raw_chunks=False)
            else:
                result.extend(wire.buffer)
                while len(result) <= 8192:
                    data = wire.receive()
                    if not data:
                        break
                    result.extend(data)
            if len(result) > 8192:
                raise ClientError("protocol")
            return int(line.split(" ")[1]), bytes(result)
        except (OSError, ValueError):
            raise ClientError("homeUnavailable") from None
        finally:
            self.release(stream)

    def pair(self) -> tuple[str, float]:
        with self._lock:
            if not self._pair_secret or time.time() >= self._expiry or self._closed:
                raise ClientError("expiredInvite")
            secret, self._pair_secret = self._pair_secret, ""  # no automatic replay after loss
        status, body = self._request("/pair/invite", secret)
        fields = _fields(body)
        if status != 200:
            raise ClientError("authorizationIncomplete")
        if (fields.keys() != {"state", "completion_handle", "comparison_phrase", "expires_at"}
                or fields["state"] != "pending-approval"
                or not re.fullmatch(r"[0-9a-f]{64}", fields["completion_handle"])
                or not re.fullmatch(r"pair-[0-9a-f]{4}(-[0-9a-f]{4}){3}", fields["comparison_phrase"])
                or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", fields["expires_at"])):
            raise ClientError("protocol")
        try:
            expiry = datetime.fromisoformat(fields["expires_at"].replace("Z", "+00:00")).timestamp()
        except ValueError:
            raise ClientError("protocol") from None
        with self._lock:
            if self._closed or not time.time() < expiry <= self._expiry:
                raise ClientError("expiredInvite")
            self._handle, self._expiry = fields["completion_handle"], expiry
        return fields["comparison_phrase"], expiry  # native dialog only; never a bridge result

    def complete(self) -> bool:
        with self._lock:
            if self._closed or not self._handle or time.time() >= self._expiry:
                raise ClientError("expiredInvite")
            handle, self._handle = self._handle, ""
        status, body = self._request("/pair/complete", handle)
        fields = _fields(body)
        with self._lock:
            if self._closed:
                raise ClientError("cancelled")
            if status == 403 and fields == {"error": "pairing_denied"}:
                self._handle = handle
                return False  # C23: pending/rejected/spent are indistinguishable
            if status != 200 or fields.keys() != {"credential"} or not re.fullmatch(r"hrpin_[1-9][0-9]{0,18}_[0-9a-f]{64}", fields["credential"]):
                raise ClientError("authorizationIncomplete")
            self._bearer = fields["credential"]
        return True

    def health(self) -> None:
        status, body = self._request("/api/v1/health")
        if 200 <= status < 300:
            return
        fields = _fields(body)
        if status == 403 and fields in ({"error": "revocation_denied"}, {"error": "revocation_stream_closed"}):
            raise ClientError("revoked")
        if status in (403, 503) and fields == {"error": "daemon_unavailable"}:
            raise ClientError("daemonUnavailable")
        raise ClientError("accessUnavailable")

    def stop(self) -> None:
        try:
            self._stop()
        except (OSError, ValueError):
            raise ClientError("cleanupIncomplete") from None

    def _stop(self) -> None:
        with self._stop_lock:
            with self._lock:
                self._closed = True
                self._bearer = self._pair_secret = self._handle = ""
                self._node = None
                self._network, self._binding = b"", None
                streams = tuple(self._streams)
                self._streams.clear()
                process, mux = self._process, self._pipe
            for stream in streams:
                _runtime.close_socket(stream)
            if mux is not None:
                mux.fail()
            if process is not None:
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()  # EOF is the lifetime capability.
            if process is not None:
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        self._cleanup_uncertain = True
                        process.kill()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            raise ClientError("cleanupIncomplete") from None
                if process.returncode != 0:
                    self._cleanup_uncertain = True
                if mux is not None:
                    for reader in (mux.reader, mux.writer):
                        if reader.is_alive() and reader is not threading.current_thread():
                            reader.join(timeout=1)
                if process.stdout:
                    process.stdout.close()
            with self._lock:
                if self._cleanup_uncertain:
                    # SIGKILL cannot confirm the Go owner's private scratch cleanup.
                    raise ClientError("cleanupIncomplete")
