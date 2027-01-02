"""Standalone source ASGI + private TLS checks. No daemon lifespan or provider traffic."""
from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import multiprocessing
import os
from pathlib import Path
from typing import Any
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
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


def cold_read(ring: MemoryKeyring, roots: tuple[Path, Path], expected: tuple[str, str]) -> None:
    """Fresh interpreter, no previous process state. Compare in memory only."""
    from runtime.infrastructure.memory_consent import ConsentError, open_consent, snapshot
    from runtime.org_secrets.names import SecretError
    first = "memory-v1:" + OSKeyring(roots[0]).account

    def read(backend: OSKeyring) -> bytes | None:
        if locked and backend.account == first:
            raise SecretError("key_locked", 423)
        return ring.read(backend)

    with patch.object(OSKeyring, "read", read), patch.object(OSKeyring, "create", side_effect=AssertionError):
        for locked in (True, False):
            for i, root in enumerate(roots):
                try:
                    current, _ = open_consent(root, snapshot(root))
                except ConsentError as exc:
                    if not (locked and i == 0 and exc.code == "storage_unavailable"):
                        raise AssertionError from None
                else:
                    if (locked and i == 0) or current is None or current.api_key != expected[i]:
                        raise AssertionError


def cold_authority(ring: MemoryKeyring, root: Path, key: str, old: dict, original: bytes) -> None:
    from runtime.infrastructure.memory_consent import open_consent, snapshot
    with patch.object(OSKeyring, "read", lambda backend: ring.read(backend)):
        data = snapshot(root)
        current, _ = open_consent(root, data)
        if (data != original or current is None or current.api_key != key
                or current.model_dump(exclude={"api_key"}) != old
                or list((root / "secrets").glob(".memory-*"))):
            raise AssertionError("cold authority changed")


def cold_index(ring: MemoryKeyring, root: Path, expected: list[str] | None,
               revisions: dict[str, str] | None = None, agent: str = "worker") -> None:
    """Independent local disk observer. No queue, network or project database."""
    import struct
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    account = "memory-v1:" + OSKeyring(root).account
    aes = AESGCM(ring.keys[account])
    folder = root / "secrets"
    sealed = (folder / "memory-v1.bin").read_bytes()
    if expected is None:
        if len(sealed) != 33 or sealed[:1] != b"D" or list(folder.glob("memory-index-*")):
            raise AssertionError("revoked work survived")
        return
    saved = json.loads(aes.decrypt(sealed[1:13], sealed[13:], account.encode()))
    grant = saved["grants"][agent]
    def read(suffix):
        name = f"memory-index-{grant['id']}-{suffix}"
        binding = b"\0".join((b"memory-index-v1", account.encode(), agent.encode(),
            json.dumps(saved["connection"], separators=(",", ":")).encode(),
            json.dumps(grant, separators=(",", ":")).encode(), name.encode()))
        data = (folder / name).read_bytes()
        return aes.decrypt(data[:12], data[12:], binding)
    records = json.loads(read("ledger"))["records"]
    if revisions is not None and {mid: r["revision"] for mid, r in records.items()} != revisions:
        raise AssertionError("unexpected persisted revision")
    if [r["state"] for r in records.values()] != expected:
        raise AssertionError("unexpected persisted progress")
    for record in records.values():
        if record["state"] == "usable" and struct.unpack("!2d", read(record["attempt"])) != (MARKER, -1):
            raise AssertionError("wrong vector")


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

    async def status_for(self, client: Any = None, prefix: str = PREFIX) -> dict:
        result = await (client or self.client).get(prefix + "/settings/memory/status")
        self.assertEqual(result.status_code, 200)
        self.clean(result)
        return result.json()

    async def action(self, name: str, body: dict, client: Any = None,
                     prefix: str = PREFIX, expected: int = 200) -> dict:
        before = len(self.requests)
        result = await (client or self.client).post(prefix + "/settings/memory/" + name, json=body)
        self.assertEqual(result.status_code, expected, name)
        self.clean(result)
        self.assertEqual(len(self.requests), before)
        return result.json()

    async def review(self, payload: dict | None = None, client: Any = None, prefix: str = PREFIX,
                     revision: str | None = None) -> dict:
        selection = payload or self.payload
        revision = revision or (await self.status_for(client, prefix))["revision"]
        before = len(self.requests)
        result = await (client or self.client).post(prefix + "/settings/memory/test", json=selection,
                                                    headers={"X-Memory-Revision": revision})
        self.assertEqual(result.status_code, 200)
        self.clean(result)
        self.assertEqual(len(self.requests), before + 1)
        _, start, headers, data, unique = self.requests[-1]
        self.assertTrue(unique and headers[b"authorization"] == b"Bearer " + selection["api_key"].encode())
        self.assertTrue(data == {"input": SAMPLE, "model": selection["model"], "encoding_format": "float"})
        self.assertEqual(result.json()["dimensions"], 2)
        self.assertTrue(set(result.json()) == {"dimensions", "proof"})
        return dict(selection=selection, revision=revision, agents=["worker"], **result.json())

    def persisted(self, org: Any, expected_key: str) -> dict:
        # Independently open the actual file, including the AEAD installation binding.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        account = "memory-v1:" + OSKeyring(org.root).account
        sealed = (org.root / "secrets/memory-v1.bin").read_bytes()
        self.assertTrue(expected_key.encode() not in sealed)
        self.assertEqual(sealed[:1], b"M")
        plain = AESGCM(self.ring.keys[account]).decrypt(sealed[1:13], sealed[13:], account.encode())
        data = json.loads(plain)
        self.assertTrue(data.pop("api_key") == expected_key)
        return data

    async def note(self, number, agent="worker", *, update=None, text=None, client=None, prefix=PREFIX):
        route = prefix + "/agents/" + agent + "/memory/entries/"
        data = dict(slug=f"fruit-{number}", topic="metadata", title=f"Harvest {number}",
                    tags=["metadata"], body=text or f"Orchard {number}")
        response = await (client or self.client).request(
            "PUT" if update else "POST", route + (update or ""), json=data)
        self.assertEqual(response.status_code, 200 if update else 201)
        return response.json()["id"]

    async def history(self, action, active, agent="worker", expected=200, **extra):
        result = await self.client.post(PREFIX + "/settings/memory/" + action,
            json=dict(revision=active["revision"], agent=agent, **extra))
        self.assertEqual(result.status_code, expected, action)
        self.clean(result)
        self.assertNotIn("Orchard", result.text)
        return result.json()

    async def progress(self, active, agent="worker", **expected):
        async with asyncio.timeout(4):
            while True:
                result = await self.history("progress", active, agent)
                if all(result[k] == v for k, v in expected.items()):
                    return result
                await asyncio.sleep(.02)

    def wire(self, expected, key=0, path=b"/one/embeddings"):
        notes = [req for req in self.requests if req[3]["input"] != SAMPLE]
        self.assertEqual(len(notes), len(expected))
        for (_, start, headers, data, unique), value in zip(notes, expected):
            self.assertTrue(unique and headers[b"authorization"] == b"Bearer " + self.keys[key].encode())
            self.assertTrue(start == b"POST " + path + b" HTTP/1.1")
            self.assertTrue(data == dict(input=value, model="orchard-v1", encoding_format="float"))

    async def test_creation_witness(self):
        tick = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch("runtime.infrastructure.learnings_store.command_time", return_value=tick):
            a = await self.action("confirm", await self.review())
            await self.note(1)
            await self.note(1, "other")
            await self.progress(a, usable=1)
            both = await self.action("change", dict(revision=a["revision"], agents=["worker", "other"]))
            await self.note(2, "other", update="LRN-001")
            await self.note(3, update="LRN-001")
            await self.progress(both, usable=1, pending=0)
            await self.note(4, "other")
            await self.progress(both, "other", usable=1)
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (1, 3, 4)])
        self.assertEqual(len(self.requests), 4)
        with closing(sqlite3.connect(self.org.db.db_path)) as reader:
            self.assertEqual(reader.execute(
                "SELECT count(*) FROM audit_log WHERE action IN ('memory_read','memory_search')").fetchone()[0], 0)

    async def test_history_stop_retry(self):
        for n in range(1, 6):
            await self.note(n)
        active = await self.action("confirm", await self.review())
        preview = await self.history("preview", active)
        self.assertEqual(preview["eligible"], 5)
        self.assertTrue(preview["charge_warning"] and preview["connection"] == active["connection"])
        await self.history("cancel", active)
        await self.history("start", active, expected=409, proof=preview["proof"])
        preview = await self.history("preview", active)
        await self.note(6, update="MEM-001")
        await self.history("start", active, expected=409, proof=preview["proof"])
        self.assertEqual(len(self.requests), 1)
        preview = await self.history("preview", active)
        original = self.serve
        # Vary HTTP outcome at the actual TLS receiver, only after the first two successes.
        async def responses(reader, writer, port):
            if len(self.requests) == 3:
                self.status = 429
            elif len(self.requests) == 4:
                self.status = 200
                self.release.clear()
            await original(reader, writer, port)
        with patch.object(self, "serve", responses):
            await self.history("start", active, proof=preview["proof"])
            async with asyncio.timeout(3):
                while len(self.requests) != 5:
                    await asyncio.sleep(.01)
            self.assertFalse(self.release.is_set())
            self.assertEqual((await asyncio.wait_for(self.client.get(PREFIX + "/settings"), 1)).status_code, 200)
            stopped = await self.history("stop", active)
            self.assertEqual([stopped[k] for k in ("usable", "failed", "unfinished")], [2, 1, 2])
            self.release.set()
        await self.progress(active, usable=2, failed=1, unfinished=2, pending=0)
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (6, 2, 3, 4)])
        await self.cold_check(["usable", "usable", "failed", "unfinished", "unfinished"])
        await asyncio.gather(*(self.history("retry", active, proof=stopped["retry_proof"]) for _ in range(2)))
        await self.progress(active, usable=3, unfinished=2)
        self.assertEqual(len(self.requests), 6)
        preview = await self.history("preview", active)
        self.assertEqual(preview["eligible"], 2)
        await self.history("start", active, proof=preview["proof"])
        await self.progress(active, usable=5, pending=0)
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (6, 2, 3, 4, 3, 4, 5)])
        empty = await self.history("preview", active)
        self.assertTrue(empty["eligible"] == 0 and empty["proof"] is None)

    async def drain(self, org=None):
        from runtime.daemon.memory_index import index_for
        async with asyncio.timeout(6):
            await asyncio.gather(*list(index_for(org or self.org).tasks))

    def derived(self, grant=None, org=None):
        return list(((org or self.org).root / "secrets").glob(f"memory-index-{grant or '*'}-*"))

    async def test_edit_during_retirement(self) -> None:
        import hashlib
        from runtime.daemon import memory_index
        from runtime.infrastructure.memory_index import open_scope

        route = PREFIX + "/agents/worker/memory/entries/"
        index = memory_index.index_for(self.org)
        original = memory_index.committed
        tick = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.enterContext(patch("runtime.infrastructure.learnings_store.command_time", return_value=tick))
        clock = self.enterContext(patch("runtime.infrastructure.learnings_store.datetime", wraps=datetime))
        clock.now.return_value = tick
        expected = []
        commit = memory_index.Index.commit
        eligible = ("history", "poll", "queued", "overlap", "unpolled", "poll-active", "rename")
        interrupted = ("timeout", "cancel-active", "stop", "revoke", "absent", "rewrite",
                       "cancel-admission", "expire-admission", "poll-absent")
        for i, mode in enumerate(eligible + interrupted):
            n = 3*i + 1
            if mode == "history":
                mid = await self.note(n)
            active = await self.action("confirm", await self.review())
            scope = open_scope(self.org.root, "worker")
            before = len(self.requests)
            self.arrived.clear()
            self.release.clear()
            if mode == "queued":
                for _ in range(memory_index.MAX_CONCURRENT):
                    await index.slots.acquire()
            if mode == "history":
                preview = await self.history("preview", active)
                self.assertEqual(preview["eligible"], 1)
                await self.history("start", active, proof=preview["proof"])
            else:
                mid = await self.note(n)
            if mode != "queued":
                await asyncio.wait_for(self.arrived.wait(), 2)
                expected.append(n)
            sent = int(mode != "queued")
            self.assertEqual(len(self.requests) - before, sent)
            oldwork, = index.tasks
            audited, resume, admitting = asyncio.Event(), asyncio.Event(), asyncio.Event()
            staged, rename = asyncio.Event(), asyncio.Event()

            async def before_commit(*args: Any, **kwargs: Any) -> None:
                if mode == "rename" and "rename" in kwargs:
                    staged.set()
                    await rename.wait()
                await commit(*args, **kwargs)

            async def after_audit(*args: Any) -> None:
                if not audited.is_set():
                    audited.set()
                    await resume.wait()
                    admitting.set()
                await original(*args)

            with closing(sqlite3.connect(self.org.db.db_path)) as db:
                last = db.execute("SELECT max(id) FROM audit_log").fetchone()[0]

                def updates() -> list[tuple[str, str]]:
                    return [(agent, json.loads(data)["id"]) for agent, data in db.execute(
                        "SELECT agent, payload FROM audit_log WHERE action='memory_updated' AND id>? ORDER BY id",
                        (last,))]

                if mode == "poll":
                    refused = await self.client.put(route + mid, json=dict(
                        slug="fruit-2", title="Collision", body="Refused", topic="metadata"))
                    self.assertEqual(refused.status_code, 409)
                    self.assertEqual(updates(), [])
                    self.assertEqual(len(self.requests) - before, sent)
                with (patch.object(memory_index, "committed", after_audit),
                      patch.object(memory_index.Index, "commit", before_commit)):
                    if mode == "rename":
                        self.release.set()
                        await asyncio.wait_for(staged.wait(), 2)
                        self.assertTrue(any(p.suffix == ".tmp" for p in self.derived()))
                    put = asyncio.create_task(self.note(n+1, update="LRN-" + mid[4:]))
                    try:
                        await asyncio.wait_for(audited.wait(), 2)
                        self.assertEqual(updates(), [("worker", mid)])
                        self.assertEqual(len(index.active()), 1)
                        if mode == "queued":
                            for _ in range(memory_index.MAX_CONCURRENT):
                                index.slots.release()
                        polled = mode in ("poll-active", "cancel-active")
                        if polled:
                            self.assertEqual((await self.history("progress", active))["usable"], 0)
                            cold_index(self.ring, self.org.root, [])
                            if mode == "cancel-active":
                                oldwork.cancel()
                        rename.set()
                        if mode != "timeout":
                            self.release.set()
                        await asyncio.wait_for(asyncio.gather(oldwork, return_exceptions=True), 7)
                        self.assertEqual(oldwork.cancelled(), mode == "cancel-active")
                        if not oldwork.cancelled():
                            oldwork.result()
                        self.assertFalse(index.active() or put.done())
                        self.assertEqual(len(self.requests) - before, sent)
                        cold_index(self.ring, self.org.root, [] if polled else ["pending"])
                        if mode in ("poll", "poll-absent", "overlap", "stop", "revoke",
                                    "cancel-admission", "expire-admission"):
                            status = await self.history("progress", active)
                            self.assertEqual((status["usable"], status["pending"]), (0, 0))
                            cold_index(self.ring, self.org.root, [])
                        final = n+1
                        if mode == "overlap":
                            final = n+2
                            response = await self.client.put(route.replace("/memory/", "/learnings/") + mid,
                                json=dict(slug=f"fruit-{final}", topic="metadata", title=f"Harvest {final}",
                                          body=f"Orchard {final}"))
                            self.assertEqual(response.status_code, 200)
                            self.assertEqual(updates(), [("worker", mid)] * 2)
                        elif mode == "stop":
                            await self.history("stop", active)
                        elif mode == "revoke":
                            await self.action("disable", dict(revision=active["revision"]))
                            cold_index(self.ring, self.org.root, None)
                            active = await self.action("confirm", await self.review())
                            before += 1  # New Test request, same destination.
                        elif mode in ("absent", "poll-absent"):
                            ledger, = self.derived()
                            self.assertTrue(ledger.name.endswith("-ledger"))
                            ledger.unlink()
                        elif mode == "rewrite":
                            path = scope.memory / f"{mid}-fruit-{final}.md"
                            path.write_bytes(path.read_bytes())
                        elif mode in ("cancel-admission", "expire-admission"):
                            async with index.screening:
                                resume.set()
                                await asyncio.wait_for(admitting.wait(), 1)
                                if mode == "cancel-admission":
                                    put.cancel()
                                    with self.assertRaises(asyncio.CancelledError):
                                        await put
                                else:
                                    self.assertEqual(await asyncio.wait_for(put, 2), mid)
                    finally:
                        rename.set()
                        self.release.set()
                        resume.set()
                        if not put.cancelled():
                            self.assertEqual(await put, mid)
                if mode in interrupted:
                    # A later edit must not inherit abandoned evidence.
                    await self.drain()
                    with self.subTest(mode=mode, step="first PUT"):
                        self.assertEqual(len(self.requests) - before, sent)
                    final = n+2
                    self.assertEqual(await self.note(final, update=mid), mid)
                    self.assertEqual(updates(), [("worker", mid)] * 2)
            await self.drain()
            latest = await self.client.get(route + mid)
            self.assertEqual(latest.status_code, 200)
            data = latest.json()
            self.assertTrue(data["authored_at"] == data["updated_at"] and data["slug"] == f"fruit-{final}"
                            and data["title"] == f"Harvest {final}" and f"Orchard {final}" in data["body"])
            hits = await self.client.post(route + "search", json={"query": f"Orchard {final}"})
            self.assertTrue(hits.status_code == 200 and any(h["id"] == mid for h in hits.json()["hits"]))
            delta = len(self.requests) - before - sent
            print(mode, "N before edit", sent, "audit(s)", final-n, "GET/search 200, successor N", delta)
            with self.subTest(mode=mode):
                self.assertEqual(delta, int(mode in eligible))
                if mode in eligible:
                    path = scope.memory / f"{mid}-fruit-{final}.md"
                    await self.cold_check(["usable"], {mid: hashlib.sha256(path.read_bytes()).hexdigest()})
                    self.assertEqual(len(self.derived()), 2)
                elif mode in ("absent", "poll-absent", "revoke"):
                    self.assertFalse(self.derived())
                else:
                    cold_index(self.ring, self.org.root, ["pending"] if mode in ("timeout", "rewrite") else [])
                status = await self.history("progress", active)
                self.assertEqual((status["usable"], status["pending"]), (int(mode in eligible), 0))
            if mode in eligible:
                expected.append(final)
            await self.action("disable", dict(revision=active["revision"]))
        self.wire([f"Harvest {i}\nOrchard {i}\n" for i in expected])

    async def test_timeout_during_history(self) -> None:
        import hashlib
        from runtime.daemon import memory_index
        from runtime.infrastructure import memory_embeddings
        from runtime.infrastructure.memory_index import open_scope

        route = PREFIX + "/agents/worker/memory/entries/"
        index = memory_index.index_for(self.org)
        mid = await self.note(1)
        second = await self.note(2)
        original = memory_index.committed
        expected = []
        for n, mode in ((1, "queued-504"), (3, "queued-deadline"), (5, "504"),
                        (7, "deadline"), (9, "poll-absent")):
            active = await self.action("confirm", await self.review())
            preview = await self.history("preview", active)
            self.assertEqual(preview["eligible"], 2)
            memory = open_scope(self.org.root, "worker").memory
            revisions = {key: hashlib.sha256((memory / f"{key}-fruit-{i}.md").read_bytes()).hexdigest()
                         for key, i in ((mid, n), (second, 2))}
            before = len(self.requests)
            self.arrived.clear()
            self.release.clear()
            # Fit the real exchange deadline inside the queued PUT's one-second budget.
            budget = .5 if mode == "queued-deadline" else memory_embeddings.TIMEOUT_SECONDS
            with patch.object(memory_embeddings, "TIMEOUT_SECONDS", budget):
                await self.history("start", active, proof=preview["proof"])
                await asyncio.wait_for(self.arrived.wait(), 2)
            batch, = index.tasks
            expected.append(f"Harvest {n}\nOrchard {n}\n")
            self.assertTrue(self.requests[-1][3]["input"] == expected[-1])
            audited, resume = asyncio.Event(), asyncio.Event()

            async def delayed(*args: Any) -> None:
                audited.set()
                await resume.wait()
                await original(*args)

            with closing(sqlite3.connect(self.org.db.db_path)) as db, patch.object(memory_index, "committed", delayed):
                last = db.execute("SELECT max(id) FROM audit_log").fetchone()[0]
                put = asyncio.create_task(self.note(n+2, update=mid))
                try:
                    await asyncio.wait_for(audited.wait(), 2)
                    rows = db.execute("SELECT agent, payload FROM audit_log WHERE action='memory_updated' AND id>?",
                                      (last,))
                    self.assertEqual([(agent, json.loads(data)["id"]) for agent, data in rows], [("worker", mid)])
                    self.arrived.clear()
                    if mode.startswith("queued-"):
                        # Lock FIFO: the audited PUT must run before timeout settlement.
                        async with index.screening, asyncio.timeout(.9):
                            resume.set()
                            while not index.screening._waiters:
                                await asyncio.sleep(.001)
                            self.assertEqual(len(index.screening._waiters), 1)
                            if mode == "queued-504":
                                self.status = 504
                                self.release.set()
                            while len(index.screening._waiters) < 2:
                                await asyncio.sleep(.001)
                            self.assertFalse(batch.done() or put.done())
                            self.status = 200
                            self.release.set()
                    elif mode == "poll-absent":
                        self.release.set()
                        await batch
                        cold_index(self.ring, self.org.root, ["pending", "usable"], revisions)
                        self.assertEqual((await self.history("progress", active))["usable"], 1)
                        cold_index(self.ring, self.org.root, ["usable"], {second: revisions[second]})
                        ledger, = (p for p in self.derived() if p.name.endswith("-ledger"))
                        ledger.unlink()
                    else:
                        # The second request keeps the same batch alive after timeout.
                        if mode == "504":
                            self.status = 504
                            self.release.set()
                            self.release = asyncio.Event()
                        await asyncio.wait_for(self.arrived.wait(), 7)
                        self.status = 200
                        self.assertTrue(self.requests[-1][3]["input"] == "Harvest 2\nOrchard 2\n")
                        self.assertFalse(put.done())
                        cold_index(self.ring, self.org.root, ["pending", "pending"], revisions)
                    expected.append("Harvest 2\nOrchard 2\n")
                    resume.set()
                    self.assertEqual(await put, mid)
                finally:
                    self.status = 200
                    self.release.set()
                    resume.set()
                    await put
            await self.drain()
            latest = await self.client.get(route + mid)
            self.assertEqual(latest.status_code, 200)
            self.assertEqual(latest.json()["slug"], f"fruit-{n+2}")
            hits = await self.client.post(route + "search", json={"query": f"Orchard {n+2}"})
            self.assertTrue(hits.status_code == 200 and any(h["id"] == mid for h in hits.json()["hits"]))
            with self.subTest(mode=mode):
                count = len(self.requests) - before
                inputs = [r[3]["input"] for r in self.requests[before:]]
                print(mode, "history N", count, "audits 1 GET/search 200", inputs)
                self.assertEqual(count, 2)
                self.assertEqual(inputs, expected[-2:])
                if mode == "poll-absent":
                    self.assertFalse(any(p.name.endswith("-ledger") for p in self.derived()))
                    status = await self.history("progress", active)
                    self.assertEqual((status["usable"], status["pending"]), (0, 0))
                else:
                    cold_index(self.ring, self.org.root, ["pending", "usable"], revisions)
                    status = await self.history("progress", active)
                    self.assertEqual((status["usable"], status["pending"]), (1, 0))
                    await self.cold_check(["usable"], {second: revisions[second]})
            await self.action("disable", dict(revision=active["revision"]))
        self.wire(expected)

    async def test_late_note(self):
        active = await self.action("confirm", await self.review())
        for n in (1, 3):
            self.arrived.clear()
            self.release.clear()
            mid = await self.note(n)
            await asyncio.wait_for(self.arrived.wait(), 2)
            old = self.release
            self.release = asyncio.Event()
            self.arrived.clear()
            try:
                await self.note(n+1, update=mid)
                await asyncio.wait_for(self.arrived.wait(), 2)
                first, last = (old, self.release) if n == 1 else (self.release, old)
                first.set()
                self.finished.clear()
                await asyncio.wait_for(self.finished.wait(), 2)
                if n == 3:
                    await self.progress(active, usable=2)
                last.set()
            finally:
                old.set()
                self.release.set()
            await self.drain()
        await self.progress(active, usable=2)
        secret = store_for(self.org.root)
        secret.mutate("create", "PRIVATE", "Orchard 2", str(uuid4()))
        self.assertEqual((await self.history("progress", active))["usable"], 1)
        self.arrived.clear()
        self.release.clear()
        try:
            await self.note(5)
            await asyncio.wait_for(self.arrived.wait(), 2)
            secret.mutate("replace", "PRIVATE", "Harvest 5", str(uuid4()))
        finally:
            self.release.set()
        await self.drain()
        self.assertEqual((await self.history("progress", active))["usable"], 1)
        self.assertEqual(len(self.derived()), 2)  # one ledger, one vector
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in range(1, 6)])

    async def test_revoke_before_release(self):
        active = await self.action("confirm", dict(await self.review(), agents=["worker", "other"]))
        await self.note(1, "other")
        await self.progress(active, "other", usable=1)
        for n, mode in enumerate(("remove", "disable", "switch"), 2):
            grant = self.persisted(self.org, self.keys[0])["grants"]["worker"]["id"]
            self.arrived.clear()
            self.release.clear()
            await self.note(n)
            await asyncio.wait_for(self.arrived.wait(), 2)
            old = self.release
            self.release = asyncio.Event()
            self.release.set()
            try:
                if mode == "remove":
                    left = await self.action("remove", dict(agent="worker", revision=active["revision"]))
                    self.assertEqual((await self.history("progress", left, "other"))["usable"], 1)
                    active = await self.action("change", dict(agents=["worker", "other"], revision=left["revision"]))
                else:
                    if mode == "switch":
                        replacement = dict(self.payload, api_key=self.keys[1], base_url="https://second.test/two")
                        await self.action("confirm", await self.review(replacement))
                    else:
                        await self.action("disable", dict(revision=active["revision"]))
                    active = await self.action("confirm", await self.review())
                self.assertFalse(self.derived(grant))
                self.assertFalse((await self.history("progress", active))["usable"])
            finally:
                old.set()
            await self.drain()
            self.assertFalse(self.derived(grant))
            await self.note(10+n, update=f"MEM-{n-1:03}")
            self.assertFalse((await self.history("progress", active))["pending"])
        await self.note(5)
        await self.progress(active, usable=1)
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in range(1, 6)])

    async def test_queued_note(self):
        active = await self.action("confirm", await self.review())
        original = socket.getaddrinfo
        for n, mode in enumerate(("sensitive", "edit", "evict", "revoke"), 1):
            entered, resume = threading.Event(), threading.Event()
            def hold(*args, **kwargs):
                entered.set()
                resume.wait(4)
                return original(*args, **kwargs)
            with patch.object(socket, "getaddrinfo", hold):
                mid = await self.note(n)
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            try:
                if mode == "sensitive":
                    store_for(self.org.root).mutate("create", "NEW_SECRET", "Orchard 1", str(uuid4()))
                elif mode == "edit":
                    await self.note(9, update=mid)
                    await self.progress(active, usable=1)
                elif mode == "evict":
                    result = await self.client.patch(PREFIX + "/agents/worker/memory/entries/" + mid + "/lifecycle",
                                                     json=dict(lifecycle="evicted", reason="Retire"))
                    self.assertEqual(result.status_code, 200)
                else:
                    await self.action("disable", dict(revision=active["revision"]))
                    active = await self.action("confirm", await self.review())
            finally:
                resume.set()
            await self.drain()
        self.wire(["Harvest 9\nOrchard 9\n"])
        self.assertFalse(self.derived())
        await self.note(8)
        await self.progress(active, usable=1)
        self.wire(["Harvest 9\nOrchard 9\n", "Harvest 8\nOrchard 8\n"])

    async def test_screen_at_dispatch(self):
        await self.screen_commit("dispatch", "Harvest 1")

    async def test_screen_at_replace(self):
        await self.screen_commit("replace", "Orchard 1")

    async def screen_commit(self, boundary: str, match: str) -> None:
        from runtime.daemon.memory_index import Index
        from runtime.infrastructure.learnings_store import MemoryStore
        from runtime.org_secrets.store import OrgSecrets
        import stat

        root = self.org.root
        memory = MemoryStore(root / "workspaces/worker/memory")
        path = memory.path_for("MEM-001", "fruit-1")
        store_for(root).mutate("create", "PRIVATE", "unrelated-value", str(uuid4()))
        independent = OrgSecrets(root)
        active = await self.action("confirm", await self.review())
        validate, sync = Index.validate, os.fsync
        observed = []

        def change() -> None:
            before = memory.read_revision(path)[1]
            observed.append((before, path.stat().st_ino, len(self.requests)))
            independent.mutate("replace", "PRIVATE", match, str(uuid4()))

        async def checked(index, *args, **kwargs):
            await validate(index, *args, **kwargs)
            if boundary == "dispatch" and len(self.attempts) == 2 and not observed:
                await asyncio.to_thread(change)

        def synced(fd):
            sync(fd)
            # The vector is already durable. Pause at the subsequent ledger
            # file sync, after response validation and before its rename.
            if (boundary == "replace" and len(self.requests) == 2 and not observed
                    and stat.S_ISREG(os.fstat(fd).st_mode)
                    and any(not p.name.endswith(("ledger", ".tmp")) for p in self.derived())):
                change()

        with patch.object(Index, "validate", checked), patch.object(os, "fsync", synced):
            await self.note(1)
            await self.drain()
        received = int(boundary == "replace")
        self.assertTrue(observed == [(memory.read_revision(path)[1], path.stat().st_ino, 1 + received)])
        self.assertTrue(store_for(root).current_values()["PRIVATE"] == match)
        expected = ["Harvest 1\nOrchard 1\n"] * received
        self.wire(expected)
        await self.cold_check(["pending"])
        self.assertEqual(len(self.derived()), 1)
        self.assertEqual((await self.history("progress", active))["usable"], 0)
        await self.cold_check([])
        independent.mutate("replace", "PRIVATE", "unrelated-value", str(uuid4()))
        await self.note(2)
        await self.drain()
        await self.cold_check(["usable"])
        expected.append("Harvest 2\nOrchard 2\n")
        self.wire(expected)

        # Reverse the order. Let an independent real writer contend for
        # the same inode during the final check. Record the actual socket
        # handoff or ledger rename before letting that writer finish.
        import fcntl
        flock, write, replace = fcntl.flock, asyncio.StreamWriter.write, os.replace
        start, contended, done = threading.Event(), threading.Event(), threading.Event()
        effects = []
        seen = len(self.requests)
        inode = (root / "secrets/store.lock").stat().st_ino

        def writer() -> None:
            if start.wait(4):
                independent.mutate("replace", "PRIVATE", "Orchard 3", str(uuid4()))
                done.set()

        def lock(fd, op):
            try:
                flock(fd, op)
            except BlockingIOError:
                if start.is_set() and op & fcntl.LOCK_EX and os.fstat(fd).st_ino == inode:
                    contended.set()
                raise
            if (op & fcntl.LOCK_SH and os.fstat(fd).st_ino == inode and not start.is_set()
                    and len(self.requests) == seen + received):
                start.set()
                if not contended.wait(1):
                    raise AssertionError("writer did not contend")

        def sent(stream, data):
            write(stream, data)
            if boundary == "dispatch" and data.startswith(b"POST "):
                effects.append(contended.is_set() and not done.is_set())

        def swapped(source, target, **kwargs):
            replace(source, target, **kwargs)
            if boundary == "replace" and str(target).endswith("-ledger") and start.is_set():
                effects.append(contended.is_set() and not done.is_set())

        if not received:
            self.release.clear()
        with (patch.object(fcntl, "flock", lock), patch.object(asyncio.StreamWriter, "write", sent),
              patch.object(os, "replace", swapped)):
            racing = asyncio.create_task(asyncio.to_thread(writer))
            try:
                await self.note(3)
                await racing
            finally:
                self.release.set()
                await self.drain()
        self.assertTrue(done.is_set() and effects == [True])
        self.wire(expected + ["Harvest 3\nOrchard 3\n"])
        await self.cold_check(["usable", "usable" if received else "pending"])
        self.assertEqual((await self.history("progress", active))["usable"], 1)
        await self.cold_check(["usable"])

    async def test_rapid_edits(self):
        from runtime.daemon import memory_index
        await self.note(1)
        active = await self.action("confirm", await self.review())
        await self.note(2, update="MEM-001")
        await self.note(3, update="MEM-001")
        mid = await self.note(4)
        await self.drain()
        route = PREFIX + "/agents/worker/memory/entries/"
        original = memory_index.committed
        for n in (5, 7):
            started, release = asyncio.Event(), asyncio.Event()

            async def delayed(*args, **kwargs):
                if not started.is_set():
                    started.set()
                    await release.wait()
                await original(*args, **kwargs)

            with patch.object(memory_index, "committed", delayed):
                earlier = asyncio.create_task(self.note(n, update="LRN-002"))
                try:
                    await asyncio.wait_for(started.wait(), 2)
                    refused = await self.client.put(route + mid, json=dict(
                        slug="fruit-3", title="Collision", body="Refused", topic="metadata"))
                    self.assertEqual(refused.status_code, 409)
                    await self.note(n+1, update=mid)
                    if n == 5:
                        await self.drain()
                finally:
                    release.set()
                    await earlier
            await self.drain()
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (4, 6, 8)])
        await self.cold_check(["usable"])
        from runtime.infrastructure.learnings_store import MemoryStore
        from runtime.infrastructure.memory_index import open_scope
        scope = open_scope(self.org.root, "worker")
        store = MemoryStore(scope.memory)
        self.assertTrue(scope.load().records[mid].revision == store.read_revision(store.path_for(mid, "fruit-8"))[1])
        result = await self.client.post(route + "search", json={"query": "Orchard 8"})
        self.assertTrue(any(hit["id"] == mid for hit in result.json()["hits"]))
        self.assertTrue("Orchard 8" in (await self.client.get(route + mid)).json()["body"])
        with closing(sqlite3.connect(self.org.db.db_path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit_log WHERE action='memory_updated'").fetchone()[0], 6)
        # Hold the first enqueue inside the index writer until the second
        # audit. Both PUTs complete before releasing either queued transfer.
        enqueue = memory_index.Index.enqueue
        audited = memory_index.audited
        first, second, send = asyncio.Event(), asyncio.Event(), asyncio.Event()
        transfer = memory_index.Index.transfer

        async def hold(*args):
            first.set()
            await asyncio.wait_for(second.wait(), 2)
            await enqueue(*args)

        def record(*args):
            outcome = audited(*args)
            if first.is_set():
                second.set()
            return outcome

        async def queued(*args):
            await send.wait()
            await transfer(*args)

        with (patch.object(memory_index.Index, "enqueue", hold), patch.object(memory_index, "audited", record),
              patch.object(memory_index.Index, "transfer", queued)):
            try:
                earlier = asyncio.create_task(self.note(9, update=mid))
                await asyncio.wait_for(first.wait(), 2)
                await asyncio.gather(earlier, self.note(10, update=mid))
                self.assertEqual(len(self.requests), 4)
            finally:
                send.set()
                await self.drain()
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (4, 6, 8, 10)])
        self.assertTrue(scope.load().records[mid].revision == store.read_revision(store.path_for(mid, "fruit-10"))[1])
        await self.action("disable", dict(revision=active["revision"]))
        active = await self.action("confirm", await self.review())
        await self.note(11, update=mid)
        await self.drain()
        self.assertEqual(len(self.requests), 6)
        self.assertFalse(self.derived())

        # Reconciliation after either audit must revoke old credit without
        # destroying the enrollment witness for the overlapping writes.
        import hashlib
        expected = [4, 6, 8, 10]
        revisions = {}
        for n, poll in ((12, "none"), (15, "first"), (18, "last"), (21, "both")):
            mid = await self.note(n)
            await self.drain()
            expected.append(n)
            before = len(self.requests)
            started, release = asyncio.Event(), asyncio.Event()
            legacy = route.replace("/memory/", "/learnings/")
            alias = "LRN-" + mid[4:]

            async def after_audit(*args: Any) -> None:
                if not started.is_set():
                    started.set()
                    await release.wait()
                elif poll in ("last", "both"):
                    status = await self.history("progress", active)
                    self.assertEqual(status["usable"], len(revisions))
                await original(*args)

            with closing(sqlite3.connect(self.org.db.db_path)) as db:
                last = db.execute("SELECT max(id) FROM audit_log").fetchone()[0]
                with patch.object(memory_index, "committed", after_audit):
                    early = asyncio.create_task(self.note(n+1, update=alias if n%2 else mid))
                    try:
                        await asyncio.wait_for(started.wait(), 2)
                        if poll in ("first", "both"):
                            status = await self.history("progress", active)
                            self.assertEqual(status["usable"], len(revisions))
                        final = n+2
                        response = await self.client.put(legacy + alias, json=dict(
                            slug=f"fruit-{final}", topic="metadata", title=f"Harvest {final}",
                            body=f"Orchard {final}"))
                        self.assertEqual(response.status_code, 200)
                    finally:
                        release.set()
                        self.assertEqual(await early, mid)
                updates = db.execute(
                    "SELECT agent, payload FROM audit_log WHERE action='memory_updated' AND id > ? ORDER BY id",
                    (last,)).fetchall()
                self.assertEqual([(a, json.loads(data)["id"]) for a, data in updates], [("worker", mid)] * 2)
            await self.drain()
            latest = await self.client.get(route + mid)
            self.assertTrue(latest.status_code == 200 and f"Orchard {final}" in latest.json()["body"])
            hits = await self.client.post(route + "search", json={"query": f"Orchard {final}"})
            self.assertTrue(hits.status_code == 200 and any(h["id"] == mid for h in hits.json()["hits"]))
            print("PUT pair, progress after", poll, "audits=2 latest GET/search ok N delta", len(self.requests)-before)
            self.assertEqual(len(self.requests)-before, 1, poll)
            expected.append(final)
            self.wire([f"Harvest {i}\nOrchard {i}\n" for i in expected])
            revisions[mid] = hashlib.sha256(store.path_for(mid, f"fruit-{final}").read_bytes()).hexdigest()
            await self.cold_check(["usable"] * len(revisions), revisions)

        # An untracked rewrite, even with identical bytes, breaks continuity.
        path = store.path_for(mid, "fruit-23")
        path.write_bytes(path.read_bytes())
        await self.note(24, update=mid)
        await self.drain()
        self.assertEqual((await self.history("progress", active))["usable"], 3)
        self.wire([f"Harvest {i}\nOrchard {i}\n" for i in expected])

    async def test_reindex_keeps_success(self):
        active = await self.action("confirm", await self.review())
        for n in (1, 2):
            await self.note(n)
            await self.drain()
        original = {p: p.read_bytes() for p in self.derived() if not p.name.endswith("ledger")}
        self.assertEqual(len(original), 2)

        async def rebuild():
            preview = await self.history("preview", active, mode="reindex")
            self.assertEqual(preview["eligible"], 2)
            return await self.history("start", active, mode="reindex", proof=preview["proof"])

        self.arrived.clear()
        self.release.clear()
        try:
            await rebuild()
            await asyncio.wait_for(self.arrived.wait(), 2)
            stopped = await self.history("stop", active)
            self.assertEqual((stopped["usable"], stopped["pending"]), (2, 0))
            self.assertTrue(all(p.read_bytes() == data for p, data in original.items()))
            await self.cold_check(["usable", "usable"])
        finally:
            self.release.set()
            await self.drain()
        await self.cold_check(["usable", "usable"])
        self.assertEqual(len(self.requests), 4)
        self.status = 429
        await rebuild()
        await self.drain()
        failed = await self.history("progress", active)
        self.assertEqual((failed["usable"], failed["failed"]), (2, 2))
        await self.cold_check(["usable", "usable"])
        self.status = 200
        await asyncio.gather(*(self.history("retry", active, proof=failed["retry_proof"]) for _ in range(2)))
        await self.drain()
        self.assertFalse(any(p.exists() for p in original))
        self.assertEqual(len(self.derived()), 3)
        await self.cold_check(["usable", "usable"])
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (1, 2, 1, 1, 2, 1, 2)])
        self.assertEqual((await self.history("progress", active))["failed"], 0)

        # Lose the active batch without Stop. A cold observer still finds
        # both original successes, while recovery marks both attempts unfinished.
        from runtime.daemon.memory_index import index_for
        self.arrived.clear()
        self.release.clear()
        try:
            await rebuild()
            await asyncio.wait_for(self.arrived.wait(), 2)
            task, = index_for(self.org).tasks
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            self.release.set()
        await self.cold_check(["usable", "usable"])
        interrupted = await self.history("progress", active)
        self.assertEqual((interrupted["usable"], interrupted["unfinished"], interrupted["issue"]),
                         (2, 2, "interrupted"))
        self.assertIsNone(interrupted["retry_proof"])
        self.assertEqual((await self.history("preview", active))["eligible"], 0)
        self.assertEqual(len(self.requests), 9)

    async def test_disable_during_key_read(self):
        active = await self.action("confirm", await self.review())
        grant = self.persisted(self.org, self.keys[0])["grants"]["worker"]["id"]
        entered, release = threading.Event(), threading.Event()
        read = OSKeyring.read

        from runtime.daemon.memory_index import Index
        transfer = Index.transfer
        background = threading.Event()

        async def start_transfer(*args):
            background.set()
            await transfer(*args)

        def stalled(backend):
            if (backend.account.startswith("memory-v1:") and background.is_set()
                    and not entered.is_set()):
                entered.set()
                release.wait(12)
            return read(backend)

        with patch.object(OSKeyring, "read", stalled), patch.object(Index, "transfer", start_transfer):
            try:
                await self.note(1)
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.ring.locked = True
                start = time.monotonic()
                response = await self.client.post(PREFIX + "/settings/memory/disable",
                    json=dict(revision=active["revision"]))
                elapsed = time.monotonic()-start
                print("disable during key read ms n=1", round(1000*elapsed, 2))
                self.assertEqual(response.status_code, 200)
                self.assertLess(elapsed, 1)
                self.assertTrue((self.org.root / "secrets/memory-v1.bin").read_bytes()[:1] == b"D")
                self.assertFalse(self.derived(grant))
                self.ring.locked = False
                restored = await self.action("confirm", await self.review())
                await self.note(2)
                await self.progress(restored, usable=1)
                await asyncio.sleep(max(0, 5.1 - (time.monotonic()-start)))
                self.assertFalse(release.is_set())
            finally:
                self.ring.locked = False
                release.set()
                await self.drain()
        self.assertFalse(self.derived(grant))
        await self.cold_check(["usable"])
        self.wire(["Harvest 2\nOrchard 2\n"])
        self.assertEqual(len(self.requests), 3)

        # Affected removal keeps the bystander. Switch back to exactly
        # the prior destination while an old result is waiting for custody.
        both = await self.action("change", dict(revision=restored["revision"], agents=["worker", "other"]))
        await self.note(3, "other")
        await self.drain()
        for n, mode in ((4, "remove"), (5, "switch")):
            old = self.persisted(self.org, self.keys[0])["grants"]["worker"]["id"]
            entered.clear()
            release.clear()
            self.arrived.clear()
            self.release.clear()
            await self.note(n)
            await asyncio.wait_for(self.arrived.wait(), 2)
            with patch.object(OSKeyring, "read", stalled):
                try:
                    self.release.set()
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    if mode == "remove":
                        left = await self.action("remove", dict(revision=both["revision"], agent="worker"))
                        self.assertEqual((await self.history("progress", left, "other"))["usable"], 1)
                        both = await self.action("change", dict(revision=left["revision"], agents=["worker", "other"]))
                    else:
                        replacement = dict(self.payload, api_key=self.keys[1], base_url="https://second.test/two")
                        await self.action("confirm", await self.review(replacement))
                        both = await self.action("confirm", await self.review())
                    self.assertFalse(self.derived(old))
                finally:
                    release.set()
                    await self.drain()
            self.assertFalse(self.derived(old))
            self.assertEqual((await self.history("progress", both))["usable"], 0)
        self.wire([f"Harvest {n}\nOrchard {n}\n" for n in (2, 3, 4, 5)])
        self.assertEqual(len(self.requests), 8)

        await self.action("disable", dict(revision=both["revision"]))
        for n, mode in enumerate(("progress", "cancel", "receipt", "probe", "create"), 10):
            with self.subTest(stall=mode):
                await self.stalled_screen(mode, 3*n)

    async def stalled_screen(self, mode: str, n: int) -> None:
        from runtime.daemon.memory_index import Index
        from runtime.infrastructure.memory_index import open_scope

        root = self.org.root
        active = await self.action("confirm", await self.review())
        if mode == "receipt":
            active = await self.action("change", dict(revision=active["revision"], agents=["worker", "other"]))
            await self.note(n, "other")
            await self.drain()
            other = open_scope(root, "other")
            bystander = other.load()
        old = open_scope(root, "worker")
        mid = await self.note(n+1)
        await self.drain()
        self.assertEqual(old.load().records[mid].state, "usable")
        store = store_for(root)
        read, snapshot, transfer = OSKeyring.read, store.content_snapshot, Index.transfer
        held, waiting, release = threading.Event(), threading.Event(), threading.Event()
        reached, proceed = asyncio.Event(), asyncio.Event()

        def stalled(backend: OSKeyring) -> bytes | None:
            if backend is store.keyring:
                held.set()
                release.wait(12)
            return read(backend)

        def screen() -> Any:
            if held.is_set():
                waiting.set()
            return snapshot()

        async def gated(*args: Any) -> None:
            reached.set()
            await proceed.wait()
            await transfer(*args)

        control = None
        with (patch.object(OSKeyring, "read", stalled), patch.object(store, "content_snapshot", screen),
              patch.object(Index, "transfer", gated)):
            if mode in ("probe", "create", "receipt"):
                if mode == "receipt":
                    self.arrived.clear()
                    self.release.clear()
                await self.note(n+2)
                await asyncio.wait_for(reached.wait(), 2)
                if mode == "receipt":
                    proceed.set()
                    await asyncio.wait_for(self.arrived.wait(), 2)
            count = len(self.requests)
            if mode == "create":
                writer = self.client.post(PREFIX + "/secrets", headers={"X-Secret-Operation": str(uuid4())},
                                          json={"name": "PRIVATE", "value": uuid4().hex})
            else:
                writer = self.client.post(PREFIX + "/secrets/key-status")
            probe = asyncio.create_task(writer)
            try:
                self.assertTrue(await asyncio.to_thread(held.wait, 2))
                if mode in ("progress", "cancel"):
                    control = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/progress",
                        json=dict(revision=active["revision"], agent="worker")))
                proceed.set()
                self.release.set()
                self.assertTrue(await asyncio.to_thread(waiting.wait, 2))
                if mode == "cancel":
                    control.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(asyncio.shield(control), 2)
                start = time.monotonic()
                if mode == "receipt":
                    left = await self.action("remove", dict(revision=active["revision"], agent="worker"))
                    self.assertFalse(self.derived(old.grant.id))
                    self.assertTrue(other.load() == bystander)
                    restored = await self.action("change", dict(revision=left["revision"], agents=["worker", "other"]))
                    self.assertNotEqual(open_scope(root, "worker").grant.id, old.grant.id)
                else:
                    response = await self.client.post(PREFIX + "/settings/memory/disable",
                        json=dict(revision=active["revision"]))
                    elapsed = time.monotonic()-start
                    print(mode, "Disable", response.status_code, "ms n=1", round(1000*elapsed, 2))
                    self.assertEqual(response.status_code, 200)
                    self.assertLess(elapsed, 1)
                    self.assertTrue((root / "secrets/memory-v1.bin").read_bytes()[:1] == b"D")
                    self.assertFalse(self.derived())
                if mode in ("probe", "create"):
                    await asyncio.sleep(max(0, 5.1 - (time.monotonic()-start)))
                self.assertFalse(probe.done())
                self.assertEqual(len(self.requests), count)
            finally:
                proceed.set()
                self.release.set()
                release.set()
                self.assertEqual((await probe).status_code, 201 if mode == "create" else 200)
                if control and not control.cancelled():
                    await control
                await self.drain()
                print(mode, "N delta after drain", len(self.requests)-count)
        self.assertEqual(len(self.requests), count)
        self.assertFalse(self.derived(old.grant.id))
        if mode == "receipt":
            self.assertTrue(other.load() == bystander)
            self.assertFalse(self.derived(open_scope(root, "worker").grant.id))
            await self.cold_check(["usable"], agent="other")
            self.assertEqual((await self.history("progress", restored, "other"))["usable"], 1)
            await self.action("disable", dict(revision=restored["revision"]))
        await self.cold_check(None)
        self.assertEqual(len(self.requests), count)

    async def test_index_controls(self):
        await self.note(1)
        await self.note(2, text=self.keys[0])
        await self.note(3, text="synthetic-founder-token")
        memory = self.org.root / "workspaces/worker/memory"
        for n, value in enumerate(("provenance: directive", "promoted_to: shared", "scope: team",
                                   "lifecycle: superseded", "lifecycle: evicted"), 4):
            (memory / f"LRN-{n:03}-archived-{n}.md").write_text(
                f"---\nid: LRN-{n:03}\nslug: archived-{n}\ntitle: Private\ntopic: fruit\n{value}\n---\nHidden\n")
        active = await self.action("confirm", await self.review())
        preview = await self.history("preview", active)
        self.assertEqual((preview["eligible"], preview["skipped"]), (1, 7))
        state = self.client._transport.app.state.daemon
        for name in ("preview", "cancel", "start", "progress", "stop", "retry"):
            url = PREFIX + "/settings/memory/" + name
            body = dict(revision=active["revision"], agent="worker")
            if name in ("start", "retry"):
                body["proof"] = preview["proof"]
            request = self.client.build_request("POST", url, json=body)
            del request.headers["Authorization"]
            request.headers.update({"X-Role": "founder", "X-Session-Id": "session-only"})
            self.error(await self.client.send(request), 401, "unauthorized")
            request.headers["Authorization"] = "Bearer wrong"
            self.error(await self.client.send(request), 401, "unauthorized")
            self.error(await self.client.post(url.replace("alpha", "unknown"), json=body), 404, "not_found")
            with patch.object(state, "_attachment_swap_pending", True):
                self.error(await self.client.post(url, json=body), 409, "org_unavailable")
        self.assertEqual(len(self.requests), 1)
        self.body = json.dumps(reply(vector=[1, 2, 3])).encode()
        await self.history("start", active, proof=preview["proof"])
        failure = await self.progress(active, failed=1, usable=0, issue="incompatible_service")
        result = await self.client.patch(PREFIX + "/agents/worker/memory/entries/MEM-001/lifecycle",
                                         json=dict(lifecycle="evicted", reason="Retire"))
        self.assertEqual(result.status_code, 200)
        await self.history("retry", active, proof=failure["retry_proof"])
        await self.drain()
        # The deliberately supplied key appears only in the original note.
        self.assertEqual([f for f in self.root.rglob("*") if f.is_file() and not f.is_symlink()
                          and self.keys[0].encode() in f.read_bytes()], [memory / "MEM-002-fruit-2.md"])
        await self.note(22, update="MEM-002")
        self.wire(["Harvest 1\nOrchard 1\n"])

    async def cold_check(self, expected: list[str] | None, revisions: dict[str, str] | None = None, agent: str = "worker") -> None:
        process = multiprocessing.get_context("spawn").Process(
            target=cold_index, args=(self.ring, self.org.root, expected, revisions, agent))
        try:
            process.start()
            await asyncio.to_thread(process.join, 8)
            self.assertEqual(process.exitcode, 0)
        finally:
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()

    async def test_index_storage(self):
        import httpx
        from runtime.daemon.memory_index import lifespan
        from scripts.test_agent_retirement import DaemonState, RuntimeDir, Settings, create_app, HEADERS
        async with fixture(self.root / "second") as (other, client):
            active = await self.action("confirm", await self.review())
            other_active = await self.action("confirm", await self.review(dict(self.payload, api_key=self.keys[1]),
                                                                          client), client)
            await self.note(1)
            await self.drain()
            await self.note(2, client=client)
            await self.drain(other)
            self.assertEqual(len(self.requests), 4)
            for i in range(2):
                _, _, headers, body, _ = self.requests[i+2]
                self.assertTrue(headers[b"authorization"] == b"Bearer " + self.keys[i].encode())
                self.assertTrue(body["input"] == f"Harvest {i+1}\nOrchard {i+1}\n")
            await self.cold_check(["usable"])
            self.ring.locked = True
            try:
                await self.note(3)
                await self.history("progress", active, expected=503)
            finally:
                self.ring.locked = False
            vector, = [f for f in self.derived() if not f.name.endswith("ledger")]
            vector.write_bytes(b"damaged")
            repair = await self.history("preview", active, mode="reindex")
            self.assertEqual((repair["eligible"], repair["usable"], repair["stale"]), (1, 0, 1))
            await self.history("start", active, proof=repair["proof"], mode="reindex")
            await self.progress(active, usable=1)
            self.assertEqual(len(self.requests), 5)
            self.assertTrue(self.requests[-1][3]["input"] == self.requests[2][3]["input"])
            self.assertEqual((await self.history("preview", active))["eligible"], 1)
            # Simulate power loss after revocation commits and before file removal.
            with patch("runtime.infrastructure.memory_index.purge", side_effect=OSError):
                result = await self.action("disable", dict(revision=other_active["revision"]), client, expected=503)
                self.assertEqual(result["detail"]["code"], "check_status")
            self.assertTrue(self.derived(org=other))
        state = DaemonState.from_runtime(RuntimeDir.load(self.root / "second/runtime"), Settings())
        try:
            app = create_app(state)
            async with lifespan(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url="http://synthetic.test", headers=HEADERS) as reopened:
                async with asyncio.timeout(2):
                    while self.derived(org=other):
                        await asyncio.sleep(.01)
                self.assertFalse((await self.status_for(reopened))["enabled"])
        finally:
            await state.close_all()
            state.metrics_store.close()
        self.assertEqual(len(self.requests), 5)
        await self.cold_check(["usable"])

    async def test_index_limits(self):
        from runtime.daemon.memory_index import index_for
        active = await self.action("confirm", await self.review())
        memory = self.org.root / "workspaces/worker/memory"
        for n in range(1, 1025):
            mid = f"{'MEM' if n%2 else 'LRN'}-{n:03}"
            (memory / f"{mid}-fruit-{n}.md").write_text(
                f"---\nid: {mid}\nslug: fruit-{n}\ntitle: Harvest\ntopic: fruit\nlifecycle: valid\n---\nFruit\n")
        start = time.monotonic()
        self.assertEqual((await self.history("preview", active))["eligible"], 1024)
        print("mixed preview records=1024 ms", round((time.monotonic()-start)*1000, 2))
        (memory / "MEM-1025-over.md").write_text("extra")
        self.assertEqual((await self.history("preview", active, expected=409))["detail"]["code"], "index_limit")
        self.assertEqual(len(self.requests), 1)
        # Four real in-flight POSTs. Stop before any queued request can leave.
        both = await self.action("change", dict(revision=active["revision"], agents=["other", "worker"]))
        self.release.clear()
        try:
            for n in range(1, 6):
                await self.note(n, "other")
            async with asyncio.timeout(2):
                while len(self.requests) < 5:
                    await asyncio.sleep(.01)
            self.assertEqual(len(index_for(self.org).tasks), 5)
            self.assertEqual((await self.history("stop", both, "other"))["unfinished"], 5)
        finally:
            self.release.set()
        await self.drain()
        self.assertEqual(len(self.requests), 5)
        self.assertEqual((await self.history("progress", both, "other"))["usable"], 0)

    async def test_index_timing(self):
        active = await self.action("confirm", await self.review())
        samples = []
        for n in range(1, 21):
            start = time.monotonic()
            await self.note(n)
            await self.drain()
            samples.append(1000 * (time.monotonic()-start))
        self.assertEqual((await self.history("progress", active))["usable"], 20)
        self.assertEqual(len(self.requests), 21)
        print("index write through drain ms n=20 p95/max", *[round(x, 2) for x in sorted(samples)[-2:]])
        self.release.clear()
        try:
            start = time.monotonic()
            self.arrived.clear()
            await self.note(21)
            await asyncio.wait_for(self.arrived.wait(), 2)
            self.assertEqual((await asyncio.wait_for(self.client.get(PREFIX + "/settings"), 1)).status_code, 200)
            await self.drain()
            print("stalled index ms n=1", round((time.monotonic()-start)*1000, 2))
        finally:
            self.release.set()
        status = await self.history("progress", active)
        self.assertEqual((status["usable"], status["failed"], status["issue"]), (20, 1, "timeout"))
        self.assertEqual(len(self.requests), 22)

    async def test_queue_capacity(self):
        from runtime.daemon.memory_index import index_for
        active = await self.action("confirm", await self.review())
        self.release.clear()
        try:
            for n in range(1, 66):
                await self.note(n)
            self.assertEqual(len(index_for(self.org).tasks), 64)
            status = await self.history("progress", active)
            self.assertEqual((status["pending"], status["issue"]), (64, "queue_full"))
            self.assertEqual(len(self.requests), 5)
            await self.history("stop", active)
        finally:
            self.release.set()
            await self.drain()
        self.assertEqual(len(self.requests), 5)
        self.assertEqual((await self.history("progress", active))["unfinished"], 64)

    async def test_interrupted_index(self):
        import httpx
        from runtime.daemon.memory_index import lifespan
        from scripts.test_agent_retirement import DaemonState, RuntimeDir, Settings, create_app, HEADERS

        async with fixture(self.root / "interrupted") as (org, client):
            app = client._transport.app
            async with lifespan(app):
                await self.action("confirm", await self.review(client=client), client)
                self.arrived.clear()
                self.release.clear()
                await self.note(1, client=client)
                await asyncio.wait_for(self.arrived.wait(), 2)
            self.release.set()

        state = DaemonState.from_runtime(RuntimeDir.load(self.root / "interrupted/runtime"), Settings())
        try:
            app = create_app(state)
            async with lifespan(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url="http://synthetic.test", headers=HEADERS) as reopened:
                active = await self.status_for(reopened)
                body = dict(revision=active["revision"], agent="worker")
                progress = await self.action("progress", body, reopened)
                self.assertEqual((progress["unfinished"], progress["usable"], progress["issue"]),
                                 (1, 0, "interrupted"))
                self.assertIsNone(progress["retry_proof"])
                self.assertEqual((await self.action("preview", dict(body, mode="reindex"), reopened))["eligible"], 0)
                self.assertEqual((await self.action("preview", body, reopened))["eligible"], 1)
        finally:
            await state.close_all()
            state.metrics_store.close()
        self.assertEqual(len(self.requests), 2)

    async def test_index_bytes(self):
        active = await self.action("confirm", await self.review())
        # 9 bytes of title, one separator, one final newline.
        await self.note(1, text="a"*8181)
        await self.drain()
        await self.note(2, text="b"*8182)
        await self.drain()
        self.wire(["Harvest 1\n" + "a"*8181 + "\n"])
        memory = self.org.root / "workspaces/worker/memory"
        for n in (3, 4):
            header = f"---\nid: MEM-00{n}\nslug: fruit-{n}\ntitle: Plum\ntopic: test\nlifecycle: valid\n#"
            body = "\n---\nPlum\n"
            (memory / f"MEM-00{n}-fruit-{n}.md").write_text(
                header + "p" * (65536 + n - 3 - len(header) - len(body)) + body)
        preview = await self.history("preview", active)
        self.assertEqual((preview["eligible"], preview["skipped"]), (1, 2))
        self.assertEqual(len(self.requests), 2)
        ledger, = [path for path in self.derived() if path.name.endswith("-ledger")]
        ledger.write_bytes(b"bad-ledger")
        self.assertEqual((await self.history("progress", active, expected=503))["detail"]["code"],
                         "index_unavailable")
        await self.note(5)
        await self.drain()
        self.assertEqual(len(self.requests), 2)
        await self.action("disable", dict(revision=active["revision"]))
        self.assertFalse(self.derived())

    async def test_local_controls(self) -> None:
        await self.initialize_settings()
        settings = (await self.client.get(PREFIX + "/settings")).json()
        with closing(sqlite3.connect(self.org.db.db_path)) as observer:
            n = observer.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            observer.executemany(
                "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?)",
                (("TASK-001", "worker", "learning_added", None if i % 2 else '{"id":"LRN-104"}',
                  "2020-01-01T00:00:00Z") for i in range(20015 - n)))
            observer.commit()
        memory = self.org.root / "workspaces/worker/memory"
        for i in range(1, 1001):
            prefix = "MEM" if i % 2 else "LRN"
            identifier = f"{prefix}-{i:03d}"
            (memory / f"{identifier}-item-{i}.md").write_text(
                f"---\nid: {identifier}\nslug: item-{i}\ntitle: Apple\ntopic: fruit\n---\nSynthetic note.\n")
        self.before = publication_state(self.org)
        self.assertEqual(len(self.before[1]["audit_log"]), 20015)
        status = await self.status_for()
        self.assertFalse(status["enabled"] or status["agents"] or status["connection"])
        state = self.client._transport.app.state.daemon
        review = await self.review()

        async def refused(name: str, body: dict | None) -> None:
            url = PREFIX + "/settings/memory/" + name
            method = "GET" if body is None else "POST"
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"X-Role": "founder"},
                            {"X-Session-Id": "session-only"}):
                req = self.client.build_request(method, url, json=body)
                del req.headers["Authorization"]
                req.headers.update(headers)
                self.error(await self.client.send(req), 401, "unauthorized")
            self.error(await self.client.request(method, url.replace("alpha", "unknown"), json=body),
                       404, "not_found")
            with patch.object(state, "_attachment_swap_pending", True):
                self.error(await self.client.request(method, url, json=body), 409, "org_unavailable")

        for name, body in (("status", None), ("test", self.payload), ("confirm", review)):
            await refused(name, body)
        self.assertEqual(await self.status_for(), status)
        self.assertTrue(self.before == publication_state(self.org))
        self.assertFalse((self.org.root / "secrets/memory-v1.bin").exists())
        self.assertEqual(len(self.requests), 1)
        active = await self.action("confirm", review)
        self.assertEqual(active["agents"], ["worker"])
        await refused("change", dict(revision=active["revision"], agents=["worker", "other"]))
        await refused("remove", dict(revision=active["revision"], agent="worker"))
        await refused("disable", dict(revision=active["revision"]))
        self.assertEqual(await self.status_for(), active)
        self.assertEqual(self.persisted(self.org, self.keys[0])["grants"]["worker"]["after"], 1000)
        self.assertTrue(self.before == publication_state(self.org))
        self.assertTrue(settings == (await self.client.get(PREFIX + "/settings")).json())
        loop = asyncio.get_running_loop()
        samples, reads = [], []
        for _ in range(20):
            start = loop.time()
            self.assertEqual(await self.status_for(), active)
            reads.append((loop.time() - start) * 1000)
            start = loop.time()
            await self.review(revision=active["revision"])
            samples.append((loop.time() - start) * 1000)
        print("timing ms n=20 status/Test p95/max", *(round(t, 2) for row in (reads, samples)
                                                       for t in sorted(row)[-2:]))
        self.assertEqual(len(self.requests), 21)
        self.assertTrue(self.before == publication_state(self.org))
        # The same bearer remains sufficient to revoke under keyring lock.
        self.ring.locked = True
        self.assertEqual((await self.status_for())["issue"], "storage_unavailable")
        disabled = await self.action("disable", {"revision": active["revision"]})
        self.ring.locked = False
        self.assertFalse(disabled["enabled"] or disabled["agents"])
        self.assertEqual(await self.status_for(), disabled)

    async def test_desktop_review(self) -> None:
        import importlib.util
        from unittest.mock import Mock

        scheme = Path(__file__).resolve().parents[1] / "packaging/linux/desktop/app_scheme.py"
        spec = importlib.util.spec_from_file_location("app_scheme", scheme)
        desktop = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(desktop)
        local = desktop.LocalDaemon(8080)
        local._compatibility = ""
        local._bearer = self.client.headers["authorization"].split()[1]

        async def send(body: dict) -> Any:
            connection = Mock()
            connection.getresponse.return_value.status = 200
            local.send(connection, "POST", ROUTE, {"Content-Type": "application/json"},
                       json.dumps(body).encode())
            self.assertEqual(connection.request.call_count, 1)
            args, sent = connection.request.call_args
            return await self.client.request(*args, headers=sent["headers"], content=sent["body"])

        revision = (await self.status_for())["revision"]
        request = dict(self.payload, revision=revision)
        result = await send(request)
        self.assertEqual(result.status_code, 200)
        self.clean(result)
        self.assertTrue(set(result.json()) == {"proof", "dimensions"})
        self.assertEqual(len(self.requests), 1)
        self.assertTrue(self.requests[0][3]["input"] == SAMPLE)
        confirm = dict(result.json(), agents=["worker"], selection=self.payload, revision=revision)
        await self.action("confirm", dict(confirm, selection=request), expected=422)
        await self.action("confirm", confirm)
        await self.action("confirm", confirm, expected=409)
        self.error(await send(request), 409, "stale_revision")
        self.error(await send(dict(request, revision=None)), 422, "invalid_request")
        self.error(await self.client.post(ROUTE, json=request, headers={"X-Memory-Revision": revision}),
                   422, "invalid_request")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual((await send(self.payload)).json(), {"dimensions": 2})
        self.assertEqual(len(self.requests), 2)

    async def test_before_send(self) -> None:
        active = await self.action("confirm", await self.review())
        resolve = socket.getaddrinfo
        for operation in ("control", "disable", "restore", "supersede", "rotate"):
            with self.subTest(operation=operation):
                entered, resume = threading.Event(), threading.Event()

                def hold(*args: Any, **kwargs: Any) -> list:
                    if not entered.is_set():
                        entered.set()
                        resume.wait(4)
                    return resolve(*args, **kwargs)

                with patch.object(socket, "getaddrinfo", hold):
                    pending = asyncio.create_task(self.client.post(ROUTE, json=self.payload,
                        headers={"X-Memory-Revision": active["revision"]}))
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                        if operation in ("disable", "restore"):
                            active = await self.action("disable", {"revision": active["revision"]})
                            if operation == "restore":
                                active = await self.action("confirm", await self.review())
                        elif operation == "supersede":
                            self.error(await self.post(dict(self.payload, api_key="")), 422, "invalid_request")
                        elif operation == "rotate":
                            active = await self.action("confirm", await self.review(
                                dict(self.payload, api_key=self.keys[1])))
                        self.assertFalse(pending.done())
                        before = len(self.requests)
                    finally:
                        resume.set()
                    result = await pending
                if operation == "control":
                    self.assertEqual(result.status_code, 200)
                    self.assertTrue("proof" in result.json())
                    self.assertEqual(len(self.requests), before + 1)
                else:
                    if operation == "disable":
                        active = await self.action("confirm", await self.review())
                    self.assertEqual(len(self.requests), before + int(operation == "disable"),
                                     "old sample reached receiver after release")
                    self.error(result, 409, "stale_review")
                self.assertEqual(await self.status_for(), active)

    async def test_queued_cancel(self) -> None:
        await self.queued_save(False)

    async def test_queued_disconnect(self) -> None:
        await self.queued_save(True)

    async def queued_save(self, disconnect: bool) -> None:
        from runtime.infrastructure.memory_consent import Publication
        active = await self.action("confirm", await self.review())
        old = self.persisted(self.org, self.keys[0])
        path = self.org.root / "secrets/memory-v1.bin"
        original = path.read_bytes()
        draft = await self.review(dict(self.payload, api_key=self.keys[1]))
        held, release = threading.Event(), threading.Event()
        dropped, observed = asyncio.Event(), asyncio.Event()
        replace = Publication.replace
        app = self.client._transport.app

        def pause(publication: Publication, *args: Any, **kwargs: Any) -> None:
            held.set()
            release.wait(4)
            replace(publication, *args, **kwargs)

        async def connection(scope: dict, receive: Any, send: Any) -> None:
            drained = False

            async def read() -> dict:
                nonlocal drained
                if not drained:
                    event = await receive()
                    drained = not event.get("more_body", False)
                    return event
                await dropped.wait()
                observed.set()
                return {"type": "http.disconnect"}

            await app(scope, read, send)

        clock = asyncio.get_running_loop().time
        start = clock()
        with patch.object(Publication, "replace", pause), patch.object(self.client._transport, "app", connection):
            task = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/confirm", json=draft))
            try:
                self.assertTrue(await asyncio.to_thread(held.wait, 2))
                self.assertTrue(original == path.read_bytes())
                queued = clock()
                if disconnect:
                    dropped.set()
                    await asyncio.sleep(0.1)
                else:
                    task.cancel()
                await asyncio.sleep(0.02)
                self.assertFalse(task.done())
            finally:
                released = clock()
                release.set()
            if disconnect:
                response = await task
            else:
                with self.assertRaises(asyncio.CancelledError):
                    await task
        print("disconnect" if disconnect else "cancel", "queued/release/drain ms",
              *(round((t - start) * 1000, 2) for t in (queued, released, clock())))
        self.assertLess(clock() - start, 5)
        self.assertTrue(original == path.read_bytes(), "aborted queued worker replaced consent")
        if disconnect:
            self.assertTrue(observed.is_set())
            self.error(response, 400, "disconnected")
        await self.unchanged(active, old, original)

    async def unchanged(self, active: dict, old: dict, original: bytes, *, samples: int = 2) -> None:
        path = self.org.root / "secrets/memory-v1.bin"
        self.assertTrue(original == path.read_bytes())
        self.assertFalse(list(path.parent.glob(".memory-*")))
        self.assertEqual(await self.status_for(), active)
        self.assertTrue(old == self.persisted(self.org, self.keys[0]))
        self.assertEqual(len(self.requests), samples)
        cold = multiprocessing.get_context("spawn").Process(
            target=cold_authority, args=(self.ring, self.org.root, self.keys[0], old, original))
        cold.start()
        try:
            await asyncio.to_thread(cold.join, 10)
            self.assertEqual(cold.exitcode, 0)
        finally:
            if cold.is_alive():
                cold.terminate()
                cold.join()
            cold.close()

    async def test_confirm_definition_timeout(self) -> None:
        await self.definition_timeout("confirm", "worker", "other")

    async def test_change_definition_timeout(self) -> None:
        await self.definition_timeout("change", "other", "worker")

    async def roster_progress(self, owner: str, peer: str, number: int, source: str = "") -> str:
        """Use a fresh task and a separate answer turn for each observation."""
        from runtime.models import ThreadInvocationPurpose, ThreadMessageKind, ThreadRecord

        db = self.org.db
        clock = asyncio.get_running_loop().time
        brief = f"Independent submission {number}"
        start = clock()
        submitted = await self.client.post(PREFIX + "/tasks", json=dict(owner=owner, brief=brief))
        submitted_at = clock()
        task_id = submitted.json().get("task_id")
        if not source:
            self.assertEqual(submitted.status_code, 200)
            source = task_id
        thread = f"THR-{number}"
        db.insert_thread(ThreadRecord(id=thread, subject="Synthetic progress",
                                     composed_by=owner, composed_from_task_id=source))
        for agent in (owner, peer):
            db.add_thread_participant(thread, agent, added_by=owner)
        db.append_thread_message(thread_id=thread, speaker=owner,
                                 kind=ThreadMessageKind.MESSAGE, body_markdown="Ready?")
        seq = db.append_thread_message(thread_id=thread, speaker=peer,
                                       kind=ThreadMessageKind.MESSAGE, body_markdown="Ready")
        inv = db.mint_thread_invocation(thread_id=thread, agent_name=owner,
                                        triggering_seq=seq, purpose=ThreadInvocationPurpose.REPLY)
        reply_start = clock()
        reply = await self.client.post(PREFIX + f"/threads/{thread}/reply", json=dict(
            thread_id=thread, speaker=owner, invocation_token=inv.invocation_token,
            body_markdown="Confirmed", in_response_to_seq=seq, resolution={"next_owner": None}))
        end = clock()
        print("probe", number, "task/reply ms", round(1000*(submitted_at-start), 2),
              round(1000*(end-reply_start), 2), "status", submitted.status_code, reply.status_code)
        for response in (submitted, reply):
            if response.status_code == 409:
                self.assertEqual(response.json()["detail"]["code"], "team_move_canonical_replacement_busy")
        self.assertEqual((submitted.status_code, reply.status_code), (200, 200))
        self.assertLess(max(submitted_at - start, end - reply_start), 1)
        self.assertEqual(reply.json()["seq"], seq + 1)
        with closing(sqlite3.connect(db.db_path)) as observer:
            self.assertEqual(observer.execute(
                "SELECT id, assigned_agent, status FROM tasks WHERE brief=?", (brief,)
            ).fetchall(), [(task_id, owner, "pending")])
            self.assertEqual(observer.execute(
                "SELECT seq, speaker, kind, body_markdown FROM thread_messages "
                "WHERE thread_id=? AND seq>? ORDER BY seq",
                (thread, seq)).fetchall(), [
                    (seq + 1, owner, "message", "Confirmed"), (seq + 2, "orchestrator", "system", None)])
            self.assertEqual(observer.execute(
                "SELECT resolved_seq, resolved_by, resolution_next_owner, status FROM threads WHERE id=?",
                (thread,)).fetchone(), (seq + 1, owner, None, "archived"))
            self.assertEqual(observer.execute(
                "SELECT status, consumed_at IS NOT NULL, reply_message_seq FROM thread_invocations "
                "WHERE invocation_token=?", (inv.invocation_token,)).fetchone(), ("consumed", 1, seq + 1))
            audit = [(action, json.loads(payload)) for action, payload in observer.execute(
                "SELECT action, payload FROM audit_log WHERE task_id=? AND agent=? AND "
                "action IN ('thread_resolved','thread_message_sent') ORDER BY id", (thread, owner))]
            self.assertEqual([(action, data["seq"]) for action, data in audit],
                             [("thread_resolved", seq + 1), ("thread_message_sent", seq + 1)])
            self.assertEqual(audit[0][1]["invocation_id"], inv.id)
            self.assertEqual(audit[0][1]["via"], "reply")
        return task_id

    async def definition_timeout(self, action: str, selected: str, owner: str) -> None:
        active = await self.action("confirm", await self.review())
        old = self.persisted(self.org, self.keys[0])
        original = (self.org.root / "secrets/memory-v1.bin").read_bytes()
        source = await self.roster_progress(owner, selected, 1)
        draft = (await self.review(dict(self.payload, api_key=self.keys[1])) if action == "confirm"
                 else dict(revision=active["revision"], agents=["worker", "other"]))
        definition = self.org.root / f"org/agents/{selected}.md"
        held, release = threading.Event(), threading.Event()
        open_file = Path.open
        loop_thread = threading.get_ident()

        def pause(path: Path, *args: Any, **kwargs: Any) -> Any:
            stream = open_file(path, *args, **kwargs)
            # The save opens first. Only delay this handle, never another reader.
            if path == definition and not held.is_set() and threading.get_ident() != loop_thread:
                held.set()
                if not release.wait(10):
                    stream.close()
                    raise TimeoutError
            return stream

        clock = asyncio.get_running_loop().time
        start = clock()
        with patch.object(Path, "open", pause):
            save = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/" + action, json=draft))
            try:
                self.assertTrue(await asyncio.to_thread(held.wait, 2))
                tick = clock()
                gaps = []
                for number in (2, 3):
                    while number == 3 and tick - start < 5.1:
                        await asyncio.sleep(0.05)
                        gaps.append(clock() - tick)
                        tick = clock()
                    with self.subTest(probe=number):
                        async with asyncio.timeout(2):
                            await self.roster_progress(owner, selected, number, source)
                    gaps.append(clock() - tick)
                    tick = clock()
                    self.assertFalse(save.done())
            finally:
                released = clock()
                release.set()
                result = await save
        print(action, "definition heartbeat n/max ms", len(gaps), round(max(gaps)*1000, 2),
              "release/drain ms", round((released-start)*1000, 2), round((clock()-start)*1000, 2))
        self.assertLess(max(gaps), 1)
        self.error(result, 504, "timeout")
        await self.unchanged(active, old, original, samples=2 if action == "confirm" else 1)

    async def test_replaced_definition(self) -> None:
        active = await self.action("confirm", await self.review())
        old = self.persisted(self.org, self.keys[0])
        original = (self.org.root / "secrets/memory-v1.bin").read_bytes()
        draft = await self.review(dict(self.payload, api_key=self.keys[1]))
        definition = self.org.root / "org/agents/worker.md"
        replacement = self.root / "replacement.md"
        replacement.write_bytes(definition.read_bytes())
        open_file = Path.open

        def replace(path: Path, *args: Any, **kwargs: Any) -> Any:
            stream = open_file(path, *args, **kwargs)
            if path == definition and replacement.exists():
                replacement.replace(definition)
            return stream

        with patch.object(Path, "open", replace):
            error = await self.action("confirm", draft, expected=409)
        self.assertFalse(replacement.exists())
        self.assertEqual(error["detail"]["code"], "history_unavailable")
        await self.unchanged(active, old, original)
        await self.action("confirm", draft)
        rotated = self.persisted(self.org, self.keys[1])
        self.assertNotEqual(rotated["grants"]["worker"]["id"], old["grants"]["worker"]["id"])
        self.assertEqual(len(self.requests), 2)

    async def test_final_inventory_timeout(self) -> None:
        from runtime.infrastructure import memory_consent as store
        from runtime.models import ThreadInvocationPurpose, ThreadMessageKind, ThreadRecord
        active = await self.action("confirm", await self.review())
        old = self.persisted(self.org, self.keys[0])
        path = self.org.root / "secrets/memory-v1.bin"
        original = path.read_bytes()
        draft = await self.review(dict(self.payload, api_key=self.keys[1]))
        db = self.org.db
        db.insert_thread(ThreadRecord(id="THR-1", subject="Synthetic progress"))
        db.add_thread_participant("THR-1", "other", added_by="founder")
        seq = db.append_thread_message(thread_id="THR-1", speaker="founder",
                                       kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic")
        token = db.mint_thread_invocation(thread_id="THR-1", agent_name="other",
            triggering_seq=seq, purpose=ThreadInvocationPurpose.REPLY).invocation_token
        held, release = threading.Event(), threading.Event()
        observe = store._observe

        def pause(item: Path) -> Any:
            if item.name == "memory" and list(path.parent.glob(".memory-*")):
                held.set()
                release.wait(9)
            return observe(item)

        clock = asyncio.get_running_loop().time
        start = clock()
        with patch.object(store, "_observe", pause):
            task = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/confirm", json=draft))
            try:
                self.assertTrue(await asyncio.to_thread(held.wait, 2))
                tick = clock()
                gaps = []
                while tick - start < 5.1:
                    await asyncio.sleep(0.05)
                    gaps.append(clock() - tick)
                    tick = clock()
                probe = clock()
                try:
                    async with asyncio.timeout(1):
                        async with self.org.teams_lock, self.org.db_lock:
                            acquired = clock()
                        reply = await self.client.post(PREFIX + "/threads/THR-1/reply", json=dict(
                            thread_id="THR-1", invocation_token=token, speaker="other",
                            body_markdown="Synthetic reply", in_response_to_seq=seq))
                        self.assertEqual(reply.status_code, 200)
                        self.assertEqual(db.get_thread_max_message_seq("THR-1"), seq + 1)
                        added = await self.client.post(PREFIX + "/agents/other/memory/entries/",
                            json=dict(slug="fresh", title="Pear", topic="notes", body="Fruit"))
                        self.assertEqual(added.status_code, 201)
                        self.assertEqual(added.json()["id"], "MEM-001")
                except TimeoutError:
                    acquired = None
                self.assertFalse(task.done())
                self.assertTrue(list(path.parent.glob(".memory-*")))
            finally:
                released = clock()
                release.set()
                result = await task
        print("inventory heartbeat n/max ms", len(gaps), round(max(gaps)*1000, 2),
              "gate ms", round((acquired-probe)*1000, 2) if acquired else "blocked >1000",
              "release/drain ms", round((released-start)*1000, 2), round((clock()-start)*1000, 2))
        self.assertIsNotNone(acquired, "reply and note gates unavailable after deadline")
        self.assertLess(max(gaps), 1)
        self.error(result, 504, "timeout")
        await self.unchanged(active, old, original)

    async def test_interrupted_history(self) -> None:
        await self.ambiguous_history(110, 110)

    async def test_lower_legacy_id(self) -> None:
        await self.ambiguous_history(110, 104)

    async def test_higher_legacy_id(self) -> None:
        await self.ambiguous_history(104, 110)

    async def ambiguous_history(self, filename: int, parsed: int) -> None:
        active = await self.action("confirm", await self.review())
        path = self.org.root / "secrets/memory-v1.bin"
        original = path.read_bytes()
        old = self.persisted(self.org, self.keys[0])
        draft = await self.review(dict(self.payload, api_key=self.keys[1]))
        root = self.org.root / "workspaces/worker"
        memory, legacy = root / "memory", root / "learnings"
        memory.rename(legacy)
        entry = "---\nid: LRN-{}\nslug: legacy\ntitle: Apple\ntopic: fruit\n---\nOld.\n"
        if filename == parsed:
            memory.mkdir()
            (memory / "MEM-105-old.md").write_text(entry.format(105).replace("LRN-", "MEM-"))
        source = legacy / f"LRN-{filename}-legacy.md"
        source.write_text(entry.format(parsed))
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        result = await self.client.post(PREFIX + "/settings/memory/confirm", json=draft)
        self.error(result, 409, "history_unavailable")
        self.assertTrue(before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})
        await self.unchanged(active, old, original)

    async def test_stale_test(self) -> None:
        for header in (False, True):
            with self.subTest(header=header):
                stale = (await self.status_for())["revision"]
                active = await self.action("confirm", await self.review())
                count = len(self.requests)

                async def test(revision: str) -> Any:
                    if header:
                        return await self.client.post(ROUTE, json=self.payload,
                                                       headers={"X-Memory-Revision": revision})
                    return await self.post(dict(self.payload, revision=revision))

                fresh = await test(active["revision"])
                self.assertEqual(fresh.status_code, 200)
                draft = dict(fresh.json(), agents=["worker"], selection=self.payload, revision=active["revision"])
                self.error(await test(stale), 409, "stale_revision")
                self.assertEqual(len(self.requests), count + 1)
                await self.action("confirm", draft)
                await self.action("confirm", draft, expected=409)
                self.assertEqual(len(self.requests), count + 1)

    async def test_save_order(self) -> None:
        await self.initialize_settings()
        active = await self.action("confirm", await self.review())
        path = self.org.root / "secrets/memory-v1.bin"
        original = path.read_bytes()
        loop = asyncio.get_running_loop()
        sync = os.fsync
        for order in ("cancel", "deadline", "competing_add", "committed"):
            with self.subTest(order=order):
                replacement = await self.review(dict(self.payload, api_key=self.keys[1]))
                held, release = threading.Event(), threading.Event()
                calls = 0

                def hold(fd: int) -> None:
                    nonlocal calls
                    calls += 1
                    if calls == (2 if order == "committed" else 1):
                        held.set()
                        release.wait(8)
                    sync(fd)

                with patch.object(os, "fsync", hold):
                    start = loop.time()
                    task = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/confirm",
                                                               json=replacement))
                    try:
                        self.assertTrue(await asyncio.to_thread(held.wait, 2))
                        if order == "cancel":
                            task.cancel()
                        if order in ("deadline", "committed"):
                            await asyncio.sleep(5.05)
                        gates_free = not (self.org.teams_lock.locked() or self.org.db_lock.locked())
                        probe = loop.time()
                        if gates_free:
                            async with asyncio.timeout(1):
                                async with self.org.teams_lock, self.org.db_lock:
                                    await asyncio.sleep(0.01)
                                if order == "competing_add":
                                    added = await self.client.post(PREFIX + "/agents/worker/memory/entries/",
                                        json=dict(slug="racing", title="Fruit", topic="notes", body="Pear"))
                                    self.assertEqual(added.status_code, 201)
                        latency = loop.time() - probe
                        self.assertFalse(task.done())
                    finally:
                        release.set()
                    if order == "cancel":
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                    else:
                        result = await task
                print(order, "free", gates_free, "probe/drain ms", round(latency * 1000, 2),
                      round((loop.time() - start) * 1000, 2))
                self.assertFalse(list(path.parent.glob(".memory-*")))
                if order == "committed":
                    self.error(result, 503, "check_status")
                    self.persisted(self.org, self.keys[1])
                    self.assertNotEqual((await self.status_for())["revision"], active["revision"])
                else:
                    self.assertTrue(original == path.read_bytes(), "cancelled or stale save replaced active bytes")
                    self.assertEqual(await self.status_for(), active)
                    self.persisted(self.org, self.keys[0])
                    if order == "deadline":
                        self.error(result, 504, "timeout")
                    if order == "competing_add":
                        self.error(result, 409, "history_unavailable")
                        await self.progress(active, usable=1)
                self.assertTrue(gates_free)
                self.assertLess(latency, 1)
        self.assertEqual(sum(r[3]["input"] == SAMPLE for r in self.requests), 5)
        self.wire(["Fruit\nPear\n"])

    async def test_first_read_migration(self) -> None:
        workspace = self.org.root / "workspaces/worker"
        memory = workspace / "memory"
        legacy = workspace / "learnings"
        memory.rename(legacy)
        (legacy / "LRN-104-legacy.md").write_text(
            "---\nid: LRN-104\nslug: legacy\ntitle: Apple\ntopic: fruit\n---\nOld.\n")
        url = PREFIX + "/agents/worker/memory/entries/"
        entered, resume = threading.Event(), threading.Event()
        original = os.open

        def pause(path: Any, *args: Any, **kwargs: Any) -> int:
            try:
                return original(path, *args, **kwargs)
            except FileNotFoundError:
                if path == memory:
                    entered.set()
                    resume.wait(3)
                raise

        draft = await self.review()
        with patch.object(os, "open", pause):
            task = asyncio.create_task(self.client.post(PREFIX + "/settings/memory/confirm", json=draft))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.assertFalse(memory.exists())
                result = await self.client.get(url)
                self.assertEqual(result.status_code, 200)
                self.assertTrue((memory / "MEM-104-legacy.md").is_file())
                self.assertFalse(legacy.exists())
                self.assertFalse(task.done())
            finally:
                resume.set()
            response = await task
        if response.status_code == 409:
            self.error(response, 409, "history_unavailable")
            self.assertFalse((self.org.root / "secrets/memory-v1.bin").exists())
            await self.action("confirm", draft)
        else:
            self.assertEqual(response.status_code, 200)
        grant = self.persisted(self.org, self.keys[0])["grants"]["worker"]
        self.assertEqual(grant["after"], 104)
        note = dict(slug="legacy", title="Apple", topic="fruit", body="Edited.")
        with patch("runtime.infrastructure.learnings_store.command_time",
                   return_value=datetime(2026, 1, 1, tzinfo=timezone.utc)):
            self.assertEqual((await self.client.put(url + "MEM-104", json=note)).status_code, 200)
            new = await self.client.post(url, json=dict(note, slug="fresh"))
            self.assertEqual(new.status_code, 201)
            self.assertEqual(new.json()["id"], "MEM-105")
        self.assertEqual(self.persisted(self.org, self.keys[0])["grants"]["worker"], grant)
        self.assertEqual(len(self.requests), 1)

    async def test_verified_review(self) -> None:
        off = await self.status_for()
        draft = await self.review()
        await self.action("confirm", dict(draft, agents=[]), expected=422)
        await self.action("confirm", dict(draft, success=True), expected=422)
        for variant in (dict(draft, proof="0" * 64), dict(draft, dimensions=3),
                        *(dict(draft, selection=dict(self.payload, **change)) for change in
                          (dict(model="other"), dict(api_key=self.keys[1]),
                           dict(base_url="https://second.test/one"), dict(base_url="https://orchard.test:8443/one"),
                           dict(base_url="https://orchard.test/two")))):
            await self.action("confirm", variant, expected=409)
        self.assertEqual(await self.status_for(), off)
        self.error(await self.post(dict(self.payload, api_key="")), 422, "invalid_request")
        await self.action("confirm", draft, expected=409)
        replacement = await self.review()
        await self.action("confirm", draft, expected=409)
        active = await self.action("confirm", replacement)
        await self.action("confirm", replacement, expected=409)
        different = dict(self.payload, base_url="https://orchard.test/two")
        self.error(await self.post(different), 409, "fresh_key_required")
        self.error(await self.post(dict(different, api_key="")), 422, "invalid_request")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(await self.status_for(), active)
        switched = await self.review(dict(different, api_key=self.keys[1]))
        self.assertTrue(self.requests[-1][1] == b"POST /two/embeddings HTTP/1.1")
        self.assertEqual(await self.status_for(), active)
        old = self.persisted(self.org, self.keys[0])
        with patch("runtime.infrastructure.memory_consent.os.replace", side_effect=OSError(self.keys[1])):
            await self.action("confirm", switched, expected=503)
        self.assertTrue(old == self.persisted(self.org, self.keys[0]))
        self.assertEqual(await self.status_for(), active)
        switched = await self.review(dict(different, api_key=self.keys[1]))
        await self.action("confirm", switched)
        self.assertEqual(len(self.requests), 4)
        new = self.persisted(self.org, self.keys[1])
        self.assertNotEqual(new["grants"], old["grants"])
        self.assertEqual(new["connection"]["base_url"], different["base_url"])
        await self.action("disable", {"revision": active["revision"]}, expected=409)
        self.error(await self.client.post(ROUTE, json=self.payload,
                   headers={"X-Memory-Revision": active["revision"]}), 409, "stale_revision")
        self.assertEqual(len(self.requests), 4)

    async def test_grant_order_and_revocation(self) -> None:
        from runtime.infrastructure.learnings_store import MemoryStore
        from runtime.org_secrets.session import session_values
        await self.initialize_settings()
        memory = self.org.root / "workspaces/worker/memory"
        (memory / "LRN-104-legacy.md").write_text("legacy without date")
        url = PREFIX + "/agents/worker/memory/entries/"
        note = dict(slug="old", title="Oranges", topic="orchard", body="harvest")
        tick = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch("runtime.infrastructure.learnings_store.command_time", return_value=tick):
            first = await self.client.post(url, json=note)
            self.assertEqual(first.status_code, 201)
            self.assertEqual(first.json()["id"], "MEM-105")
            debris = [memory / "MEM-106-new.abcdefgh.tmp", memory / "LRN-999-old.md.bak"]
            for path in debris:
                path.write_text("residue")
            draft = await self.review()
            creates = self.ring.creates
            await self.action("confirm", dict(draft, agents=["unknown"]), expected=409)
            self.assertEqual(creates, self.ring.creates)
            active = await self.action("confirm", draft)
            original = self.persisted(self.org, self.keys[0])["grants"]["worker"]
            self.assertEqual(original["after"], 105)
            second = await self.client.post(url, json=dict(note, slug="new"))
            self.assertEqual(second.status_code, 201)
            self.assertEqual(second.json()["id"], "MEM-106")
            self.assertTrue(all(path.read_text() == "residue" for path in debris))
            self.assertEqual(first.json()["authored_at"], second.json()["authored_at"])
        self.assertEqual((await self.client.put(url + "MEM-105", json=dict(note, body="revised"))).status_code, 200)
        await self.progress(active, usable=1)
        before = MemoryStore(memory).read_revision(memory / "MEM-105-old.md")
        from runtime.orchestrator.context_builder import ContextBuilder
        from scripts.test_founder_create_contract import payload
        with patch.object(ContextBuilder, "ensure_workspace_ready"), patch.object(ContextBuilder, "create_agent_dirs"):
            created = await self.client.post(PREFIX + "/agents", json=payload("engineering", "worker"))
            self.assertEqual(created.status_code, 200)
            self.assertNotIn(created.json()["canonical_id"], (await self.status_for())["agents"])
        identities = (await self.client.get(PREFIX + "/identities")).json()["identities"]
        worker = next(i for i in identities if i["canonical_id"] == "worker")
        renamed = await self.client.put(PREFIX + "/agents/worker/addressable-name", json={
            "addressable_name": "OrchardWorker", "expected_name_revision": worker["name_revision"]})
        self.assertEqual(renamed.status_code, 200)
        identities = (await self.client.get(PREFIX + "/identities")).json()["identities"]
        self.assertEqual(next(i["addressable_name"] for i in identities if i["canonical_id"] == "worker"),
                         "OrchardWorker")
        self.assertEqual(await self.status_for(), active)
        other_url = url.replace("worker", "other")
        self.assertEqual((await self.client.post(other_url, json=note)).status_code, 201)
        change = dict(revision=active["revision"], agents=["worker", "other"])
        await self.action("change", dict(change, agents=[]), expected=422)
        await self.action("change", dict(change, agents=["worker", "worker"]), expected=422)
        with patch("runtime.infrastructure.memory_consent._MAX_ENTRIES", 1):
            error = await self.action("change", change, expected=409)
            self.assertEqual(error["detail"]["code"], "history_limit")
        self.assertEqual(await self.status_for(), active)
        added = await self.action("change", change)
        grants = self.persisted(self.org, self.keys[0])["grants"]
        self.assertEqual(grants["worker"], original)
        self.assertEqual(grants["other"]["after"], 1)
        await self.action("change", change, expected=409)
        left = await self.action("remove", dict(revision=added["revision"], agent="worker"))
        self.assertEqual(self.persisted(self.org, self.keys[0])["grants"], {"other": grants["other"]})
        back = await self.action("change", dict(change, revision=left["revision"]))
        restored = self.persisted(self.org, self.keys[0])["grants"]
        self.assertNotEqual(restored["worker"]["id"], original["id"])
        self.assertEqual(restored["worker"]["after"], 106)
        self.assertEqual(restored["other"], grants["other"])
        left = await self.action("remove", dict(revision=back["revision"], agent="other"))
        off = await self.action("remove", dict(revision=left["revision"], agent="worker"))
        self.assertFalse(off["enabled"] or off["agents"])
        self.assertTrue(MemoryStore(memory).read_revision(memory / "MEM-105-old.md") == before)
        hits = (await self.client.post(url + "search", json={"query":"Oranges"})).json()["hits"]
        self.assertIn("MEM-105", [h["id"] for h in hits])
        self.assertFalse(session_values("alpha", memory.parent, fresh=True))
        self.assertEqual(sum(r[3]["input"] == SAMPLE for r in self.requests), 1)
        self.wire(["Oranges\nharvest\n"])

    async def test_late_result(self) -> None:
        active = await self.action("confirm", await self.review())
        for operation in ("change", "disable", "rotate"):
            old = self.persisted(self.org, self.keys[0])["grants"]["worker"]["id"]
            self.arrived.clear()
            self.finished.clear()
            self.release.clear()
            start = len(self.requests)
            pending = asyncio.create_task(self.client.post(ROUTE, json=self.payload,
                headers={"X-Memory-Revision": active["revision"]}))
            await asyncio.wait_for(self.arrived.wait(), 2)
            try:
                released = self.release
                self.release = asyncio.Event()
                self.release.set()  # only subsequent samples respond immediately
                if operation == "change":
                    active = await self.action("change", dict(revision=active["revision"], agents=["worker", "other"]))
                else:
                    if operation == "disable":
                        await self.action("disable", {"revision": active["revision"]})
                        replacement = self.payload
                    else:
                        replacement = dict(self.payload, api_key=self.keys[1])
                    active = await self.action("confirm", await self.review(replacement))
                    new = self.persisted(self.org, replacement["api_key"])["grants"]["worker"]["id"]
                    self.assertNotEqual(new, old)
                self.assertFalse(pending.done())
                self.assertEqual(len(self.requests), start + (1 if operation == "change" else 2))
                self.finished.clear()
            finally:
                released.set()
            self.error(await pending, 409, "stale_review")
            await asyncio.wait_for(self.finished.wait(), 1)
            self.assertEqual(await self.status_for(), active)
        self.assertEqual(len(self.requests), 6)

    async def test_pair_and_lock(self) -> None:
        from runtime.org_secrets.session import session_values
        await self.initialize_settings()
        store = store_for(self.org.root)
        store.mutate("create", "EXISTING_PROVIDER", uuid4().hex, str(uuid4()))
        env = session_values("alpha", self.org.root / "workspaces/worker", fresh=True)
        status = await self.status_for()
        self.assertFalse(status["agents"] or status["enabled"])
        self.keys.extend([uuid4().hex, uuid4().hex])
        async with fixture(self.root / "second", second_slug="beta") as (other, client):
            # Identical names, slug, destination, width, agent and version in two homes.
            beta = PREFIX.replace("alpha", "beta")
            first = await self.review()
            second = await self.review(dict(self.payload, api_key=self.keys[1]), client)
            foreign = await self.review(dict(self.payload, api_key=self.keys[2]), client, beta)
            await self.action("confirm", dict(first, revision=second["revision"]), client, expected=409)
            await self.action("confirm", dict(second, revision=foreign["revision"]), client, beta, 409)
            await self.action("confirm", foreign, client, beta)
            a = await self.action("confirm", first)
            b = await self.action("confirm", second, client)
            self.assertEqual(a["connection"], b["connection"])
            a_key = "memory-v1:" + OSKeyring(self.org.root).account
            candidate = await self.review(dict(self.payload, api_key=self.keys[2]))
            with patch.object(self.ring, "read", side_effect=lambda backend:
                              None if backend.account == a_key else self.ring.keys.get(backend.account)):
                await self.action("confirm", candidate, expected=503)
                self.assertEqual((await self.status_for())["issue"], "storage_unavailable")
                self.error(await self.post(), 503, "storage_unavailable")
                self.assertEqual(await self.status_for(client), b)
                self.assertTrue(session_values("alpha", self.org.root / "workspaces/worker", fresh=True) == env)
                clean = await self.client.post(PREFIX + "/agents/worker/memory/entries/",
                    json=dict(slug="clean", title="Clean", topic="notes", body="independent"))
                self.assertEqual(clean.status_code, 201)
            self.assertEqual(await self.status_for(), a)
            original = self.persisted(self.org, self.keys[0])
            next_a = await self.action("confirm", await self.review(dict(self.payload, api_key=self.keys[2])))
            self.assertNotEqual(original["grants"], self.persisted(self.org, self.keys[2])["grants"])
            self.persisted(other, self.keys[1])
            next_b = await self.action("confirm", await self.review(dict(self.payload, api_key=self.keys[3]), client), client)
            self.assertEqual(next_a["connection"], next_b["connection"])
            self.persisted(other, self.keys[3])
            self.persisted(self.org, self.keys[2])
            self.assertTrue(session_values("alpha", self.org.root / "workspaces/worker", fresh=True) == env)
            self.assertEqual(len(self.requests), 6)
            # The two fake OS accounts travel in memory over the spawn pipe.
            cold = multiprocessing.get_context("spawn").Process(target=cold_read, args=(
                self.ring, (self.org.root, other.root), (self.keys[2], self.keys[3])))
            cold.start()
            try:
                await asyncio.to_thread(cold.join, 20)
                self.assertEqual(cold.exitcode, 0)
            finally:
                if cold.is_alive():
                    cold.terminate()
                    cold.join()
                cold.close()
            previous = await self.review(dict(self.payload, api_key=self.keys[3]), client)
            await self.action("confirm", dict(previous, revision=next_a["revision"]), expected=409)
        # Reattach the same closed fixture home. No lifespan, queues or launches.
        import httpx
        from scripts.test_agent_retirement import DaemonState, RuntimeDir, Settings, create_app, HEADERS
        state = DaemonState.from_runtime(RuntimeDir.load(self.root / "second/runtime"), Settings())
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                          base_url="http://synthetic.test", headers=HEADERS) as reopened:
                observed = await self.status_for(reopened)
                self.assertNotEqual(previous["revision"], observed["revision"])
                self.assertEqual(observed["connection"], next_b["connection"])
                self.assertEqual(observed["agents"], ["worker"])
                await self.action("confirm", previous, reopened, expected=409)
                await self.action("confirm", dict(previous, revision=observed["revision"]), reopened, expected=409)
                self.assertEqual(len(self.requests), 7)
        finally:
            await state.close_all()
            state.metrics_store.close()


class RemoteMemory(unittest.TestCase):
    def test_paired_gateway(self) -> None:
        from scripts.test_attachment_reads import connector, response
        from runtime.remote_access.models import RemoteRequest
        from runtime.remote_access.credentials import StaticDaemonCredentialProvider
        read = StaticDaemonCredentialProvider.read_bearer
        with connector(response(2)) as peer, patch.object(StaticDaemonCredentialProvider, "read_bearer",
                                                         autospec=True, side_effect=read) as lookup:
            def decide(method: str, target: str) -> Any:
                return peer.gateway.decide(RemoteRequest(method, target), peer.context(datetime.now(timezone.utc)))

            for action in ("status", "test", "confirm", "change", "remove", "disable",
                           "preview", "cancel", "start", "progress", "stop", "retry"):
                method = "GET" if action == "status" else "POST"
                for target in ("/memory/", "/%6Demory/", "/memory%2F"):
                    result = decide(method, PREFIX + "/settings" + target + action)
                    self.assertFalse(result.allowed)
                    self.assertIn(result.audit_category, ("normalization_denied", "unclassified_denied"))
            self.assertFalse(lookup.called or peer.upstream.requests)
            self.assertTrue(decide("GET", PREFIX + "/settings").allowed)
            self.assertEqual(lookup.call_count, 1)
            self.assertEqual(len(peer.upstream.requests), 1)
