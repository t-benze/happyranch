"""Standalone native process/socket contracts; synthetic authority only."""
from __future__ import annotations

import ast
import base64
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("client_session", Path(__file__).with_name("client_session.py"))
client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(client)
BEARER = "hrpin_1_" + "b" * 64
HANDLE = "a" * 64

# A real executable peer exercises private stdin/stdout, multiplexed frames,
# fragmented status/HTTP, EOF and signals. It never implements client policy.
HELPER = r'''#!/usr/bin/python3
import json, os, signal, socket, struct, sys, threading, time
from pathlib import Path
root = Path(__file__).parent.parent
mode = (root / "mode").read_text() if (root / "mode").exists() else "normal"
def exact(size):
    data = b""
    while len(data) < size:
        part = sys.stdin.buffer.read(size-len(data))
        if not part: raise EOFError()
        data += part
    return data
magic, kind, sid, size = struct.unpack("!4sB3xII", exact(16))
assert magic == b"HRP1" and kind == 1 and sid == 0
cfg = json.loads(exact(size))
(root / "launch").write_text(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ), "cfg": cfg}))
output_lock = threading.RLock()
def frame(kind, sid, data, magic=b"HRP1"):
    raw = struct.pack("!4sB3xII", magic, kind, sid, len(data)) + data
    with output_lock:
        for offset in range(0,len(raw),7): os.write(1,raw[offset:offset+7])
lock = threading.Lock()
count = 0

def send(conn, data):
    for offset in range(0, len(data), 7):
        conn.sendall(data[offset:offset+7])

def serve(conn):
    global count
    try:
        raw = b""
        while not raw.endswith(b"\r\n\r\n"):
            part = conn.recv(1)
            if not part: return
            raw += part
        lines = raw.decode().split("\r\n")
        headers = dict(line.lower().split(": ", 1) for line in lines[1:] if line)
        body = b""
        if "content-length" in headers:
            while len(body) < int(headers["content-length"]):
                part = conn.recv(int(headers["content-length"]) - len(body))
                if not part: return
                body += part
        elif headers.get("transfer-encoding") == "chunked":
            while not body.endswith(b"0\r\n\r\n"):
                part = conn.recv(1)
                if not part: return
                body += part
        with lock:
            with (root / "requests").open("a") as out:
                out.write(json.dumps({"head": raw.decode(), "body": body.decode()}) + "\n")
        path = lines[0].split()[1]
        if path == "/ws":
            send(conn, b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: upgrade\r\n\r\n")
            while True:
                data = conn.recv(65536)
                if not data: return
                conn.sendall(data)
        if path == "/hold":
            send(conn, b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n")
            conn.recv(1)
            return
        if path == "/events":
            send(conn, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/event-stream\r\nSet-Cookie: one=1\r\nSet-Cookie: two=2\r\n\r\n9\r\ndata:")
            # Hold the suffix until the test has consumed the prefix. This
            # forces separate reads without depending on scheduler timing.
            deadline = time.monotonic() + 3
            while not (root / "sse-prefix-read").exists():
                if time.monotonic() >= deadline: return
                time.sleep(0.001)
            send(conn, b" x\n\n\r\n0\r\n\r\n")
            return
        if (root / "reply").exists():
            send(conn, (root / "reply").read_bytes())
            if path == "/bounds": conn.recv(1)
            return
        status = 200
        if path == "/pair/invite":
            payload = {"state": "pending-approval", "completion_handle": "a"*64,
                       "comparison_phrase": "pair-1111-2222-3333-4444", "expires_at": (root / "expiry").read_text()}
        elif path == "/pair/complete":
            with lock:
                count += 1
                current = count
            status = 403 if current == 1 else 200
            credential = (root / "saved-credential").read_text() if (root / "saved-credential").exists() else "hrpin_1_" + "b"*64
            payload = {"error": "pairing_denied"} if current == 1 else {"credential": credential}
        else:
            payload = {"ok": True}
        if (root / "native-runtime").exists():
            payload = {"api_contract": {"current": 1, "min_client": 1}} if path == "/api/v1/health" else None
            if payload is None:
                send(conn, b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                return
        data = json.dumps(payload).encode()
        # Native request parser must decode fragmented chunked JSON.
        send(conn, f"HTTP/1.1 {status} Result\r\nTransfer-Encoding: chunked\r\n\r\n".encode() + f"{len(data):x}\r\n".encode() + data + b"\r\n0\r\n\r\n")
    except (OSError, ValueError):
        pass
    finally:
        conn.close()

streams = {}
pending_data = {}
condition = threading.Condition()
def pump(sid, sock):
    try:
        while True:
            with condition:
                while sid in streams and streams[sid][1] == 0: condition.wait()
                if sid not in streams: return
                count = min(16384, streams[sid][1])
            data = sock.recv(count)
            if not data: return
            with condition:
                if sid not in streams: return
                streams[sid][1] -= len(data)
            frame(5,sid,data)
    except OSError: pass
    finally:
        frame(7,sid,struct.pack("!i",-14 if (root / "fail-close").exists() else 0))
        sock.close()
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
stable_node = (root / "stable-node").read_text() if (root / "stable-node").exists() else "node-synthetic"
if mode != "hang-ready":
    node = b"replacement-node" if mode == "identity-changed" else stable_node.encode()
    if mode == "bad-ready": node = b"bad node"
    status = -22 if mode == "identity-refused" else 0
    frame(2,0,struct.pack("!i",status) + (node if status == 0 else b""), b"HRP0" if mode == "old-version" else b"HRP1")
if cfg.get("saveIntent"):
    def state(changed=False):
        body = json.dumps({"version": 1, "controlPlaneID": cfg["controlPlaneID"], "stableNodeID": stable_node,
                           "store": {"auxiliary": "Y2hhbmdlZA==" if changed else "U1RBVEUtQ0FOQVJZ"}}).encode()
        if mode == "bad-state": body = b"{}"
        if mode == "oversize-state": body = b"x"*65537
        frame(3,0,body)
    state()
    signal.signal(signal.SIGUSR1, lambda *_: state(True))
if mode == "ignore-stop":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    (root / "ignoring").touch()
    while True: time.sleep(1)
try:
    while True:
        magic, kind, sid, size = struct.unpack("!4sB3xII", exact(16))
        assert magic == b"HRP1"
        data = exact(size)
        if kind == 4:
            if (root / "stall-opens").exists():
                pending_data[sid] = {"sid": sid, "frames": 0, "bytes": 0}
                with (root / "pending-opens").open("a") as opened: opened.write(str(sid) + "\n")
                continue
            if mode == "hang-open" and sid == 1: continue
            local, app = socket.socketpair()
            with condition: streams[sid] = [local,65536]
            frame(4,sid,struct.pack("!i",0))
            threading.Thread(target=serve,args=(app,),daemon=True).start()
            threading.Thread(target=pump,args=(sid,local),daemon=True).start()
        elif kind == 5:
            if sid in pending_data:
                pending_data[sid]["frames"] += 1
                pending_data[sid]["bytes"] += len(data)
            elif sid in streams:
                streams[sid][0].sendall(data)
                frame(6,sid,struct.pack("!I",len(data)))
        elif kind == 6:
            with condition:
                if sid in streams: streams[sid][1] += struct.unpack("!I",data)[0]
                condition.notify_all()
        elif kind == 7:
            # Publish raw receipt counts before CLOSE becomes the test barrier.
            if sid in pending_data:
                with (root / "pending-data").open("a") as observed:
                    observed.write(json.dumps(pending_data.pop(sid)) + "\n")
            with (root / "closed-streams").open("a") as closed: closed.write(str(sid) + "\n")
            with condition:
                item = streams.pop(sid,None)
                condition.notify_all()
            if item:
                try: item[0].shutdown(socket.SHUT_RDWR)
                except OSError: pass
                item[0].close()
except (EOFError,OSError): pass
'''


class ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory(prefix="hrclient-test-", dir="/tmp")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.prefix = self.root / "payload"
        (self.prefix / "bin").mkdir(parents=True)
        helper = self.prefix / "bin/happyranch-home-bridge"
        helper.write_text(HELPER)
        helper.chmod(0o700)
        # Reuse the existing public DER fixture without importing retired pytest.
        tree = ast.parse((ROOT / "scripts/test_invite_v2.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "SWIFT_CA")
        ca = base64.b64decode(ast.literal_eval(node.value.args[0]))
        now = int(time.time())
        encoded = client._codec.encode(home_id="test-home", control_plane_id="test-control", connector_id="test-connector",
                                       ca_der=ca, dial_ip="192.168.1.40", home_endpoint="100.64.0.10:443",
                                       join_key="cafe12" * 8, issued_at=now, expires_at=now + 240)
        self.invite = client.decode_invite(encoded.invite_text)
        (self.prefix / "expiry").write_text(datetime.fromtimestamp(now + 180, timezone.utc).isoformat())
        self.environment = patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.runtime), "SSLKEYLOGFILE": "DEBUG-CANARY",
                                                  "TS_DEBUG_TLS_DIAL": "TRUST-CANARY", "HAPPYRANCH_TOKEN": "ENV-CANARY"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.session = client.ClientSession(self.prefix)
        self.addCleanup(self.session.stop)

    def joined(self) -> None:
        self.session.join(self.invite)

    def paired(self) -> None:
        self.joined()
        phrase, expiry = self.session.pair()
        self.assertEqual(phrase, "pair-1111-2222-3333-4444")
        self.assertLessEqual(expiry, self.invite.expires_at)
        self.assertFalse(self.session.complete())
        self.assertTrue(self.session.complete())

    def requests(self) -> list[dict]:
        return [json.loads(line) for line in (self.prefix / "requests").read_text().splitlines()]

    def call(self, method: str, path: str, headers: dict | None = None, body: bytes = b"",
             *, deadline: float | None = None) -> object:
        call = client._runtime.RemoteCall(self.session.dial, self.session.release, self.session._credential)
        self.addCleanup(call.close)
        return call.send(method,path,headers or {},body,deadline=deadline)

    def test_launch_environment_ownership_and_reap(self) -> None:
        self.joined()
        record = json.loads((self.prefix / "launch").read_text())
        self.assertEqual(record["argv"], ["--home-session-v1"])
        # CPython itself may add LC_CTYPE; launch env must still have no controls.
        self.assertLessEqual(set(record["env"]), {"XDG_RUNTIME_DIR", "LC_CTYPE"})
        self.assertEqual(set(record["cfg"]), {"version", "caDER", "dialIP", "homeID", "controlPlaneID", "fingerprint",
                                             "controlURL", "hostname", "joinKey", "target"})
        self.assertEqual(record["cfg"]["version"], 2)
        self.assertTrue(record["cfg"]["joinKey"])
        stream = self.session.dial(time.monotonic() + 2)
        process = self.session._process
        self.session.stop()
        self.assertIsNotNone(process.returncode)
        self.assertEqual(stream.fileno(), -1)
        with self.assertRaises(client.ClientError):
            self.session.dial(time.monotonic() + 2)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_saved_record_resume_custody_and_updates(self) -> None:
        self.session.join(self.invite, save_intent=True)
        with self.assertRaises(client.ClientError):
            self.session.saved_record()
        self.session.pair()
        self.assertFalse(self.session.complete())
        self.assertTrue(self.session.complete())
        record = self.session.saved_record()
        self.assertEqual(repr(record), "SavedRecord(<redacted>)")
        self.assertEqual(record.bearer, BEARER)
        self.assertEqual(record.home_id, "test-home")
        self.assertEqual(record.control_plane_id, "test-control")
        self.assertEqual(record.stable_node_id, "node-synthetic")
        self.assertEqual(record.connector_id, "test-connector")
        self.assertEqual(record.ca_der, self.invite.ca_der)
        self.assertFalse(hasattr(record, "__dict__"))
        self.assertEqual(set(record.__slots__), {"version", "bearer", "home_id", "control_plane_id", "stable_node_id",
                         "connector_id", "control_url", "ca_der", "fingerprint", "dial_ip", "home_endpoint",
                         "profile_id", "hostname", "network_state"})
        with self.assertRaises(client._codec.InviteError):
            record.bearer = "replacement"
        os.kill(self.session._process.pid, signal.SIGUSR1)
        deadline = time.monotonic() + 2
        while self.session.saved_record().network_state == record.network_state and time.monotonic() < deadline:
            time.sleep(0.01)
        updated = self.session.saved_record()
        self.assertNotEqual(updated.network_state, record.network_state)
        self.session.stop()
        with self.assertRaises(client.ClientError):
            self.session.saved_record()
        before = len(self.requests())
        resumed = client.ClientSession.resume(self.prefix, updated)
        self.addCleanup(resumed.stop)
        launch = json.loads((self.prefix / "launch").read_text())["cfg"]
        self.assertEqual(launch["version"], 3)
        self.assertEqual(launch["stableNodeID"], record.stable_node_id)
        self.assertEqual(launch["hostname"], record.hostname)
        self.assertEqual(base64.b64decode(launch["networkState"]), updated.network_state)
        self.assertNotIn("joinKey", launch)
        self.assertEqual(resumed._pair_secret, "")
        self.assertEqual(resumed._handle, "")
        resumed.health()
        self.assertFalse(hasattr(resumed, "open_runtime"))
        self.assertTrue(all(item["head"].startswith("GET /api/v1/health ") for item in self.requests()[before:]))
        (self.prefix / "reply").write_bytes(b'HTTP/1.1 403 Refused\r\nContent-Length: 30\r\n\r\n{"error": "revocation_denied"}')
        with self.assertRaisesRegex(client.ClientError, "^revoked$"):
            resumed.health()

    def test_address_recovery_frame_identity_and_grant(self) -> None:
        # The host's existing refresh ceremony table supplies actual old/new
        # IssueInvite details and its independently approved grant. Optional
        # inputs exist only in this test instance and executable native peer.
        host = getattr(self, "host_refresh", None)
        if host is not None:
            initial, refreshed, stable_node, credential, record = host
            self.invite = client._codec.DecodedInvite(**{
                name: getattr(initial, name) for name in initial.__slots__})
            (self.prefix / "stable-node").write_text(stable_node)
            (self.prefix / "saved-credential").write_text(credential)
        else:
            self.session.join(self.invite, save_intent=True)
            self.session.pair()
            self.session.complete()
            self.session.complete()
            record = self.session.saved_record()
            self.session.stop()
        values = {name: getattr(self.invite, name) for name in self.invite.__slots__}
        changed = client._codec.DecodedInvite(**(values | dict(dial_ip="192.168.1.41",
            control_url=self.invite.control_url + "/", home_endpoint="100.64.0.11:443")))
        if host is not None:
            changed = client._codec.DecodedInvite(**{
                name: getattr(refreshed, name) for name in refreshed.__slots__})
            self.assertEqual((record.stable_node_id, record.bearer), (stable_node, credential))
            for field in ("home_id", "control_plane_id", "connector_id", "control_url", "ca_der", "home_endpoint"):
                self.assertEqual(getattr(changed, field), getattr(record, field))
        before = 0 if host is not None else len(self.requests())
        self.session = client.ClientSession(self.prefix)
        self.addCleanup(self.session.stop)
        self.session.recover_address(record, changed)
        launch = json.loads((self.prefix / "launch").read_text())["cfg"]
        self.assertEqual((launch["dialIP"], launch["controlURL"], launch["target"]),
                         (changed.dial_ip, changed.control_url, changed.home_endpoint))
        self.assertNotIn("joinKey", launch)
        self.assertNotIn("recovery", launch)
        self.assertEqual(base64.b64decode(launch["networkState"]), record.network_state)
        updated = self.session.saved_record()
        for field in ("bearer", "stable_node_id", "profile_id", "hostname", "ca_der", "fingerprint",
                      "home_id", "control_plane_id", "connector_id", "network_state"):
            self.assertEqual(getattr(updated, field), getattr(record, field))
        self.assertEqual(launch["stableNodeID"], record.stable_node_id)
        self.assertEqual((updated.dial_ip, updated.control_url, updated.home_endpoint),
                         (changed.dial_ip, changed.control_url, changed.home_endpoint))
        self.assertEqual(self.session._pair_secret, "")
        self.assertEqual(len(self.requests()[before:]), 1)
        self.assertTrue(self.requests()[-1]["head"].startswith("GET /api/v1/health "))
        self.assertIn("x-happyranch-device-credential: " + record.bearer, self.requests()[-1]["head"].lower())
        self.session.stop()
        for field, value in (("home_id", "other"), ("control_plane_id", "other"),
                             ("connector_id", "other"), ("ca_der", b"other-ca")):
            with self.subTest(identity=field):
                (self.prefix / "launch").unlink(missing_ok=True)
                candidate = client.ClientSession(self.prefix)
                with self.assertRaisesRegex(client.ClientError, "^identityMismatch$"):
                    candidate.recover_address(record, client._codec.DecodedInvite(**(values | {field: value})))
                self.assertFalse((self.prefix / "launch").exists())
        for mode in ("identity-refused", "identity-changed"):
            with self.subTest(mode=mode):
                (self.prefix / "mode").write_text(mode)
                candidate = client.ClientSession(self.prefix)
                with self.assertRaisesRegex(client.ClientError, "^identityMismatch$"):
                    candidate.recover_address(record, changed)
                with self.assertRaises(client.ClientError):
                    candidate.saved_record()
        (self.prefix / "mode").unlink()
        (self.prefix / "reply").write_bytes(b'HTTP/1.1 403 Refused\r\nContent-Length: 30\r\n\r\n{"error": "revocation_denied"}')
        candidate = client.ClientSession(self.prefix)
        with self.assertRaisesRegex(client.ClientError, "^revoked$"):
            candidate.recover_address(record, changed)
        with self.assertRaises(client.ClientError):
            candidate.saved_record()

    def test_saved_state_refusals_and_identity(self) -> None:
        self.session.join(self.invite, save_intent=True)
        self.session.pair()
        self.session.complete()
        self.session.complete()
        record = self.session.saved_record()
        self.session.stop()
        values = {name: getattr(record, name) for name in record.__slots__}
        for data in (b"{}", b"x" * 65537, record.network_state.replace(b'"version": 1', b'"version": 2'),
                     record.network_state.replace(b'"test-control"', b'"another-control"'),
                     record.network_state.replace(b'"node-synthetic"', b'"another-node"'),
                     b'{"version":1,"version":1}'):
            with self.subTest(data_size=len(data)):
                (self.prefix / "launch").unlink(missing_ok=True)
                with self.assertRaisesRegex(client.ClientError, "^resumeUnavailable$"):
                    client.ClientSession.resume(self.prefix, client.SavedRecord(**(values | {"network_state": data})))
                self.assertFalse((self.prefix / "launch").exists())
        for mode in ("identity-refused", "identity-changed", "bad-state", "oversize-state"):
            with self.subTest(mode=mode):
                (self.prefix / "mode").write_text(mode)
                expected = "identityMismatch" if mode.startswith("identity-") else "resumeUnavailable"
                with self.assertRaisesRegex(client.ClientError, "^" + expected + "$"):
                    client.ClientSession.resume(self.prefix, record)
                self.assertEqual(list(self.runtime.iterdir()), [])

    def test_runtime_directory_refusals(self) -> None:
        alias = self.root / "alias"
        alias.symlink_to(self.runtime)
        for value in ("", "relative", str(alias), str(alias / "child"), str(self.runtime) + "/../runtime"):
            with self.subTest(value=value), patch.dict(os.environ, {"XDG_RUNTIME_DIR": value}):
                with self.assertRaises(client.ClientError):
                    client.ClientSession(self.prefix).join(self.invite)
        self.runtime.chmod(0o755)
        with self.assertRaises(client.ClientError):
            self.joined()
        self.assertFalse((self.prefix / "launch").exists())

    def test_malformed_ready_reaps(self) -> None:
        (self.prefix / "mode").write_text("bad-ready")
        with self.assertRaises(client.ClientError) as error:
            self.joined()
        self.assertEqual(str(error.exception), "joinUnavailable")
        self.assertIsNotNone(self.session._process.returncode)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_cancel_during_ready(self) -> None:
        (self.prefix / "mode").write_text("hang-ready")
        errors = []
        def join() -> None:
            try: self.joined()
            except client.ClientError as error: errors.append(str(error))
        worker = threading.Thread(target=join)
        worker.start()
        deadline = time.monotonic() + 3
        while not (self.prefix / "launch").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((self.prefix / "launch").exists())
        self.session.stop()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, ["joinUnavailable"])
        self.assertIsNone(self.session._node)
        self.assertIsNotNone(self.session._process.returncode)

    def test_force_kill_reports_uncertain_cleanup(self) -> None:
        (self.prefix / "mode").write_text("ignore-stop")
        self.joined()
        deadline = time.monotonic() + 2
        while not (self.prefix / "ignoring").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        start = time.monotonic()
        with self.assertRaisesRegex(client.ClientError, "^cleanupIncomplete$"):
            self.session.stop()
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(self.session._process.returncode, -9)
        with self.assertRaises(client.ClientError): self.session.stop()
        self._cleanups = [entry for entry in self._cleanups if entry[0] != self.session.stop]

    def test_pair_complete_health_custody(self) -> None:
        self.paired()
        self.session.health()
        requests = self.requests()
        self.assertEqual(requests[0]["body"], self.invite.pair_secret)
        self.assertEqual(requests[1]["body"], HANDLE)
        self.assertEqual(requests[2]["body"], HANDLE)
        self.assertIn(BEARER, requests[3]["head"])
        self.assertNotIn(BEARER, repr(self.session))
        self.assertNotIn(HANDLE, repr(self.session))
        self.session.stop()
        self.assertEqual(self.session._bearer, "")
        self.assertEqual(self.session._handle, "")

    def test_strict_pair_reply_and_no_replay(self) -> None:
        self.joined()
        good = {"state": "pending-approval", "completion_handle": HANDLE,
                "comparison_phrase": "pair-1111-2222-3333-4444", "expires_at": (self.prefix / "expiry").read_text()}
        bodies = [json.dumps(good | {key: value}).encode() for key, value in
                  (("extra", "untrusted"), ("completion_handle", True), ("expires_at", "bad"),
                   ("expires_at", "2999-01-01T00:00:00Z"))]
        bodies += [b'[]', json.dumps(good).replace('"state":', '"state":"duplicate","state":').encode()]
        for body in bodies:
            (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            with self.subTest(body=body), self.assertRaises(client.ClientError): self.session.pair()
            with self.assertRaises(client.ClientError): self.session.pair()
            self.session.stop()
            self.session = client.ClientSession(self.prefix)
            self.addCleanup(self.session.stop)
            self.joined()
        self.assertNotIn(self.invite.pair_secret, repr(client.ClientError("protocol")))

    def test_complete_and_health_refusals(self) -> None:
        self.paired()
        for status, code, expected in ((403, "revocation_denied", "revoked"),
                                       (503, "daemon_unavailable", "daemonUnavailable"),
                                       (403, "pairing_denied", "accessUnavailable")):
            body = json.dumps({"error": code}).encode()
            (self.prefix / "reply").write_bytes(f"HTTP/1.1 {status} Result\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            with self.subTest(code=code), self.assertRaisesRegex(client.ClientError, "^" + expected + "$"):
                self.session.health()
        for reply in (b"Content-Length: 0\r\nContent-Length: 1\r\n\r\nx",
                      b"Content-Length: 8193\r\n\r\n", b"Content-Length: 5\r\n\r\nx"):
            (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\n" + reply)
            with self.subTest(reply=reply), self.assertRaises(client.ClientError): self.session.health()
        self.session.stop()
        (self.prefix / "reply").unlink()
        self.session = client.ClientSession(self.prefix)
        self.addCleanup(self.session.stop)
        self.joined()
        self.session.pair()
        body = b'{"credential":"NOT-A-CREDENTIAL"}'
        (self.prefix / "reply").write_bytes(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        with self.assertRaises(client.ClientError): self.session.complete()
        with self.assertRaises(client.ClientError): self.session.complete()
        self.assertEqual(self.session._bearer, "")

    def test_native_response_framing_refusals(self) -> None:
        self.paired()
        for headers in (b"Content-Length: 0\r\nContent-Length: 0",
                        b"Content-Length: 0\r\nContent-Length: 1",
                        b"Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked",
                        b"Content-Length: 0\r\nTransfer-Encoding: chunked",
                        b"Connection: close\r\nConnection: keep-alive",
                        b"Upgrade: websocket\r\nUpgrade: other"):
            (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n\r\n0\r\n\r\n")
            with self.subTest(headers=headers), self.assertRaisesRegex(client.ClientError, "^protocol$"):
                self.session.health()

    def test_native_headers_http_and_upload(self) -> None:
        self.paired()
        response = self.call("POST", "/upload", {"Authorization":"Bearer JS-CANARY",
            "X-HappyRanch-Device-Credential":"SPOOF-CANARY", "X-Tailscale-User":"ID-CANARY",
            "Connection":"close, x-hide", "X-Hide":"HOP-CANARY"}, b"body")
        self.assertEqual(response.status,200)
        response.close()
        forwarded = self.requests()[-1]
        for canary in ("JS-CANARY", "SPOOF-CANARY", "ID-CANARY", "HOP-CANARY"):
            self.assertNotIn(canary,forwarded["head"])
        self.assertEqual(forwarded["head"].count(BEARER),1)
        self.assertEqual(forwarded["body"],"body")
        self.assertFalse(hasattr(self.session,"open_runtime"))
        self.assertFalse(hasattr(client._runtime,"RuntimeProxy"))

    def test_sse_upgrade_refusal_and_stream_stop(self) -> None:
        self.paired()
        response = self.call("GET","/events",deadline=time.monotonic() + 3)
        frame = b""
        while not frame.endswith(b"\n\n"):
            self.assertLess(len(frame),len(b"data: x\n\n"))
            part = response.read1(len(b"data: x\n\n") - len(frame))
            self.assertTrue(part,"SSE ended before the frame delimiter")
            frame += part
            (self.prefix / "sse-prefix-read").touch()
        self.assertEqual(frame,b"data: x\n\n")
        self.assertEqual(response.read1(),b"")
        response.close()
        with self.assertRaisesRegex(client.ClientError,"^protocol$"):
            self.call("GET","/ws")  # an unsolicited upgrade never becomes a tunnel
        response = self.call("GET","/hold")
        self.assertEqual(response.status,200)
        start = time.monotonic()
        self.session.stop()
        self.assertLess(time.monotonic()-start,5)
        self.assertEqual(response.read1(),b"")
        self.assertFalse(self.session._streams)

    def test_bad_structured_request_never_dials(self) -> None:
        self.paired()
        before = len(self.requests())
        for method,path,headers in (("GET\r\nX:","/bad",{}), ("GET","//evil",{}),
                                     ("GET","/bad#fragment",{}), ("GET","/bad",{"x-a":"bad\r\n"})):
            with self.subTest(path=path), self.assertRaises(client.ClientError):
                self.call(method,path,headers)
        self.assertEqual(len(self.requests()),before)

    def test_mixed_helper_version_refuses_without_fallback(self) -> None:
        (self.prefix / "mode").write_text("old-version")
        with self.assertRaises(client.ClientError): self.joined()
        self.assertEqual(self.session._process.returncode, 0, "Version refusal must reap cleanly")
        self.assertEqual(list(self.runtime.iterdir()),[])

    def test_installed_isolated_import(self) -> None:
        desktop = self.prefix / "share/happyranch/desktop"
        desktop.mkdir(parents=True)
        for name in ("client_session.py", "client_runtime.py", "client_pipe.py"):
            shutil.copyfile(Path(__file__).with_name(name), desktop / name)
        shutil.copyfile(ROOT / "runtime/remote_access/invite_v2.py", desktop / "invite_v2.py")
        result = subprocess.run(["/usr/bin/python3", "-I", "-B", str(desktop / "client_session.py")],
                                capture_output=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
