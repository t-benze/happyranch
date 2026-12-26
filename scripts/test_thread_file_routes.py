"""B2 HTTP evidence in a disposable real create_app lifespan and TCP listener.

Run: uv run --frozen python scripts/test_thread_file_routes.py -v
Written HTTP 0/1/999999999/1000000000-byte qualification: --qualify (job).
No retired-suite imports, live runtime/config, provider or service manager.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from unittest.mock import patch
from uuid import uuid4

# This retained fixture sets a private HOME and daemon-home BEFORE runtime
# imports, asserts every locator, seeds isolated config and acquires a real lock.
from test_thread_file_lifecycle import Venue, TOKEN, CONFIG, slots

import httpx
import uvicorn
from starlette.requests import Request
from runtime.daemon.routes.thread_files import _control
from runtime.infrastructure.thread_file_operations import CHUNK_BYTES, WholeFileCheck
from runtime.infrastructure.thread_file_staging import StagingFile
from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError
from runtime.models import TaskRecord, TaskStatus, ThreadRecord
from runtime.org_secrets.content import REFUSAL_MESSAGE
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import OrgSecrets, _STORES
from runtime.org_secrets.names import SecretError

FOUNDER = {"kind": "founder"}
PROOF_HEADER = "X-HappyRanch-File-Proof"  # independent public wire oracle
TASK = {"kind": "task", "agent_id": "keeper", "task_id": "TASK-1", "session_id": "synthetic-session"}
INVOCATION = {"kind": "invocation", "agent_id": "other", "thread_id": "THR-1", "invocation_token": "synthetic-invocation"}
BASE = "/api/v1/orgs/alpha/thread-file-operations/"


def control(proof: dict = FOUNDER) -> dict:
    return {"version": 1, "proof": proof}


def headers(proof: dict = FOUNDER) -> dict:
    encoded = base64.urlsafe_b64encode(json.dumps(control(proof), separators=(",", ":")).encode()).decode().rstrip("=")
    return {PROOF_HEADER: encoded}


def begin_body(size: int | None, proof: dict = FOUNDER) -> dict:
    return {**control(proof), "destination": {"kind": "thread", "draft_id": str(uuid4()), "thread_id": "THR-1"},
            "display_name": "synthetic.bin", "content_type": "application/octet-stream", "size_bytes": size}


class HTTPVenue(Venue):
    async def start(self) -> None:
        await super().start()
        for slug in self.state.orgs:
            await self.idle(slug)
        self.org = self.state.get_org("alpha")
        for other in self.state.orgs.values():
            if other is not self.org:
                other.db.insert_thread(ThreadRecord(id="THR-1", subject="Other synthetic org"))
        self.org.db.insert_thread(ThreadRecord(id="THR-1", subject="Synthetic HTTP"))
        self.org.db.add_thread_participant("THR-1", "keeper", added_by="founder")
        self.org.db.add_thread_participant("THR-1", "other", added_by="founder")
        self.org.db.insert_task(TaskRecord(id="TASK-1", brief="Synthetic", status=TaskStatus.IN_PROGRESS, assigned_agent="keeper"))
        self.org.sessions.set_active("TASK-1", "keeper", TASK["session_id"], org_slug="alpha")
        with self.org.db._lock:
            self.org.db._conn.execute("INSERT INTO thread_invocations (thread_id,agent_name,invocation_token,triggering_seq,purpose,status,enqueued_at) "
                "VALUES ('THR-1','other','synthetic-invocation',0,'reply','pending','2026-12-05T00:00:00+00:00')")
            self.org.db._conn.commit()
        await self.client.aclose()
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.settings.daemon_port,
                                                   lifespan="off", log_level="error", access_log=False))
        self.listener = asyncio.create_task(self.server.serve())
        async with asyncio.timeout(10):
            while not self.server.started:
                if self.listener.done():
                    self.listener.result()
                await asyncio.sleep(0.01)
        self.client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{self.settings.daemon_port}",
            headers={"Authorization": "Bearer " + TOKEN}, timeout=30)

    async def stop(self) -> None:
        if hasattr(self, "server"):
            self.server.should_exit = True
            await self.listener
            del self.server
        await super().stop()


async def begin(v: HTTPVenue, size: int | None, proof: dict = FOUNDER, *, body: dict | None = None) -> str:
    operation_id = str(uuid4())
    response = await v.client.put(BASE + operation_id, json=body or begin_body(size, proof), headers=headers(proof))
    assert response.status_code == 201, (response.status_code, response.text)
    return operation_id


async def chunk(v: HTTPVenue, op: str, data: bytes, index: int = 0, *, phase: str = "check", proof: dict = FOUNDER) -> httpx.Response:
    return await v.client.put(BASE + op + f"/{phase}/{index}", content=data,
                              headers={**headers(proof), "Content-Type": "application/octet-stream"})


async def action(v: HTTPVenue, op: str, name: str, proof: dict = FOUNDER, **extra: object) -> httpx.Response:
    return await v.client.post(BASE + op + "/" + name, json={**control(proof), **extra}, headers=headers(proof))


async def prepare(v: HTTPVenue, data: bytes, proof: dict = FOUNDER) -> str:
    op = await begin(v, len(data), proof)
    if data:
        assert (await chunk(v, op, data, proof=proof)).status_code == 200
    response = await action(v, op, "checked", proof, byte_count=len(data), sha256=hashlib.sha256(data).hexdigest())
    assert response.status_code == 200, response.text
    return op


async def refresh(v: HTTPVenue) -> None:
    for index in range(100):
        try:
            await asyncio.to_thread(v.org.thread_file_uploads.refresh_usage, restart=index == 0)
            return
        except UploadError as exc:
            if exc.code != UploadCode.USAGE_UNAVAILABLE:
                raise
    raise AssertionError("fixture inventory incomplete")


def census(v: HTTPVenue) -> tuple:
    root = v.org.root / "threads"
    files = tuple(sorted((str(p.relative_to(root)), p.stat().st_size) for p in root.rglob("*") if p.is_file()))
    with v.org.db._lock:
        attachments = tuple(tuple(r) for r in v.org.db._conn.execute("SELECT * FROM thread_scoped_attachments"))
    return files, attachments


async def socket_open(v: HTTPVenue, op: str, *, length: int | None = CHUNK_BYTES, phase: str = "check", slug: str = "alpha") -> tuple:
    reader, writer = await asyncio.open_connection("127.0.0.1", v.settings.daemon_port)
    framing = f"Content-Length: {length}\r\n" if length is not None else "Transfer-Encoding: chunked\r\n"
    writer.write((f"PUT {BASE.replace('alpha', slug)}{op}/{phase}/0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\n"
                  f"{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\nContent-Type: application/octet-stream\r\n{framing}\r\n").encode())
    await writer.drain()
    return reader, writer


async def response(reader: asyncio.StreamReader, *, timeout: float = 5) -> tuple[int, dict]:
    async with asyncio.timeout(timeout):
        raw = await reader.readuntil(b"\r\n\r\n")
        code = int(raw.split(b" ", 2)[1])
        values = dict(line.lower().split(b": ", 1) for line in raw.split(b"\r\n")[1:] if b": " in line)
        data = await reader.readexactly(int(values[b"content-length"]))
        return code, json.loads(data)


class Routes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="thread-file-http-")
        configs = {"alpha": CONFIG, "beta": CONFIG, "unconfigured": None}
        if self._testMethodName == "test_capacity_size_order_and_changed_bytes":
            configs["off"] = {**CONFIG, "large_thread_uploads_enabled": False}
            configs["quota"] = None
        self.v = HTTPVenue(Path(self.temp.name), configs=configs)
        await self.v.start()
        if "quota" in self.v.state.orgs:
            quota = self.v.state.get_org("quota")
            with (quota.root / "threads" / "existing.bin").open("wb") as stream:
                stream.truncate(50_000_000_000)
            from scripts.test_thread_file_recovery import refresh as refresh_service
            await asyncio.to_thread(refresh_service, quota.thread_file_uploads)

    async def asyncTearDown(self) -> None:
        await self.v.close()
        self.temp.cleanup()

    def error(self, r: httpx.Response, status: int, code: str) -> None:
        self.assertEqual(r.status_code, status, r.text)
        self.assertEqual(r.json()["detail"]["code"], code)
        self.assertEqual(set(r.json()["detail"]), {"code", "max_bytes", "retryable"})
        self.assertEqual(r.headers["cache-control"], "no-store")

    async def test_roundtrip_actors_replays_and_no_publication(self) -> None:
        for proof, kind in ((FOUNDER, "thread"), (FOUNDER, "compose"), (TASK, "thread"), (TASK, "compose"), (INVOCATION, "thread")):
            body = begin_body(1, proof)
            if kind == "compose":
                body["destination"] = {"kind": "compose", "draft_id": str(uuid4()), "recipients": ["@founder"]}
            op = await begin(self.v, 1, proof, body=body)
            r = await self.v.client.put(BASE + op, json=body, headers=headers(proof))
            self.assertEqual(r.status_code, 200, r.text)
            for _ in range(2):
                r = await chunk(self.v, op, b"x", proof=proof)
                self.assertEqual((r.status_code, r.json()["check_bytes"]), (200, 1))
            for _ in range(2):
                r = await action(self.v, op, "checked", proof, byte_count=1, sha256=hashlib.sha256(b"x").hexdigest())
                self.assertEqual((r.status_code, r.json()["state"]), (200, "storing"))
            for _ in range(2):
                r = await chunk(self.v, op, b"x", phase="store", proof=proof)
                self.assertEqual((r.status_code, r.json()["store_bytes"]), (200, 1))
            ids = [(await action(self.v, op, "finalize", proof)).json()["attachment_id"] for _ in range(2)]
            self.assertEqual(ids[0], ids[1])
            self.assertIsNotNone(ids[0])
            self.assertEqual((await action(self.v, op, "status", proof)).json()["state"], "ready")
            for _ in range(2):
                r = await action(self.v, op, "cancel", proof)
                self.assertEqual((r.status_code, r.json()["state"]), (200, "cancelled"))
            # A fresh inventory, as the real lifecycle does after cancellation.
            await refresh(self.v)
        self.assertEqual(census(self.v)[1], ())
        self.assertEqual(slots(self.v.org), (0, 0, 0))

    async def test_strict_controls_and_early_authority(self) -> None:
        op = str(uuid4())
        valid = json.dumps(begin_body(1)).encode()
        # Each negative has every otherwise-required Begin field, so another
        # missing-field guard cannot hide a broken parser/type/extra-field gate.
        for content in (valid.replace(b'"version": 1', b'"version":1,"version":1'),
                        valid.replace(b'"kind": "founder"', b'"kind":"founder","kind":"founder"'),
                        valid.replace(b'"version": 1', b'"version":true'),
                        valid.replace(b'"version": 1', b'"version":2'),
                        valid[:-1] + b',"unknown":1}',
                        valid.replace(b'"size_bytes": 1', b'"size_bytes":NaN'),
                        valid.replace(b'"size_bytes": 1', b'"size_bytes":true'),
                        valid.replace(b'"size_bytes": 1', b'"size_bytes":"1"'), b"x" * 65_537):
            r = await self.v.client.put(BASE + op, content=content, headers={**headers(), "Content-Type": "application/json"})
            self.error(r, 400, "invalid_request")
        r = await self.v.client.put(BASE + op, json=begin_body(1), headers={**headers(), "Authorization": "Bearer wrong"})
        self.error(r, 401, "authentication_required")
        r = await self.v.client.put(BASE + op, json=begin_body(1), headers={PROOF_HEADER: "bad"})
        self.error(r, 401, "proof_invalid")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.v.settings.daemon_port)
        writer.write((f"PUT {BASE}{op}/check/0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer wrong\r\n"
            f"{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\nContent-Type: application/octet-stream\r\nContent-Length: {CHUNK_BYTES}\r\n\r\n").encode())
        await writer.drain()
        self.assertEqual((await response(reader))[0], 401)  # no body byte sent
        writer.close()
        self.assertEqual(slots(self.v.org), (0, 0, 0))
        r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers=headers())
        self.assertEqual(r.json(), dict(version=1, max_file_bytes=1_000_000_000, max_files=5, chunk_bytes=CHUNK_BYTES,
                                       large_uploads_enabled=True, capacity_configured=True, streaming_reads=True))

    async def test_capacity_size_order_and_changed_bytes(self) -> None:
        r = await self.v.client.put(BASE + str(uuid4()), json=begin_body(1_000_000_001), headers=headers())
        self.error(r, 413, "attachment_too_large")
        self.assertEqual(r.json()["detail"]["max_bytes"], 1_000_000_000)
        r = await self.v.client.put(BASE.replace("alpha", "unconfigured") + str(uuid4()), json=begin_body(20_000_000), headers=headers())
        self.assertEqual(r.status_code, 201, r.text)
        cancelled = await self.v.client.post(str(r.request.url) + "/cancel", json=control(), headers=headers())
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        r = await self.v.client.put(BASE.replace("alpha", "off") + str(uuid4()), json=begin_body(20_000_000), headers=headers())
        self.assertEqual(r.status_code, 201, r.text)
        cancelled = await self.v.client.post(str(r.request.url) + "/cancel", json=control(), headers=headers())
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        r = await self.v.client.put(BASE.replace("alpha", "quota") + str(uuid4()), json=begin_body(10_485_761), headers=headers())
        self.assertEqual(r.status_code, 413, r.text)
        self.assertEqual(r.json(), {"detail": {
            "code": "attachment_quota_exceeded", "max_bytes": None, "retryable": False,
            "used_bytes": 50_000_000_000, "reserved_bytes": 0, "requested_bytes": 10_485_761, "limit_bytes": 50_000_000_000}})
        self.assertEqual(r.headers["cache-control"], "no-store")
        quota = self.v.state.get_org("quota")
        with quota.db._lock:
            self.assertEqual(quota.db._conn.execute("SELECT COUNT(*) FROM thread_file_operations_v1").fetchone()[0], 0)
        schema = (await self.v.client.get("/openapi.json")).json()
        detail = schema["paths"][BASE.replace("alpha", "{slug}") + "{operation_id}"]["put"]["responses"]["413"][
            "content"]["application/json"]["schema"]["properties"]["detail"]
        self.assertEqual([set(branch["required"]) for branch in detail["anyOf"]], [
            {"code", "max_bytes", "retryable"},
            {"code", "max_bytes", "retryable", "used_bytes", "reserved_bytes", "requested_bytes", "limit_bytes"}])
        self.assertTrue(all(branch["additionalProperties"] is False for branch in detail["anyOf"]))
        legacy = await self.v.client.post("/api/v1/orgs/unconfigured/threads/THR-1/attachments?agent=founder",
                                          files={"file": ("small.txt", b"x", "text/plain")})
        self.assertEqual((legacy.status_code, legacy.json()["size_bytes"]), (200, 1))
        op = await begin(self.v, 1)
        self.error(await chunk(self.v, op, b"x", 1), 400, "invalid_order")
        self.assertEqual((await chunk(self.v, op, b"x")).status_code, 200)
        self.error(await chunk(self.v, op, b"y"), 409, "chunk_conflict")
        await refresh(self.v)
        op = await prepare(self.v, b"x")
        self.error(await chunk(self.v, op, b"y", phase="store"), 409, "source_changed")
        self.assertEqual(census(self.v)[1], ())

    async def test_receipt_only_and_access_loss(self) -> None:
        op = await begin(self.v, 1, TASK)
        self.v.org.sessions.clear("TASK-1", "keeper")
        with patch("runtime.daemon.routes.thread_files._enrolled", side_effect=AssertionError("receipt performed source lookup")), \
             patch.object(self.v.org.thread_file_uploads.capacity, "usage", side_effect=AssertionError("receipt performed capacity lookup")):
            r = await action(self.v, op, "status", TASK)
        self.assertEqual((r.status_code, r.json()["capacity"]), (200, None))
        for name in ("cancel", "finalize", "checked"):
            r = await action(self.v, op, name, TASK)
            self.error(r, 401, "proof_invalid")
        self.error(await action(self.v, op, "status", {**TASK, "session_id": "other-session"}), 403, "operation_owner_mismatch")
        self.error(await action(self.v, op, "status", FOUNDER), 403, "operation_owner_mismatch")
        inv = await begin(self.v, 1, INVOCATION)
        with self.v.org.db._lock:
            self.v.org.db._conn.execute("UPDATE thread_invocations SET status='consumed' WHERE invocation_token='synthetic-invocation'")
            self.v.org.db._conn.commit()
        r = await action(self.v, inv, "status", INVOCATION)
        self.assertEqual((r.status_code, r.json()["capacity"]), (200, None))
        self.error(await action(self.v, inv, "cancel", INVOCATION), 409, "proof_consumed")
        self.v.org.db.remove_thread_participant("THR-1", "other")
        self.error(await action(self.v, inv, "status", INVOCATION), 403, "not_participant")
        # Raw proof never enters the upload owner rows.
        with self.v.org.db._lock:
            owner = self.v.org.db._conn.execute("SELECT session_id FROM thread_file_operations_v1 WHERE operation_id=?", (op,)).fetchone()[0]
        self.assertEqual(owner, hashlib.sha256(TASK["session_id"].encode()).hexdigest())

    async def test_socket_busy_cap_disconnect_and_cancel_ingress(self) -> None:
        a, b = await begin(self.v, CHUNK_BYTES), await begin(self.v, CHUNK_BYTES)
        reader, writer = await socket_open(self.v, a)
        writer.write(b"x")
        await writer.drain()
        async with asyncio.timeout(5):
            while slots(self.v.org)[2] != 1:
                await asyncio.sleep(0.01)
        # A sender has already queued the complete 2 MiB, yet gets the early
        # refusal. TCP is genuinely duplex; it need not finish writing first.
        r2, w2 = await socket_open(self.v, b)
        w2.write(b"x" * CHUNK_BYTES)
        code, result = await response(r2)
        self.assertEqual((code, result["detail"]["code"]), (429, "upload_busy"))
        w2.close()
        self.assertEqual((await action(self.v, b, "status")).status_code, 200)
        r = await action(self.v, a, "cancel")
        self.assertIn(r.status_code, (200, 202))
        await response(reader)
        writer.close()
        async with asyncio.timeout(5):
            while slots(self.v.org)[2]:
                await asyncio.sleep(0.01)
        await refresh(self.v)
        # Unknown HTTP length, real chunked framing and an actual cap+1 byte.
        c = await begin(self.v, None)
        r3, w3 = await socket_open(self.v, c, length=None)
        w3.write(f"{CHUNK_BYTES + 1:x}\r\n".encode() + b"x" * (CHUNK_BYTES + 1) + b"\r\n0\r\n\r\n")
        code, result = await response(r3)
        self.assertEqual((code, result["detail"]["code"], result["detail"]["max_bytes"]),
                         (413, "attachment_too_large", 1_000_000_000))
        w3.close()
        await refresh(self.v)
        early = await begin(self.v, None)
        re, we = await socket_open(self.v, early, length=CHUNK_BYTES + 1)
        we.write(b"x" * CHUNK_BYTES)  # declared last byte never arrives
        self.assertEqual((await response(re))[0], 413)
        we.close()
        await refresh(self.v)
        d = await begin(self.v, 100)
        _, wd = await socket_open(self.v, d, length=100)
        wd.write(b"x")
        await wd.drain()
        wd.close()
        await wd.wait_closed()
        async with asyncio.timeout(5):
            while slots(self.v.org)[2]:
                await asyncio.sleep(0.01)
        self.assertEqual((await action(self.v, d, "status")).json()["check_bytes"], 0)

    async def test_secret_both_sides_of_chunk_boundary_and_snapshot_change(self) -> None:
        self.v.snapshot.stop()  # use the actual encrypted synthetic org store
        keys: dict[str, bytes] = {}
        def read(keyring: OSKeyring) -> bytes | None:
            return keys.get(keyring.account)
        def create(keyring: OSKeyring) -> bytes:
            keys[keyring.account] = b"s" * 32
            return keys[keyring.account]
        try:
            with patch.object(OSKeyring, "read", read), patch.object(OSKeyring, "create", create):
                store = OrgSecrets(self.v.org.root)
                _STORES[self.v.org.root.resolve()] = store
                secret = "synthetic-boundary-secret"
                store.mutate("create", "SYNTHETIC", secret, str(uuid4()))
                baseline = census(self.v)
                for split in (1, len(secret) - 1):
                    op = await begin(self.v, CHUNK_BYTES + len(secret) - split)
                    r = await chunk(self.v, op, b"x" * (CHUNK_BYTES - split) + secret[:split].encode())
                    self.assertEqual(r.status_code, 200, r.text)
                    r = await chunk(self.v, op, secret[split:].encode(), 1)
                    self.assertEqual((r.status_code, r.json()), (409, {"detail": {"code": "org_secret_content_refused", "message": REFUSAL_MESSAGE}}))
                    self.assertEqual(r.headers["cache-control"], "no-store")
                    self.assertEqual(census(self.v), baseline)
                    self.assertFalse((self.v.org.root / "threads" / ".upload-staging" / op).exists())
                    with self.v.org.db._lock:
                        row = self.v.org.db._conn.execute("SELECT metadata_json,manifest,attachment_id FROM thread_file_operations_v1 WHERE operation_id=?", (op,)).fetchone()
                    self.assertEqual(tuple(row), (None, None, None))
                    await refresh(self.v)
                op = await prepare(self.v, b"later-value")
                store.mutate("replace", "SYNTHETIC", "later-value", str(uuid4()))
                self.assertEqual((await chunk(self.v, op, b"later-value", phase="store")).status_code, 200)
                self.assertEqual((await action(self.v, op, "finalize")).json()["state"], "ready")
                await action(self.v, op, "cancel")
        finally:
            _STORES.pop(self.v.org.root.resolve(), None)

    async def test_two_org_bodies_and_third_refused_while_reads_answer(self) -> None:
        a = await prepare(self.v, b"x")
        b = str(uuid4())
        beta = BASE.replace("alpha", "beta") + b
        self.assertEqual((await self.v.client.put(beta, json=begin_body(1), headers=headers())).status_code, 201)
        self.assertEqual((await self.v.client.put(beta + "/check/0", content=b"x", headers={**headers(), "Content-Type": "application/octet-stream"})).status_code, 200)
        self.assertEqual((await self.v.client.post(beta + "/checked", json={**control(), "byte_count": 1, "sha256": hashlib.sha256(b"x").hexdigest()}, headers=headers())).status_code, 200)
        c = await begin(self.v, 1)
        ra, wa = await socket_open(self.v, a, phase="store")
        rb, wb = await socket_open(self.v, b, phase="store", slug="beta")
        wa.write(b"x")
        wb.write(b"x")
        await asyncio.gather(wa.drain(), wb.drain())
        async with asyncio.timeout(5):
            while slots(self.v.org)[2] != 1 or slots(self.v.state.get_org("beta"))[2] != 1:
                await asyncio.sleep(0.01)
        rc, wc = await socket_open(self.v, c)
        wc.write(b"x" * CHUNK_BYTES)
        self.assertEqual((await response(rc))[0], 429)
        wc.close()
        self.assertEqual((await action(self.v, c, "status")).status_code, 200)
        self.assertEqual((await self.v.client.get("/api/v1/orgs/alpha/threads/THR-1")).status_code, 200)
        await action(self.v, a, "cancel")
        await self.v.client.post(beta + "/cancel", json=control(), headers=headers())
        await asyncio.gather(response(ra), response(rb))
        wa.close()
        wb.close()
        self.assertEqual(slots(self.v.org)[2], 0)
        self.assertEqual(slots(self.v.state.get_org("beta"))[2], 0)

    async def test_ingress_byte_activity_and_authority_rechecked_after_read(self) -> None:
        now = [time.time()]
        self.v.org.thread_file_uploads.clock = lambda: now[0]
        op = await begin(self.v, 3, TASK)
        reader, writer = await asyncio.open_connection("127.0.0.1", self.v.settings.daemon_port)
        writer.write((f"PUT {BASE}{op}/check/0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\n"
            f"{PROOF_HEADER}: {headers(TASK)[PROOF_HEADER]}\r\nContent-Type: application/octet-stream\r\nContent-Length: 3\r\n\r\n").encode())
        await writer.drain()
        for _ in range(2):
            writer.write(b"x")
            await writer.drain()
            async with asyncio.timeout(5):
                while self.v.org.thread_file_uploads._ops[op].last_ingress_at != now[0]:
                    await asyncio.sleep(0.01)
            now[0] += 100
            await asyncio.to_thread(self.v.org.thread_file_uploads.expire_due)
            self.assertEqual((await action(self.v, op, "status", TASK)).json()["state"], "checking")
        # More than 120 logical seconds overall, each actual byte gap <120.
        # Removing access before the last byte must still refuse acceptance.
        self.v.org.db.remove_thread_participant("THR-1", "keeper")
        writer.write(b"x")
        await writer.drain()
        code, result = await response(reader)
        self.assertEqual(code, 403)
        self.assertEqual(result["detail"]["code"], "not_participant")
        writer.close()
        with self.v.org.db._lock:
            count = self.v.org.db._conn.execute("SELECT check_bytes FROM thread_file_operations_v1 WHERE operation_id=?", (op,)).fetchone()[0]
        self.assertEqual(count, 0)

    async def test_missing_wrong_expired_and_recovery_proofs(self) -> None:
        op = await begin(self.v, 1)
        self.error(await action(self.v, str(uuid4()), "status"), 404, "operation_not_found")
        self.error(await action(self.v, op, "status", {**TASK, "agent_id": "other"}), 403, "operation_owner_mismatch")
        r = await self.v.client.post(BASE.replace("alpha", "beta") + op + "/status", json=control(), headers=headers())
        self.error(r, 404, "operation_not_found")
        r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers={**headers(), "Authorization": ""})
        self.error(r, 401, "authentication_required")
        r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities")
        self.error(r, 401, "proof_invalid")
        self.v.org.sessions.mark_recovery_session("TASK-1", "keeper", TASK["session_id"])
        r = await self.v.client.put(BASE + str(uuid4()), json=begin_body(1, TASK), headers=headers(TASK))
        self.error(r, 401, "proof_invalid")
        self.v.org.db.insert_thread(ThreadRecord(id="THR-2", subject="Wrong destination"))
        body = begin_body(1, INVOCATION)
        body["destination"]["thread_id"] = "THR-2"
        r = await self.v.client.put(BASE + str(uuid4()), json=body, headers=headers(INVOCATION))
        self.assertIn(r.json()["detail"]["code"], ("operation_owner_mismatch", "not_participant"))
        for purpose, status in (("dispatch", "pending"), ("reply", "timeout"), ("reply", "consumed")):
            with self.v.org.db._lock:
                self.v.org.db._conn.execute("UPDATE thread_invocations SET purpose=?,status=?", (purpose, status))
                self.v.org.db._conn.commit()
            r = await self.v.client.put(BASE + str(uuid4()), json=begin_body(1, INVOCATION), headers=headers(INVOCATION))
            self.error(r, 401 if purpose == "dispatch" else 409, "proof_invalid" if purpose == "dispatch" else "proof_consumed")

    async def test_disconnect_native_worker_retains_body_until_join(self) -> None:
        op = await begin(self.v, 1)
        entered, release = threading.Event(), threading.Event()
        original = WholeFileCheck.add
        def gate(*args: object, **kwargs: object) -> object:
            entered.set()
            assert release.wait(10)
            return original(*args, **kwargs)
        with patch.object(WholeFileCheck, "add", gate):
            _, writer = await socket_open(self.v, op, length=1)
            writer.write(b"x")
            await writer.drain()
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            writer.close()
            await writer.wait_closed()
            self.assertEqual(slots(self.v.org)[2], 1)
            self.assertEqual(self.v.state._thread_file_requests[id(self.v.org)], 1)
            release.set()
            async with asyncio.timeout(5):
                while slots(self.v.org)[2]:
                    await asyncio.sleep(0.01)
        self.assertNotIn(id(self.v.org), self.v.state._thread_file_requests)

    async def test_repeated_task_cancellation_joins_finalize(self) -> None:
        op = await prepare(self.v, b"x")
        self.assertEqual((await chunk(self.v, op, b"x", phase="store")).status_code, 200)
        entered, release = threading.Event(), threading.Event()
        original = StagingFile.digest
        def gate(*args: object, **kwargs: object) -> object:
            entered.set()
            assert release.wait(10)
            return original(*args, **kwargs)
        raw = json.dumps(control()).encode()
        async def receive() -> dict:
            return {"type": "http.request", "body": raw, "more_body": False}
        request = Request({"type": "http", "method": "POST", "app": self.v.app,
            "path_params": {"slug": "alpha", "operation_id": op}, "query_string": b"",
            "headers": [(key.lower().encode(), value.encode()) for key, value in
                        {**headers(), "Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}.items()]}, receive)
        with patch.object(StagingFile, "digest", gate):
            pending = asyncio.create_task(_control(request, "finalize"))
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            for _ in range(2):
                pending.cancel()
                await asyncio.sleep(0.02)
                if pending.done():
                    release.set()  # cleanup also survives the intended mutant
                self.assertFalse(pending.done(), "request escaped before native finalize joined")
                self.assertEqual(self.v.state._thread_file_requests[id(self.v.org)], 1)
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertNotIn(id(self.v.org), self.v.state._thread_file_requests)
        self.assertEqual((await action(self.v, op, "status")).json()["state"], "ready")

    async def test_openapi_classification_and_generated_mirror(self) -> None:
        schema = (await self.v.client.get("/openapi.json")).json()
        root = Path(__file__).resolve().parents[1]
        classified = json.loads((root / "tests/contract/route-classification.json").read_text())
        paths = {path: methods for path, methods in schema["paths"].items() if "thread-file-" in path}
        org = "/api/v1/orgs/{slug}"
        naming = f"{org}/naming-delivery/v1/{{generation}}"
        operations = {
            ("PUT", ""), ("PUT", "/check/{index}"), ("POST", "/checked"),
            ("PUT", "/store/{index}"), ("POST", "/finalize"), ("POST", "/status"), ("POST", "/cancel"),
        }
        expected = {f"GET {org}/thread-file-capabilities"}
        for prefix in (org, naming, f"{naming}/threads/compose-as-agent"):
            expected.update(f"{method} {prefix}/thread-file-operations/{{operation_id}}{suffix}"
                            for method, suffix in operations)
        self.assertEqual({f"{method.upper()} {path}" for path, methods in paths.items() for method in methods}, expected)
        for path, methods in paths.items():
            for method, operation in methods.items():
                key = f"{method.upper()} {path}"
                bucket = "excluded" if "/compose-as-agent/" in path else "included"
                other = "included" if bucket == "excluded" else "excluded"
                self.assertIn(key, classified[bucket])
                self.assertNotIn(key, classified[other])
                self.assertIn(PROOF_HEADER, [p["name"] for p in operation["parameters"]])
                self.assertIn("413", operation["responses"])
                if method != "get":
                    self.assertIn("requestBody", operation)
        result = await asyncio.to_thread(subprocess.run, [sys.executable, "scripts/generate_thread_file_api.py", "--check"],
                                         cwd=root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    async def test_unavailable_secret_store_keeps_upload_error_shape(self) -> None:
        with patch("runtime.infrastructure.thread_file_operations.snapshot_for", side_effect=SecretError("store_unavailable", 503)):
            r = await self.v.client.put(BASE + str(uuid4()), json=begin_body(1), headers=headers())
        self.error(r, 503, "store_unavailable")

    async def test_control_request_budget_and_slot_return(self) -> None:
        writers = []
        try:
            for _ in range(32):
                _, writer = await asyncio.open_connection("127.0.0.1", self.v.settings.daemon_port)
                writers.append(writer)
                writer.write((f"PUT {BASE}{uuid4()} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\n"
                    f"{PROOF_HEADER}: {headers()[PROOF_HEADER]}\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n").encode())
                await writer.drain()
            async with asyncio.timeout(5):
                while self.v.state._thread_file_requests.get(id(self.v.org), 0) != 32:
                    await asyncio.sleep(0.01)
            r = await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers=headers())
            self.error(r, 429, "upload_busy")
            self.assertEqual((await self.v.client.get("/api/v1/orgs/alpha/threads/THR-1")).status_code, 200)
        finally:
            for writer in writers:
                writer.close()
            await asyncio.gather(*(writer.wait_closed() for writer in writers))
        async with asyncio.timeout(5):
            while id(self.v.org) in self.v.state._thread_file_requests:
                await asyncio.sleep(0.01)
        self.assertEqual((await self.v.client.get("/api/v1/orgs/alpha/thread-file-capabilities", headers=headers())).status_code, 200)

    async def test_byte_inactivity_120_seconds_over_http(self) -> None:
        """Full wall-clock qualification belongs in the final durable job."""
        op = await begin(self.v, 100)
        reader, writer = await socket_open(self.v, op, length=100)
        started = time.monotonic()
        writer.write(b"x")
        await writer.drain()
        try:
            code, result = await response(reader, timeout=135)
            elapsed = time.monotonic() - started
            self.assertEqual((code, result["detail"]["code"]), (410, "operation_expired"))
            self.assertGreaterEqual(elapsed, 119)
            self.assertLess(elapsed, 130)
            self.assertEqual(slots(self.v.org)[2], 0)
            print(json.dumps({"byte_inactivity_seconds": elapsed, "status": code}), flush=True)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_cancel_native_workers_and_finalize_replay_race(self) -> None:
        for phase in ("check", "store", "finalize"):
            op = await begin(self.v, 1) if phase == "check" else await prepare(self.v, b"x")
            if phase == "finalize":
                self.assertEqual((await chunk(self.v, op, b"x", phase="store")).status_code, 200)
            entered, release = threading.Event(), threading.Event()
            target, name = ((WholeFileCheck, "add") if phase == "check" else
                            (StagingFile, "verify") if phase == "store" else (StagingFile, "digest"))
            original = getattr(target, name)
            def gate(*args: object, **kwargs: object) -> object:
                entered.set()
                assert release.wait(10), "native test gate timed out"
                return original(*args, **kwargs)
            with patch.object(target, name, gate):
                pending = asyncio.create_task(action(self.v, op, "finalize") if phase == "finalize" else chunk(self.v, op, b"x", phase=phase))
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                cancel = await action(self.v, op, "cancel")
                self.assertEqual((cancel.status_code, cancel.json()["state"]), (202, "cancelling"))
                replay = asyncio.create_task(action(self.v, op, "finalize")) if phase == "finalize" else None
                release.set()
                await pending
                if replay:
                    self.assertIn((await replay).status_code, (400, 410, 429))
            self.assertEqual((await action(self.v, op, "status")).json()["state"], "cancelled")
            self.assertEqual(slots(self.v.org), (0, 0, 0))
            await refresh(self.v)

    async def test_shutdown_during_body_keeps_custody_until_return(self) -> None:
        op = await begin(self.v, CHUNK_BYTES)
        reader, writer = await socket_open(self.v, op)
        writer.write(b"x")
        await writer.drain()
        async with asyncio.timeout(5):
            while slots(self.v.org)[2] != 1:
                await asyncio.sleep(0.01)
        # Actual app lifespan stop fences and drains B2 before closing its DB.
        async with asyncio.timeout(10):
            await Venue.stop(self.v)
        code, _ = await response(reader)
        self.assertEqual(code, 410)
        writer.close()
        self.assertEqual(slots(self.v.org), (0, 0, 0))


async def serve_qualification(root: Path) -> None:
    v = HTTPVenue(root)
    tracemalloc.start()
    try:
        await v.start()
        print(json.dumps({"port": v.settings.daemon_port, "pid": os.getpid(), "private_home": str(Path.home()),
                          "runtime": str(v.runtime.root)}), flush=True)
        while not (root / "stop").exists():
            measure = root / "measure-request"
            if measure.exists():
                tag = measure.read_text()
                measure.unlink()
                current, peak = tracemalloc.get_traced_memory()
                (root / f"measure-{tag}.json").write_text(json.dumps({"tracemalloc_current": current, "tracemalloc_peak": peak}))
                tracemalloc.reset_peak()
            await asyncio.sleep(0.05)
        current, peak = tracemalloc.get_traced_memory()
        print(json.dumps({"tracemalloc_current": current, "tracemalloc_peak": peak}), flush=True)
    finally:
        await v.close()


def qualify() -> None:
    """Separate server process; client retains at most one 2 MiB chunk."""
    with tempfile.TemporaryDirectory(prefix="thread-http-qualification-") as temporary:
        root = Path(temporary)
        child = subprocess.Popen([sys.executable, __file__, "--serve", str(root)], stdout=subprocess.PIPE, text=True)
        samples: list[tuple[int, int]] = []
        stop = threading.Event()
        def sample() -> tuple[int, int]:
            values = dict(line.split(":", 1) for line in Path(f"/proc/{child.pid}/smaps_rollup").read_text().splitlines() if ":" in line)
            return int(values["Rss"].split()[0]) * 1024, int(values["Pss"].split()[0]) * 1024
        def memory() -> None:
            while not stop.wait(0.1):
                try:
                    samples.append(sample())
                except (OSError, KeyError):
                    pass
        sampler = threading.Thread(target=memory)
        try:
            ready = json.loads(child.stdout.readline())
            assert ready["pid"] == child.pid
            assert str(root) in ready["runtime"] and ready["private_home"] != str(Path.home())
            sampler.start()
            with httpx.Client(base_url=f"http://127.0.0.1:{ready['port']}", headers={"Authorization": "Bearer " + TOKEN}, timeout=120) as client:
                for size in (0, 1, 999_999_999, 1_000_000_000):
                    first_sample = len(samples)
                    baseline = sample()
                    samples.append(baseline)
                    started = time.monotonic()
                    op = str(uuid4())
                    r = client.put(BASE + op, json=begin_body(size), headers=headers())
                    assert r.status_code == 201, r.text
                    digest = hashlib.sha256()
                    for offset in range(0, size, CHUNK_BYTES):
                        data = b"x" * min(CHUNK_BYTES, size - offset)
                        digest.update(data)
                        r = client.put(BASE + op + f"/check/{offset // CHUNK_BYTES}", content=data, headers={**headers(), "Content-Type": "application/octet-stream"})
                        assert r.status_code == 200, r.text
                    r = client.post(BASE + op + "/checked", json={**control(), "byte_count": size, "sha256": digest.hexdigest()}, headers=headers())
                    assert r.status_code == 200, r.text
                    for offset in range(0, size, CHUNK_BYTES):
                        r = client.put(BASE + op + f"/store/{offset // CHUNK_BYTES}", content=b"x" * min(CHUNK_BYTES, size - offset),
                                       headers={**headers(), "Content-Type": "application/octet-stream"})
                        assert r.status_code == 200, r.text
                    r = client.post(BASE + op + "/finalize", json=control(), headers=headers())
                    assert r.status_code == 200 and r.json()["state"] == "ready", r.text
                    assert r.json()["sha256"] == digest.hexdigest()
                    path = root / "runtime" / "orgs" / "alpha" / "threads" / ".upload-staging" / op / "ready"
                    actual = hashlib.sha256()
                    count = 0
                    with path.open("rb") as source:
                        while block := source.read(65_536):
                            count += len(block)
                            actual.update(block)
                    assert count == size and actual.hexdigest() == digest.hexdigest()
                    (root / "measure-request").write_text(str(size))
                    deadline = time.monotonic() + 5
                    measured = root / f"measure-{size}.json"
                    while not measured.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    assert measured.exists(), "server allocation sample missing"
                    samples.append(sample())
                    recent = samples[first_sample:]
                    print(json.dumps({"size_bytes": size, "actually_written": count, "sha256": actual.hexdigest(),
                        "idle_rss_bytes": baseline[0], "idle_pss_bytes": baseline[1],
                        "seconds": time.monotonic() - started, "peak_rss_bytes": max((s[0] for s in recent), default=0),
                        "peak_pss_bytes": max((s[1] for s in recent), default=0), "samples": len(recent),
                        **json.loads(measured.read_text())}), flush=True)
                    # Keep Ready files until fixture shutdown. Their accounted
                    # renames do not invalidate the epoch; no minute wait or
                    # test-only production refresh endpoint is needed.
                r = client.put(BASE + str(uuid4()), json=begin_body(1_000_000_001), headers=headers())
                assert r.status_code == 413 and r.json()["detail"]["max_bytes"] == 1_000_000_000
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
                print(json.dumps({"actual_check_bytes_sent": 1_000_000_001, "status": r.status_code,
                                  "detail": r.json()["detail"]}), flush=True)
        finally:
            stop.set()
            if sampler.ident:
                sampler.join()
            (root / "stop").touch()
            child.wait(timeout=30)
            print(child.stdout.read(), end="")
            assert child.returncode == 0, child.returncode


if __name__ == "__main__":
    if "--serve" in sys.argv:
        asyncio.run(serve_qualification(Path(sys.argv[sys.argv.index("--serve") + 1])))
    elif "--qualify" in sys.argv:
        qualify()
    else:
        unittest.main()
