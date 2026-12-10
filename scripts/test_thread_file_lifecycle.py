"""Daemon-owned upload lifecycle in disposable homes; no retired-suite imports.

Run: uv run --frozen python scripts/test_thread_file_lifecycle.py -v
Written 1,000,000,000-byte recovery/ASGI heartbeat: --qualify (durable job).
Uses create_app's REAL lifespan/DaemonState and a real private lifetime lock.
No daemon/service-manager entrypoint or external provider is invoked.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from typing import Any
from unittest.mock import patch
from uuid import uuid4

# Set HOME and daemon home BEFORE importing any runtime module. Never fall back
# to the caller's ~/.happyranch, even during module-level Settings construction.
_PRIVATE_BASE = Path(tempfile.gettempdir()).resolve()
_BOOT = tempfile.TemporaryDirectory(prefix="thread-file-lifecycle-")
_BOOT_ROOT = Path(_BOOT.name).resolve()
os.environ["HOME"] = str(_BOOT_ROOT / "user")
os.environ["HAPPYRANCH_DAEMON_HOME"] = str(_BOOT_ROOT / "daemon")
Path(os.environ["HOME"]).mkdir()
Path(os.environ["HAPPYRANCH_DAEMON_HOME"]).mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import yaml
from runtime.config import Settings
from runtime.daemon.app import create_app
from runtime.daemon.lifetime_lock import acquire_daemon_lock
from runtime.daemon.org_state import _OrgBusyError
from runtime.daemon.state import DaemonState
from runtime.daemon.thread_file_lifecycle import read_configuration
from runtime.infrastructure import thread_file_upload_service as service_module
from runtime.infrastructure.thread_file_capacity import ThreadFileCapacity, UploadConfiguration, UploadError
from runtime.infrastructure.thread_file_operations import CHUNK_BYTES, UploadDestination, UploadOwner, WholeFileCheck
from runtime.infrastructure.thread_file_staging import StagingFile
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents, save_org_config, write_org_setting_to_db
from runtime.org_secrets.matching import Snapshot
from runtime.runtime import RuntimeDir, daemon_home

OWNER = UploadOwner(actor_id="synthetic-founder", kind="founder")
DEST = UploadDestination(kind="compose", draft_id="00000000-0000-4000-8000-000000000001", recipients=("founder",))
TOKEN = "synthetic-lifecycle-token"
CONFIG: dict = {}
LEGACY_CONFIG = {"private_thread_storage": {"limit_bytes": 20_000_000_000, "warning_bytes": 19_000_000_000,
          "over_limit_policy": "refuse_all_new_files"}, "private_thread_free_disk_floor_bytes": 4096,
          "large_thread_uploads_enabled": False}


def seed(runtime: RuntimeDir, slug: str, config: dict | None = CONFIG) -> Path:
    root = runtime.orgs_dir / slug
    agents = root / "org" / "agents"
    agents.mkdir(parents=True)
    (root / "org" / "teams.yaml").write_text(yaml.safe_dump({"default_team": "default", "task_default_team": "engineering",
        "teams": {"default": {"manager": {"kind": "human", "principal": "founder"}, "workers": []},
                  "engineering": {"manager": "keeper", "workers": ["other"]}}}))
    (root / "org" / "config.yaml").write_text(yaml.safe_dump({"reviewer_agents": [], **(config or {})}))
    for name, role in (("keeper", "manager"), ("other", "worker")):
        (agents / (name + ".md")).write_text(f"---\nname: {name}\nteam: engineering\nrole: {role}\nexecutor: claude\n---\nSynthetic.\n")
    db = initialize_fresh_org_database(root / "happyranch.db", expected_org_slug=slug)
    initialize_fresh_reviewer_agents(OrgPaths(root), db)
    db.close()
    return root


class Venue:
    def __init__(self, root: Path, *, configs: dict[str, dict | None] | None = None, existing: bool = False) -> None:
        self.root = root.resolve()
        assert self.root != _PRIVATE_BASE and self.root.is_relative_to(_PRIVATE_BASE), "fixture outside private temp"
        self.home = self.root / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        self.env = patch.dict(os.environ, {"HAPPYRANCH_DAEMON_HOME": str(self.home)})
        self.env.start()
        self.runtime = RuntimeDir.load(self.root / "runtime") if existing else RuntimeDir.init(self.root / "runtime")
        # Resolve every state locator before first construction and assert the
        # fixture roots are confined. No read or copy of an ambient config/DB.
        from runtime.daemon import paths
        for path in (daemon_home(), paths.token_file(), paths.port_file(), paths.runtimes_file(), self.runtime.root,
                     Path.home(), self.runtime.orgs_dir):
            assert path.resolve().is_relative_to(_BOOT_ROOT) or path.resolve().is_relative_to(self.root), path
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.settings = Settings(daemon_bind_host="127.0.0.1", daemon_port=port)
        (self.home / "daemon.token").write_text(TOKEN)
        (self.home / "daemon.port").write_text(str(port))
        if not existing:
            for slug, config in (configs or {"alpha": CONFIG}).items():
                seed(self.runtime, slug, config)
            # A real exited process supplies the transition helper's positive
            # dead-PID evidence. The helper, never this test, creates its marker.
            prior = subprocess.Popen([sys.executable, "-c", "pass"])
            prior.wait(timeout=10)
            (self.home / "daemon.pid").write_text(str(prior.pid))
        self.lock = acquire_daemon_lock(self.home)
        assert self.lock.proof.proven, self.lock.proof
        self.snapshot = patch("runtime.infrastructure.thread_file_operations.snapshot_for", lambda root: Snapshot(0, "available", ()))
        self.snapshot.start()
        self.state: DaemonState | None = None
        self.lifespan = None
        self.client = None

    async def start(self) -> None:
        self.state = await asyncio.to_thread(DaemonState.from_runtime, self.runtime, self.settings,
                                             startup_lock_proof=self.lock.proof)
        assert not self.state.broken_orgs, self.state.broken_orgs
        self.app = create_app(self.state)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
            base_url=f"http://127.0.0.1:{self.settings.daemon_port}", headers={"Authorization": "Bearer " + TOKEN})

    async def idle(self, slug: str = "alpha") -> Any:
        org = self.state.get_org(slug)
        async with asyncio.timeout(30):
            while org._thread_file_lifecycle.task is not None:
                await asyncio.sleep(0.005)
        return org

    async def stop(self) -> None:
        if self.lifespan is not None:
            life, self.lifespan = self.lifespan, None
            await life.__aexit__(None, None, None)
        elif self.state is not None and not self.state._shutdown_complete:
            await self.state.close_all()
        if self.client is not None:
            await self.client.aclose()
            self.client = None

    async def close(self) -> None:
        try:
            await self.stop()
        finally:
            self.snapshot.stop()
            os.close(self.lock.fd)
            self.env.stop()


async def ready(venue: Venue, slug: str = "alpha", *, size: int = 17, operation_id: str | None = None) -> dict:
    org = venue.state.get_org(slug)
    operation_id = operation_id or str(uuid4())
    with venue.state.thread_file_request(org) as service:
        def upload() -> dict:
            service.begin(operation_id, OWNER, DEST, lambda: True, display_name="synthetic.bin", content_type=None, size_bytes=size)
            digest = hashlib.sha256()
            for offset in range(0, size, CHUNK_BYTES):
                data = b"x" * min(CHUNK_BYTES, size - offset)
                digest.update(data)
                with service.admit_body(operation_id, OWNER, lambda: True, phase="checking") as body:
                    service.check_chunk(body, offset // CHUNK_BYTES, data)
            service.checked(operation_id, OWNER, lambda: True, byte_count=size, sha256=digest.hexdigest())
            for offset in range(0, size, CHUNK_BYTES):
                with service.admit_body(operation_id, OWNER, lambda: True, phase="storing") as body:
                    service.store_chunk(body, offset // CHUNK_BYTES, b"x" * min(CHUNK_BYTES, size - offset))
            return service.finalize(operation_id, OWNER, lambda: True)
        return await asyncio.to_thread(upload)


def slots(org: Any) -> tuple[int, int, int]:
    key = org.thread_file_uploads.org_key
    with service_module._SLOTS.lock:
        return tuple(sum(k[0] == key for k in values) for values in
                     (service_module._SLOTS.live, service_module._SLOTS.scans, service_module._SLOTS.bodies))


async def child(mode: str, root: Path, window: str = "", size: int = 17) -> None:
    v = Venue(root, existing=True)
    try:
        await v.start()
        org = await v.idle()
        service = org.thread_file_uploads
        if mode == "recover":
            from scripts.test_thread_file_recovery import observation
            result = observation(service)
            result["capacity"] = (await asyncio.to_thread(service.capacity.usage, service.configuration)).used_bytes
            await v.stop()
            result["after_slots"] = slots(org)
            print("RESULT:" + json.dumps(result), flush=True)
            return
        cls, method = {"checking": (WholeFileCheck, "add"), "storing": (StagingFile, "wrote"),
                       "finalizing": (StagingFile, "digest"), "ready": (service_module.ThreadFileUploads, "finalize")}[window]
        original = getattr(cls, method)
        def frozen(*args: Any, **kwargs: Any) -> Any:
            # Finalizing is after its COMMIT and before whole-file hash. Other
            # phases stop after the named effect, with the real DB still open.
            value = None if window == "finalizing" else original(*args, **kwargs)
            op = next(iter(service._ops))
            row = service._row(op)
            print("KILL_WINDOW:" + json.dumps({key: row[key] for key in
                ("operation_id", "state", "attachment_id", "expires_at")}), flush=True)
            threading.Event().wait()
            return value
        with patch.object(cls, method, frozen):
            await ready(v, size=size)
        raise AssertionError("kill window not reached")
    finally:
        await v.close()


def kill_child(root: Path, window: str) -> tuple[dict, dict]:
    args = [sys.executable, str(Path(__file__).resolve()), "--child", "upload", str(root), window]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors, text=True)
        try:
            deadline = time.monotonic() + 20
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                    raise AssertionError("kill hook timed out")
                line = process.stdout.readline()
                if line.startswith("KILL_WINDOW:"):
                    before = json.loads(line.partition(":")[2])
                    break
                if process.poll() is not None:
                    errors.seek(0)
                    raise AssertionError(errors.read().decode()[-12000:] + line)
            process.kill()
            process.wait(timeout=10)
            assert process.returncode == -signal.SIGKILL, process.returncode
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            process.stdout.close()
        recovered = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", "recover", str(root)],
                                   capture_output=True, text=True, timeout=30)
        assert recovered.returncode == 0, recovered.stderr[-12000:] + recovered.stdout
        line = next(line for line in recovered.stdout.splitlines() if line.startswith("RESULT:"))
        return before, json.loads(line.partition(":")[2])


async def qualify() -> None:
    """Actually write 1 GB, cleanly close, hash it at a real new lifespan."""
    with tempfile.TemporaryDirectory(dir=_BOOT_ROOT) as scratch:
        v = Venue(Path(scratch))
        try:
            await v.start()
            await v.idle()
            start = time.monotonic()
            uploaded = await ready(v, size=1_000_000_000)
            write_seconds = time.monotonic() - start
            await v.stop()
            active, finished = threading.Event(), threading.Event()
            original = service_module.ThreadFileUploads._recovery_digest
            def measured(*args: Any, **kwargs: Any) -> Any:
                active.set()
                try:
                    return original(*args, **kwargs)
                finally:
                    finished.set()
            delays, responses = [], []
            async def heartbeat() -> None:
                previous = time.monotonic()
                while not finished.is_set():
                    await asyncio.sleep(0.002)
                    now = time.monotonic()
                    if active.is_set():
                        delays.append(now - previous)
                    previous = now
            async def requests() -> None:
                while not active.is_set():
                    await asyncio.sleep(0.002)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=v.app),
                    base_url=f"http://127.0.0.1:{v.settings.daemon_port}", headers={"Authorization": "Bearer " + TOKEN}) as client:
                    while not finished.is_set():
                        started = time.monotonic()
                        response = await client.get("/api/v1/orgs")
                        ended = time.monotonic()
                        if not finished.is_set():
                            assert response.status_code == 200, response.text
                            responses.append(ended - started)
                        await asyncio.sleep(0)
            with patch.object(service_module.ThreadFileUploads, "_recovery_digest", measured):
                started = time.monotonic()
                beats = asyncio.create_task(heartbeat())
                await v.start()
                calls = asyncio.create_task(requests())
                org = await v.idle()
                await asyncio.gather(beats, calls)
                recovery_seconds = time.monotonic() - started
            assert responses, "no ASGI response overlapped the real 1 GB recovery hash"
            row = org.thread_file_uploads._row(uploaded["operation_id"])
            assert row["state"] == "ready" and row["attachment_id"] == uploaded["attachment_id"]
            assert (await asyncio.to_thread(org.thread_file_uploads.capacity.usage,
                                            org.thread_file_uploads.configuration)).used_bytes == 1_000_000_000
            print(json.dumps({"written_bytes": 1_000_000_000, "write_seconds": write_seconds,
                "recovery_seconds": recovery_seconds, "worst_heartbeat_delay_seconds": max(delays),
                "worst_asgi_response_seconds": max(responses), "responses_during_hash": len(responses),
                "attachment_id_preserved": True}), flush=True)
        finally:
            await v.close()


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(dir=_BOOT_ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.venue = Venue(Path(self.tmp.name))
        self.addAsyncCleanup(self.venue.close)

    async def test_real_lifespan_reopens_ready_and_second_empty_start(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        result = await ready(v)
        operation_id = result["operation_id"]
        row = org.thread_file_uploads._row(operation_id)
        before = (row["attachment_id"], row["expires_at"], row["sha256"])
        await v.stop()
        self.assertEqual(slots(org), (0, 0, 0))
        await v.start()
        org = await v.idle()
        row = org.thread_file_uploads._row(operation_id)
        self.assertEqual((row["attachment_id"], row["expires_at"], row["sha256"]), before)
        self.assertEqual(row["state"], "ready")
        self.assertEqual(slots(org), (1, 0, 0))
        self.assertTrue(org.thread_file_uploads._ops[operation_id].local, "startup proof must adopt Ready")
        status = await asyncio.to_thread(org.thread_file_uploads.status, operation_id, OWNER, lambda: True)
        self.assertEqual(status["state"], "ready")
        await asyncio.to_thread(org.thread_file_uploads.cancel, operation_id, OWNER, lambda: True)
        await v.stop()
        await v.start()
        org = await v.idle()
        self.assertEqual(slots(org), (0, 0, 0))
        self.assertEqual(org.thread_file_uploads._row(operation_id)["state"], "cancelled")

    async def test_initial_expiry_waits_for_other_db_writer_before_refresh(self) -> None:
        v = self.venue
        entered, release, expiry = threading.Event(), threading.Event(), threading.Event()
        original = service_module.ThreadFileUploads.after_commit
        writers = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            def before_bookkeeping(service: Any, ids: Any) -> None:
                if not writers:
                    def writer() -> None:
                        with service.db._lock:
                            service.db._conn.execute("BEGIN IMMEDIATE")
                            try:
                                entered.set()
                                if not release.wait(10):
                                    raise AssertionError("startup writer barrier timed out")
                                service.db._conn.commit()
                            finally:
                                service.db._conn.rollback()
                    writers.append(pool.submit(writer))
                    if not entered.wait(5):
                        raise AssertionError("startup writer did not acquire DB")
                    expiry.set()
                return original(service, ids)
            try:
                with patch.object(service_module.ThreadFileUploads, "after_commit", before_bookkeeping):
                    await v.start()
                    self.assertTrue(await asyncio.to_thread(expiry.wait, 5))
                    response = await asyncio.wait_for(v.client.get("/api/v1/orgs"), 1)
                    self.assertEqual(response.status_code, 200)
                    # Allow the unguarded implementation to observe the other
                    # writer's transaction before releasing it. The final
                    # capacity oracle still detects a skipped initial refresh.
                    await asyncio.sleep(0.03)
                    release.set()
                    org = await v.idle()
                for writer in writers:
                    await asyncio.wrap_future(writer)
                try:
                    capacity = await asyncio.to_thread(org.thread_file_uploads.capacity.usage,
                                                      org.thread_file_uploads.configuration)
                except UploadError as error:
                    self.fail("initial refresh skipped behind unrelated DB writer: " + str(error.code))
                self.assertEqual(capacity.used_bytes, 0)
                await ready(v)
            finally:
                release.set()

    async def test_p5_hook_runs_off_loop_before_recovery_only_with_startup_proof(self) -> None:
        from runtime.daemon.thread_file_lifecycle import settle_sends_before_recovery
        v = self.venue
        await v.start()
        await v.idle()
        await ready(v)
        await ready(v)
        await v.stop()
        events = []
        loop_thread = threading.get_ident()
        original = service_module.ThreadFileUploads.recover
        original_expire = service_module.ThreadFileUploads.expire_due
        def settled(org: Any, proof: Any) -> int:
            self.assertIs(proof, v.lock.proof)
            self.assertNotEqual(threading.get_ident(), loop_thread)
            events.append("settle")
            return settle_sends_before_recovery(org, proof)
        def recovered(service: Any, proof: Any, **kwargs: Any) -> Any:
            self.assertNotEqual(threading.get_ident(), loop_thread)
            events.append("recover")
            kwargs['max_operations'] = 1  # real persisted rows require two native slices
            return original(service, proof, **kwargs)
        def expired(service: Any, **kwargs: Any) -> Any:
            self.assertNotEqual(threading.get_ident(), loop_thread)
            events.append("expire")
            return original_expire(service, **kwargs)
        with patch("runtime.daemon.thread_file_lifecycle.settle_sends_before_recovery", settled), patch.object(
            service_module.ThreadFileUploads, "recover", recovered), patch.object(
            service_module.ThreadFileUploads, "expire_due", expired):
            await v.start()
            await v.idle()
            self.assertEqual(events[:4], ["settle", "recover", "recover", "expire"])
            self.assertEqual(events.count("settle"), 1)
            await v.state.remove_org("alpha")
            await v.state.add_org("alpha")
            await v.idle()
            self.assertEqual(events.count("settle"), 1, "later attachment borrowed startup proof")

    async def test_legacy_keys_ignored_without_rewrite_or_warning(self) -> None:
        path = self.venue.runtime.orgs_dir / "alpha" / "org" / "config.yaml"
        cases = [{}, LEGACY_CONFIG, {"large_thread_uploads_enabled": False},
                 {"private_thread_storage": {"limit_bytes": "invalid"}},
                 {"private_thread_storage": [], "private_thread_free_disk_floor_bytes": -1,
                  "large_thread_uploads_enabled": "invalid"}]
        for raw in cases:
            with self.subTest(raw=raw):
                path.write_text(yaml.safe_dump(raw))
                before = path.read_bytes()
                try:
                    with self.assertNoLogs("runtime.daemon.thread_file_lifecycle", level="WARNING"):
                        await self.venue.start()
                        org = await self.venue.idle()
                    self.assertEqual(org.thread_file_uploads.configuration, UploadConfiguration())
                    self.assertEqual(path.read_bytes(), before)
                    receipt = await ready(self.venue, size=10_485_761)
                    await asyncio.to_thread(org.thread_file_uploads.cancel, receipt["operation_id"], OWNER, lambda: True)
                finally:
                    await self.venue.stop()
        path.unlink()
        await self.venue.start()
        org = await self.venue.idle()
        self.assertEqual(org.thread_file_uploads.configuration, UploadConfiguration())
        self.assertIsNotNone(org.thread_file_uploads.reference_check)
        await ready(self.venue, size=10_485_761)
        self.assertFalse(path.exists())

    async def test_fresh_org_no_policy_keys_preserves_explicit_examples(self) -> None:
        from runtime.daemon.routes.orgs import _seed_skeleton
        root = self.venue.root / "fresh"
        _seed_skeleton(root, from_example=None)
        path = OrgPaths(root).org_config_path
        self.assertFalse(path.exists(), "fresh skeleton must not seed upload policy")
        self.assertEqual(read_configuration(path), UploadConfiguration())
        example = self.venue.root / "example"
        (example / "org").mkdir(parents=True)
        (example / "org" / "teams.yaml").write_text("teams: {}\n")
        example_config = example / "org" / "config.yaml"
        for index, raw in enumerate(({"timezone": "UTC"}, LEGACY_CONFIG,
                                      {"private_thread_storage": {"limit_bytes": "invalid"}})):
            example_config.write_text(yaml.safe_dump(raw))
            copied = self.venue.root / f"copied-{index}"
            _seed_skeleton(copied, from_example=example)
            copied_path = OrgPaths(copied).org_config_path
            self.assertEqual(copied_path.read_bytes(), example_config.read_bytes())
            self.assertEqual(read_configuration(copied_path), UploadConfiguration())

    async def test_legacy_false_inventory_and_content_free_operations_warning(self) -> None:
        from scripts.test_thread_file_capacity import SHIPPED_POLICY
        v = self.venue
        alpha = v.runtime.orgs_dir / "alpha"
        OrgPaths(alpha).org_config_path.write_text(yaml.safe_dump(SHIPPED_POLICY))
        seed(v.runtime, "beta", SHIPPED_POLICY)
        (alpha / "threads").mkdir(exist_ok=True)
        private_name = "synthetic-private-filename-never-log"
        with (alpha / "threads" / private_name).open("wb") as stream:
            stream.truncate(40_000_000_000)
        with self.assertLogs("runtime.daemon.thread_file_lifecycle", level="WARNING") as logs:
            await v.start()
            org = await v.idle()
            beta = await v.idle("beta")
        warnings = [line for line in logs.output if "Private thread storage warning;" in line]
        self.assertEqual(len(warnings), 1)
        self.assertIn("org=alpha used_bytes=40000000000 reserved_bytes=0 warning_bytes=40000000000", warnings[0])
        self.assertNotIn(private_name, "\n".join(logs.output))
        self.assertNotIn("org=beta", "\n".join(warnings))
        service = org.thread_file_uploads
        self.assertTrue(service.capacity.usage(service.configuration).warning)
        self.assertFalse(beta.thread_file_uploads.capacity.usage(beta.thread_file_uploads.configuration).warning)
        receipt = await ready(v, size=0)
        status = await asyncio.to_thread(service.status, receipt["operation_id"], OWNER, lambda: True)
        self.assertEqual(status["capacity"], dict(used_bytes=40_000_000_000, reserved_bytes=0,
            limit_bytes=50_000_000_000, warning_bytes=40_000_000_000, warning=True))
        result = await asyncio.to_thread(service.capacity.reserve, "synthetic-small", 10_485_760,
                                        service.configuration, protocol=False)
        self.assertTrue(result.enforced)

    async def test_legacy_false_http_and_periodic_accounting(self) -> None:
        from base64 import urlsafe_b64encode
        from runtime.models import ThreadRecord

        v = self.venue
        off = LEGACY_CONFIG
        OrgPaths(v.runtime.orgs_dir / "alpha").org_config_path.write_text(yaml.safe_dump(off))
        seed(v.runtime, "beta", off)
        await v.start()
        alpha, beta = await v.idle(), await v.idle("beta")
        for org in (alpha, beta):
            org.db.insert_thread(ThreadRecord(id="THR-1", subject="Synthetic off-switch upload"))
        for slug, data in (("alpha", b"synthetic-small"), ("beta", b"other!!")):
            response = await v.client.post(f"/api/v1/orgs/{slug}/threads/THR-1/attachments?agent=founder",
                files={"file": ("small.txt", data, "text/plain")})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["size_bytes"], len(data))
        service = alpha.thread_file_uploads
        self.assertEqual(service.capacity.usage(service.configuration).used_bytes, 15)
        other = beta.thread_file_uploads
        self.assertEqual(other.capacity.usage(other.configuration).used_bytes, 7)

        # Legacy keys do not suppress the next on-disk census.
        # Drive the existing timer callback, never prime the capacity fixture.
        (alpha.root / "threads" / "later-accounted.txt").write_bytes(b"xx")
        life = alpha._thread_file_lifecycle
        life.timer.cancel()
        life._due()
        await v.idle()
        self.assertEqual(service.capacity.usage(service.configuration).used_bytes, 17)
        self.assertEqual(other.capacity.usage(other.configuration).used_bytes, 7)
        self.assertIsNotNone(life.timer)
        self.assertEqual(service.configuration, UploadConfiguration())

        proof = {"version": 1, "proof": {"kind": "founder"}}
        encoded = urlsafe_b64encode(json.dumps(proof).encode()).decode().rstrip("=")
        response = await v.client.put(f"/api/v1/orgs/alpha/thread-file-operations/{uuid4()}",
            headers={"X-HappyRanch-File-Proof": encoded}, json={**proof,
                "destination": {"kind": "thread", "draft_id": str(uuid4()), "thread_id": "THR-1"},
                "display_name": "large.bin", "content_type": None, "size_bytes": 10_485_761})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(alpha.db.execute("SELECT count(*) FROM thread_file_operations_v1").fetchone()[0], 1)

    async def test_policy_reader_never_opens_config(self) -> None:
        path = self.venue.runtime.orgs_dir / "alpha" / "org" / "config.yaml"
        with patch.object(Path, "read_text", side_effect=PermissionError("synthetic-private-value")):
            with self.assertNoLogs("runtime.daemon.thread_file_lifecycle", level="WARNING"):
                self.assertEqual(read_configuration(path), UploadConfiguration())

    async def test_settings_save_preserves_file_keys_and_reload_boundary(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        path = OrgPaths(org.root).org_config_path
        path.write_text(yaml.safe_dump({"reviewer_agents": [], **LEGACY_CONFIG}))
        before = path.read_bytes()
        await asyncio.to_thread(write_org_setting_to_db, OrgPaths(org.root), org.db, {"threads": {"enabled": False}})
        self.assertEqual(path.read_bytes(), before)
        await asyncio.to_thread(save_org_config, OrgPaths(org.root), {"threads": {"enabled": True}})
        raw = yaml.safe_load(path.read_text())
        self.assertEqual({key: raw[key] for key in LEGACY_CONFIG}, LEGACY_CONFIG)
        self.assertFalse(any(org.db.get_org_setting(key) is not None for key in LEGACY_CONFIG))
        path.write_text(yaml.safe_dump({**CONFIG, "large_thread_uploads_enabled": False}))
        self.assertEqual(org.thread_file_uploads.configuration, UploadConfiguration())
        await ready(v)
        await v.stop()
        await v.start()
        org = await v.idle()
        self.assertEqual(org.thread_file_uploads.configuration, UploadConfiguration())
        await ready(v)

    async def test_two_orgs_remove_readd_later_rows_counted_and_swap(self) -> None:
        v = self.venue
        seed(v.runtime, "beta")
        await v.start()
        alpha, beta = await v.idle(), await v.idle("beta")
        a, b = await ready(v), await ready(v, "beta")
        self.assertNotEqual(a["attachment_id"], b["attachment_id"])
        self.assertEqual(slots(alpha), (1, 0, 0))
        await v.state.remove_org("alpha")
        self.assertEqual(slots(alpha), (0, 0, 0))
        with self.assertRaises(_OrgBusyError):
            with v.state.thread_file_request(alpha):
                self.fail("stale org admitted")
        with self.assertLogs("runtime.daemon.thread_file_lifecycle", level="WARNING") as logs:
            try:
                new = await v.state.add_org("alpha")
            except UploadError as error:
                self.fail("re-add refused after close: " + str(error.code))
            await v.idle()
        self.assertIsNot(new, alpha)
        self.assertIn("counted rows=1", " ".join(logs.output))
        self.assertIsNone(new._thread_file_startup_proof)
        self.assertTrue(new._thread_file_lifecycle.settled_sends, "empty send journal must not block a later attach")
        self.assertFalse(new.thread_file_uploads._ops[a["operation_id"]].local)
        self.assertEqual(slots(new), (1, 0, 0))
        with self.assertRaises(UploadError) as refused:
            await asyncio.to_thread(new.thread_file_uploads.cancel, a["operation_id"], OWNER, lambda: True)
        self.assertEqual(str(refused.exception.code), "operation_expired")
        await ready(v)
        other_runtime = RuntimeDir.init(v.root / "replacement")
        seed(other_runtime, "gamma")
        response = await v.client.post("/api/v1/runtime", json={"path": str(other_runtime.root)})
        self.assertEqual(response.status_code, 200, response.text)
        gamma = await v.idle("gamma")
        self.assertEqual(slots(beta), (0, 0, 0))
        self.assertEqual(slots(new), (0, 0, 0))
        self.assertTrue(beta.thread_file_uploads._closed)
        self.assertIsNone(gamma._thread_file_startup_proof)
        await ready(v, "gamma")

    async def test_admitted_request_refuses_removal_and_swap_without_closing_uploads(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        with v.state.thread_file_request(org):
            with self.assertRaises(_OrgBusyError):
                await v.state.remove_org("alpha")
            response = await v.client.post("/api/v1/runtime", json={"path": str(v.runtime.root)})
            self.assertEqual(response.status_code, 409)
            self.assertFalse(org.thread_file_uploads._closing)
        result = await ready(v)
        self.assertEqual(result["state"], "ready")
        await v.state.remove_org("alpha")
        self.assertTrue(org.thread_file_uploads._closed)
        self.assertEqual(slots(org), (0, 0, 0))

    async def _worker_overlap(self, phase: str, *, stopping: bool) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        entered, release = threading.Event(), threading.Event()
        cls, method = {"checking": (WholeFileCheck, "add"), "storing": (StagingFile, "wrote"),
                       "finalizing": (StagingFile, "digest")}[phase]
        original = getattr(cls, method)
        def blocked(*args: Any, **kwargs: Any) -> Any:
            entered.set()
            if not release.wait(15):
                raise AssertionError("barrier not released")
            return original(*args, **kwargs)
        with patch.object(cls, method, blocked):
            worker = asyncio.create_task(ready(v))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 5), phase)
                if stopping:
                    stop = asyncio.create_task(v.stop())
                    await asyncio.sleep(0.03)
                    stop.cancel()
                    await asyncio.sleep(0.02)
                    stop.cancel()
                    await asyncio.sleep(0.02)
                    self.assertFalse(stop.done(), "shutdown escaped native custody")
                    self.assertFalse(org._local_close_complete)
                    with self.assertRaises(_OrgBusyError):
                        with v.state.thread_file_request(org):
                            self.fail("stop admitted a new request")
                else:
                    with self.assertRaises(_OrgBusyError):
                        await v.state.remove_org("alpha")
                    self.assertFalse(org.thread_file_uploads._closing)
            finally:
                release.set()
            result = await worker
            self.assertEqual(result["state"], "ready")
            if stopping:
                with self.assertRaises(asyncio.CancelledError):
                    await stop
                self.assertTrue(org._local_close_complete)
                self.assertEqual(slots(org), (0, 0, 0))
            else:
                followup = await ready(v)
                for receipt in (result, followup):
                    await asyncio.to_thread(org.thread_file_uploads.cancel, receipt["operation_id"], OWNER, lambda: True)
                await v.stop()
        self.assertEqual(slots(org), (0, 0, 0))

    async def test_stop_twice_cancelled_during_check_store_finalize(self) -> None:
        for phase in ("checking", "storing", "finalizing"):
            with self.subTest(phase=phase):
                await self._worker_overlap(phase, stopping=True)

    async def test_remove_during_check_store_finalize_is_atomic_refusal(self) -> None:
        for phase in ("checking", "storing", "finalizing"):
            with self.subTest(phase=phase):
                await self._worker_overlap(phase, stopping=False)

    async def test_service_close_joins_body_returns_slots_and_never_changes_rows(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        service = org.thread_file_uploads
        op = str(uuid4())
        await asyncio.to_thread(service.begin, op, OWNER, DEST, lambda: True,
                                display_name="synthetic.bin", content_type=None, size_bytes=1)
        context = service.admit_body(op, OWNER, lambda: True, phase="checking")
        # Enter and exit on distinct threads, as B2's sequential handoff permits.
        enter_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        exit_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.addCleanup(enter_pool.shutdown)
        self.addCleanup(exit_pool.shutdown)
        body = await asyncio.get_running_loop().run_in_executor(enter_pool, context.__enter__)
        await asyncio.to_thread(service.check_chunk, body, 0, b"x")
        before = service._row(op)
        close = asyncio.create_task(asyncio.to_thread(service.close))
        await asyncio.sleep(0.02)
        self.assertFalse(close.done())
        with self.assertRaises(UploadError):
            await asyncio.to_thread(service.status, op, OWNER, lambda: True)
        await asyncio.get_running_loop().run_in_executor(exit_pool, context.__exit__, None, None, None)
        await close
        self.assertEqual(service._row(op), {**before, "revision": before["revision"] + 1, "writer_id": None})
        self.assertEqual(slots(org), (0, 0, 0))
        await asyncio.to_thread(service.close)
        with self.assertRaises(UploadError):
            await asyncio.get_running_loop().run_in_executor(enter_pool, service.status, op, OWNER, lambda: True)

    async def test_close_retires_held_descriptors_once_without_disk_or_row_change(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        service = org.thread_file_uploads
        op = str(uuid4())
        def store() -> None:
            service.begin(op, OWNER, DEST, lambda: True, display_name="synthetic.bin", content_type=None, size_bytes=1)
            with service.admit_body(op, OWNER, lambda: True, phase="checking") as body:
                service.check_chunk(body, 0, b"x")
            service.checked(op, OWNER, lambda: True, byte_count=1, sha256=hashlib.sha256(b"x").hexdigest())
            with service.admit_body(op, OWNER, lambda: True, phase="storing") as body:
                service.store_chunk(body, 0, b"x")
        await asyncio.to_thread(store)
        stage = service._ops[op].staging
        owned = (stage.fd, *stage.dirs)
        before = service._row(op)
        path = org.root / "threads" / ".upload-staging" / op / "part"
        self.assertEqual(path.read_bytes(), b"x")
        self.assertTrue(owned)
        counts = {fd: 0 for fd in owned}
        original = os.close
        def closed(fd: int) -> None:
            if fd in counts:
                counts[fd] += 1
            original(fd)
        with patch.object(os, "close", closed):
            await asyncio.to_thread(service.close)
            await asyncio.to_thread(service.close)
        self.assertEqual(counts, {fd: 1 for fd in owned})
        for fd in owned:
            with self.assertRaises(OSError):
                os.fstat(fd)
        self.assertEqual(service._row(op), before)
        self.assertEqual(path.read_bytes(), b"x")
        self.assertEqual(slots(org), (0, 0, 0))

    async def test_cancel_invalidates_inventory_then_tick_refreshes_and_failure_backs_off(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        uploaded = await ready(v)
        life = org._thread_file_lifecycle
        from scripts.test_thread_file_recovery import refresh
        await asyncio.to_thread(refresh, org.thread_file_uploads)
        await asyncio.to_thread(org.thread_file_uploads.cancel, uploaded["operation_id"], OWNER, lambda: True)
        with self.assertRaises(UploadError):
            await asyncio.to_thread(org.thread_file_uploads.capacity.usage, org.thread_file_uploads.configuration)
        life.timer.cancel()
        life.timer = None
        life.next_expiry = 0
        life.start()
        await v.idle()
        capacity = await asyncio.to_thread(org.thread_file_uploads.capacity.usage, org.thread_file_uploads.configuration)
        self.assertEqual(capacity.used_bytes, 0)
        # A real unsafe symlink invalidates inventory; one restart then backoff.
        (org.root / "threads" / "unsafe").symlink_to(org.root / "happyranch.db")
        life.timer.cancel()
        life.timer = None
        with patch.object(org.thread_file_uploads, "refresh_usage", wraps=org.thread_file_uploads.refresh_usage) as calls:
            life.start()
            await v.idle()
            count = calls.call_count
            await asyncio.sleep(0.04)
            self.assertEqual(calls.call_count, count)
            self.assertLessEqual(count, 4)
            self.assertGreaterEqual(count, 2)
        self.assertGreater(life.timer.when() - asyncio.get_running_loop().time(), 59)
        (org.root / "threads" / "unsafe").unlink()
        life.timer.cancel()
        life.timer = None
        life.start()
        await v.idle()
        self.assertEqual((await asyncio.to_thread(org.thread_file_uploads.capacity.usage,
                                                  org.thread_file_uploads.configuration)).used_bytes, 0)

    async def large_begin(self, org: Any) -> dict:
        return await asyncio.to_thread(org.thread_file_uploads.begin, str(uuid4()), OWNER, DEST, lambda: True,
            display_name="large.bin", content_type=None, size_bytes=10_485_761)

    async def large_refused(self, org: Any) -> None:
        with self.assertRaises(UploadError) as caught:
            await self.large_begin(org)
        self.assertEqual(caught.exception.code, "usage_unavailable")
        self.assertEqual(caught.exception.status, 503)

    async def test_startup_needs_new_post_recovery_epoch_even_with_previous_epoch(self) -> None:
        v = self.venue
        for previous in (False, True):
            with self.subTest(previous=previous):
                if previous:
                    await v.stop()
                entered, release = threading.Event(), threading.Event()
                original = ThreadFileCapacity._observe
                def blocked(capacity: Any, relative: str) -> Any:
                    if capacity.org_root.name == "alpha" and relative == "":
                        entered.set()
                        if not release.wait(15):
                            raise AssertionError("inventory barrier timed out")
                    return original(capacity, relative)
                with patch.object(ThreadFileCapacity, "_observe", blocked):
                    await v.start()
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                        org = v.state.get_org("alpha")
                        await self.large_refused(org)
                        proof = {"version": 1, "proof": {"kind": "founder"}}
                        from base64 import urlsafe_b64encode
                        encoded = urlsafe_b64encode(json.dumps(proof).encode()).decode().rstrip("=")
                        caps = await v.client.get("/api/v1/orgs/alpha/thread-file-capabilities",
                            headers={"X-HappyRanch-File-Proof": encoded})
                        self.assertEqual(caps.status_code, 200, caps.text)
                        self.assertTrue(caps.json()["large_uploads_enabled"])
                        self.assertTrue(caps.json()["capacity_configured"])
                    finally:
                        release.set()
                    org = await v.idle()
                receipt = await self.large_begin(org)
                await asyncio.to_thread(org.thread_file_uploads.cancel, receipt["operation_id"], OWNER, lambda: True)
                # Leave an explicitly completed persisted epoch for the next load.
                from scripts.test_thread_file_recovery import refresh
                await asyncio.to_thread(refresh, org.thread_file_uploads)

    async def test_fresh_small_begin_and_legacy_before_first_epoch(self) -> None:
        from base64 import urlsafe_b64encode
        from runtime.models import ThreadRecord

        v = self.venue
        entered, release = threading.Event(), threading.Event()
        original = service_module.ThreadFileUploads.refresh_usage

        def paused(service: Any, *args: Any, **kwargs: Any) -> Any:
            # Pause before inventory takes any DB/filesystem custody.
            entered.set()
            if not release.wait(15):
                raise AssertionError("first inventory barrier timed out")
            return original(service, *args, **kwargs)

        control = {"version": 1, "proof": {"kind": "founder"}}
        encoded = urlsafe_b64encode(json.dumps(control).encode()).decode().rstrip("=")
        headers = {"X-HappyRanch-File-Proof": encoded}
        prefix = "/api/v1/orgs/alpha/thread-file-operations/"

        async def begin(size: int) -> Any:
            return await v.client.put(prefix + str(uuid4()), headers=headers, json={
                **control, "destination": {"kind": "thread", "draft_id": str(uuid4()), "thread_id": "THR-1"},
                "display_name": "synthetic.bin", "content_type": None, "size_bytes": size})

        with patch.object(service_module.ThreadFileUploads, "refresh_usage", paused):
            try:
                await v.start()
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                org = v.state.get_org("alpha")
                org.db.insert_thread(ThreadRecord(id="THR-1", subject="Synthetic fresh org"))
                self.assertTrue(org._thread_file_lifecycle.recovered)
                self.assertEqual(org.db.execute(
                    "SELECT count(*) FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()[0], 0)
                large = await begin(11 * 1024 * 1024)
                self.assertEqual(large.status_code, 503, large.text)
                self.assertEqual(large.json()["detail"]["code"], "usage_unavailable")
                for path in ("begin", "legacy"):
                    with self.subTest(path=path):
                        if path == "begin":
                            response = await begin(1024)
                            self.assertEqual(response.status_code, 201, response.text)
                            self.assertIsNone(response.json()["capacity"])
                            # Also complete a small operation through real check/store/finalize.
                            receipt = await ready(v, size=1024)
                            self.assertEqual(receipt["state"], "ready")
                            self.assertIsNone(receipt["capacity"])
                        else:
                            response = await v.client.post(
                                "/api/v1/orgs/alpha/threads/THR-1/attachments?agent=founder",
                                files={"file": ("small.txt", b"x" * 1024, "text/plain")})
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertEqual(response.json()["size_bytes"], 1024)
                self.assertEqual(org.db.execute(
                    "SELECT count(*) FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()[0], 0)
                with self.assertRaises(UploadError) as caught:
                    await asyncio.to_thread(org.thread_file_uploads.capacity.usage,
                                            org.thread_file_uploads.configuration)
                self.assertEqual(caught.exception.code, "usage_unavailable")
                await self.large_refused(org)
            finally:
                release.set()
                await v.idle()

    async def test_replaced_private_root_refuses_small_begin_and_legacy(self) -> None:
        from base64 import urlsafe_b64encode
        from runtime.models import ThreadRecord

        v = self.venue
        await v.start()
        org = await v.idle()
        org.db.insert_thread(ThreadRecord(id="THR-1", subject="Synthetic root replacement"))
        self.assertEqual(org.thread_file_uploads.configuration, UploadConfiguration())
        self.assertEqual(org.db.execute(
            "SELECT complete FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()[0], 1)
        threads = org.root / "threads"
        original = threads.stat()
        threads.rename(threads.with_name("old-threads"))
        threads.mkdir()
        self.assertEqual(threads.stat().st_dev, original.st_dev)
        self.assertNotEqual(threads.stat().st_ino, original.st_ino)
        control = {"version": 1, "proof": {"kind": "founder"}}
        encoded = urlsafe_b64encode(json.dumps(control).encode()).decode().rstrip("=")
        headers = {"X-HappyRanch-File-Proof": encoded}
        for path in ("small_begin", "legacy", "large_begin"):
            with self.subTest(path=path):
                if path == "legacy":
                    response = await v.client.post(
                        "/api/v1/orgs/alpha/threads/THR-1/attachments?agent=founder",
                        files={"file": ("small.txt", b"x" * 1024, "text/plain")})
                else:
                    response = await v.client.put(
                        "/api/v1/orgs/alpha/thread-file-operations/" + str(uuid4()), headers=headers,
                        json={**control,
                            "destination": {"kind": "thread", "draft_id": str(uuid4()), "thread_id": "THR-1"},
                            "display_name": "synthetic.bin", "content_type": None,
                            "size_bytes": 1024 if path == "small_begin" else 10485761})
                self.assertEqual(response.status_code, 503, response.text)
                self.assertEqual(response.json()["detail"]["code"], "usage_unavailable")

    async def test_previous_complete_epoch_cannot_admit_before_lifecycle_starts(self) -> None:
        v = self.venue
        await v.start()
        await v.idle()
        await v.stop()
        probe = await asyncio.to_thread(DaemonState.from_runtime, v.runtime, v.settings,
                                        startup_lock_proof=v.lock.proof)
        try:
            org = probe.get_org("alpha")
            self.assertIsNone(org._thread_file_lifecycle)
            self.assertEqual(org.db.execute(
                "SELECT complete FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()[0], 1)
            await self.large_refused(org)
        finally:
            await probe.close_all()

    async def test_unproven_recovery_retries_then_requires_fresh_epoch(self) -> None:
        from runtime.daemon.lifetime_lock import LockProof
        v = self.venue
        original = service_module.ThreadFileUploads.recover
        def unproven(service: Any, proof: Any, **kwargs: Any) -> Any:
            return original(service, LockProof(False, True, "synthetic-unproven", None), **kwargs)
        with patch.object(service_module.ThreadFileUploads, "recover", unproven):
            await v.start()
            org = await v.idle()
            self.assertFalse(org._thread_file_lifecycle.recovered)
            await self.large_refused(org)
        life = org._thread_file_lifecycle
        life.timer.cancel()
        life.timer = None
        with patch.object(org.thread_file_uploads, "refresh_usage", wraps=org.thread_file_uploads.refresh_usage) as calls:
            life.start()
            await v.idle()
        self.assertTrue(life.recovered)
        self.assertTrue(calls.call_args_list[0].kwargs["restart"])
        self.assertEqual((await self.large_begin(org))["state"], "checking")

    async def test_failed_first_inventory_is_unavailable_until_successful_restart(self) -> None:
        v = self.venue
        root = v.runtime.orgs_dir / "alpha"
        (root / "threads").mkdir(exist_ok=True)
        unsafe = root / "threads" / "unsafe"
        unsafe.symlink_to(root / "happyranch.db")
        await v.start()
        org = await v.idle()
        self.assertTrue(org._thread_file_lifecycle.recovered)
        await self.large_refused(org)
        with self.assertRaises(UploadError) as caught:
            await asyncio.to_thread(org.thread_file_uploads.capacity.usage, org.thread_file_uploads.configuration)
        self.assertEqual(caught.exception.code, "usage_unavailable")
        unsafe.unlink()
        life = org._thread_file_lifecycle
        life.timer.cancel()
        life.timer = None
        life.start()
        await v.idle()
        self.assertEqual((await self.large_begin(org))["state"], "checking")

    async def test_recording_failure_closes_until_all_writers_drain_and_new_epoch(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        service = org.thread_file_uploads
        from scripts.test_thread_file_recovery import refresh
        with patch.object(service.capacity, "_writers_file", side_effect=PermissionError):
            custody = service.capacity._legacy_custody()
        self.assertFalse(custody.recorded)
        await self.large_refused(org)
        # A second admitted native worker is still running when custody closes.
        with service._admission():
            custody.close()
            await asyncio.to_thread(refresh, service)
            await self.large_refused(org)
        # Completing/resuming that epoch after drain supplies no fresh-start proof.
        await asyncio.to_thread(service.refresh_usage)
        await self.large_refused(org)
        await asyncio.to_thread(refresh, service)
        self.assertEqual((await self.large_begin(org))["state"], "checking")

    async def test_later_attachment_starts_closed_despite_previous_complete_epoch(self) -> None:
        v = self.venue
        await v.start()
        org = await v.idle()
        await v.state.remove_org("alpha")
        await v.state.add_org("alpha")
        attached = v.state.get_org("alpha")
        self.assertIsNot(attached, org)
        await self.large_refused(attached)
        await v.idle()
        # Existing later-attachment path has no startup lock proof; it cannot
        # borrow one or turn the previous attachment's epoch into readiness.
        await self.large_refused(attached)

    async def test_recovery_keeps_loop_other_org_new_upload_and_tick_usable(self) -> None:
        v = self.venue
        seed(v.runtime, "beta")
        await v.start()
        await v.idle()
        await v.idle("beta")
        old = await ready(v)
        await v.stop()
        entered, release = threading.Event(), threading.Event()
        original = service_module.ThreadFileUploads._recovery_digest
        def blocked(service: Any, *args: Any, **kwargs: Any) -> Any:
            if service.capacity.org_root.name == "alpha":
                entered.set()
                if not release.wait(15):
                    raise AssertionError("recovery barrier timed out")
            return original(service, *args, **kwargs)
        with patch.object(service_module.ThreadFileUploads, "_recovery_digest", blocked):
            await v.start()
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            try:
                beta = await v.idle("beta")
                response = await asyncio.wait_for(v.client.get("/api/v1/orgs"), 1)
                self.assertEqual(response.status_code, 200)
                await ready(v, "beta")
                alpha = v.state.get_org("alpha")
                with self.assertRaises(_OrgBusyError):
                    await v.state.remove_org("alpha")
                await self.large_refused(alpha)
                small = await ready(v)
                self.assertIsNone(small["capacity"], "closed readiness must not report healthy usage")
                alpha._thread_file_lifecycle.next_expiry = 0
                await alpha._thread_file_lifecycle._expire()
                self.assertFalse(alpha.thread_file_uploads._ops[old["operation_id"]].local)
                self.assertFalse(beta.thread_file_uploads._closing)
            finally:
                release.set()
            alpha = await v.idle()
        self.assertTrue(alpha.thread_file_uploads._ops[old["operation_id"]].local)

    async def test_stop_and_remove_during_recovery_inventory_and_tick(self) -> None:
        v = self.venue
        for phase in ("recovery", "inventory", "tick"):
            for stopping in (False, True):
                with self.subTest(phase=phase, stopping=stopping):
                    await v.stop()
                    await v.start()
                    org = await v.idle()
                    for old_op in tuple(org.thread_file_uploads._ops):
                        if org.thread_file_uploads._row(old_op)["state"] == "ready":
                            await asyncio.to_thread(org.thread_file_uploads.cancel, old_op, OWNER, lambda: True)
                    life = org._thread_file_lifecycle
                    life.timer.cancel()
                    life.timer = None
                    life.start()
                    await v.idle()
                    if phase == "recovery":
                        await ready(v)
                    await v.stop()
                    entered, release = threading.Event(), threading.Event()
                    (v.runtime.orgs_dir / "alpha" / "threads" / "observation.bin").write_bytes(b"safe")
                    cls, method = {"recovery": (service_module.ThreadFileUploads, "_recovery_digest"),
                                   "inventory": (ThreadFileCapacity, "_observe"),
                                   "tick": (service_module.ThreadFileUploads, "expire_due")}[phase]
                    original = getattr(cls, method)
                    blocked_once = False
                    def blocked(instance: Any, *args: Any, **kwargs: Any) -> Any:
                        nonlocal blocked_once
                        eligible = phase != "inventory" or (args and args[0] == "observation.bin")
                        if eligible and not blocked_once:
                            blocked_once = True
                            entered.set()
                            if not release.wait(15):
                                raise AssertionError("background barrier timed out")
                        return original(instance, *args, **kwargs)
                    with patch.object(cls, method, blocked):
                        await v.start()
                        org = v.state.get_org("alpha")
                        try:
                            self.assertTrue(await asyncio.to_thread(entered.wait, 5), phase)
                            if stopping:
                                stop = asyncio.create_task(v.stop())
                                await asyncio.sleep(0.03)
                                stop.cancel()
                                await asyncio.sleep(0.02)
                                stop.cancel()
                                self.assertFalse(stop.done())
                                self.assertFalse(org._local_close_complete)
                            else:
                                with self.assertRaises(_OrgBusyError):
                                    await v.state.remove_org("alpha")
                                self.assertFalse(org.thread_file_uploads._closing)
                        finally:
                            release.set()
                        if stopping:
                            with self.assertRaises(asyncio.CancelledError):
                                await stop
                            self.assertEqual(slots(org), (0, 0, 0))
                        else:
                            await v.idle()
                            await ready(v)
                            await v.stop()

    async def test_sigkill_each_durable_phase_then_new_lifespan_census(self) -> None:
        for window in ("checking", "storing", "finalizing", "ready"):
            with self.subTest(window=window), tempfile.TemporaryDirectory(dir=_BOOT_ROOT) as scratch:
                root = Path(scratch)
                seeded = Venue(root)
                await seeded.close()
                before, recovered = await asyncio.to_thread(kill_child, root, window)
                row = recovered["rows"][0]
                self.assertEqual(before["state"], window)
                self.assertEqual(row["operation_id"], before["operation_id"])
                self.assertEqual(recovered["after_slots"], [0, 0, 0])
                if window == "ready":
                    self.assertEqual(row["state"], "ready")
                    self.assertEqual(row["attachment_id"], before["attachment_id"])
                    self.assertEqual(row["expires_at"], before["expires_at"])
                    self.assertEqual(recovered["total"], 17)
                    self.assertEqual(recovered["capacity"], 17)
                    self.assertEqual(recovered["live"], 1)
                    self.assertEqual(len(recovered["files"]), 1)
                    self.assertEqual(next(iter(recovered["files"].values())),
                                     {"bytes": 17, "sha256": hashlib.sha256(b"x" * 17).hexdigest()})
                else:
                    self.assertEqual(row["state"], "failed")
                    self.assertEqual(recovered["total"], 0)
                    self.assertEqual(recovered["capacity"], 0)
                    self.assertEqual(recovered["live"], 0)
                    self.assertEqual(recovered["files"], {})
                    self.assertFalse(any(before["operation_id"] in path for path in recovered["directories"]))


if __name__ == "__main__":
    if "--child" in sys.argv:
        offset = sys.argv.index("--child")
        asyncio.run(child(sys.argv[offset + 1], Path(sys.argv[offset + 2]),
                          sys.argv[offset + 3] if len(sys.argv) > offset + 3 else ""))
    elif "--qualify" in sys.argv:
        asyncio.run(qualify())
    else:
        unittest.main()
