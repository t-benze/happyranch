"""Standalone source ASGI + private TLS checks. No daemon lifespan or provider traffic."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

import certifi
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from runtime.remote_access.allowlist import AllowEntry, AllowList
from scripts.test_agent_retirement import fixture, PREFIX
from scripts.test_org_secrets import MemoryKeyring, publication_state

ROUTE = PREFIX + "/settings/memory/test"
SAMPLE = "The orchard opens at dawn."
OPENAI = "api.openai.com"
QWEN = {
    "beijing": "dashscope.aliyuncs.com",
    "singapore": "dashscope-intl.aliyuncs.com",
    "hong-kong": "cn-hongkong.dashscope.aliyuncs.com",
}
HOST = "orchard.test"
PUBLIC = "93.184.216.34"
MARKER = 0.734159267


def certificate(root: Path) -> ssl.SSLContext:
    # Ephemeral, trusted only by the isolated client. No system trust changes.
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, HOST)])
    now = datetime.now(timezone.utc)
    names = [HOST, "second.test", OPENAI, *QWEN.values()]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), False)
            .sign(key, hashes.SHA256()))
    public = root / "ca.pem"
    public.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    with tempfile.NamedTemporaryFile(dir=root) as private:
        private.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
        private.flush()
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(public, private.name)
    return server


def reply(model="orchard-v1", vector=None, index=0):
    return {"model": model, "data": [{"embedding": [MARKER, -1] if vector is None else vector, "index": index}]}


class MemoryConnection(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(root), "PATH": os.environ["PATH"], "TMPDIR": str(root),
            "HTTPS_PROXY": "http://forbidden.test", "OPENAI_API_KEY": uuid4().hex,
            "DASHSCOPE_API_KEY": uuid4().hex, "SSLKEYLOGFILE": str(root / "forbidden.log"),
        }, clear=True))
        ring = MemoryKeyring()
        self.enterContext(patch.object(OSKeyring, "read", lambda b: ring.read(b)))
        self.enterContext(patch.object(OSKeyring, "create", lambda b: ring.create(b)))
        self.ring = ring
        self.keys = [uuid4().hex, uuid4().hex]
        self.payload = dict(provider="custom", model="orchard-v1", api_key=self.keys[0],
                            base_url="https://orchard.test/one")
        self.requests = []
        self.attempts = []
        self.resolutions = []
        self.answers = [PUBLIC]
        self.peer = PUBLIC
        self.chunked = False
        self.status = 200
        self.body = json.dumps(reply()).encode()
        self.extra = b""
        self.release = asyncio.Event()
        self.release.set()
        self.arrived = asyncio.Event()
        self.finished = asyncio.Event()
        self.logs = []
        handler = logging.Handler()
        handler.emit = lambda record: self.logs.append(handler.format(record))
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)

        # Deny all IP egress at the socket boundary. Map only this test's
        # preselected IP/port pairs to the three private TLS listeners.
        ports = {}
        connect, getpeername = socket.socket.connect, socket.socket.getpeername

        def resolve(host, port, *args, **kwargs):
            self.resolutions.append(host)
            if host == "offline.test":
                raise socket.gaierror(self.keys[0])
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in self.answers]

        def dial(sock, address):
            self.attempts.append(address)
            if address not in ports:
                raise OSError("unregistered destination")
            return connect(sock, ("127.0.0.1", ports[address]))

        def peername(sock):
            addr = getpeername(sock)
            for (_, port), local in ports.items():
                if addr == ("127.0.0.1", local):
                    return self.peer, port
            return addr

        self.enterContext(patch.object(socket, "getaddrinfo", resolve))
        self.enterContext(patch.object(socket.socket, "connect", dial))
        self.enterContext(patch.object(socket.socket, "connect_ex", side_effect=OSError))
        self.enterContext(patch.object(socket.socket, "sendto", side_effect=OSError))
        self.enterContext(patch.object(socket.socket, "getpeername", peername))
        server = certificate(root)
        self.original_ca = certifi.where
        self.enterContext(patch("certifi.where", return_value=str(root / "ca.pem")))
        for port in (443, 8443, 8444):
            listener = await asyncio.start_server(
                lambda r, w, p=port: self.serve(r, w, p), "127.0.0.1", 0, ssl=server)
            self.addAsyncCleanup(self.close_listener, listener)
            ports[PUBLIC, port] = listener.sockets[0].getsockname()[1]
        self.org, self.client = await self.enterAsyncContext(fixture(root / "installation"))
        self.before = publication_state(self.org)

    async def close_listener(self, listener):
        listener.close()
        await asyncio.wait_for(listener.wait_closed(), 2)
        self.assertFalse(listener.sockets)

    async def serve(self, reader, writer, port):
        try:
            lines = await reader.readuntil(b"\r\n\r\n")
            start, *headers = lines.strip().split(b"\r\n")
            pairs = [line.split(b": ", 1) for line in headers]
            fields = {k.lower(): v for k, v in pairs}
            data = await reader.readexactly(int(fields[b"content-length"]))
            self.requests.append((port, start, fields, json.loads(data), len(fields) == len(pairs)))
            self.arrived.set()
            await self.release.wait()
            writer.write(f"HTTP/1.1 {self.status} Result\r\n".encode() + self.extra)
            if self.chunked:
                writer.write(b"Transfer-Encoding: chunked\r\n\r\n")
                writer.write(f"{len(self.body):x}\r\n".encode() + self.body + b"\r\n0\r\n\r\n")
            else:
                writer.write(f"Content-Length: {len(self.body)}\r\n".encode()
                             + b"Content-Type: application/json\r\n\r\n" + self.body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            self.finished.set()

    def clean(self, response):
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertTrue(all(item not in response.text for item in (*self.keys, SAMPLE, str(MARKER))))

    async def post(self, payload=None):
        response = await self.client.post(ROUTE, json=self.payload if payload is None else payload)
        self.clean(response)
        return response

    def error(self, response, status, code):
        self.clean(response)
        self.assertEqual(response.status_code, status)
        self.assertTrue(response.json() == {"detail": {"code": code}})

    async def asyncTearDown(self):
        self.release.set()
        self.assertFalse((self.root / "forbidden.log").exists())
        for needle in (*self.keys, SAMPLE, str(MARKER)):
            self.assertFalse(any(needle in line for line in self.logs))
            self.assertFalse(any(needle.encode() in f.read_bytes() for f in self.root.rglob("*")
                                 if f.is_file() and not f.is_symlink()))

    async def initialize_settings(self):
        # First GET reconciles Shared Artifacts. Separate its own policy/audit
        # writes from Test, then compare all table rows, selected file trees and
        # dream queue size. Teardown separately scans logs and files for markers.
        self.assertEqual((await self.client.get(PREFIX + "/settings")).status_code, 200)
        current = publication_state(self.org)
        self.assertTrue(self.before[0] == current[0])
        changed = {name for name, rows in current[1].items() if self.before[1].get(name) != rows}
        self.assertTrue(all(k.startswith("shared_artifact_") or k in ("audit_log", "sqlite_sequence")
                            for k in changed))
        self.assertFalse(self.resolutions or self.attempts or self.requests)
        self.before = current

    async def test_owner_and_org(self):
        await self.initialize_settings()
        for token in ("", "Bearer session-only", "Bearer wrong"):
            req = self.client.build_request("POST", ROUTE, json=self.payload)
            del req.headers["Authorization"]
            if token:
                req.headers["Authorization"] = token
            req.headers.update({"X-Role": "founder", "X-Session-Id": "session-only"})
            self.error(await self.client.send(req), 401, "unauthorized")
        self.error(await self.client.post(ROUTE.replace("alpha", "unknown"), json=self.payload), 404, "not_found")
        state = self.client._transport.app.state.daemon
        with patch.object(state, "_attachment_swap_pending", True):
            self.error(await self.post(), 409, "org_unavailable")
        policy = json.loads(Path("runtime/remote_access/route_policy.json").read_text())
        remote = AllowList(tuple(AllowEntry(row["method"], row["path_template"]) for row in policy["allow"]))
        self.assertIsNotNone(remote.match("GET", PREFIX + "/settings"))
        self.assertIsNone(remote.match("POST", ROUTE))
        self.assertFalse(self.resolutions or self.attempts or self.requests)
        self.assertEqual((await self.post()).status_code, 200)
        self.assertEqual(len(self.requests), 1)
        self.assertTrue(self.before == publication_state(self.org))

    async def test_selected_wire(self):
        presets = [
            ({"provider": "openai", "model": "text-embedding-3-" + size}, OPENAI, "/v1", width)
            for size, width in (("small", 1536), ("large", 3072))
        ] + [
            ({"provider": "qwen", "region": region, "model": "text-embedding-v4"},
             host, "/compatible-mode/v1", 1024) for region, host in QWEN.items()
        ]
        for i, (payload, host, path, width) in enumerate(presets + [
            (self.payload, HOST, "/one", 2),
            (self.payload, HOST, "/two", 3),
            (self.payload, "second.test:8443", "/prefix/v1", 4),
        ]):
            with self.subTest(choice=i):
                key = uuid4().hex
                self.keys.append(key)
                if payload is self.payload:
                    payload = dict(payload, base_url=f"https://{host}{path}/")
                    self.error(await self.post({**payload, "api_key": ""}), 422, "invalid_request")
                self.body = json.dumps(reply(payload["model"], [MARKER] * width)).encode()
                response = await self.post(dict(payload, api_key=key))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json() == {"dimensions": width})
                self.assertEqual(len(self.requests), i + 1)
                port, start, fields, body, unique = self.requests[-1]
                self.assertEqual(port, 8443 if ":" in host else 443)
                self.assertTrue(unique and fields[b"authorization"] == b"Bearer " + key.encode())
                self.assertTrue(fields[b"host"] == host.encode() and fields[b"content-type"] == b"application/json")
                self.assertTrue(start == f"POST {path}/embeddings HTTP/1.1".encode())
                self.assertTrue(body == {"input": SAMPLE, "encoding_format": "float", "model": payload["model"]})
                self.assertTrue(self.resolutions[-1] == host.split(":")[0])
        self.assertEqual(len(self.attempts), 8)
        self.assertEqual(len(self.resolutions), 8)
        self.assertTrue(self.before == publication_state(self.org))

    async def test_closed_input_and_screening(self):
        for patch_body in ({"input": self.keys[1]}, {"consent": True}, {"api_key": None},
                           {"api_key": "bad\nkey"}, {"api_key": "synthetic-founder-token"},
                           {"api_key": "orchard"}, {"model": ""}, {"provider": "openai"},
                           {"region": "beijing"}, {"model": self.keys[0]}):
            self.error(await self.post({**self.payload, **patch_body}), 422, "invalid_request")
        for field in self.payload:
            self.error(await self.post({k: v for k, v in self.payload.items() if k != field}), 422, "invalid_request")
        raw = json.dumps(self.payload).encode()
        for body in (raw[:-1], b'{"model":"duplicate",' + raw[1:], b'[' * 1400):
            self.error(await self.client.post(ROUTE, content=body, headers={"Content-Type": "application/json"}),
                       422, "invalid_request")
        self.error(await self.post(dict(self.payload, api_key="z" * 17000)), 413, "request_too_large")
        store = store_for(self.org.root)
        store.mutate("create", "TEST_ONLY", "dawn", str(uuid4()))
        self.ring.locked = True  # retained usable key must still screen
        self.error(await self.post(), 409, "org_secret_content_refused")
        self.ring.locked = False
        store.mutate("replace", "TEST_ONLY", "orchard-v1", str(uuid4()))
        self.error(await self.post(), 409, "org_secret_content_refused")
        store.mutate("replace", "TEST_ONLY", self.keys[1], str(uuid4()))
        self.error(await self.post(dict(self.payload, api_key=self.keys[1])), 409, "org_secret_content_refused")
        with patch.object(store, "_key", None):
            self.error(await self.post(), 503, "screening_unavailable")
        with patch.object(store, "content_snapshot", side_effect=OSError(self.keys[0])):
            self.error(await self.post(), 503, "screening_unavailable")
        self.assertFalse(self.resolutions or self.attempts or self.requests)
        self.assertEqual((await self.post()).status_code, 200)

    async def test_destination_and_tls(self):
        for base in ("http://orchard.test", "https://user@orchard.test", "https://orchard.test:0",
                     "https://orchard.test/%2f", "https://orchard.test/a/../b", "https://orchard.test?a=1",
                     "https://orchard.test#fragment", "https://orchard.test\\bad", "https://localhost"):
            self.error(await self.post(dict(self.payload, base_url=base)), 422, "unsafe_destination")
        self.assertFalse(self.resolutions)
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1",
                   "::ffff:127.0.0.1", "fc00::1", "64:ff9b::a00:1", "2002:7f00:1::"):
            self.answers = [PUBLIC, ip]
            self.error(await self.post(), 422, "unsafe_destination")
        self.assertFalse(self.attempts)
        self.answers = [PUBLIC]
        self.peer = "127.0.0.1"
        self.error(await self.post(), 422, "unsafe_destination")
        self.peer = PUBLIC
        self.error(await self.post(dict(self.payload, base_url="https://other.test")), 502, "tls_error")
        with patch("certifi.where", self.original_ca):
            self.error(await self.post(), 502, "tls_error")
        self.error(await self.post(dict(self.payload, base_url="https://offline.test")), 502, "connection_failed")
        self.assertFalse(self.requests)
        self.assertEqual((await self.post()).status_code, 200)
        self.assertEqual(len(self.requests), 1)

    async def test_reply_contract(self):
        row = reply()["data"][0]
        malformed = [b'bad', b'[]', b'{"choices":[]}', b'{"model":"other",' + json.dumps(reply()).encode()[1:],
                     b'x' * 300000, json.dumps(reply("different")).encode()]
        malformed += [json.dumps(dict(reply(), data=items)).encode()
                      for items in ([], [row, row], [{"embedding": [1]}])]
        malformed += [json.dumps(reply(index=i)).encode() for i in (True, 1, 0.0, "0")]
        malformed += [json.dumps(reply(vector=values)).encode() for values in (
            [], [0, 0], [False, 1], ["1"], [None], [float("nan")], [float("inf")],
            [1.6e308, 1.6e308], [1] * 8193)]
        for i, body in enumerate(malformed):
            with self.subTest(case=i):
                self.body = body
                self.error(await self.post(), 502, "incompatible_service")
        self.body = json.dumps(reply("text-embedding-3-small")).encode()
        self.error(await self.post(dict(provider="openai", model="text-embedding-3-small",
                                        api_key=self.keys[0])), 502, "incompatible_service")
        self.chunked = True
        self.body = b" " * 270000 + json.dumps(reply()).encode()
        self.error(await self.post(), 502, "incompatible_service")
        self.body = json.dumps(reply()).encode()
        self.assertEqual((await self.post()).status_code, 200)
        self.assertEqual(len(self.requests), len(malformed) + 3)
        self.assertTrue(self.before == publication_state(self.org))

    async def test_single_send_errors(self):
        self.body = json.dumps({"echo": self.keys[0], "text": SAMPLE, "data": [MARKER]}).encode()
        for i, (status, code) in enumerate(((401, "invalid_key"), (403, "invalid_key"),
                                           (429, "quota"), (503, "service_unavailable"),
                                           (404, "incompatible_service"), (307, "incompatible_service"),
                                           (308, "incompatible_service"))):
            self.status = status
            location = "/two" if status == 307 else "https://second.test:8444/receiver"
            self.extra = f"Location: {location}\r\n".encode()
            self.error(await self.post(), 502, code)
            self.assertEqual(len(self.requests), i + 1)
            self.assertEqual(len(self.attempts), i + 1)
        self.assertTrue(self.before == publication_state(self.org))

    async def test_stall_and_cancel(self):
        await self.initialize_settings()
        # Cancellation while the native resolver is still running cannot
        # progress to a socket after the worker finally returns.
        entered, resume, returned = threading.Event(), threading.Event(), threading.Event()
        original = socket.getaddrinfo

        def stalled(*args, **kwargs):
            entered.set()
            resume.wait(2)
            returned.set()
            return original(*args, **kwargs)

        with patch.object(socket, "getaddrinfo", stalled):
            pending = asyncio.create_task(self.post())
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                self.assertFalse(returned.is_set())
                pending.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await pending
            finally:
                resume.set()
                self.assertTrue(await asyncio.to_thread(returned.wait, 1))
        self.assertFalse(self.attempts)
        for cancel in (True, False):
            self.release.clear()
            self.finished.clear()
            self.arrived.clear()
            loop = asyncio.get_running_loop()
            start = loop.time()
            task = asyncio.create_task(self.post())
            try:
                await asyncio.wait_for(self.arrived.wait(), 2)
                heartbeat = asyncio.Event()
                loop.call_later(0.01, heartbeat.set)
                read = await asyncio.wait_for(self.client.get(PREFIX + "/settings"), 1)
                self.assertEqual(read.status_code, 200)
                await asyncio.wait_for(heartbeat.wait(), 1)
                self.assertFalse(task.done())
                if cancel:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    self.error(await asyncio.wait_for(task, 6), 504, "timeout")
                    elapsed = loop.time() - start
                    self.assertLess(elapsed, 6)
                    print(f"stalled Test returned in {elapsed:.3f}s")
            finally:
                self.release.set()
                await asyncio.wait_for(self.finished.wait(), 1)
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(self.before == publication_state(self.org))
