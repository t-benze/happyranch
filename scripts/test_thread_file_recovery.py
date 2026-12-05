"""Real SIGKILL/cold-reopen recovery, outside the retired unit suite.

Run: uv run --frozen python scripts/test_thread_file_recovery.py -v
Written 1 GB rename/recovery qualification (durable job): --qualify
All kill hooks are installed only in this script's disposable child processes.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import resource
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime.daemon.lifetime_lock import LockProof, acquire_daemon_lock
from runtime.infrastructure.database import Database
from runtime.infrastructure.thread_file_capacity import UploadConfiguration, UploadError
from runtime.infrastructure.thread_file_operations import (
    CHUNK_BYTES, UploadDestination, UploadOwner, WholeFileCheck, install_thread_file_schema,
)
from runtime.infrastructure.thread_file_staging import StagingFile
from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
from runtime.infrastructure import thread_file_upload_service as service_module
from runtime.org_secrets.matching import Snapshot

OWNER = UploadOwner(actor_id="synthetic-agent", kind="founder")
DEST = UploadDestination(kind="compose", draft_id="00000000-0000-4000-8000-000000000001", recipients=("founder",))
OP = "00000000-0000-4000-8000-000000000002"
WINDOWS = {
    "begin": ("checking", "failed"), "check": ("checking", "failed"),
    "eof": ("checking", "failed"), "manifest": ("storing", "failed"),
    "mkdir": ("storing", "failed"), "create": ("storing", "held"),
    "mid_write": ("storing", "failed"), "write_receipt": ("storing", "failed"),
    "stored": ("storing", "failed"), "finalizing": ("finalizing", "failed"),
    "rename": ("finalizing", "ready"), "ready": ("ready", "ready"),
    "cancelling": ("cancelling", "cancelled"), "unlink": ("cancelling", "cancelled"),
    "terminal": ("cancelled", "cancelled"), "bound": ("bound", "bound"),
}


def config() -> UploadConfiguration:
    return UploadConfiguration.from_mapping({"private_thread_storage": {
        "limit_bytes": 10_000_000_000, "warning_bytes": 9_000_000_000,
        "over_limit_policy": "refuse_all_new_files"},
        "private_thread_free_disk_floor_bytes": 4096, "large_thread_uploads_enabled": True})


def open_service(root: Path, stack: ExitStack, *, initialize: bool = False,
                 configuration: UploadConfiguration | None = None, org: str = "alpha") -> ThreadFileUploads:
    org_root = root / "orgs" / org
    if initialize:
        (org_root / "threads").mkdir(parents=True)
    db = Database(org_root / "happyranch.db")
    stack.callback(db.close)
    if initialize:
        install_thread_file_schema(db)
    stack.enter_context(patch("runtime.infrastructure.thread_file_operations.snapshot_for",
                              lambda root: Snapshot(0, "available", ())))
    return ThreadFileUploads(root, org_root, db, configuration or config())


def refresh(service: ThreadFileUploads) -> None:
    for index in range(2000):
        try:
            service.refresh_usage(restart=index == 0)
            return
        except UploadError as error:
            if str(error.code) != "usage_unavailable":
                raise
    raise AssertionError("inventory did not complete")


def upload(service: ThreadFileUploads, size: int, window: str = "", operation_id: str = OP) -> str:
    def stop(at: str) -> None:
        if at == window:
            print("KILL_WINDOW:" + at, flush=True)
            while True:
                signal.pause()

    # Hooks wrap real effects, never a production hook/export/flag.
    with ExitStack() as hooks:
        def before(cls: Any, name: str, at: str, *, after: bool = False) -> None:
            original = getattr(cls, name)
            def wrapped(*args: Any, **kwargs: Any) -> Any:
                if not after:
                    stop(at)
                value = original(*args, **kwargs)
                if after:
                    stop(at)
                return value
            hooks.enter_context(patch.object(cls, name, wrapped))
        before(WholeFileCheck, "add", "check", after=True)
        before(WholeFileCheck, "checked", "eof", after=True)
        before(StagingFile, "create", "manifest")
        before(StagingFile, "wrote", "write_receipt", after=True)
        before(StagingFile, "digest", "finalizing")
        before(StagingFile, "rename", "rename", after=True)
        before(StagingFile, "unlink", "unlink", after=True)
        before(ThreadFileUploads, "_cleanup", "cancelling")
        original_mkdir, original_open, original_write = os.mkdir, os.open, os.write
        def mkdir(name: Any, *args: Any, **kwargs: Any) -> Any:
            value = original_mkdir(name, *args, **kwargs)
            if name == operation_id:
                stop("mkdir")
            return value
        def opened(name: Any, *args: Any, **kwargs: Any) -> Any:
            fd = original_open(name, *args, **kwargs)
            if name == "part":
                stop("create")
            return fd
        def write(fd: int, data: Any) -> int:
            op = service._ops.get(operation_id)
            if window == "mid_write" and op and op.staging and op.staging.fd == fd:
                original_write(fd, data[:max(1, len(data) // 2)])
                stop("mid_write")
            return original_write(fd, data)
        hooks.enter_context(patch.object(os, "mkdir", mkdir))
        hooks.enter_context(patch.object(os, "open", opened))
        hooks.enter_context(patch.object(os, "write", write))
        refresh(service)
        service.begin(operation_id, OWNER, DEST, lambda: True, display_name="synthetic.bin",
                      content_type=None, size_bytes=size)
        stop("begin")
        digest = hashlib.sha256()
        block = b"x" * CHUNK_BYTES
        for offset in range(0, size, CHUNK_BYTES):
            data = block[:min(CHUNK_BYTES, size - offset)]
            digest.update(data)
            with service.admit_body(operation_id, OWNER, lambda: True, phase="checking") as body:
                service.check_chunk(body, offset // CHUNK_BYTES, data)
        service.checked(operation_id, OWNER, lambda: True, byte_count=size, sha256=digest.hexdigest())
        for offset in range(0, size, CHUNK_BYTES):
            data = block[:min(CHUNK_BYTES, size - offset)]
            with service.admit_body(operation_id, OWNER, lambda: True, phase="storing") as body:
                service.store_chunk(body, offset // CHUNK_BYTES, data)
        stop("stored")
        service.finalize(operation_id, OWNER, lambda: True)
        stop("ready")
        if window == "bound":
            with service._transaction() as conn:
                service._update(conn, service._ops[operation_id], {"state": "bound", "send_id": "synthetic-send",
                    "thread_id": "THR-synthetic", "message_seq": 1})
            stop("bound")
        if window in ("cancelling", "unlink", "terminal"):
            service.cancel(operation_id, OWNER, lambda: True)
            stop("terminal")
        return operation_id


def cold_proof(root: Path) -> Any:
    # Real helper and held native lock, on a private synthetic daemon home.
    home = root / "synthetic-home"
    home.mkdir(exist_ok=True)
    # Seed the helper's lock-era marker by a separate process before fixture use.
    return acquire_daemon_lock(home)


def observation(service: ThreadFileUploads) -> dict[str, Any]:
    with service.db._lock:
        rows = [dict(zip([d[0] for d in cursor.description], row)) for cursor in
                [service.db._conn.execute("SELECT * FROM thread_file_operations_v1 ORDER BY operation_id")]
                for row in cursor]
        usages = [dict(zip([d[0] for d in cursor.description], row)) for cursor in
                  [service.db._conn.execute("SELECT * FROM thread_file_usage_v1 WHERE kind='reservation' ORDER BY usage_id")]
                  for row in cursor]
    files = {}
    directories = []
    base = service.capacity.org_root / "threads"
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            files[str(path.relative_to(base))] = {"symlink": True}
        elif path.is_dir():
            directories.append(str(path.relative_to(base)))
        elif path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                while block := stream.read(65536):
                    digest.update(block)
            files[str(path.relative_to(base))] = {"bytes": path.stat().st_size, "sha256": digest.hexdigest()}
    return {"rows": [{k: v for k, v in row.items() if k != "manifest"} for row in rows],
            "usage": usages, "files": files, "directories": directories,
            "live": sum(key[0] == service.org_key for key in service_module._SLOTS.live),
            "total": sum(max(row["materialized_bytes"], row["held_bytes"]) + row["reserved_bytes"]
                         for row in usages if not row["released"])}


def child(mode: str, root: Path, window: str, size: int) -> None:
    with ExitStack() as stack:
        if mode == "seed":
            home = root / "synthetic-home"
            home.mkdir()
            prior = subprocess.Popen([sys.executable, "-c", "pass"])
            prior.wait(timeout=10)
            (home / "daemon.pid").write_text(str(prior.pid))
            lock = cold_proof(root)
            assert lock.proof.proven, lock.proof
            os.close(lock.fd)
            return
        if mode == "upload":
            service = open_service(root, stack, initialize=True)
            upload(service, size, window)
            raise AssertionError("kill window was not reached")
        service = open_service(root, stack)
        lock = cold_proof(root)
        assert lock.proof.proven, lock.proof
        started = time.monotonic()
        if window == "recovery":
            original = os.pread
            reads = 0
            def interrupted(fd: int, count: int, offset: int) -> bytes:
                nonlocal reads
                data = original(fd, count, offset)
                reads += 1
                if reads == 3:
                    print("KILL_WINDOW:recovery", flush=True)
                    while True:
                        signal.pause()
                return data
            stack.enter_context(patch.object(os, "pread", interrupted))
        if window == "recovery_unlink":
            original_unlink = StagingFile.unlink
            def unlink(stage: StagingFile) -> None:
                original_unlink(stage)
                print("KILL_WINDOW:recovery_unlink", flush=True)
                while True:
                    signal.pause()
            stack.enter_context(patch.object(StagingFile, "unlink", unlink))
        results = []
        for _ in range(10000):
            result = service.recover(lock.proof, max_seconds=0.01)
            results.append(asdict(result))
            if not result.pending:
                break
        else:
            raise AssertionError("recovery did not finish")
        repeat = service.recover(lock.proof)
        assert repeat == result, (repeat, result)
        recovery_seconds = time.monotonic() - started
        print(json.dumps({"result": asdict(result), "calls": len(results), "recovery_seconds": recovery_seconds,
                          "observation": observation(service),
                          "elapsed_seconds": time.monotonic() - started,
                          "maxrss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}), flush=True)
        os.close(lock.fd)


def run_child(mode: str, root: Path, window: str = "", size: int = CHUNK_BYTES + 17,
              *, kill: bool = False) -> Any:
    args = [sys.executable, str(Path(__file__).resolve()), "--child", mode, str(root), window, str(size)]
    if not kill:
        result = subprocess.run(args, capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr + result.stdout
        return json.loads(result.stdout) if result.stdout else None
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        # A finite parent deadline also covers a hook that never arrives.
        assert select.select([process.stdout], [], [], 30)[0], "kill hook timed out"
        line = process.stdout.readline()
        assert line.strip() == "KILL_WINDOW:" + window, (line, process.stderr.read())
        process.kill()
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == -signal.SIGKILL, (process.returncode, stdout, stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


class RecoveryChecks(unittest.TestCase):
    def setUp(self) -> None:
        isolate = patch.object(service_module, "_SLOTS", service_module._Slots())
        isolate.start()
        self.addCleanup(isolate.stop)

    def test_sigkill_windows(self) -> None:
        for window, (durable, expected) in WINDOWS.items():
            with self.subTest(window=window), tempfile.TemporaryDirectory(prefix="upload-recover-") as tmp:
                root = Path(tmp)
                run_child("seed", root)
                run_child("upload", root, window, kill=True)
                with sqlite3.connect(root / "orgs/alpha/happyranch.db") as db:
                    prior = db.execute("SELECT state,attachment_id,expires_at FROM thread_file_operations_v1").fetchone()
                    self.assertEqual(prior[0], durable)
                result = run_child("recover", root)
                obs = result["observation"]
                row, usage = obs["rows"][0], obs["usage"][0]
                self.assertEqual(row["state"], expected, result)
                self.assertEqual((row["attachment_id"], row["expires_at"]), prior[1:])
                live = expected in ("ready", "held")
                counted = live or expected == "bound"
                self.assertEqual(obs["live"], int(live))
                self.assertEqual(usage["released"], int(not counted))
                self.assertEqual(obs["total"], CHUNK_BYTES + 17 if counted else 0)
                self.assertEqual(len(obs["files"]), int(counted))
                self.assertEqual([entry for entry in obs["directories"] if entry != ".upload-staging"],
                                 [".upload-staging/" + OP] if counted else [])
                self.assertTrue(all(name in (".upload-staging/" + OP + "/part", ".upload-staging/" + OP + "/ready")
                                    for name in obs["files"]))
                if counted:
                    file = next(iter(obs["files"].values()))
                    self.assertEqual(file["bytes"], 0 if window == "create" else CHUNK_BYTES + 17)
                    self.assertEqual(file["sha256"], hashlib.sha256(b"" if window == "create" else b"x" * (CHUNK_BYTES + 17)).hexdigest())
                self.assertEqual(result["result"]["pending"], 0)
                if expected == "failed":
                    self.assertEqual(row["error_code"], "operation_expired")

    def test_kill_during_recovery(self) -> None:
        for window in ("recovery", "recovery_unlink"):
            with self.subTest(window=window), tempfile.TemporaryDirectory(prefix="upload-recover-again-") as tmp:
                root = Path(tmp)
                run_child("seed", root)
                run_child("upload", root, "stored", kill=True)
                run_child("recover", root, window, kill=True)
                result = run_child("recover", root)
                obs = result["observation"]
                self.assertEqual(obs["rows"][0]["state"], "failed", result)
                self.assertEqual(obs["rows"][0]["error_code"], "operation_expired")
                self.assertEqual((obs["total"], obs["live"], obs["files"]), (0, 0, {}))

    def fixture(self, window: str = "stored") -> tuple[Path, ExitStack, ThreadFileUploads, Any]:
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="upload-recover-cases-")))
        run_child("seed", root)
        run_child("upload", root, window, kill=True)
        service = open_service(root, stack)
        lock = cold_proof(root)
        stack.callback(os.close, lock.fd)
        return root, stack, service, lock.proof

    def test_proof_and_constructor_boundary(self) -> None:
        _, _, service, proof = self.fixture()
        before = observation(service)
        for unproven in (None, type("Fake", (), {"proven": True})(), LockProof(False, True, "unknown", None)):
            result = service.recover(unproven)
            self.assertFalse(result.proven)
            self.assertEqual(before, observation(service))
        refresh(service)
        new = str(uuid4())
        service.begin(new, OWNER, DEST, lambda: True, display_name="new.bin", content_type=None, size_bytes=1)
        result = service.recover(proof)
        self.assertEqual(result.settled, 1)
        self.assertEqual(service.status(new, OWNER, lambda: True)["state"], "checking")
        self.assertEqual(service.status(OP, OWNER, lambda: True)["state"], "failed")
        service.cancel(new, OWNER, lambda: True)
        refresh(service)
        upload(service, 17, operation_id=str(uuid4()))

    def test_adopted_ready_cancel_and_expiry(self) -> None:
        for expire in (False, True):
            with self.subTest(expire=expire):
                _, _, service, proof = self.fixture("ready")
                original = service._row(OP)
                service.recover(proof)
                adopted = service._row(OP)
                self.assertEqual(adopted, original)
                self.assertTrue(service._ops[OP].local)
                if expire:
                    service.clock = lambda: original["expires_at"] + 1
                    service.expire_due()
                else:
                    service.cancel(OP, OWNER, lambda: True)
                obs = observation(service)
                self.assertEqual(obs["rows"][0]["state"], "expired" if expire else "cancelled")
                self.assertEqual((obs["total"], obs["live"], obs["files"]), (0, 0, {}))

    def test_uncertainty_holds_counted_objects(self) -> None:
        for defect in ("symlink", "hardlink", "replace", "bytes", "reference", "pinned", "p5", "missing", "tail_large", "prefix", "scoped_reference"):
            with self.subTest(defect=defect):
                root, _, service, proof = self.fixture("stored")
                path = root / "orgs/alpha/threads/.upload-staging" / OP / "part"
                if defect == "symlink":
                    target = root / "foreign"
                    path.rename(target)
                    path.symlink_to(target)
                elif defect == "hardlink":
                    os.link(path, root / "foreign")
                elif defect == "replace":
                    path.rename(root / "foreign")
                    path.write_bytes(b"x" * (CHUNK_BYTES + 17))
                    path.chmod(0o600)
                elif defect in ("bytes", "prefix"):
                    with path.open("r+b") as file:
                        file.write(b"y")
                    if defect == "prefix":
                        # Synthetic stale receipt window: preserve inode, allow
                        # one extra tail, but a receipted prefix was corrupted.
                        with service.db._lock:
                            service.db._conn.execute("UPDATE thread_file_operations_v1 SET store_bytes=?,extent_bytes=?", (CHUNK_BYTES, CHUNK_BYTES))
                            service.db._conn.commit()
                elif defect == "missing":
                    path.unlink()
                elif defect == "tail_large":
                    with service.db._lock:
                        service.db._conn.execute("UPDATE thread_file_operations_v1 SET store_bytes=0,extent_bytes=0")
                        service.db._conn.commit()
                else:
                    with service.db._lock:
                        if defect in ("reference", "scoped_reference"):
                            # Real standard reference query, no product/mock seam.
                            service.db._conn.execute("INSERT INTO threads(id,subject,started_at) VALUES ('THR-synthetic','synthetic','synthetic')")
                            if defect == "reference":
                                service.db._conn.execute("INSERT INTO thread_message_attachments(thread_id,message_seq,ordinal,artifact_name,display_name,uploaded_by,created_at) VALUES ('THR-synthetic',1,0,?,'synthetic','synthetic','synthetic')", (service._row(OP)["attachment_id"],))
                            else:
                                service.db._conn.execute("INSERT INTO thread_scoped_attachments(attachment_id,thread_id,display_name,size_bytes,uploaded_by,created_at) VALUES (?,'THR-synthetic','synthetic',?,'synthetic','synthetic')", (service._row(OP)["attachment_id"], CHUNK_BYTES + 17))
                        elif defect == "pinned":
                            service.db._conn.execute("UPDATE thread_file_operations_v1 SET pinned_send_id='synthetic-send'")
                        else:
                            service.db._conn.execute("CREATE TABLE thread_message_operations_v1 (id TEXT)")
                            service.db._conn.execute("CREATE TABLE thread_file_bind_intents_v1 (id TEXT)")
                        service.db._conn.commit()
                before = observation(service)
                result = service.recover(proof)
                after = observation(service)
                self.assertEqual(after["files"], before["files"])
                self.assertEqual(after["total"], before["total"])
                self.assertEqual(after["live"], 1)
                self.assertEqual(after["rows"][0]["state"], "storing" if defect == "pinned" else "held")
                self.assertEqual(result.pinned if defect == "pinned" else result.held, 1)
                self.assertEqual(service.recover(proof), result)

    def test_off_unconfigured_and_no_inventory(self) -> None:
        for window in ("stored", "rename", "ready"):
            for policy in (UploadConfiguration.from_mapping({}), config().model_copy(update={"large_thread_uploads_enabled": False})):
                with self.subTest(window=window, policy=policy):
                    _, _, service, proof = self.fixture(window)
                    service.configuration = policy
                    # Explicit inventory invalidation, no recovery-triggered walk.
                    with service.db._lock:
                        service.db._conn.execute("UPDATE thread_file_usage_v1 SET complete=0 WHERE usage_id='@inventory'")
                        service.db._conn.commit()
                    with patch.object(service.capacity, "inventory", side_effect=AssertionError("recovery walked")):
                        result = service.recover(proof)
                    self.assertEqual(result.settled, 1)
                    self.assertEqual(service._row(OP)["state"], "failed" if window == "stored" else "ready")
                    self.assertEqual(observation(service)["total"], 0 if window == "stored" else CHUNK_BYTES + 17)

    def test_batches_and_real_slots(self) -> None:
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="upload-recover-batch-")))
            run_child("seed", root)
            run_child("upload", root, "begin", kill=True)
            with sqlite3.connect(root / "orgs/alpha/happyranch.db") as db:
                db.row_factory = sqlite3.Row
                operation = dict(db.execute("SELECT * FROM thread_file_operations_v1").fetchone())
                usage = dict(db.execute("SELECT * FROM thread_file_usage_v1 WHERE kind='reservation'").fetchone())
                for _ in range(104):
                    operation_id = str(uuid4())
                    operation["operation_id"] = operation_id
                    usage["usage_id"] = usage["operation_id"] = operation_id
                    for table, row in (("thread_file_operations_v1", operation), ("thread_file_usage_v1", usage)):
                        db.execute("INSERT INTO " + table + " (" + ",".join(row) + ") VALUES (" + ",".join("?" for _ in row) + ")", tuple(row.values()))
            service = open_service(root, stack)
            lock = cold_proof(root)
            stack.callback(os.close, lock.fd)
            first = service.recover(lock.proof)
            self.assertEqual((first.settled, first.pending), (100, 5))
            second = service.recover(lock.proof)
            self.assertEqual((second.settled, second.pending), (105, 0))
            obs = observation(service)
            self.assertEqual((obs["live"], obs["total"], obs["files"]), (0, 0, {}))
            upload(service, 17, operation_id=str(uuid4()))

    def test_overlaps_and_hash_budget(self) -> None:
        root, stack, service, proof = self.fixture()
        other = open_service(root, stack, initialize=True, org="beta")
        refresh(service)
        refresh(other)
        entered, release = threading.Event(), threading.Event()
        original = os.pread
        def slow(fd: int, count: int, offset: int) -> bytes:
            if threading.current_thread().name.startswith("recover") and not entered.is_set():
                entered.set()
                self.assertTrue(release.wait(5))
            return original(fd, count, offset)
        with patch.object(os, "pread", slow), concurrent.futures.ThreadPoolExecutor(thread_name_prefix="recover") as pool:
            worker = pool.submit(service.recover, proof, max_seconds=0.001)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(service.status(OP, OWNER, lambda: True)["state"], "cancelling")
                with self.assertRaises(UploadError):
                    service.cancel(OP, OWNER, lambda: True)
                self.assertEqual(service.expire_due(), 0)
                refresh(service)
                service.begin(str(uuid4()), OWNER, DEST, lambda: True, display_name="new.bin", content_type=None, size_bytes=1)
                upload(other, 17, operation_id=str(uuid4()))
                concurrent_result = service.recover(proof)
                self.assertEqual((concurrent_result.reason, concurrent_result.pending), ("recovery_busy", 1))
            finally:
                release.set()
            result = worker.result(timeout=5)
        self.assertEqual(result.pending, 1)
        previous = service._ops[OP].cleanup_bytes
        self.assertGreater(previous, 0)
        for _ in range(100):
            result = service.recover(proof, max_seconds=0.001)
            if not result.pending:
                break
            self.assertGreater(service._ops[OP].cleanup_bytes, previous)
            previous = service._ops[OP].cleanup_bytes
        self.assertEqual(result.pending, 0)
        self.assertEqual(service._row(OP)["state"], "failed")

    def test_deadline_and_durable_outcomes(self) -> None:
        _, _, service, proof = self.fixture("ready")
        original = service._row(OP)
        service.clock = lambda: original["expires_at"] + 1
        result = service.recover(proof)
        self.assertEqual(result.settled, 1)
        self.assertEqual(service._row(OP)["state"], "expired")
        self.assertEqual(observation(service)["files"], {})
        for outcome, error in (("failed", "operation_expired"), ("failed", "source_changed"), ("expired", "operation_expired"), ("cancelled", None)):
            with self.subTest(outcome=outcome, error=error):
                _, _, old, old_proof = self.fixture("stored")
                with old.db._lock:
                    old.db._conn.execute("UPDATE thread_file_operations_v1 SET state='cancelling',cancel_requested=1,cleanup_state='pending',writer_id=?,error_code=?", ("cleanup:" + outcome, error))
                    old.db._conn.commit()
                old.recover(old_proof)
                row = old._row(OP)
                self.assertEqual((row["state"], row["error_code"]), (outcome, error))
                self.assertEqual((observation(old)["total"], observation(old)["files"]), (0, {}))

    def test_legacy_ambiguous_cancellation_stays_held(self) -> None:
        with tempfile.TemporaryDirectory(prefix="upload-recover-legacy-") as tmp:
            root = Path(tmp)
            run_child("seed", root)
            run_child("upload", root, "stored", kill=True)
            with sqlite3.connect(root / "orgs/alpha/happyranch.db") as db:
                db.execute("UPDATE thread_file_operations_v1 SET state='cancelling',cancel_requested=1,cleanup_state='pending',writer_id=NULL,error_code='operation_expired'")
            for _ in range(2):
                result = run_child("recover", root)
                obs = result["observation"]
                self.assertEqual((obs["rows"][0]["state"], obs["rows"][0]["error_code"]), ("held", "operation_expired"))
                self.assertEqual((obs["total"], obs["live"], len(obs["files"])), (CHUNK_BYTES + 17, 1, 1))

    def test_invalid_generated_id_never_traverses(self) -> None:
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="upload-recover-path-")))
            run_child("seed", root)
            run_child("upload", root, "stored", kill=True)
            threads = root / "orgs/alpha/threads"
            (threads / ".upload-staging" / OP).rename(threads / "foreign")
            with sqlite3.connect(root / "orgs/alpha/happyranch.db") as db:
                db.execute("UPDATE thread_file_operations_v1 SET operation_id='../foreign'")
                db.execute("UPDATE thread_file_usage_v1 SET usage_id='../foreign',operation_id='../foreign' WHERE kind='reservation'")
            service = open_service(root, stack)
            lock = cold_proof(root)
            stack.callback(os.close, lock.fd)
            before = observation(service)
            result = service.recover(lock.proof)
            after = observation(service)
            self.assertEqual(after["files"], before["files"])
            self.assertEqual(result.held, 1)
            self.assertEqual(after["rows"][0]["state"], "held")
            self.assertEqual((after["total"], after["live"]), (CHUNK_BYTES + 17, 1))

    def test_org_fence_checked_when_attached(self) -> None:
        from runtime.infrastructure.org_access_fence import OrgAccessFence
        root, _, service, proof = self.fixture()
        home = root / "fence-home"
        home.mkdir()
        with patch("runtime.runtime.daemon_home", lambda: home):
            fence = OrgAccessFence.acquire(service.capacity.org_root, exclusive=True)
        service.db._org_access_fence = fence
        try:
            fence.assert_held()
            fence.close()
            before = observation(service)
            result = service.recover(proof)
            self.assertFalse(result.proven)
            self.assertEqual(result.reason, "org_fence_not_held")
            self.assertEqual(observation(service), before)
        finally:
            del service.db._org_access_fence
            fence.close()

    def test_empty_recovery(self) -> None:
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="upload-recover-empty-")))
            run_child("seed", root)
            service = open_service(root, stack, initialize=True)
            lock = cold_proof(root)
            stack.callback(os.close, lock.fd)
            result = service.recover(lock.proof)
            self.assertEqual((result.settled, result.held, result.pending, result.pinned), (0, 0, 0, 0))
            self.assertEqual(service.recover(lock.proof), result)


def qualify() -> None:
    with tempfile.TemporaryDirectory(prefix="upload-recover-1gb-") as tmp:
        root = Path(tmp)
        run_child("seed", root)
        began = time.monotonic()
        run_child("upload", root, "rename", 1_000_000_000, kill=True)
        result = run_child("recover", root, size=1_000_000_000)
        obs = result["observation"]
        assert obs["rows"][0]["state"] == "ready", result
        assert obs["total"] == 1_000_000_000 and obs["live"] == 1
        file = next(iter(obs["files"].values()))
        expected = hashlib.sha256()
        full, tail = divmod(1_000_000_000, CHUNK_BYTES)
        block = b"x" * CHUNK_BYTES
        for _ in range(full):
            expected.update(block)
        expected.update(block[:tail])
        assert file["bytes"] == 1_000_000_000
        assert file["sha256"] == obs["rows"][0]["sha256"] == expected.hexdigest()
        print(json.dumps({"qualification": "written-1000000000-killed-after-rename", "total_seconds": time.monotonic() - began, **result}))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        child(sys.argv[2], Path(sys.argv[3]), sys.argv[4], int(sys.argv[5]))
    elif "--qualify" in sys.argv:
        qualify()
    else:
        unittest.main()
