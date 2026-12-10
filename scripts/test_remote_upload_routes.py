"""B3 real connector + disposable daemon socket evidence; no retired suites.

uv run --frozen python scripts/test_remote_upload_routes.py -v
uv run --frozen python scripts/test_remote_upload_routes.py --qualify
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import patch
from uuid import uuid4

# Imports the retained isolated-HOME fixture BEFORE any runtime import.
from test_thread_file_routes import (
    HTTPVenue, TOKEN, CONFIG, CHUNK_BYTES, BASE, PROOF_HEADER, TASK, INVOCATION,
    control, headers, begin_body, begin, chunk, action, prepare, response,
    refresh, census, OSKeyring, OrgSecrets, _STORES, REFUSAL_MESSAGE, slots,
)
import httpx
from runtime.remote_access.authorization import TrustState
from runtime.remote_access.credentials import StaticDaemonCredentialProvider
from runtime.remote_access.diy_provider import DiyProviderAdapter, DiyProviderConfig, make_diy_context_factory
from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
from runtime.remote_access.identity import ConnectorIdentity
from runtime.remote_access.network import NetworkConfig
from runtime.remote_access.pairing import PairingManager
from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer
from runtime.remote_access.state import InMemoryTrustStateStore
from runtime.remote_access.streams import StreamRegistry
from runtime.remote_access.streams import StreamHandle
from runtime.remote_access.models import Header
from runtime.remote_access.httpd import IdentityUnixServer
from runtime.remote_access import thread_uploads

DEVICE_HEADER = "X-HappyRanch-Device-Credential"


class Connector:
    """Shipping DIY handler, credential verifier, gateway and HTTP forwarder.

    Only listener readiness/network binding is fixture-owned: a loopback TCP
    server replaces the encrypted tailnet listener. No new production seam.
    """

    def __init__(self, daemon_port: int, root: Path) -> None:
        now = datetime.now(timezone.utc)
        identity = ConnectorIdentity(tenant_id="tenant", home_id="home", connector_id="connector")
        store = InMemoryTrustStateStore(TrustState(identity, 1, 0))
        self.registry = StreamRegistry()
        self.pairing = PairingManager(state_store=store, identity=identity, registry=self.registry)
        issued = self.pairing.issue_pairing_code("synthetic-device")
        self.credential = self.pairing.redeem_pairing(issued.code)
        assert self.credential
        self.device = self.pairing.find_device_by_credential(self.credential).device_id
        artifact = json.loads(Path("runtime/remote_access/route_policy.json").read_text())
        policy = RoutePolicyConsumer.from_envelope(PolicyEnvelope(
            schema_version=1, artifact_version=artifact["version"], artifact=artifact,
            issued_at=now - timedelta(seconds=1), max_age_seconds=3600, revision=1, state="active"), now=now)
        self.provider = StaticDaemonCredentialProvider(TOKEN)
        owner = self
        self.observed: list[dict] = []

        class Forwarder(HttpLoopbackForwarder):
            def open_stream(self, method: str, path: str, query: str | None, values: tuple[Header, ...],
                            *args: Any, **kwargs: Any) -> StreamHandle:
                owner.observed.append({h.name: h.value for h in values})
                return super().open_stream(method, path, query, values, *args, **kwargs)

            def open_upload(self, method: str, path: str, query: str | None, values: tuple[Header, ...],
                            *args: Any, **kwargs: Any) -> thread_uploads.UploadExchange:
                # Keep only names; never retain file proofs in evidence/logs.
                owner.observed.append({h.name: "present" for h in values})
                return super().open_upload(method, path, query, values, *args, **kwargs)

        forwarder = Forwarder(LoopbackTarget("127.0.0.1", daemon_port))
        factory = make_diy_context_factory(identity=identity, pairing=self.pairing, policy=policy,
            credential_provider=self.provider, forwarder=forwarder, registry=self.registry,
            now_fn=lambda: datetime.now(timezone.utc))
        self.adapter = DiyProviderAdapter(config=DiyProviderConfig(network=NetworkConfig()),
            readiness=SimpleNamespace(), pairing=self.pairing, identity=identity, ctx_factory=factory)
        self.adapter._ready = True
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.adapter._handler_factory())
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        # Short private socket-only directory; fixture config/data stay in the
        # task temp root. No existing path is reused or followed.
        self.socket_temp = tempfile.TemporaryDirectory(prefix="hr-b3-sock-", dir="/tmp")
        self.unix_path = Path(self.socket_temp.name) / "connector.sock"
        self.unix = IdentityUnixServer(str(self.unix_path), self.adapter._handler_factory(), os.getuid())
        self.unix_thread = threading.Thread(target=self.unix.serve_forever, daemon=True)
        self.unix_thread.start()

    def close(self) -> None:
        self.registry.close_all()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.unix.shutdown()
        self.unix.server_close()
        self.unix_thread.join()
        self.socket_temp.cleanup()


class RemoteVenue(HTTPVenue):
    async def start(self) -> None:
        await super().start()
        self.daemon_client = self.client
        self.connector = Connector(self.settings.daemon_port, self.root)
        self.client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{self.connector.port}",
            headers={DEVICE_HEADER: self.connector.credential}, timeout=10)

    async def stop(self) -> None:
        if hasattr(self, "connector"):
            await self.client.aclose()
            await asyncio.to_thread(self.connector.close)
            self.client = self.daemon_client
            del self.connector
        await super().stop()


async def opened(v: RemoteVenue, op: str, *, length: int | None = CHUNK_BYTES,
                 slug: str = "alpha", phase: str = "check", extra: str = "") -> tuple:
    reader, writer = await asyncio.open_connection("127.0.0.1", v.connector.port)
    framing = f"Content-Length: {length}\r\n" if length is not None else "Transfer-Encoding: chunked\r\n"
    writer.write((f"PUT {BASE.replace('alpha', slug)}{op}/{phase}/0 HTTP/1.1\r\nHost: localhost\r\n"
        f"{DEVICE_HEADER}: {v.connector.credential}\r\n{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\n"
        f"Content-Type: application/octet-stream\r\n{framing}{extra}\r\n").encode())
    await writer.drain()
    return reader, writer


async def eventually(predicate: Callable[[], bool], timeout: float = 5) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


async def busy_response(reader: asyncio.StreamReader) -> tuple[int, dict]:
    async with asyncio.timeout(5):
        head = await reader.readuntil(b"\r\n\r\n")
        values = dict(line.lower().split(b": ", 1) for line in head.split(b"\r\n") if b": " in line)
        assert values[b"retry-after"] == b"1", head
        body = await reader.readexactly(int(values[b"content-length"]))
        return int(head.split(b" ", 2)[1]), json.loads(body)


def all_slots_free() -> bool:
    leases = []
    for _ in range(2):
        if not thread_uploads._body_slots.acquire(blocking=False):
            break
        leases.append(True)
    for _ in leases:
        thread_uploads._body_slots.release()
    return len(leases) == 2


class RemoteUploads(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="remote-upload-")
        self.v = RemoteVenue(Path(self.temp.name), configs={"alpha": CONFIG, "beta": CONFIG, "unconfigured": None,
            "quota": None})
        await self.v.start()
        quota = self.v.state.get_org("quota")
        with (quota.root / "threads" / "existing.bin").open("wb") as stream:
            stream.truncate(50_000_000_000)
        from scripts.test_thread_file_recovery import refresh as refresh_service
        await asyncio.to_thread(refresh_service, quota.thread_file_uploads)

    async def asyncTearDown(self) -> None:
        await self.v.close()
        self.temp.cleanup()
        self.assertTrue(all_slots_free(), "connector leaked a body slot")

    def error(self, r: httpx.Response, status: int, code: str) -> None:
        self.assertEqual((r.status_code, r.json()["detail"]["code"]), (status, code), r.text)
        self.assertEqual(r.headers["cache-control"], "no-store")

    async def test_ordinary_replay_ready_status_cancel_capabilities(self) -> None:
        op = str(uuid4())
        body = begin_body(3)
        for expected in (201, 200):
            r = await self.v.client.put(BASE + op, json=body, headers=headers())
            self.assertEqual(r.status_code, expected, r.text)
        for _ in range(2):
            self.assertEqual((await chunk(self.v, op, b"abc")).json()["check_bytes"], 3)
        for _ in range(2):
            self.assertEqual((await action(self.v, op, "checked", byte_count=3, sha256=hashlib.sha256(b"abc").hexdigest())).status_code, 200)
        for _ in range(2):
            self.assertEqual((await chunk(self.v, op, b"abc", phase="store")).json()["store_bytes"], 3)
        ready = (await action(self.v, op, "finalize")).json()
        self.assertEqual(ready["state"], "ready")
        self.assertEqual((await action(self.v, op, "finalize")).json()["attachment_id"], ready["attachment_id"])
        self.assertEqual((await action(self.v, op, "status")).json()["attachment_id"], ready["attachment_id"])
        self.assertEqual((await action(self.v, op, "cancel")).json()["state"], "cancelled")
        self.assertEqual((await action(self.v, op, "cancel")).json()["state"], "cancelled")
        r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers=headers())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"version": 1, "max_file_bytes": 1_000_000_000, "max_files": 5,
            "chunk_bytes": CHUNK_BYTES, "large_uploads_enabled": True, "capacity_configured": True, "streaming_reads": True})

    async def test_capacity_quota_and_total_errors_unchanged(self) -> None:
        r = await self.v.client.put(BASE + str(uuid4()), json=begin_body(1_000_000_001), headers=headers())
        self.error(r, 413, "attachment_too_large")
        self.assertEqual(r.json()["detail"], {"code": "attachment_too_large", "max_bytes": 1_000_000_000, "retryable": False})
        r = await self.v.client.put(BASE.replace("alpha", "unconfigured") + str(uuid4()),
            json=begin_body(20_000_000), headers=headers())
        self.assertEqual(r.status_code, 201, r.text)
        for slug, size, status, code in (("quota", 10_485_761, 413, "attachment_quota_exceeded"),):
            r = await self.v.client.put(BASE.replace("alpha", slug) + str(uuid4()), json=begin_body(size), headers=headers())
            self.error(r, status, code)
            if slug == "quota":
                self.assertEqual(r.json(), {"detail": {"code": code, "max_bytes": None, "retryable": False,
                    "used_bytes": 50_000_000_000, "reserved_bytes": 0, "requested_bytes": 10_485_761, "limit_bytes": 50_000_000_000}})

    async def test_bounded_framing_and_actual_bytes(self) -> None:
        op = await begin(self.v, CHUNK_BYTES)
        r = await chunk(self.v, op, b"x" * CHUNK_BYTES)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["check_bytes"], CHUNK_BYTES)
        # A declared oversize refuses without waiting for a body.
        reader, writer = await opened(self.v, op, length=CHUNK_BYTES + 1)
        writer.write(b"x" * 65_536)  # refusal reaches an already sending client
        await writer.drain()
        self.assertEqual(await response(reader), (413, {"detail": {
            "code": "attachment_too_large", "max_bytes": 1_000_000_000, "retryable": False}}))
        writer.close()
        await writer.wait_closed()
        await action(self.v, op, "cancel")
        op = await begin(self.v, CHUNK_BYTES)
        reader, writer = await opened(self.v, op, length=None)
        writer.write(f"{CHUNK_BYTES + 1:x}\r\n".encode() + b"x" * (CHUNK_BYTES + 1) + b"\r\n0\r\n\r\n")
        await writer.drain()
        self.assertEqual((await response(reader))[0], 413)
        writer.close()
        await writer.wait_closed()
        self.assertEqual((await action(self.v, op, "status")).json()["check_bytes"], 0)
        await action(self.v, op, "cancel")
        # Malformed/truncated chunk framing never produces a chunk receipt.
        for wire in (b"bogus\r\n", b"1\r\nxNO", b"2\r\nx"):
            op = await begin(self.v, 2)
            reader, writer = await opened(self.v, op, length=None)
            writer.write(wire)
            await writer.drain()
            writer.write_eof()
            self.assertEqual((await response(reader))[0], 400)
            writer.close()
            await writer.wait_closed()
            await action(self.v, op, "cancel")
        r = await self.v.client.put(BASE + str(uuid4()), content=b"x" * 65_537,
            headers={**headers(), "Content-Type": "application/json"})
        self.error(r, 400, "invalid_request")
        padded_id = str(uuid4())
        padded = json.dumps(begin_body(1)).encode()
        r = await self.v.client.put(BASE + padded_id, content=padded + b" " * (65_536 - len(padded)),
            headers={**headers(), "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 201, r.text)
        await action(self.v, padded_id, "cancel")
        # Encoded fixed path components cannot fall back to eager buffering.
        reader, writer = await asyncio.open_connection("127.0.0.1", self.v.connector.port)
        path = (BASE + str(uuid4()) + "/check/0").replace("thread-file", "%74hread-file")
        writer.write((f"PUT {path} HTTP/1.1\r\nHost: localhost\r\n{DEVICE_HEADER}: {self.v.connector.credential}\r\n"
            f"{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\nContent-Length: {CHUNK_BYTES + 1}\r\n\r\n").encode())
        await writer.drain()
        self.assertEqual((await response(reader))[0], 413)
        writer.close()
        await writer.wait_closed()

    async def test_overlap_busy_disconnect_cancel_and_read(self) -> None:
        a = await begin(self.v, CHUNK_BYTES)
        b = str(uuid4())
        r = await self.v.client.put(BASE.replace("alpha", "beta") + b, json=begin_body(CHUNK_BYTES), headers=headers())
        self.assertEqual(r.status_code, 201, r.text)
        first = await opened(self.v, a)
        second = await opened(self.v, b, slug="beta")
        first[1].write(b"x")
        second[1].write(b"x")
        await first[1].drain()
        await second[1].drain()
        await eventually(lambda: slots(self.v.org)[2] == 1 and slots(self.v.state.get_org("beta"))[2] == 1)
        self.assertEqual((await self.v.client.get("/api/v1/orgs/alpha/threads")).status_code, 200)
        upstream_count = len(self.v.connector.observed)
        reader, writer = await opened(self.v, a)
        # Client has already started sending when the connector rejects it.
        writer.write(b"x" * 65_536)
        await writer.drain()
        code, detail = await busy_response(reader)
        self.assertEqual((code, detail), (429, {"detail": {"code": "upload_busy", "max_bytes": None, "retryable": True}}))
        self.assertEqual(len(self.v.connector.observed), upstream_count, "busy connector must not open an upstream request")
        writer.close()
        await writer.wait_closed()
        # Disconnect one, finish the other by explicit cancel through connector.
        first[1].close()
        await first[1].wait_closed()
        await eventually(lambda: slots(self.v.org)[2] == 0)
        cancel = await self.v.client.post(BASE.replace("alpha", "beta") + b + "/cancel", json=control(), headers=headers())
        self.assertIn(cancel.status_code, (200, 202), cancel.text)
        await response(second[0])
        second[1].close()
        await second[1].wait_closed()
        await eventually(all_slots_free)

        # Daemon-level early 429 with only one connector slot occupied.
        c = await begin(self.v, CHUNK_BYTES)
        first = await opened(self.v, c)
        first[1].write(b"x")
        await first[1].drain()
        await eventually(lambda: slots(self.v.org)[2] == 1)
        reader, writer = await opened(self.v, c)
        writer.write(b"x" * 65_536)
        await writer.drain()
        self.assertEqual((await busy_response(reader))[0], 429)
        writer.close()
        first[1].close()
        await writer.wait_closed()
        await first[1].wait_closed()
        await eventually(all_slots_free)
        await action(self.v, a, "cancel")
        await action(self.v, c, "cancel")
        resumed = await begin(self.v, 1)
        self.assertEqual((await chunk(self.v, resumed, b"z")).status_code, 200)
        await action(self.v, resumed, "cancel")

    async def test_legacy_private_get_limit_range_and_denials(self) -> None:
        from runtime.infrastructure.thread_scoped_attachment_store import ThreadScopedAttachmentStore

        data = b"x" * 10_485_760
        attachment = str(uuid4())
        store = ThreadScopedAttachmentStore(self.v.org.root / "threads")
        store.put("THR-1", attachment, data)
        self.v.org.db.insert_thread_scoped_attachment(attachment_id=attachment, thread_id="THR-1",
            display_name="synthetic.bin", size_bytes=len(data), content_type="application/octet-stream", uploaded_by="founder")
        path = f"/api/v1/orgs/alpha/threads/THR-1/attachments/{attachment}"
        r = await self.v.client.get(path, params={"agent": "founder"})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(len(r.content), 10_485_760)
        self.assertEqual(hashlib.sha256(r.content).digest(), hashlib.sha256(data).digest())
        etag = r.headers["etag"]
        for validator, expected in ((etag, 206), ('"changed"', 200)):
            r = await self.v.client.get(path, params={"agent": "founder"},
                headers={"Range": "bytes=0-2097151", "If-Range": validator})
            self.assertEqual(r.status_code, expected)
            self.assertEqual(len(r.content), CHUNK_BYTES if expected == 206 else len(data))
            self.assertEqual(self.v.connector.observed[-1].get("if-range"), validator)
        for method, route in (("HEAD", path), ("GET", "/api/v1/orgs/alpha/artifacts/unknown"),
                              ("GET", "/api/v1/orgs/alpha/artifacts")):
            self.assertEqual((await self.v.client.request(method, route)).status_code, 403)

    async def test_device_bearer_actor_and_header_boundaries(self) -> None:
        for proof in (TASK, INVOCATION):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.v.connector.port)
            writer.write((f"PUT {BASE}{uuid4()}/check/0 HTTP/1.1\r\nHost: localhost\r\n"
                f"{DEVICE_HEADER}: {self.v.connector.credential}\r\n{PROOF_HEADER}: {headers(proof)[PROOF_HEADER]}\r\n"
                f"Content-Length: {CHUNK_BYTES}\r\n\r\n").encode())
            await writer.drain()
            self.assertEqual((await response(reader))[0], 403)
            writer.close()
            await writer.wait_closed()
        for credential in ("", "wrong"):
            r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers={**headers(), DEVICE_HEADER: credential})
            self.assertEqual(r.status_code, 403)
        for bearer in ("", "wrong"):
            self.v.connector.provider._bearer = bearer
            r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers=headers())
            self.error(r, 401, "authentication_required")
        self.v.connector.provider._bearer = TOKEN
        r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities",
            headers={**headers(), "Authorization": "Bearer wrong", "X-HappyRanch-Forged": "synthetic"})
        self.assertEqual(r.status_code, 200, r.text)  # final hop alone supplies bearer
        self.assertNotIn("x-happyranch-forged", self.v.connector.observed[-1])
        self.assertIn("x-happyranch-file-proof", self.v.connector.observed[-1])
        r = await self.v.client.get("/api/v1/orgs/alpha/threads", headers={**headers(), "X-HappyRanch-Forged": "synthetic", "If-Range": '"synthetic"'})
        self.assertEqual(r.status_code, 200, r.text)
        sent = self.v.connector.observed[-1]
        self.assertNotIn("x-happyranch-file-proof", sent)
        self.assertNotIn("x-happyranch-forged", sent)
        self.assertEqual(sent["if-range"], '"synthetic"')
        for method, path in (("POST", BASE + str(uuid4())), ("DELETE", BASE + str(uuid4())),
                             ("GET", BASE + str(uuid4()) + "/check/0"),
                             ("POST", "/api/v1/orgs/alpha/threads/THR-1/reply")):
            self.assertEqual((await self.v.client.request(method, path, headers=headers())).status_code, 403)
        op = await begin(self.v, CHUNK_BYTES)
        reader, writer = await opened(self.v, op)
        writer.write(b"x")
        await writer.drain()
        await eventually(lambda: slots(self.v.org)[2] == 1)
        result = await asyncio.to_thread(self.v.connector.pairing.revoke, self.v.connector.device)
        self.assertTrue(result.complete)
        self.assertEqual((await response(reader))[0], 403)
        writer.close()
        await writer.wait_closed()
        await eventually(all_slots_free)
        await eventually(lambda: slots(self.v.org)[2] == 0)
        self.assertEqual((await self.v.client.get("/api/v1/orgs/alpha/threads")).status_code, 403)

    async def test_split_secret_has_fixed_envelope_and_no_files(self) -> None:
        self.v.snapshot.stop()  # actual encrypted synthetic store, as in B2
        keys = {}
        def read(keyring: OSKeyring) -> bytes | None:
            return keys.get(keyring.account)
        def create(keyring: OSKeyring) -> bytes:
            keys[keyring.account] = b"s" * 32
            return keys[keyring.account]
        try:
            with patch.object(OSKeyring, "read", read), patch.object(OSKeyring, "create", create):
                store = OrgSecrets(self.v.org.root)
                _STORES[self.v.org.root.resolve()] = store
                secret = "synthetic-remote-boundary-secret"
                store.mutate("create", "SYNTHETIC", secret, str(uuid4()))
                baseline = census(self.v)
                for split in (1, len(secret) - 1):
                    op = await begin(self.v, CHUNK_BYTES + len(secret) - split)
                    self.assertEqual((await chunk(self.v, op, b"x" * (CHUNK_BYTES - split) + secret[:split].encode())).status_code, 200)
                    r = await chunk(self.v, op, secret[split:].encode(), 1)
                    self.assertEqual((r.status_code, r.json()), (409, {"detail": {
                        "code": "org_secret_content_refused", "message": REFUSAL_MESSAGE}}))
                    self.assertEqual(r.headers["cache-control"], "no-store")
                    self.assertEqual(census(self.v), baseline)
                    self.assertFalse((self.v.org.root / "threads/.upload-staging" / op).exists())
                    with self.v.org.db._lock:
                        row = self.v.org.db._conn.execute("SELECT metadata_json,manifest,attachment_id FROM thread_file_operations_v1 WHERE operation_id=?", (op,)).fetchone()
                    self.assertEqual(tuple(row), (None, None, None))
                    await refresh(self.v)

        finally:
            _STORES.pop(self.v.org.root.resolve(), None)

    async def test_protected_identity_ingress_preserves_only_upload_proof(self) -> None:
        for path, proof_forwarded in (("/api/v1/orgs/alpha/thread-file-capabilities", True),
                                      ("/api/v1/orgs/alpha/threads", False)):
            reader, writer = await asyncio.open_unix_connection(str(self.v.connector.unix_path))
            identity = b"synthetic-node"
            writer.write(b"HRID\x01" + len(identity).to_bytes(2, "big") + identity)
            writer.write((f"GET {path} HTTP/1.1\r\nHost: localhost\r\n"
                f"{DEVICE_HEADER}: {self.v.connector.credential}\r\n{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\n"
                "X-HappyRanch-Forged: synthetic\r\nIf-Range: \"synthetic\"\r\n\r\n").encode())
            await writer.drain()
            self.assertEqual((await response(reader))[0], 200)
            sent = self.v.connector.observed[-1]
            self.assertEqual("x-happyranch-file-proof" in sent, proof_forwarded)
            self.assertNotIn("x-happyranch-forged", sent)
            self.assertIn("if-range", sent)
            writer.close()
            await writer.wait_closed()

    async def test_byte_inactivity_and_slow_progress(self) -> None:
        # Test-side clock budget compression, no shipped flag/export. B2's
        # retained HTTP script separately observes the real 120-second timer.
        with patch.object(thread_uploads, "IDLE_SECONDS", 0.4):
            op = await begin(self.v, 3)
            reader, writer = await opened(self.v, op, length=3)
            started = time.monotonic()
            try:
                for value in (b"a", b"b", b"c"):
                    writer.write(value)
                    await writer.drain()
                    await asyncio.sleep(0.25)
                self.assertEqual((await response(reader))[0], 200)
            except (ConnectionError, asyncio.IncompleteReadError):
                self.fail("progressing body closed before byte inactivity")
            self.assertGreater(time.monotonic() - started, 0.4)
            writer.close()
            await writer.wait_closed()
            await action(self.v, op, "cancel")
            op = await begin(self.v, CHUNK_BYTES)
            reader, writer = await opened(self.v, op)
            writer.write(b"x")
            await writer.drain()
            await eventually(lambda: slots(self.v.org)[2] == 1)
            self.assertEqual((await response(reader))[0], 400)
            writer.close()
            await writer.wait_closed()
            await eventually(all_slots_free)
            await eventually(lambda: slots(self.v.org)[2] == 0)


def serve_connector(root: Path, daemon_port: int) -> None:
    connector = Connector(daemon_port, root)
    try:
        # Synthetic fixture credential is delivered privately over the pipe;
        # never print this handshake to evidence streams.
        print(json.dumps({"pid": os.getpid(), "port": connector.port, "credential": connector.credential,
                          "private_home": str(Path.home())}), flush=True)
        while not (root / "connector-stop").exists():
            time.sleep(0.05)
    finally:
        connector.close()


def qualify() -> None:
    """Independent connector/daemon processes; real 1 GB write + disk hash."""
    with tempfile.TemporaryDirectory(prefix="remote-qualification-") as temporary:
        root = Path(temporary)
        daemon = subprocess.Popen([sys.executable, str(Path(__file__).with_name("test_thread_file_routes.py")), "--serve", str(root)],
                                  stdout=subprocess.PIPE, text=True)
        connector = None
        samples = []
        stop = threading.Event()
        sampler = None
        def sample() -> dict:
            result = {}
            for name, child in (("daemon", daemon), ("connector", connector)):
                values = dict(line.split(":", 1) for line in Path(f"/proc/{child.pid}/smaps_rollup").read_text().splitlines() if ":" in line)
                result[name] = {key.lower() + "_bytes": int(values[key].split()[0]) * 1024 for key in ("Rss", "Pss")}
            return result
        def memory() -> None:
            while not stop.wait(0.1):
                try:
                    samples.append(sample())
                except (OSError, KeyError):
                    pass
        try:
            ready = json.loads(daemon.stdout.readline())
            assert ready["pid"] == daemon.pid and str(root) in ready["runtime"]
            connector = subprocess.Popen([sys.executable, __file__, "--serve", str(root), str(ready["port"])],
                                         stdout=subprocess.PIPE, text=True)
            remote = json.loads(connector.stdout.readline())
            assert remote["pid"] == connector.pid
            assert Path(remote["private_home"]).is_relative_to(Path(tempfile.gettempdir()))
            print(json.dumps({"daemon_pid": daemon.pid, "connector_pid": connector.pid,
                "isolated_runtime": ready["runtime"], "daemon_private_home": ready["private_home"],
                "connector_private_home": remote["private_home"]}), flush=True)
            sampler = threading.Thread(target=memory)
            sampler.start()
            with httpx.Client(base_url=f"http://127.0.0.1:{remote['port']}",
                headers={DEVICE_HEADER: remote["credential"]}, timeout=120) as client:
                for size in (1, 1_000_000_000):
                    start_sample = len(samples)
                    samples.append(sample())
                    started = time.monotonic()
                    op = str(uuid4())
                    r = client.put(BASE + op, json=begin_body(size), headers=headers())
                    assert r.status_code == 201, r.text
                    digest = hashlib.sha256()
                    for offset in range(0, size, CHUNK_BYTES):
                        data = b"x" * min(CHUNK_BYTES, size - offset)
                        digest.update(data)
                        r = client.put(BASE + op + f"/check/{offset // CHUNK_BYTES}", content=data,
                            headers={**headers(), "Content-Type": "application/octet-stream"})
                        assert r.status_code == 200, r.text
                    r = client.post(BASE + op + "/checked", json={**control(), "byte_count": size, "sha256": digest.hexdigest()}, headers=headers())
                    assert r.status_code == 200, r.text
                    for offset in range(0, size, CHUNK_BYTES):
                        r = client.put(BASE + op + f"/store/{offset // CHUNK_BYTES}", content=b"x" * min(CHUNK_BYTES, size - offset),
                            headers={**headers(), "Content-Type": "application/octet-stream"})
                        assert r.status_code == 200, r.text
                    r = client.post(BASE + op + "/finalize", json=control(), headers=headers())
                    assert r.status_code == 200 and r.json()["state"] == "ready", r.text
                    path = root / "runtime/orgs/alpha/threads/.upload-staging" / op / "ready"
                    disk_hash = hashlib.sha256()
                    count = 0
                    with path.open("rb") as source:
                        while data := source.read(65_536):
                            count += len(data)
                            disk_hash.update(data)
                    assert count == size and disk_hash.hexdigest() == digest.hexdigest() == r.json()["sha256"]
                    samples.append(sample())
                    recent = samples[start_sample:]
                    print(json.dumps({"size_bytes": size, "actually_written": count, "sha256": disk_hash.hexdigest(),
                        "seconds": time.monotonic() - started, "samples": len(recent),
                        **{name: {"peak_" + key: max(s[name][key] for s in recent) for key in ("rss_bytes", "pss_bytes")}
                           for name in ("connector", "daemon")}}), flush=True)
                r = client.put(BASE + str(uuid4()), json=begin_body(1_000_000_001), headers=headers())
                assert r.status_code == 413 and r.json()["detail"]["max_bytes"] == 1_000_000_000, r.text
                op = str(uuid4())
                r = client.put(BASE + op, json=begin_body(None), headers=headers())
                assert r.status_code == 201, r.text
                for offset in range(0, 1_000_000_001, CHUNK_BYTES):
                    r = client.put(BASE + op + f"/check/{offset // CHUNK_BYTES}",
                        content=b"x" * min(CHUNK_BYTES, 1_000_000_001 - offset),
                        headers={**headers(), "Content-Type": "application/octet-stream"})
                    if offset + CHUNK_BYTES < 1_000_000_001:
                        assert r.status_code == 200, r.text
                assert r.status_code == 413 and r.json()["detail"]["max_bytes"] == 1_000_000_000, r.text
                assert not (root / "runtime/orgs/alpha/threads/.upload-staging" / op).exists()
                print(json.dumps({"actual_check_bytes_sent": 1_000_000_001, "status": r.status_code, "detail": r.json()["detail"]}), flush=True)
        finally:
            stop.set()
            if sampler is not None:
                sampler.join()
            try:
                if connector is not None:
                    (root / "connector-stop").touch()
                    connector.wait(timeout=30)
            finally:
                (root / "stop").touch()
                daemon.wait(timeout=30)
            print(daemon.stdout.read(), end="")
            assert daemon.returncode == 0, daemon.returncode
            if connector is not None:
                assert connector.returncode == 0, connector.returncode


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve_connector(Path(sys.argv[2]), int(sys.argv[3]))
    elif "--qualify" in sys.argv:
        qualify()
    else:
        unittest.main()
