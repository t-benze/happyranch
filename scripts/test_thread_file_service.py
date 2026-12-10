"""Disposable A2 real-file/SQLite checks; never a daemon or retired-suite run.

Run: uv run --frozen python scripts/test_thread_file_service.py -v
Large-file qualification (durable job): same command with --qualify.
"""
from __future__ import annotations

import concurrent.futures
import errno
import gc
import hashlib
import json
import os
import resource
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.infrastructure.database import Database
from runtime.infrastructure.thread_file_capacity import UploadCode, UploadConfiguration, UploadError, PrivateThreadStorage
from runtime.infrastructure.thread_file_operations import (
    CHUNK_BYTES, MAX_FILE_BYTES, UploadDestination, UploadOwner, install_thread_file_schema,
)
from runtime.infrastructure.thread_file_staging import StagingFile
from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.matching import BLOCK_BYTES
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import OrgSecrets, _STORES
from runtime.infrastructure import thread_file_upload_service as service_module


def configuration(*, limit: int = 10_000_000_000) -> UploadConfiguration:
    # Synthetic low-limit ledger arithmetic, never a production config override.
    return UploadConfiguration.model_construct(private_thread_storage=PrivateThreadStorage.model_construct(
        limit_bytes=limit, warning_bytes=limit - 1, over_limit_policy="refuse_all_new_files"),
        private_thread_free_disk_floor_bytes=4096)


@contextmanager
def close_released_error(root: Path, targets: tuple[int, ...]) -> Any:
    """Real close + EIO, followed by natural reuse by unrelated opens."""
    original_close = os.close
    opened: list[int] = []
    attempts = dict.fromkeys(targets, 0)
    reused: list[int] = []

    def close(fd: int) -> None:
        if fd in attempts:
            attempts[fd] += 1
            original_close(fd)
            if attempts[fd] == 1:
                while True:
                    sentinel = os.open(root / f"unrelated-{len(opened)}", os.O_CREAT | os.O_RDWR, 0o600)
                    opened.append(sentinel)
                    assert sentinel <= fd, "released descriptor was not naturally reused"
                    if sentinel == fd:
                        break
                os.write(sentinel, b"unrelated")
                reused.append(sentinel)
                raise OSError(errno.EIO, f"synthetic released close {fd}")
            return
        original_close(fd)

    try:
        with patch.object(service_module.os, "close", close):
            yield attempts, reused
    finally:
        for fd in opened:
            try:
                original_close(fd)
            except OSError:
                pass


class Fixture:
    def __init__(self) -> None:
        self.stack = ExitStack()
        # Test-side isolation of process counters; no production reset seam.
        self.stack.enter_context(patch.object(service_module, "_SLOTS", service_module._Slots()))
        self.tmp = self.stack.enter_context(tempfile.TemporaryDirectory(prefix="upload-a2-"))
        self.root = Path(self.tmp)
        self.now = 1000.0
        self.keys: dict[str, bytes] = {}
        self.locked = False

        def read(backend: OSKeyring) -> bytes | None:
            if self.locked:
                raise SecretError("key_locked", 423)
            return self.keys.get(backend.account)

        def create(backend: OSKeyring) -> bytes:
            self.keys[backend.account] = b"k" * 32
            return self.keys[backend.account]

        self.stack.enter_context(patch.object(OSKeyring, "read", read))
        self.stack.enter_context(patch.object(OSKeyring, "create", create))
        self.services: list[ThreadFileUploads] = []
        self.a = self.service("alpha")
        self.b = self.service("beta")
        self.owner = UploadOwner(actor_id="synthetic-agent", kind="task", task_id="TASK-1", session_id="synthetic-session")
        self.destination = UploadDestination(kind="compose", draft_id=str(uuid4()), recipients=("founder",))

    def service(self, name: str) -> ThreadFileUploads:
        org = self.root / "orgs" / name
        (org / "threads").mkdir(parents=True)
        db = Database(org / "happyranch.db")
        self.stack.callback(db.close)
        install_thread_file_schema(db)
        store = OrgSecrets(org)
        _STORES[org.resolve()] = store
        self.stack.callback(_STORES.pop, org.resolve(), None)
        service = ThreadFileUploads(self.root, org, db, configuration(), clock=lambda: self.now)
        self.services.append(service)
        self.refresh(service)
        return service

    @staticmethod
    def refresh(service: ThreadFileUploads) -> Any:
        from runtime.daemon.lifetime_lock import LockProof
        if not service._large_recovery_completed and not service._recovery:
            result = service.recover(LockProof(True, False, "synthetic-private-fixture", None))
            assert result.proven and result.pending == 0, result
        for i in range(2000):
            try:
                return service.refresh_usage(restart=i == 0)
            except UploadError as error:
                if error.code != UploadCode.USAGE_UNAVAILABLE:
                    raise
        raise AssertionError("fresh inventory failed to complete")

    def begin(self, data: bytes = b"x", *, service: ThreadFileUploads | None = None,
              operation_id: str | None = None, size: int | None = -1,
              owner: UploadOwner | None = None, name: str = "synthetic.bin") -> str:
        service = service or self.a
        operation_id = operation_id or str(uuid4())
        service.begin(operation_id, owner or self.owner, self.destination, lambda: True,
                      display_name=name, content_type=None, size_bytes=len(data) if size == -1 else size)
        return operation_id

    def chunk(self, operation_id: str, index: int, data: bytes, *, phase: str = "checking",
              service: ThreadFileUploads | None = None, authority: Any = lambda: True) -> Any:
        service = service or self.a
        with service.admit_body(operation_id, self.owner, authority, phase=phase) as body:
            call = service.check_chunk if phase == "checking" else service.store_chunk
            return call(body, index, data)

    def checked(self, operation_id: str, data: bytes, *, service: ThreadFileUploads | None = None) -> Any:
        return (service or self.a).checked(operation_id, self.owner, lambda: True,
                                           byte_count=len(data), sha256=hashlib.sha256(data).hexdigest())

    def ready(self, data: bytes = b"x", *, service: ThreadFileUploads | None = None) -> str:
        service = service or self.a
        operation_id = self.begin(data, service=service)
        for i in range(0, len(data), CHUNK_BYTES):
            self.chunk(operation_id, i // CHUNK_BYTES, data[i:i + CHUNK_BYTES], service=service)
        self.checked(operation_id, data, service=service)
        for i in range(0, len(data), CHUNK_BYTES):
            self.chunk(operation_id, i // CHUNK_BYTES, data[i:i + CHUNK_BYTES], phase="storing", service=service)
        service.finalize(operation_id, self.owner, lambda: True)
        return operation_id

    def status(self, operation_id: str, *, service: ThreadFileUploads | None = None) -> Any:
        return (service or self.a).status(operation_id, self.owner, lambda: True)

    def path(self, operation_id: str, name: str = "part") -> Path:
        return self.a.capacity.org_root / "threads" / ".upload-staging" / operation_id / name

    def close(self) -> None:
        for service in self.services:
            for operation_id, op in list(service._ops.items()):
                try:
                    service.cancel(operation_id, op.owner, lambda: True)
                except UploadError:
                    pass
        self.stack.close()
        gc.collect()


class ServiceChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def error(self, code: UploadCode, call: Any, *args: Any, **kwargs: Any) -> None:
        with self.assertRaises(UploadError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def overlap_before_worker(self, late: Any, first: Any, *, before_body: bool = False) -> Any:
        """Pause one real public call after its early read, before its lock."""
        entered, resume = threading.Event(), threading.Event()
        thread: list[int] = []
        original = self.f.a._worker
        original_row = self.f.a._row
        reads = [0]

        def read_gate(*args: Any, **kwargs: Any) -> Any:
            row = original_row(*args, **kwargs)
            if thread and threading.get_ident() == thread[0]:
                reads[0] += 1
                if reads[0] == 2:
                    entered.set()
                    if not resume.wait(5):
                        raise AssertionError("body phase-read gate not released")
            return row

        @contextmanager
        def gate(*args: Any, **kwargs: Any) -> Any:
            if thread and threading.get_ident() == thread[0]:
                entered.set()
                if not resume.wait(5):
                    raise AssertionError("pre-lock gate not released")
            with original(*args, **kwargs) as row:
                yield row

        def delayed() -> Any:
            thread.append(threading.get_ident())
            try:
                return late()
            except UploadError as error:
                return error.code

        with (patch.object(self.f.a, "_row" if before_body else "_worker", read_gate if before_body else gate),
              concurrent.futures.ThreadPoolExecutor(1) as pool):
            future = pool.submit(delayed)
            try:
                self.assertTrue(entered.wait(5))
                first()
            finally:
                resume.set()
            return future.result(timeout=5)

    def test_overlapping_finalize_replays_ready(self) -> None:
        f = self.f
        for size in (1, CHUNK_BYTES):
            with self.subTest(size=size):
                f.refresh(f.a)
                data = b"x" * size
                op = f.begin(data)
                f.chunk(op, 0, data)
                f.checked(op, data)
                f.chunk(op, 0, data, phase="storing")
                final = lambda: f.a.finalize(op, f.owner, lambda: True)
                first: list[Any] = []
                snapshot: list[Any] = []

                def complete() -> None:
                    first.append(final())
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))

                second = self.overlap_before_worker(final, complete)
                self.assertIsInstance(second, dict)
                self.assertEqual(second["attachment_id"], first[0]["attachment_id"])
                self.assertEqual(second["state"], "ready")
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op, "ready").read_bytes(), data)
                f.a.cancel(op, f.owner, lambda: True)

    def test_overlapping_checked_replays_or_conflicts(self) -> None:
        f = self.f
        for mismatch in (None, "count", "hash"):
            with self.subTest(mismatch=mismatch):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                snapshot: list[Any] = []

                def complete() -> None:
                    f.checked(op, b"x")
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))

                result = self.overlap_before_worker(
                    lambda: f.a.checked(op, f.owner, lambda: True,
                        byte_count=2 if mismatch == "count" else 1,
                        sha256="0" * 64 if mismatch == "hash" else hashlib.sha256(b"x").hexdigest()), complete)
                if mismatch:
                    self.assertEqual(result, UploadCode.CONFLICT)
                else:
                    self.assertIsInstance(result, dict)
                    self.assertEqual(result["state"], "storing")
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op).read_bytes(), b"")
                f.a.cancel(op, f.owner, lambda: True)

    def test_late_body_admission_cannot_enter_new_phase(self) -> None:
        f = self.f
        for phase, target in (("checking", "storing"), ("checking", "finalizing"),
                              ("checking", "ready"), ("storing", "ready")):
            with self.subTest(phase=phase, target=target):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                if phase == "storing":
                    f.checked(op, b"x")
                    f.chunk(op, 0, b"x", phase="storing")
                snapshot: list[Any] = []

                def advance() -> None:
                    if phase == "checking":
                        f.checked(op, b"x")
                    if target in ("finalizing", "ready"):
                        if phase == "checking":
                            f.chunk(op, 0, b"x", phase="storing")
                        if target == "finalizing":
                            # Same durable phase boundary used by the real finalizer;
                            # no descriptor or byte effects are invented here.
                            with f.a._transaction() as conn:
                                f.a._update(conn, f.a._ops[op], {"state": "finalizing"})
                        else:
                            f.a.finalize(op, f.owner, lambda: True)
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))

                def admit() -> Any:
                    with f.a.admit_body(op, f.owner, lambda: True, phase=phase):
                        return "WRONGLY_ADMITTED"

                result = self.overlap_before_worker(admit, advance, before_body=True)
                self.assertEqual(result, UploadCode.INVALID_ORDER)
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op, "ready" if target == "ready" else "part").read_bytes(),
                                 b"" if target == "storing" else b"x")
                f.a.cancel(op, f.owner, lambda: True)

    def test_ready_bookkeeping_faults_preserve_file(self) -> None:
        f = self.f
        for fault in ("close", "directory_close", "retirement_write", "retirement_read"):
            with self.subTest(fault=fault):
                f = Fixture()
                self.addCleanup(f.close)
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                f.chunk(op, 0, b"x", phase="storing")
                local = f.a._ops[op]
                stage = local.staging
                original_update, original_row = f.a._update, f.a._row
                ready = [False]
                target = stage.fd if fault == "close" else stage.dirs[-1]
                close_result = None

                def update(conn: Any, operation: Any, values: Any, *args: Any, **kwargs: Any) -> None:
                    if ready[0] and values == {"writer_id": None}:
                        raise sqlite3.OperationalError("synthetic redundant write failure")
                    original_update(conn, operation, values, *args, **kwargs)
                    if values.get("state") == "ready":
                        ready[0] = True

                def row(operation_id: str) -> Any:
                    if ready[0]:
                        raise sqlite3.OperationalError("synthetic post-Ready read failure")
                    return original_row(operation_id)

                with ExitStack() as resources:
                    if fault in ("close", "directory_close"):
                        close_result = resources.enter_context(close_released_error(f.root, (target,)))
                    with ExitStack() as patches:
                        patches.enter_context(patch.object(f.a, "_update", update))
                        if fault == "retirement_read":
                            patches.enter_context(patch.object(f.a, "_row", row))
                        try:
                            f.a.finalize(op, f.owner, lambda: True)
                        except UploadError as error:
                            self.assertEqual(error.code, UploadCode.HELD)
                    self.assertEqual(f.status(op)["state"], "ready")
                    self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 0)
                    if close_result is not None:
                        attempts, reused = close_result
                        self.assertEqual(reused, [target])
                        self.assertEqual(attempts, {target: 1})
                        # EIO may follow kernel release. Retaining/retrying
                        # that integer can close another daemon worker's fd.
                        self.assertIsNone(local.staging)
                        self.assertIsNone(stage.fd)
                        self.assertEqual(stage.dirs, [])
                    before = (f.a._row(op), f.a.capacity._row(f.a.db._conn, op))
                    f.a.expire_due()
                    stage.close()
                    self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
                    self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                    self.assertEqual(f.refresh(f.a).used_bytes, 1)
                    self.assertEqual(f.a.cancel(op, f.owner, lambda: True)["state"], "cancelled")
                    self.assertFalse(f.path(op, "ready").exists())
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)
                    if close_result is not None:
                        self.assertEqual(attempts, {target: 1})
                        self.assertEqual(os.pread(target, 9, 0), b"unrelated")
                        os.write(target, b"still works")

    def test_late_replay_revalidates_authority_without_mutation(self) -> None:
        f = self.f
        for method in ("checked", "finalize"):
            with self.subTest(method=method):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                if method == "finalize":
                    f.checked(op, b"x")
                    f.chunk(op, 0, b"x", phase="storing")
                live = [True]
                snapshot: list[Any] = []

                def call(authority: Any) -> Any:
                    if method == "checked":
                        return f.a.checked(op, f.owner, authority, byte_count=1,
                                           sha256=hashlib.sha256(b"x").hexdigest())
                    return f.a.finalize(op, f.owner, authority)

                def complete() -> None:
                    call(lambda: True)
                    live[0] = False
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))

                self.assertEqual(self.overlap_before_worker(lambda: call(lambda: live[0]), complete),
                                 UploadCode.PROOF_INVALID)
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op, "ready" if method == "finalize" else "part").read_bytes(),
                                 b"x" if method == "finalize" else b"")
                f.a.cancel(op, f.owner, lambda: True)

    def test_ready_close_error_does_not_starve_expiry(self) -> None:
        f = self.f
        for kind in ("file", "directory"):
            with self.subTest(kind=kind):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                f.chunk(op, 0, b"x", phase="storing")
                stage = f.a._ops[op].staging
                target = stage.fd if kind == "file" else stage.dirs[-1]
                with close_released_error(f.root, (target,)) as (attempts, reused):
                    f.a.finalize(op, f.owner, lambda: True)
                    self.assertEqual(f.status(op)["state"], "ready")
                    self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["materialized_bytes"], 1)
                    # A later normal expiry reopens custody; there is no
                    # descriptor retry and no false unclosed-inode hold.
                    f.now += 86400
                    f.a.expire_due()
                    stage.close()
                    self.assertEqual(reused, [target])
                    self.assertEqual(attempts, {target: 1})
                    self.assertEqual(os.pread(target, 9, 0), b"unrelated")
                    self.assertEqual(f.status(op)["state"], "expired")
                    self.assertFalse(f.path(op, "ready").exists())
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)
                    f.a.cancel(op, f.owner, lambda: True)
                    self.assertEqual(os.pread(target, 9, 0), b"unrelated")

    def test_cleanup_close_error_holds_without_reclosing(self) -> None:
        f = self.f
        for kind in ("file", "directory"):
            with self.subTest(kind=kind):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                f.chunk(op, 0, b"x", phase="storing")
                stage = f.a._ops[op].staging
                target = stage.fd if kind == "file" else stage.dirs[-1]
                with close_released_error(f.root, (target,)) as (attempts, reused):
                    result = f.a.cancel(op, f.owner, lambda: True)
                    self.assertEqual(result["state"], "held")
                    self.assertFalse(f.path(op).exists())
                    row, usage = f.a._row(op), f.a.capacity._row(f.a.db._conn, op)
                    self.assertEqual(usage["released"], 0)
                    self.assertEqual(usage["materialized_bytes"], 1)
                    self.assertGreaterEqual(usage["held_bytes"], 1)
                    self.assertIsNone(f.a._ops[op].staging)
                    f.a.expire_due()
                    f.a.cancel(op, f.owner, lambda: True)
                    stage.close()
                    self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), (row, usage))
                    self.assertEqual(reused, [target])
                    self.assertEqual(attempts, {target: 1})
                    self.assertEqual(os.pread(target, 9, 0), b"unrelated")
                    self.assertIsNone(stage.fd)
                    self.assertEqual(stage.dirs, [])

    def test_hold_close_error_retries_settlement_only(self) -> None:
        f = self.f
        op = f.begin()
        f.chunk(op, 0, b"x")
        f.checked(op, b"x")
        f.chunk(op, 0, b"x", phase="storing")
        local = f.a._ops[op]
        stage = local.staging
        target = stage.fd
        other_link = f.path(op).with_name("other-link")
        os.link(f.path(op), other_link)
        original_update = f.a._update
        failed = [False]

        def update(conn: Any, operation: Any, values: Any, *args: Any, **kwargs: Any) -> None:
            if values.get("state") == "held" and not failed[0]:
                failed[0] = True
                raise sqlite3.OperationalError("synthetic hold settlement failure")
            original_update(conn, operation, values, *args, **kwargs)

        with close_released_error(f.root, (target,)) as (attempts, reused):
            with patch.object(f.a, "_update", update):
                self.assertEqual(f.a.cancel(op, f.owner, lambda: True)["state"], "cancelling")
            self.assertTrue(local.retirement_pending)
            f.a.expire_due()
            self.assertEqual(f.status(op)["state"], "held")
            self.assertFalse(local.retirement_pending)
            self.assertIsNone(local.staging)
            usage = f.a.capacity._row(f.a.db._conn, op)
            self.assertEqual(usage["released"], 0)
            self.assertEqual(usage["materialized_bytes"], 1)
            self.assertGreaterEqual(usage["held_bytes"], 1)
            before = (f.a._row(op), usage)
            f.a.expire_due()
            f.a.cancel(op, f.owner, lambda: True)
            stage.close()
            self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
            self.assertEqual(f.path(op).read_bytes(), b"x")
            self.assertEqual(other_link.read_bytes(), b"x")
            self.assertEqual(reused, [target])
            self.assertEqual(attempts, {target: 1})
            self.assertEqual(os.pread(target, 9, 0), b"unrelated")

    def test_staging_close_reports_first_error_after_all_descriptors(self) -> None:
        f = self.f
        op = f.begin()
        f.chunk(op, 0, b"x")
        f.checked(op, b"x")
        stage = f.a._ops[op].staging
        targets = (stage.fd, *reversed(stage.dirs))
        with close_released_error(f.root, targets) as (attempts, reused):
            with self.assertRaises(OSError) as caught:
                stage.close()
            self.assertEqual(str(caught.exception), str(OSError(errno.EIO, f"synthetic released close {targets[0]}")))
            self.assertEqual(attempts, dict.fromkeys(targets, 1))
            self.assertEqual(reused, list(targets))
            stage.close()
            self.assertIsNone(stage.fd)
            self.assertEqual(stage.dirs, [])
            self.assertEqual(attempts, dict.fromkeys(targets, 1))
            for fd in targets:
                self.assertEqual(os.pread(fd, 9, 0), b"unrelated")
            self.assertEqual(f.path(op).read_bytes(), b"")
            self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 0)

    def test_staging_directories_close_all_after_error(self) -> None:
        f = self.f
        op = f.begin()
        f.chunk(op, 0, b"x")
        f.checked(op, b"x")
        stage = f.a._ops[op].staging
        with ExitStack() as stack:
            dirs = stack.enter_context(stage.directories())
            targets = tuple(reversed(dirs))
            with close_released_error(f.root, targets) as (attempts, reused):
                with self.assertRaises(OSError) as caught:
                    stack.close()
                self.assertEqual(str(caught.exception), str(OSError(errno.EIO, f"synthetic released close {targets[0]}")))
                self.assertEqual(attempts, dict.fromkeys(targets, 1))
                self.assertEqual(reused, list(targets))
                before = (f.a._row(op), f.a.capacity._row(f.a.db._conn, op))
                f.a.expire_due()
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
                f.a.cancel(op, f.owner, lambda: True)
                stage.close()
                for fd in targets:
                    self.assertEqual(os.pread(fd, 9, 0), b"unrelated")

    def test_ready_fence_close_error_preserves_commit(self) -> None:
        f = self.f
        op = f.begin()
        f.chunk(op, 0, b"x")
        f.checked(op, b"x")
        f.chunk(op, 0, b"x", phase="storing")
        original_open, original_close = os.open, os.close
        fence_fds: set[int] = set()
        fired: list[int] = []
        sentinels: list[int] = []
        snapshot: list[Any] = []

        def opened(path: Any, *args: Any, **kwargs: Any) -> int:
            fd = original_open(path, *args, **kwargs)
            if path == f.a.capacity._fence_path:
                fence_fds.add(fd)
            return fd

        def close(fd: int) -> None:
            if fd in fence_fds:
                fence_fds.remove(fd)
                if not fired and f.a._row(op)["state"] == "ready":
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))
                    original_close(fd)
                    fired.append(fd)
                    while True:
                        other = original_open(f.root / f"fence-unrelated-{len(sentinels)}", os.O_CREAT | os.O_RDWR, 0o600)
                        sentinels.append(other)
                        self.assertLessEqual(other, fd)
                        if other == fd:
                            break
                    os.write(fd, b"unrelated")
                    raise OSError(errno.EIO, "synthetic released fence close")
            original_close(fd)

        try:
            with patch.object(service_module.os, "open", opened), patch.object(service_module.os, "close", close):
                try:
                    result = f.a.finalize(op, f.owner, lambda: True)
                except UploadError as error:
                    self.fail(f"lock close turned committed Ready into failure: {error.code}")
                self.assertEqual(result["state"], "ready")
                self.assertEqual(len(fired), 1)
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                self.assertEqual(f.refresh(f.a).used_bytes, 1)
                f.a.expire_due()
                self.assertEqual(os.pread(fired[0], 9, 0), b"unrelated")
                self.assertEqual(f.a.cancel(op, f.owner, lambda: True)["state"], "cancelled")
                self.assertFalse(f.path(op, "ready").exists())
                self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)
                self.assertEqual(os.pread(fired[0], 9, 0), b"unrelated")
        finally:
            for fd in sentinels:
                try:
                    original_close(fd)
                except OSError:
                    pass

    def test_body_keyword_call_serializes_guard(self) -> None:
        f = self.f
        op = f.begin()
        f.chunk(op, 0, b"x")
        f.checked(op, b"x")
        entered, resume = threading.Event(), threading.Event()
        original = os.write

        def write(*args: Any) -> int:
            entered.set()
            if not resume.wait(5):
                raise AssertionError("keyword worker not released")
            return original(*args)

        with f.a.admit_body(op, f.owner, lambda: True, phase="storing") as body:
            with patch.object(service_module.os, "write", write), concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(f.a.store_chunk, body=body, index=0, data=b"x")
                try:
                    self.assertTrue(entered.wait(5))
                    before = (f.a._row(op), f.a.capacity._row(f.a.db._conn, op))
                    self.error(UploadCode.BUSY, f.a.store_chunk, body, 0, b"x")
                    self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
                finally:
                    resume.set()
                self.assertEqual(future.result(timeout=5)["state"], "storing")
        self.assertEqual(f.path(op).read_bytes(), b"x")
        self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["materialized_bytes"], 1)

    def test_held_supersedes_pending_cleanup(self) -> None:
        f = self.f
        for trigger in ("cancel", "tick"):
            with self.subTest(trigger=trigger):
                f.refresh(f.a)
                op = f.ready()
                local = f.a._ops[op]
                original = f.a._cleanup
                snapshot: list[Any] = []

                def held_before_cleanup(operation: Any, **kwargs: Any) -> None:
                    # This caller has acquired the operation lock after its
                    # cancelling COMMIT; another drainer already settled held.
                    f.a._hold(operation)
                    snapshot.append((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)))
                    original(operation, **kwargs)

                with patch.object(f.a, "_cleanup", held_before_cleanup):
                    if trigger == "cancel":
                        f.a.cancel(op, f.owner, lambda: True)
                    else:
                        f.now += 86400
                        f.a.expire_due()
                self.assertEqual(f.status(op)["state"], "held")
                self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), snapshot[0])
                self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                self.assertIn(f.a._key(op), service_module._SLOTS.live)
                self.assertFalse(local.lock.locked())

    def test_stale_body_cannot_fail_live_worker(self) -> None:
        f = self.f
        for phase in ("checking", "storing"):
            with self.subTest(phase=phase):
                f.refresh(f.a)
                op = f.begin()
                if phase == "storing":
                    f.chunk(op, 0, b"x")
                    f.checked(op, b"x")
                with f.a.admit_body(op, f.owner, lambda: True, phase=phase) as stale:
                    pass
                entered, resume = threading.Event(), threading.Event()
                seam = f.a._ops[op].check if phase == "checking" else service_module.os
                name = "add" if phase == "checking" else "write"
                original = getattr(seam, name)

                def paused(*args: Any) -> Any:
                    entered.set()
                    if not resume.wait(5):
                        raise AssertionError("live body gate not released")
                    return original(*args)

                call = f.a.check_chunk if phase == "checking" else f.a.store_chunk
                with patch.object(seam, name, paused), concurrent.futures.ThreadPoolExecutor(1) as pool:
                    future = pool.submit(f.chunk, op, 0, b"x", phase=phase)
                    try:
                        self.assertTrue(entered.wait(5))
                        local = f.a._ops[op]
                        snapshot = (f.a._row(op), f.a.capacity._row(f.a.db._conn, op), local.body_received_at)
                        # Pass-1 also has a pending physical-equivalent scan
                        # effect; use the actual flag only for pass-2's write.
                        self.error(UploadCode.INVALID_ORDER, call, stale, 0, b"x")
                        self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op), local.body_received_at), snapshot)
                    finally:
                        resume.set()
                    self.assertEqual(future.result(timeout=5)["state"], phase)
                self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 0)
                if phase == "storing":
                    self.assertEqual(f.path(op).read_bytes(), b"x")
                f.a.cancel(op, f.owner, lambda: True)

    def test_cancel_unverified_read_error_changes_nothing(self) -> None:
        f = self.f
        op = f.ready()
        local = f.a._ops[op]
        before = (f.a._row(op), f.a.capacity._row(f.a.db._conn, op))
        wrong = f.owner.model_copy(update={"actor_id": "other-synthetic-agent"})
        with patch.object(f.a, "_row", side_effect=sqlite3.OperationalError("synthetic first read")):
            self.error(UploadCode.HELD, f.a.cancel, op, wrong, lambda: True)
        self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
        checks = [0]

        def authority() -> bool:
            checks[0] += 1
            if checks[0] == 2:
                raise sqlite3.OperationalError("synthetic authority lookup unavailable")
            return True

        self.error(UploadCode.HELD, f.a.cancel, op, f.owner, authority)
        self.assertEqual(checks[0], 2)
        self.assertEqual((f.a._row(op), f.a.capacity._row(f.a.db._conn, op)), before)
        self.assertFalse(local.uncertain)
        self.assertFalse(local.cancel.is_set())
        self.assertEqual(f.path(op, "ready").read_bytes(), b"x")

    def test_begin_publication_cannot_replay_missing_row(self) -> None:
        f = self.f
        op = str(uuid4())
        entered, resume, duplicate_read = threading.Event(), threading.Event(), threading.Event()
        creator_thread: list[int] = []
        real_operation, real_row = service_module._Operation, f.a._row

        class FirstAcquireGate:
            def __init__(self) -> None:
                self.lock = threading.Lock()

            def acquire(self, blocking: bool = True) -> bool:
                if threading.get_ident() == creator_thread[0]:
                    entered.set()
                    if not resume.wait(5):
                        raise AssertionError("begin gate not released")
                return self.lock.acquire(blocking=blocking)

            def release(self) -> None:
                self.lock.release()

        def operation(*args: Any, **kwargs: Any) -> Any:
            value = real_operation(*args, **kwargs)
            value.lock = FirstAcquireGate()
            return value

        def row(operation_id: str) -> Any:
            try:
                return real_row(operation_id)
            finally:
                if creator_thread and threading.get_ident() != creator_thread[0]:
                    duplicate_read.set()

        def begin(creator: bool = False) -> Any:
            if creator:
                creator_thread.append(threading.get_ident())
            try:
                return f.begin(operation_id=op)
            except UploadError as error:
                return error.code

        with (patch.object(service_module, "_Operation", operation), patch.object(f.a, "_row", row),
              concurrent.futures.ThreadPoolExecutor(2) as pool):
            first = pool.submit(begin, True)
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(begin)
                self.assertTrue(duplicate_read.wait(5))
                if op in f.a._ops:  # Broken publication permits the duplicate to finish first.
                    result = second.result(timeout=5)
                    resume.set()
                else:
                    resume.set()
                    result = second.result(timeout=5)
                self.assertIn(result, (op, UploadCode.BUSY))
            finally:
                resume.set()
            self.assertEqual(first.result(timeout=5), op)
        self.assertEqual(f.status(op)["state"], "checking")
        self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["reserved_bytes"], 1)
        self.assertFalse(f.path(op).exists())

    def census(self) -> tuple[Any, ...]:
        f = self.f
        files = sorted(str(p.relative_to(f.a.capacity.org_root)) for p in
                       (f.a.capacity.org_root / "threads").rglob("*"))
        conn = f.a.db._conn
        return (files, list(conn.execute("SELECT metadata_json,manifest,sha256,attachment_id,device,inode,store_bytes "
                                         "FROM thread_file_operations_v1")),
                list(conn.execute("SELECT * FROM thread_scoped_attachments")),
                list(conn.execute("SELECT * FROM thread_message_attachments")))

    def health(self, operation_id: str) -> None:
        """Fresh inventory, status and another Begin after EVERY normal step."""
        f = self.f
        usage = f.refresh(f.a)
        files = [p for p in (f.a.capacity.org_root / "threads").rglob("*") if p.is_file()]
        real = sum(p.stat().st_size for p in files)
        self.assertEqual(usage.used_bytes, real)
        row = f.a._row(operation_id)
        s = f.status(operation_id)
        self.assertEqual(s["state"], row["state"])
        self.assertEqual(s["capacity"]["used_bytes"], real)
        outstanding = f.a.db._conn.execute("SELECT coalesce(sum(reserved_bytes),0) FROM thread_file_usage_v1 "
                                          "WHERE kind='reservation' AND released=0").fetchone()[0]
        self.assertEqual(s["capacity"]["reserved_bytes"], outstanding)
        other = f.begin(b"")
        self.assertEqual(f.a.cancel(other, f.owner, lambda: True)["state"], "cancelled")

    def test_lifecycle_inventory_and_replays(self) -> None:
        f = self.f
        data = b"a" * CHUNK_BYTES + b"tail"
        operation_id = f.begin(data)
        self.health(operation_id)
        for index, block in enumerate((data[:CHUNK_BYTES], b"tail")):
            before = self.census()
            first = f.chunk(operation_id, index, block)
            replay = f.chunk(operation_id, index, block)
            self.assertEqual(first, replay)
            # Only content-free counters have changed on disk.
            self.assertEqual(self.census()[0:4], before)
            self.health(operation_id)
        with patch.object(f.a.capacity, "check_write", side_effect=UploadError(UploadCode.USAGE_UNAVAILABLE)):
            self.error(UploadCode.USAGE_UNAVAILABLE, f.checked, operation_id, data)
        self.assertEqual(f.status(operation_id)["state"], "checking")
        self.assertIsNone(f.a._row(operation_id)["manifest"])
        self.assertFalse(f.path(operation_id).exists())
        f.checked(operation_id, data)
        self.assertEqual(f.path(operation_id).stat().st_mode & 0o777, 0o600)
        self.assertEqual(f.path(operation_id).parent.stat().st_mode & 0o777, 0o700)
        self.health(operation_id)  # checked includes durable create + zero receipt
        for index, block in enumerate((data[:CHUNK_BYTES], b"tail")):
            f.chunk(operation_id, index, block, phase="storing")
            self.assertEqual(f.chunk(operation_id, index, block, phase="storing")["store_bytes"],
                             min(len(data), (index + 1) * CHUNK_BYTES))
            self.health(operation_id)
        s = f.a.finalize(operation_id, f.owner, lambda: True)
        self.assertEqual(s["state"], "ready")
        info = f.path(operation_id, "ready").stat()
        self.assertEqual(hashlib.sha256(f.path(operation_id, "ready").read_bytes()).hexdigest(), s["sha256"])
        self.assertEqual(f.a.finalize(operation_id, f.owner, lambda: True), s)
        self.assertEqual(f.checked(operation_id, data), s)
        self.assertEqual(info, f.path(operation_id, "ready").stat())
        self.health(operation_id)
        self.assertEqual(f.a.db._conn.execute("SELECT count(*) FROM thread_scoped_attachments").fetchone()[0], 0)
        self.assertEqual(f.a.cancel(operation_id, f.owner, lambda: True)["state"], "cancelled")
        self.assertEqual(f.a.cancel(operation_id, f.owner, lambda: True)["state"], "cancelled")
        self.health(operation_id)
        abandoned = f.begin()
        f.now += 120
        self.assertEqual(f.a.expire_due(), 1)
        self.assertEqual(f.status(abandoned)["state"], "expired")
        self.health(abandoned)

    def test_finalize_refusal_keeps_stored_file_retryable(self) -> None:
        f = self.f
        for cause in ("incomplete", "cancelled_other", "floor"):
            with self.subTest(cause=cause):
                f.refresh(f.a)
                other = f.ready()
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                f.chunk(op, 0, b"x", phase="storing")
                f.refresh(f.a)
                if cause == "incomplete":
                    self.error(UploadCode.USAGE_UNAVAILABLE, f.a.refresh_usage, restart=True, batch_entries=1)
                elif cause == "cancelled_other":
                    f.a.cancel(other, f.owner, lambda: True)
                with ExitStack() as stack:
                    if cause == "floor":
                        stack.enter_context(patch.object(f.a.capacity, "check_write",
                            side_effect=UploadError(UploadCode.DISK_UNAVAILABLE)))
                    self.error(UploadCode.DISK_UNAVAILABLE if cause == "floor" else UploadCode.USAGE_UNAVAILABLE,
                               f.a.finalize, op, f.owner, lambda: True)
                self.assertEqual(f.status(op)["state"], "storing")
                self.assertEqual(f.path(op).read_bytes(), b"x")
                f.refresh(f.a)
                self.assertEqual(f.a.finalize(op, f.owner, lambda: True)["state"], "ready")
                self.assertEqual(f.path(op, "ready").read_bytes(), b"x")
                f.a.cancel(op, f.owner, lambda: True)
                f.a.cancel(other, f.owner, lambda: True)

    def test_persistent_retirement_failure_releases_body_and_tick_settles(self) -> None:
        f = self.f
        for failure in ("commit", "update"):
            for settler in ("tick", "cancel"):
                with self.subTest(failure=failure, settler=settler):
                    f.refresh(f.a)
                    op = f.begin()
                    f.chunk(op, 0, b"x")
                    f.checked(op, b"x")
                    original = f.a.db._conn

                    class PersistentFault:
                        armed = False
                        attempts = 0

                        def __getattr__(self, name: str) -> Any:
                            return getattr(original, name)

                        def refuse(self) -> None:
                            self.attempts += 1
                            # Bound the pre-fix spin, without pretending storage
                            # recovered on the fixed worker's return.
                            if self.attempts == 20:
                                self.armed = False
                            if self.armed:
                                raise sqlite3.OperationalError("synthetic persistent storage failure")

                        def commit(self) -> None:
                            if self.armed and failure == "commit":
                                self.refuse()
                            original.commit()

                        def execute(self, sql: str, *args: Any) -> Any:
                            if self.armed and failure == "update" and sql.startswith("UPDATE"):
                                self.refuse()
                            return original.execute(sql, *args)

                    proxy = PersistentFault()
                    f.a.db._conn = proxy
                    try:
                        with f.a.admit_body(op, f.owner, lambda: True, phase="storing") as body:
                            proxy.armed = True
                            self.error(UploadCode.HELD, f.a.store_chunk, body, 0, b"x")
                        self.assertTrue(proxy.armed, "worker spun until the test restored storage")
                        self.assertLessEqual(proxy.attempts, 6)
                    finally:
                        f.a.db._conn = original
                    key = f.a._key(op)
                    self.assertNotIn(key, service_module._SLOTS.bodies)
                    self.assertIn(key, service_module._SLOTS.live)
                    self.assertTrue(f.path(op).exists())
                    self.assertEqual(f.a.capacity._row(original, op)["released"], 0)
                    self.assertTrue(f.a._ops[op].lock.acquire(blocking=False))
                    f.a._ops[op].lock.release()
                    # No timeout advance: pick up unresolved retirement now.
                    if settler == "tick":
                        self.assertEqual(f.a.expire_due(), 1)
                    else:
                        f.a.cancel(op, f.owner, lambda: True)
                    self.assertEqual(f.status(op)["state"], "held")
                    self.assertIn(key, service_module._SLOTS.live)
                    self.assertEqual(f.path(op).read_bytes(), b"x")

    def test_chunk_deadline_uses_arrival_before_scan_or_write(self) -> None:
        from runtime.infrastructure.thread_file_operations import WholeFileCheck
        f = self.f
        for phase in ("checking", "storing"):
            for slow in (10, 130):
                with self.subTest(phase=phase, slow=slow):
                    f.refresh(f.a)
                    op = f.begin()
                    if phase == "storing":
                        f.chunk(op, 0, b"x")
                        f.checked(op, b"x")
                    arrived = f.now + 110
                    f.now = arrived
                    original = WholeFileCheck.add if phase == "checking" else os.write

                    def process(*args: Any) -> Any:
                        result = original(*args)
                        f.now += slow
                        self.assertEqual(f.a.expire_due(), 0, "tick expired an in-time active chunk")
                        return result

                    target = patch.object(WholeFileCheck, "add", process) if phase == "checking" else patch.object(os, "write", process)
                    with target:
                        s = f.chunk(op, 0, b"x", phase=phase)
                    self.assertIsNotNone(s, "timely chunk was expired by server processing")
                    self.assertEqual(s["check_bytes" if phase == "checking" else "store_bytes"], 1)
                    self.assertEqual(f.a._row(op)["last_byte_at"], arrived)
                    self.assertEqual(s["state"], phase)
                    f.now = max(f.now, arrived + 120)
                    self.assertEqual(f.a.expire_due(), 1)
                    self.assertEqual(f.status(op)["state"], "expired")

    def test_cancel_before_worker_yield_returns_closed_error(self) -> None:
        f = self.f
        for phase in ("checking", "storing", "checked", "finalize"):
            with self.subTest(phase=phase):
                f.refresh(f.a)
                op = f.begin()
                if phase != "checking":
                    f.chunk(op, 0, b"x")
                if phase in ("storing", "finalize"):
                    f.checked(op, b"x")
                if phase == "finalize":
                    f.chunk(op, 0, b"x", phase="storing")
                checkpoint = f.a._checkpoint
                once = [True]

                def cancel_after_checkpoint(*args: Any, **kwargs: Any) -> None:
                    checkpoint(*args, **kwargs)
                    if once[0]:
                        once[0] = False
                        f.a.cancel(op, f.owner, lambda: True)

                def call() -> Any:
                    if phase == "checked":
                        return f.checked(op, b"x")
                    if phase == "finalize":
                        return f.a.finalize(op, f.owner, lambda: True)
                    with f.a.admit_body(op, f.owner, lambda: True, phase=phase):
                        self.fail("cancelled admission yielded")

                with patch.object(f.a, "_checkpoint", cancel_after_checkpoint):
                    self.error(UploadCode.EXPIRED, call)
                self.assertEqual(f.status(op)["state"], "cancelled")
                self.assertNotIn(f.a._key(op), service_module._SLOTS.bodies)

    def test_post_write_refusal_never_rewrites_chunk(self) -> None:
        f = self.f
        cases = (("materialize", UploadCode.PROOF_INVALID), ("materialize", UploadCode.CONFLICT),
                 ("materialize", UploadCode.USAGE_UNAVAILABLE), ("update", UploadCode.CONFLICT),
                 ("authority", UploadCode.PROOF_INVALID))
        for where, code in cases:
            with self.subTest(where=where, code=code):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                live = [True]
                update, write = f.a._update, os.write

                def refuse_update(conn: Any, operation: Any, values: Any, *args: Any, **kwargs: Any) -> None:
                    if "store_bytes" in values:
                        raise UploadError(code)
                    update(conn, operation, values, *args, **kwargs)

                def revoke_after_write(*args: Any) -> int:
                    written = write(*args)
                    live[0] = False
                    return written

                with ExitStack() as patches:
                    if where == "materialize":
                        patches.enter_context(patch.object(f.a, "_materialize", side_effect=UploadError(code)))
                    elif where == "update":
                        patches.enter_context(patch.object(f.a, "_update", refuse_update))
                    else:
                        patches.enter_context(patch.object(os, "write", revoke_after_write))
                    self.error(code, f.chunk, op, 0, b"x", phase="storing", authority=lambda: live[0])
                self.assertEqual(f.status(op)["state"], "failed")
                self.assertFalse(f.path(op).exists())
                with patch.object(os, "write", side_effect=AssertionError("replayed physical write")):
                    self.error(UploadCode.INVALID_ORDER, f.chunk, op, 0, b"x", phase="storing")
                self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)

    def test_post_phase_refusals_settle_instead_of_stranding(self) -> None:
        f = self.f
        cases = ("create", "inode_receipt", "hash_authority", "rename_authority", "ready_receipt", "private_root")
        for case in cases:
            with self.subTest(case=case):
                for previous in list(f.a._ops):
                    f.a.cancel(previous, f.owner, lambda: True)
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                if case not in ("create", "inode_receipt"):
                    f.checked(op, b"x")
                    f.chunk(op, 0, b"x", phase="storing")
                code = UploadCode.PROOF_INVALID if "authority" in case else UploadCode.DISK_UNAVAILABLE
                with ExitStack() as stack:
                    if case == "create":
                        stack.enter_context(patch.object(StagingFile, "create", side_effect=UploadError(code)))
                    elif case in ("inode_receipt", "ready_receipt"):
                        stack.enter_context(patch.object(f.a, "_materialize", side_effect=UploadError(code)))
                    elif case in ("hash_authority", "rename_authority"):
                        method = "digest" if case == "hash_authority" else "rename"
                        original = getattr(StagingFile, method)

                        def revoked(stage: Any, checkpoint: Any) -> Any:
                            def refuse() -> None:
                                raise UploadError(code)
                            return original(stage, refuse)

                        stack.enter_context(patch.object(StagingFile, method, revoked))
                    else:
                        stack.enter_context(patch.object(StagingFile, "sync", side_effect=UploadError(code)))
                    call = (lambda: f.checked(op, b"x")) if case in ("create", "inode_receipt") else (lambda: f.a.finalize(op, f.owner, lambda: True))
                    self.error(code, call)
                s = f.status(op)
                self.assertIn(s["state"], ("failed", "held"))
                row = f.a._row(op)
                if case == "inode_receipt":
                    # A3a must keep the failed outcome through held custody:
                    # this created inode never acquired a durable receipt.
                    self.assertEqual(s["state"], "held")
                    self.assertEqual(row["writer_id"], "cleanup:failed")
                    self.assertEqual(row["error_code"], str(code))
                    self.assertIsNone(row["inode"])
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 0)
                else:
                    self.assertIsNone(row["writer_id"])
                self.assertEqual(s["state"] == "held", f.path(op).exists() or f.path(op, "ready").exists())
                if s["state"] == "held":
                    self.assertIn(f.a._key(op), service_module._SLOTS.live)
                else:
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)

    def test_retirement_read_error_is_closed_and_preserves_original(self) -> None:
        f = self.f
        for original_error in (None, UploadCode.SOURCE_CHANGED):
            with self.subTest(original_error=original_error):
                f.refresh(f.a)
                op = f.begin()
                f.chunk(op, 0, b"x")
                f.checked(op, b"x")
                with ExitStack() as patches:
                    with self.assertRaises(UploadError) as caught:
                        with f.a.admit_body(op, f.owner, lambda: True, phase="storing"):
                            patches.enter_context(patch.object(f.a, "_row",
                                side_effect=sqlite3.OperationalError("synthetic read failure")))
                            patches.enter_context(patch.object(f.a, "_update",
                                side_effect=sqlite3.OperationalError("synthetic retirement write failure")))
                            if original_error is not None:
                                raise UploadError(original_error)
                    self.assertEqual(caught.exception.code, original_error or UploadCode.HELD)
                self.assertNotIn(f.a._key(op), service_module._SLOTS.bodies)
                self.assertIn(f.a._key(op), service_module._SLOTS.live)
                self.assertEqual(f.a.expire_due(), 1)
                self.assertEqual(f.status(op)["state"], "held")

    def test_retirement_read_failure_after_terminal_commit_preserves_receipt(self) -> None:
        f = self.f
        op = f.begin()
        original = f.a._read
        once = [True]

        def fail_after_terminal(conn: Any, operation_id: str) -> Any:
            row = original(conn, operation_id)
            if operation_id == op and row["state"] == "cancelled" and once[0]:
                once[0] = False
                raise sqlite3.OperationalError("synthetic read failure after terminal COMMIT")
            return row

        with ExitStack() as patches:
            with self.assertRaises(UploadError) as caught:
                with f.a.admit_body(op, f.owner, lambda: True, phase="checking"):
                    f.a.cancel(op, f.owner, lambda: True)
                    patches.enter_context(patch.object(f.a, "_read", fail_after_terminal))
            self.assertEqual(caught.exception.code, UploadCode.HELD)
        self.assertFalse(once[0], "terminal-commit read failure was not reached")
        self.assertEqual(f.status(op)["state"], "cancelled")
        self.assertEqual(f.a.capacity._row(f.a.db._conn, op)["released"], 1)
        self.assertNotIn(f.a._key(op), service_module._SLOTS.live)
        self.assertFalse(f.a._ops[op].retirement_pending)
        self.assertEqual(f.a.expire_due(), 0)

    def test_begin_unknown_commit_and_read_failure_stays_counted(self) -> None:
        f = self.f
        for committed in (False, True):
            with self.subTest(committed=committed):
                f.refresh(f.a)
                op = str(uuid4())
                original = f.a.db._conn

                class UnknownCommit:
                    unreadable = False

                    def __getattr__(self, name: str) -> Any:
                        return getattr(original, name)

                    def execute(self, sql: str, *args: Any) -> Any:
                        if self.unreadable:
                            raise sqlite3.OperationalError("synthetic storage unavailable")
                        return original.execute(sql, *args)

                    def commit(self) -> None:
                        if committed:
                            original.commit()
                        self.unreadable = True
                        raise sqlite3.OperationalError("synthetic unknown commit outcome")

                f.a.db._conn = UnknownCommit()
                try:
                    self.error(UploadCode.USAGE_UNAVAILABLE, f.begin, operation_id=op)
                finally:
                    f.a.db._conn = original
                self.assertIn(f.a._key(op), service_module._SLOTS.live)
                self.assertFalse(f.path(op).exists())
                self.assertEqual(f.a.expire_due(), 1)
                if committed:
                    self.assertEqual(f.status(op)["state"], "held")
                    self.assertEqual(f.a.capacity._row(original, op)["released"], 0)
                else:
                    self.assertNotIn(f.a._key(op), service_module._SLOTS.live)
                    self.error(UploadCode.NOT_FOUND, f.status, op)
                    self.assertIsNone(original.execute("SELECT usage_id FROM thread_file_usage_v1 WHERE usage_id=?", (op,)).fetchone())

    def test_order_and_changed_source(self) -> None:
        f = self.f
        operation_id = f.begin()
        self.error(UploadCode.INVALID_ORDER, f.chunk, operation_id, 1, b"x")
        f.chunk(operation_id, 0, b"x")
        self.error(UploadCode.CONFLICT, f.a.begin, operation_id, f.owner, f.destination, lambda: True,
                   display_name="changed.bin", content_type=None, size_bytes=1)
        self.error(UploadCode.CHUNK_CONFLICT, f.chunk, operation_id, 0, b"y")
        self.assertEqual(f.status(operation_id)["state"], "failed")
        operation_id = f.begin()
        f.chunk(operation_id, 0, b"x")
        f.checked(operation_id, b"x")
        self.error(UploadCode.SOURCE_CHANGED, f.chunk, operation_id, 0, b"y", phase="storing")
        self.assertEqual(f.status(operation_id)["state"], "failed")
        self.assertFalse(f.path(operation_id).exists())

    def test_secret_refusal_has_no_content_on_disk(self) -> None:
        f = self.f
        store = _STORES[f.a.capacity.org_root.resolve()]
        for value in (b"z", "跨界\nsynthetic-value".encode(), b"v" * 65_536):
            store.mutate("create", "SYNTHETIC", value.decode(), str(uuid4()))
            for boundary in (BLOCK_BYTES, CHUNK_BYTES):
                for split in sorted({1, max(1, len(value) - 1)}):
                    data = b"x" * (boundary - split) + value + b"tail"
                    operation_id = f.begin(data)
                    before = self.census()
                    with self.assertRaises(SecretError):
                        for offset in range(0, len(data), CHUNK_BYTES):
                            f.chunk(operation_id, offset // CHUNK_BYTES, data[offset:offset + CHUNK_BYTES])
                    after = self.census()
                    self.assertEqual(after, before)
                    def serial(census: Any) -> Any:
                        return [census[0], *[[list(row) for row in table] for table in census[1:]]]
                    print("SECRET_CENSUS " + json.dumps(dict(boundary=boundary, split=split,
                          value_bytes=len(value), before=serial(before), after=serial(after))), flush=True)
                    self.assertEqual(f.status(operation_id)["state"], "failed")
                    f.refresh(f.a)
            store.mutate("delete", "SYNTHETIC", None, str(uuid4()))
        before = self.census()
        store.mutate("create", "SYNTHETIC", "synthetic-name", str(uuid4()))
        with self.assertRaises(SecretError):
            f.begin(name="synthetic-name.bin")
        self.assertEqual(self.census(), before)

    def test_snapshot_changes_and_key_availability(self) -> None:
        f = self.f
        root = f.a.capacity.org_root.resolve()
        store = _STORES[root]
        for phase in ("checking", "storing", "finalizing"):
            for action in ("create", "replace", "delete"):
                store.mutate("create", "OLD", "old-synthetic-value", str(uuid4()))
                data = b"new-synthetic-value"
                operation_id = f.begin(data)
                if phase != "checking":
                    f.chunk(operation_id, 0, data)
                    f.checked(operation_id, data)
                if phase == "finalizing":
                    f.chunk(operation_id, 0, data, phase="storing")

                def change() -> None:
                    if action == "create":
                        store.mutate("create", "NEW", data.decode(), str(uuid4()))
                    elif action == "replace":
                        store.mutate("replace", "OLD", data.decode(), str(uuid4()))
                    else:
                        store.mutate("delete", "OLD", None, str(uuid4()))

                if phase == "finalizing":
                    original = StagingFile.digest

                    def during(stage: StagingFile, checkpoint: Any) -> Any:
                        change()
                        return original(stage, checkpoint)

                    with patch.object(StagingFile, "digest", during):
                        s = f.a.finalize(operation_id, f.owner, lambda: True)
                else:
                    change()
                    if phase == "checking":
                        try:
                            f.chunk(operation_id, 0, data)
                        except SecretError:
                            self.fail("original snapshot was replaced during an admitted command")
                        f.checked(operation_id, data)
                    f.chunk(operation_id, 0, data, phase="storing")
                    s = f.a.finalize(operation_id, f.owner, lambda: True)
                self.assertEqual(s["state"], "ready")
                f.a.cancel(operation_id, f.owner, lambda: True)
                for name in ("OLD", "NEW"):
                    # Delete only fixture entries that actually still exist.
                    if name == "NEW" and action == "create" or name == "OLD" and action != "delete":
                        store.mutate("delete", name, None, str(uuid4()))
                f.refresh(f.a)
        operation_id = f.begin()
        with patch.object(store, "_read", side_effect=SecretError("store_unavailable", 503)):
            f.chunk(operation_id, 0, b"x")
            f.checked(operation_id, b"x")
            f.chunk(operation_id, 0, b"x", phase="storing")
            self.assertEqual(f.a.finalize(operation_id, f.owner, lambda: True)["state"], "ready")
            with self.assertRaises(SecretError):
                f.begin()
        f.a.cancel(operation_id, f.owner, lambda: True)
        f.refresh(f.a)
        store.mutate("create", "RETAINED", "x", str(uuid4()))
        f.locked = True
        with self.assertRaises(SecretError):
            f.begin(name="x.bin")  # retained key still matches metadata
        _STORES[root] = OrgSecrets(root)
        operation_id = f.ready(b"x")  # genuinely locked cold store preserves the documented gap
        row = f.a._row(operation_id)
        self.assertEqual(row["snapshot_availability"], "key_locked")

    def test_authority_receipts_and_body_boundary(self) -> None:
        f = self.f
        operation_id = f.begin()
        active = [True]
        with f.a.admit_body(operation_id, f.owner, lambda: active[0], phase="checking") as body:
            before = f.a._row(operation_id)
            active[0] = False  # session ended while PR B read the body
            self.error(UploadCode.PROOF_INVALID, f.a.check_chunk, body, 0, b"x")
            after = f.a._row(operation_id)
            self.assertEqual(before, after)
        with patch.object(f.a.capacity, "usage", side_effect=AssertionError("receipt did fresh capacity lookup")):
            self.assertIsNone(f.a.status(operation_id, f.owner, lambda: False)["capacity"])
        other = UploadOwner(actor_id="other", kind="founder")
        self.error(UploadCode.OWNER_MISMATCH, f.a.status, operation_id, other, lambda: True)
        self.error(UploadCode.PROOF_INVALID, f.a.cancel, operation_id, f.owner, lambda: False)
        invocation = UploadOwner(actor_id="reply-agent", kind="invocation", proof_thread_id="THR-1", invocation_id=2)
        second = f.begin(owner=invocation)
        self.error(UploadCode.PROOF_CONSUMED, f.a.finalize, second, invocation, lambda: False)
        self.assertIsNone(f.a.status(second, invocation, lambda: False)["capacity"])

    def test_limits_and_parallel_body_admission(self) -> None:
        f = self.f
        one = f.begin()
        two = f.begin(service=f.b)
        self.error(UploadCode.BUSY, f.begin)
        with f.a.admit_body(one, f.owner, lambda: True, phase="checking"):
            with f.b.admit_body(two, f.owner, lambda: True, phase="checking"):
                with self.assertRaises(UploadError) as caught:
                    with f.a.admit_body(one, f.owner, lambda: True, phase="checking"):
                        self.fail("parallel body admitted")
                self.assertEqual(caught.exception.code, UploadCode.BUSY)
        f.a.cancel(one, f.owner, lambda: True)
        f.b.cancel(two, f.owner, lambda: True)
        # Ready counts, but releases its scan slot. Five live operations/actor.
        ready = [f.ready() for _ in range(5)]
        self.error(UploadCode.BUSY, f.begin)
        for operation_id in ready:
            f.a.cancel(operation_id, f.owner, lambda: True)
        f.refresh(f.a)
        self.assertEqual(f.status(f.begin())["state"], "checking")

    def test_cancel_during_real_workers(self) -> None:
        f = self.f
        for phase in ("checking", "storing", "finalizing"):
            operation_id = f.begin()
            if phase != "checking":
                f.chunk(operation_id, 0, b"x")
                f.checked(operation_id, b"x")
            if phase == "finalizing":
                f.chunk(operation_id, 0, b"x", phase="storing")
            entered, resume = threading.Event(), threading.Event()
            original = StagingFile.digest
            from runtime.infrastructure.thread_file_operations import WholeFileCheck
            original_check = WholeFileCheck.add
            original_write = os.write

            def stopped(stage: StagingFile, checkpoint: Any) -> Any:
                entered.set()
                if not resume.wait(3):
                    raise AssertionError("worker was not released")
                return original(stage, checkpoint)

            def worker() -> None:
                if phase == "finalizing":
                    f.a.finalize(operation_id, f.owner, lambda: True)
                else:
                    with f.a.admit_body(operation_id, f.owner, lambda: True, phase=phase) as body:
                        (f.a.check_chunk if phase == "checking" else f.a.store_chunk)(body, 0, b"x")

            def stopped_check(check: Any, index: int, data: bytes) -> Any:
                entered.set()
                if not resume.wait(3):
                    raise AssertionError("scan worker was not released")
                return original_check(check, index, data)

            def stopped_write(fd: int, data: bytes) -> int:
                entered.set()
                if not resume.wait(3):
                    raise AssertionError("write worker was not released")
                return original_write(fd, data)

            with (concurrent.futures.ThreadPoolExecutor() as executor,
                  patch.object(StagingFile, "digest", stopped),
                  patch.object(WholeFileCheck, "add", stopped_check),
                  patch("runtime.infrastructure.thread_file_upload_service.os.write", stopped_write)):
                future = executor.submit(worker)
                self.assertTrue(entered.wait(3))
                start = time.monotonic()
                self.assertIn(f.status(operation_id)["state"], (phase, "finalizing"))
                self.assertLess(time.monotonic() - start, .5)
                s = f.a.cancel(operation_id, f.owner, lambda: True)
                self.assertEqual(s["state"], "cancelling")
                self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 0)
                if phase != "checking":
                    self.assertIsNotNone(f.a._ops[operation_id].staging.fd)
                resume.set()
                future.result(timeout=3)
            self.assertEqual(f.status(operation_id)["state"], "cancelled")
            self.health(operation_id)

    def test_replacement_links_and_reference_during_cancel(self) -> None:
        f = self.f
        for damage in ("replacement", "hardlink", "reference", "symlink"):
            operation_id = f.ready()
            path = f.path(operation_id, "ready")
            if damage == "replacement":
                path.rename(path.with_name("displaced"))
                path.write_bytes(b"y")
                path.chmod(0o600)
            elif damage == "symlink":
                path.rename(path.with_name("displaced"))
                path.symlink_to("displaced")
            elif damage == "hardlink":
                os.link(path, path.with_name("other-link"))
            else:
                original = os.pread
                inserted = False

                def insert(fd: int, size: int, offset: int) -> bytes:
                    nonlocal inserted
                    result = original(fd, size, offset)
                    if result or inserted:
                        return result
                    inserted = True
                    attachment = f.status(operation_id)["attachment_id"]
                    # Full standard table layout and real FK to a synthetic thread.
                    conn = f.a.db._conn
                    conn.execute("PRAGMA foreign_keys=OFF")
                    conn.execute("INSERT INTO thread_scoped_attachments "
                                 "(attachment_id,thread_id,display_name,size_bytes,uploaded_by,created_at) "
                                 "VALUES (?,'THR-synthetic','synthetic',1,'synthetic','synthetic')", (attachment,))
                    conn.commit()
                    conn.execute("PRAGMA foreign_keys=ON")
                    return result

                with patch("runtime.infrastructure.thread_file_upload_service.os.pread", insert):
                    self.assertEqual(f.a.cancel(operation_id, f.owner, lambda: True)["state"], "held")
            if damage != "reference":
                self.assertEqual(f.a.cancel(operation_id, f.owner, lambda: True)["state"], "held")
            self.assertTrue(path.exists())
            self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 0)
            # Unsafe inventory refuses; ordinary referenced files remain countable.
            if damage == "symlink":
                break
            f.refresh(f.a)

    def test_configuration_atomic_reservation_and_io_failures(self) -> None:
        f = self.f
        for cfg, code in ((configuration(limit=1), UploadCode.QUOTA),):
            f.a.configuration = cfg
            self.error(code, f.begin, b"xx")
            self.assertEqual(f.a.db._conn.execute("SELECT count(*) FROM thread_file_operations_v1").fetchone()[0], 0)
        f.a.configuration = configuration()
        with patch.object(f.a.capacity, "reserve_in", side_effect=sqlite3.OperationalError("synthetic failure")):
            self.error(UploadCode.USAGE_UNAVAILABLE, f.begin)
        self.assertEqual(f.a.db._conn.execute("SELECT count(*) FROM thread_file_operations_v1").fetchone()[0], 0)
        self.assertEqual(f.a.db._conn.execute("SELECT count(*) FROM thread_file_usage_v1 WHERE kind='reservation'").fetchone()[0], 0)
        f.a.configuration = configuration(limit=1)
        exact = f.begin()
        self.error(UploadCode.QUOTA, f.begin)
        f.a.cancel(exact, f.owner, lambda: True)
        f.a.configuration = configuration()
        for failure in ("ENOSPC", "short", "fsync"):
            payload = b"xy"
            operation_id = f.begin(payload)
            f.chunk(operation_id, 0, payload)
            f.checked(operation_id, payload)
            if failure == "fsync":
                f.chunk(operation_id, 0, payload, phase="storing")
                with patch("runtime.infrastructure.thread_file_staging.os.fsync", side_effect=OSError(errno.EIO, "synthetic")):
                    self.error(UploadCode.HELD, f.a.finalize, operation_id, f.owner, lambda: True)
            else:
                real_write = os.write
                def short(fd: int, data: bytes) -> int:
                    return real_write(fd, data[:1])
                with f.a.admit_body(operation_id, f.owner, lambda: True, phase="storing") as body:
                    with patch("runtime.infrastructure.thread_file_upload_service.os.write",
                               side_effect=OSError(errno.ENOSPC, "synthetic") if failure == "ENOSPC" else short):
                        # PR B may catch a domain error while retaining admission;
                        # the actual context exit must still settle the failure.
                        self.error(UploadCode.DISK_FULL, f.a.store_chunk, body, 0, payload)
            self.assertNotEqual(f.status(operation_id)["state"], "ready")
            f.refresh(f.a)

    def test_sizes_and_status_never_renews(self) -> None:
        f = self.f
        for size in (0, 1, 999_999_999, 1_000_000_000):
            operation_id = f.begin(size=size)
            self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["requested_bytes"], size)
            f.a.cancel(operation_id, f.owner, lambda: True)
        self.error(UploadCode.TOO_LARGE, f.begin, size=MAX_FILE_BYTES + 1)
        operation_id = f.begin()
        before = f.a._row(operation_id)
        f.now += 119
        f.status(operation_id)
        self.assertEqual(f.a._row(operation_id), before)
        f.now += 1
        f.a.expire_due()
        self.assertEqual(f.status(operation_id)["state"], "expired")
        operation_id = f.ready()
        f.now += 24 * 60 * 60
        f.a.expire_due()
        self.assertEqual(f.status(operation_id)["state"], "expired")

    def test_old_process_rows_are_receipts_only(self) -> None:
        f = self.f
        operation_id = f.begin()
        # Constructor observes persisted rows after process-local owner is gone;
        # no disk or sqlite rows are edited to manufacture recovery authority.
        from runtime.infrastructure import thread_file_upload_service as module
        with module._SERVICES_LOCK:
            module._SERVICES.pop(f.a.org_key)
        reopened = ThreadFileUploads(f.root, f.a.capacity.org_root, f.a.db, configuration(), clock=lambda: f.now)
        self.assertEqual(reopened.status(operation_id, f.owner, lambda: False)["state"], "checking")
        for call in (reopened.cancel, reopened.finalize):
            self.error(UploadCode.EXPIRED, call, operation_id, f.owner, lambda: True)
        self.assertEqual(reopened.expire_due(), 0)
        self.assertEqual(reopened.capacity._row(f.a.db._conn, operation_id)["released"], 0)
        fresh = f.begin(b"", service=reopened)
        f.now += 120
        self.assertEqual(reopened.expire_due(max_operations=1), 1)
        self.assertEqual(reopened.status(fresh, f.owner, lambda: True)["state"], "expired")
        self.assertEqual(reopened.status(operation_id, f.owner, lambda: False)["state"], "checking")

    def test_call_state_table(self) -> None:
        """Every public call in every persisted state, with real files/rows.

        Non-shipping P5 bound and in-flight phase labels are table fixtures;
        real threaded cancellation is independently exercised above.
        """
        f = self.f
        states = ("checking", "storing", "finalizing", "ready", "bound", "cancelling",
                  "failed", "cancelled", "expired", "held")
        calls = ("begin", "check", "checked", "store", "finalize", "status", "cancel", "expire", "refresh")
        for state in states:
            for call in calls:
                with self.subTest(state=state, call=call):
                    operation_id = f.begin()
                    f.chunk(operation_id, 0, b"x")
                    if state != "checking":
                        f.checked(operation_id, b"x")
                    if state not in ("checking", "storing"):
                        f.chunk(operation_id, 0, b"x", phase="storing")
                        f.a.finalize(operation_id, f.owner, lambda: True)
                    # Exact SQL fixtures for states whose creators are deferred
                    # or whose normal worker must remain busy in real execution.
                    if state not in ("checking", "storing", "ready"):
                        with f.a._transaction() as conn:
                            op = f.a._ops[operation_id]
                            values: dict[str, Any] = {"state": state}
                            if state == "bound":
                                values.update(send_id=str(uuid4()), thread_id="THR-fixture", message_seq=1)
                            f.a._update(conn, op, values)
                    expected_error = None
                    if call == "begin":
                        invoke = lambda: f.a.begin(operation_id, f.owner, f.destination, lambda: True,
                                                    display_name="synthetic.bin", content_type=None, size_bytes=1)
                    elif call == "check":
                        invoke = lambda: f.chunk(operation_id, 0, b"x")
                        expected_error = None if state == "checking" else UploadCode.INVALID_ORDER
                    elif call == "checked":
                        invoke = lambda: f.checked(operation_id, b"x")
                        expected_error = None if state in ("checking", "storing", "finalizing", "ready", "bound") else UploadCode.INVALID_ORDER
                    elif call == "store":
                        invoke = lambda: f.chunk(operation_id, 0, b"x", phase="storing")
                        expected_error = None if state == "storing" else UploadCode.INVALID_ORDER
                    elif call == "finalize":
                        invoke = lambda: f.a.finalize(operation_id, f.owner, lambda: True)
                        expected_error = None if state in ("ready", "bound") else UploadCode.INVALID_ORDER
                    elif call == "status":
                        invoke = lambda: f.status(operation_id)
                    elif call == "cancel":
                        invoke = lambda: f.a.cancel(operation_id, f.owner, lambda: True)
                    elif call == "expire":
                        f.now += 86_400
                        invoke = f.a.expire_due
                    else:
                        invoke = lambda: f.refresh(f.a)
                    if expected_error is None:
                        result = invoke()
                        if call in ("begin", "status"):
                            self.assertEqual(result["state"], state)
                        if call == "cancel":
                            self.assertEqual(result["state"], state if state in
                                             ("failed", "cancelled", "expired", "bound", "held") else "cancelled")
                    else:
                        self.error(expected_error, invoke)
                    print(f"STATE {state} CALL {call}: observed", flush=True)
                    # Table fixtures with terminal labels must not consume live
                    # slots forever in this one process. Restore solely fixture
                    # labels, then use the real cancellation path for disposal.
                    op = f.a._ops[operation_id]
                    if f.status(operation_id)["state"] in ("bound", "held", "failed", "expired", "cancelled"):
                        with f.a._transaction() as conn:
                            f.a._update(conn, op, {"state": "ready" if f.path(operation_id, "ready").exists() else "checking",
                                                   "send_id": None, "thread_id": None, "message_seq": None})
                    f.a.cancel(operation_id, f.owner, lambda: True)
                    f.refresh(f.a)

    def test_commit_failure_holds_and_begin_is_atomic(self) -> None:
        f = self.f

        class CommitFault:
            def __init__(self, conn: sqlite3.Connection, *, after: bool) -> None:
                self.conn, self.after = conn, after
                self.armed = True

            def __getattr__(self, name: str) -> Any:
                return getattr(self.conn, name)

            def commit(self) -> None:
                if self.armed:
                    self.armed = False
                    if self.after:
                        self.conn.commit()
                    raise sqlite3.OperationalError("synthetic COMMIT failure")
                self.conn.commit()

        for after in (False, True):
            operation_id = str(uuid4())
            original = f.a.db._conn
            f.a.db._conn = CommitFault(original, after=after)
            try:
                self.error(UploadCode.USAGE_UNAVAILABLE, f.begin, operation_id=operation_id)
            finally:
                f.a.db._conn = original
            owner = original.execute("SELECT state FROM thread_file_operations_v1 WHERE operation_id=?", (operation_id,)).fetchone()
            usage = original.execute("SELECT released FROM thread_file_usage_v1 WHERE usage_id=?", (operation_id,)).fetchone()
            self.assertEqual(owner is None, usage is None)
            if after:
                self.assertEqual(owner[0], "held")
                self.assertEqual(usage[0], 0)
        operation_id = f.begin()
        f.chunk(operation_id, 0, b"x")
        f.checked(operation_id, b"x")
        original = f.a.db._conn
        proxy = CommitFault(original, after=False)
        proxy.armed = False
        f.a.db._conn = proxy
        try:
            with f.a.admit_body(operation_id, f.owner, lambda: True, phase="storing") as body:
                proxy.armed = True  # the chunk metadata COMMIT, after write
                self.error(UploadCode.HELD, f.a.store_chunk, body, 0, b"x")
        finally:
            f.a.db._conn = original
        self.assertEqual(f.status(operation_id)["state"], "held")
        self.assertEqual(f.a.capacity._row(original, operation_id)["released"], 0)
        self.assertTrue(f.path(operation_id).exists())

    def test_caller_floor_two_org_race_and_memory_storage(self) -> None:
        f = self.f
        budget = f.a.capacity.disk_budget(1, 1)
        fs = type("FS", (), {"f_bavail": 4096 + budget, "f_frsize": 1, "f_favail": 10})()
        barrier = threading.Barrier(2)

        def race(service: ThreadFileUploads) -> tuple[str, str | None]:
            barrier.wait(timeout=3)
            try:
                return "admitted", f.begin(service=service)
            except UploadError as error:
                return str(error.code), None

        with patch("runtime.infrastructure.thread_file_capacity.os.statvfs", return_value=fs):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(race, (f.a, f.b)))
            self.assertEqual(sorted(r[0] for r in results), ["admitted", "disk_capacity_unavailable"])
        for service, (outcome, operation_id) in zip((f.a, f.b), results):
            if operation_id:
                service.cancel(operation_id, f.owner, lambda: True)
        with patch("runtime.infrastructure.thread_file_upload_service.disk_backed",
                   side_effect=UploadError(UploadCode.DISK_UNAVAILABLE)):
            self.error(UploadCode.DISK_UNAVAILABLE, f.begin)
        self.assertFalse((f.a.capacity.org_root / "threads" / ".upload-staging").exists())

    def test_org_and_daemon_live_limits(self) -> None:
        f = self.f
        services = (f.a, f.b, f.service("gamma"), f.service("delta"), f.service("epsilon"))
        original = f.owner
        for org_index, service in enumerate(services):
            for actor_index in range(4):
                f.owner = UploadOwner(actor_id=f"actor-{org_index}-{actor_index}", kind="founder")
                for _ in range(5):
                    f.ready(b"", service=service)
            f.owner = UploadOwner(actor_id=f"extra-{org_index}", kind="founder")
            self.error(UploadCode.BUSY, f.begin, b"", service=service)
        sixth = f.service("zeta")
        self.error(UploadCode.BUSY, f.begin, b"", service=sixth)
        f.owner = original

    def test_expiry_drains_body_and_slots(self) -> None:
        f = self.f
        operation_id = f.begin()
        with f.a.admit_body(operation_id, f.owner, lambda: True, phase="checking"):
            f.now += 120
            self.assertEqual(f.a.expire_due(), 1)
            self.assertEqual(f.status(operation_id)["state"], "cancelling")
            self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 0)
            self.error(UploadCode.INVALID_ORDER, f.chunk, operation_id, 0, b"x")
        self.assertEqual(f.status(operation_id)["state"], "expired")
        self.health(operation_id)

    def test_expiry_budget_resumes_cleanup(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        f = self.f
        def live() -> int:
            return gauge.snapshot()["domains"]["upload_processing"]["current_bytes"]
        observed: list[int] = []
        class Digest:
            def __init__(self, original: Any) -> None:
                self.original = original
            def update(self, data: bytes) -> None:
                observed.append(len(data))
                self_test.assertEqual(live(), len(data), "cleanup digest block must stay counted during hashing")
                self.original.update(data)
            def hexdigest(self) -> str:
                return self.original.hexdigest()
        self_test = self
        for finish in ("tick", "cancel"):
            with self.subTest(finish=finish), ExitStack() as hashes:
                ids = [f.ready(b"x" * (192 * 1024)) for _ in range(2)]
                for operation_id in ids:
                    op = f.a._ops[operation_id]
                    hashes.enter_context(patch.object(op, "cleanup_hash", Digest(op.cleanup_hash)))
                f.now += 86400
                elapsed = [0.0]
                reads: dict[int, list[int]] = {}
                real_read = os.pread

                def slow_read(fd: int, size: int, offset: int) -> bytes:
                    self.assertEqual(live(), 0, "previous read must retire before the next allocation")
                    reads.setdefault(os.fstat(fd).st_ino, []).append(offset)
                    data = real_read(fd, size, offset)
                    elapsed[0] += .02  # One disk read takes longer than a tick.
                    return data

                with (patch.object(service_module.time, "monotonic", lambda: elapsed[0]),
                      patch("runtime.infrastructure.thread_file_staging.os.pread", slow_read)):
                    self.assertEqual(f.a.expire_due(max_seconds=.01), 1)
                    self.assertEqual(live(), 0, "sliced cleanup return must release its read buffer")
                    active = next(i for i in ids if f.status(i)["state"] != "ready")
                    ids = [active] + [i for i in ids if i != active]
                    self.assertEqual(f.status(ids[0])["state"], "cancelling")
                    self.assertEqual(f.path(ids[0], "ready").stat().st_size, 192 * 1024)
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, ids[0])["released"], 0)
                    self.assertIn(f.a._key(ids[0]), service_module._SLOTS.live)
                    if finish == "cancel":
                        self.assertEqual(f.a.cancel(ids[0], f.owner, lambda: True)["state"], "expired")
                    for _ in range(12):
                        f.a.expire_due(max_seconds=.01)
                        self.assertEqual(live(), 0)
                        if all(f.status(i)["state"] == "expired" for i in ids):
                            break
                for operation_id in ids:
                    self.assertEqual(f.status(operation_id)["state"], "expired")
                    self.assertFalse(f.path(operation_id, "ready").exists())
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 1)
                    self.assertNotIn(f.a._key(operation_id), service_module._SLOTS.live)
                self.assertTrue(reads)
                for offsets in reads.values():
                    self.assertEqual(offsets, [0, 65536, 131072, 196608], "hash restarted each tick")
                f.refresh(f.a)
        self.assertEqual(observed, [65536] * 12)

    def test_cleanup_digest_exception_balance(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        f = self.f
        def live() -> int:
            return gauge.snapshot()["domains"]["upload_processing"]["current_bytes"]
        for failure in ("read", "hash"):
            with self.subTest(failure=failure):
                data = b"x" * (128 * 1024)
                operation_id = f.begin(data)
                f.chunk(operation_id, 0, data)
                f.checked(operation_id, data)
                f.chunk(operation_id, 0, data, phase="storing")
                op = f.a._ops[operation_id]
                digest = op.cleanup_hash
                seen: list[int] = []
                self_test = self
                class Digest:
                    def update(self, block: bytes) -> None:
                        seen.append(len(block))
                        self_test.assertEqual(live(), len(block), "failed hash still owns its read buffer")
                        if failure == "hash":
                            raise OSError("synthetic digest failure")
                        digest.update(block)
                    def hexdigest(self) -> str:
                        return digest.hexdigest()
                original = os.pread
                def read(fd: int, size: int, offset: int) -> bytes:
                    self.assertEqual(live(), 0, "old block must not overlap a new read")
                    if failure == "read" and offset:
                        raise OSError("synthetic cleanup read failure")
                    return original(fd, size, offset)
                with patch.object(service_module.os, "pread", read), patch.object(op, "cleanup_hash", Digest()):
                    self.assertEqual(f.a.cancel(operation_id, f.owner, lambda: True)["state"], "held")
                self.assertEqual(seen, [65536])
                self.assertEqual(live(), 0)
                self.assertTrue(f.path(operation_id).exists())

    def test_cancel_at_worker_unlock_drains(self) -> None:
        f = self.f
        for trigger in ("cancel", "expire"):
            with self.subTest(trigger=trigger):
                operation_id = f.begin()
                at_unlock, release, attempted = threading.Event(), threading.Event(), threading.Event()
                worker_id: list[int] = []

                class UnlockGate:
                    def __init__(self) -> None:
                        self.lock = threading.Lock()
                        self.once = True

                    def acquire(self, blocking: bool = True) -> bool:
                        if worker_id and threading.get_ident() != worker_id[0]:
                            attempted.set()
                        return self.lock.acquire(blocking=blocking)

                    def release(self) -> None:
                        if self.once and threading.get_ident() == worker_id[0]:
                            self.once = False
                            at_unlock.set()
                            if not release.wait(3):
                                raise AssertionError("unlock gate not released")
                        self.lock.release()

                f.a._ops[operation_id].lock = UnlockGate()

                def worker() -> None:
                    worker_id.append(threading.get_ident())
                    with f.a.admit_body(operation_id, f.owner, lambda: True, phase="checking"):
                        pass

                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                    future = executor.submit(worker)
                    try:
                        self.assertTrue(at_unlock.wait(3))
                        if trigger == "cancel":
                            stop = executor.submit(f.a.cancel, operation_id, f.owner, lambda: True)
                        else:
                            f.now += 120
                            stop = executor.submit(f.a.expire_due)
                        # Old code commits cancellation and loses the lock race.
                        # Fixed code serializes the final check/unlock with COMMIT.
                        attempted.wait(.1)
                    finally:
                        release.set()
                    future.result(timeout=3)
                    stop.result(timeout=3)
                self.assertEqual(f.status(operation_id)["state"],
                                 "cancelled" if trigger == "cancel" else "expired")
                self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 1)
                f.refresh(f.a)

    def test_expiry_preserves_first_outcome(self) -> None:
        f = self.f
        for outcome in ("cancelled", "failed"):
            with self.subTest(outcome=outcome):
                operation_id = f.begin()
                f.chunk(operation_id, 0, b"x")
                with f.a.admit_body(operation_id, f.owner, lambda: True, phase="checking") as body:
                    if outcome == "cancelled":
                        f.a.cancel(operation_id, f.owner, lambda: True)
                    else:
                        self.error(UploadCode.CHUNK_CONFLICT, f.a.check_chunk, body, 0, b"y")
                    before = f.status(operation_id)["error"]
                    f.now += 120
                    self.assertEqual(f.a.expire_due(), 1)
                    self.assertEqual(f.status(operation_id)["error"], before)
                self.assertEqual(f.status(operation_id)["state"], outcome)
                self.assertEqual(f.status(operation_id)["error"], before)
                f.refresh(f.a)

    def test_finalize_uses_custody_and_chunk_checkpoints(self) -> None:
        f = self.f
        data = b"x" * (2 * CHUNK_BYTES + 5)
        operation_id = f.begin(data)
        for index, offset in enumerate(range(0, len(data), CHUNK_BYTES)):
            f.chunk(operation_id, index, data[offset:offset + CHUNK_BYTES])
        f.checked(operation_id, data)
        for index, offset in enumerate(range(0, len(data), CHUNK_BYTES)):
            f.chunk(operation_id, index, data[offset:offset + CHUNK_BYTES], phase="storing")
        real_read = os.pread
        calls, reads, ticks = [0], [0], []

        def authority() -> bool:
            if reads[0]:
                calls[0] += 1
            return True

        def slow_read(fd: int, size: int, offset: int) -> bytes:
            self.assertLessEqual(size, 64 * 1024)
            reads[0] += 1
            f.now += 4
            if reads[0] == 1:
                f.now += 120
                ticks.append(f.a.expire_due())
            return real_read(fd, size, offset)

        with patch("runtime.infrastructure.thread_file_staging.os.pread", slow_read):
            status = f.a.finalize(operation_id, f.owner, authority)
        self.assertEqual(status["state"], "ready")
        self.assertEqual(ticks, [0])
        self.assertEqual(f.path(operation_id, "ready").read_bytes(), data)
        self.assertLessEqual(calls[0], 10, "authority/SQLite checkpoint on every 64 KiB")
        # A complete body awaiting finalize still has the client deadline.
        f.refresh(f.a)
        abandoned = f.begin()
        f.chunk(abandoned, 0, b"x")
        f.checked(abandoned, b"x")
        f.chunk(abandoned, 0, b"x", phase="storing")
        f.now += 120
        f.a.expire_due()
        self.assertEqual(f.status(abandoned)["state"], "expired")

    def test_all_body_limits_and_descriptor_retirement(self) -> None:
        f = self.f
        services = (f.a, f.b, f.service("gamma"))
        ids = []
        for service in services:
            operation_id = f.begin(service=service)
            f.chunk(operation_id, 0, b"x", service=service)
            f.checked(operation_id, b"x", service=service)
            ids.append(operation_id)
        with (f.a.admit_body(ids[0], f.owner, lambda: True, phase="storing"),
              f.b.admit_body(ids[1], f.owner, lambda: True, phase="storing")):
            with self.assertRaises(UploadError) as caught:
                with services[2].admit_body(ids[2], f.owner, lambda: True, phase="storing"):
                    self.fail("third daemon body admitted")
            self.assertEqual(caught.exception.code, UploadCode.BUSY)
        stage = f.a._ops[ids[0]].staging
        original = f.a.capacity.release_in

        def release(conn: Any, usage_id: str, *, proof: Any) -> None:
            if proof is not None and usage_id == ids[0]:
                self.assertIsNone(stage.fd, "reservation released before descriptor retired")
            original(conn, usage_id, proof=proof)

        with patch.object(f.a.capacity, "release_in", release):
            self.assertEqual(f.a.cancel(ids[0], f.owner, lambda: True)["state"], "cancelled")

    def test_slow_work_holds_no_shared_writer_or_fence(self) -> None:
        f = self.f
        from runtime.infrastructure.thread_file_operations import WholeFileCheck
        original_add, original_digest, original_sync = WholeFileCheck.add, StagingFile.digest, StagingFile.sync

        def unlocked() -> None:
            self.assertFalse(f.a.db._conn.in_transaction)
            self.assertFalse(f.a.db._lock._is_owned())
            self.assertFalse(getattr(f.a.capacity._local, "fenced", False))

        def add(check: Any, index: int, data: bytes) -> Any:
            unlocked()
            return original_add(check, index, data)

        def digest(stage: StagingFile, checkpoint: Any) -> Any:
            unlocked()
            return original_digest(stage, checkpoint)

        def sync(stage: StagingFile) -> None:
            unlocked()
            original_sync(stage)

        with (patch.object(WholeFileCheck, "add", add), patch.object(StagingFile, "digest", digest),
              patch.object(StagingFile, "sync", sync)):
            operation_id = f.ready()
            f.a.cancel(operation_id, f.owner, lambda: True)

    def test_body_exit_joins_the_actual_chunk_worker(self) -> None:
        f = self.f
        operation_id = f.begin(b"xy")
        f.chunk(operation_id, 0, b"xy")
        f.checked(operation_id, b"xy")
        context = f.a.admit_body(operation_id, f.owner, lambda: True, phase="storing")
        body = context.__enter__()
        entered, resume = threading.Event(), threading.Event()
        real_write = os.write

        def stopped(fd: int, data: bytes) -> int:
            entered.set()
            if not resume.wait(3):
                raise AssertionError("write worker was not released")
            return real_write(fd, data)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            try:
                with patch("runtime.infrastructure.thread_file_upload_service.os.write", stopped):
                    worker = executor.submit(f.a.store_chunk, body, 0, b"xy")
                    self.assertTrue(entered.wait(3))
                    f.a.cancel(operation_id, f.owner, lambda: True)
                    exiting = executor.submit(context.__exit__, None, None, None)
                    time.sleep(.05)
                    self.assertFalse(exiting.done(), "body admission retired before chunk worker ended")
                    self.assertIsNotNone(f.a._ops[operation_id].staging.fd)
                    self.assertEqual(f.a.capacity._row(f.a.db._conn, operation_id)["released"], 0)
                    resume.set()
                    with self.assertRaises(UploadError):
                        worker.result(timeout=3)
                    exiting.result(timeout=3)
            finally:
                resume.set()
        self.assertEqual(f.status(operation_id)["state"], "cancelled")


def file_qualification(size: int) -> None:
    f = Fixture()
    try:
        start = time.monotonic()
        operation_id = f.begin(size=size)
        tracemalloc.start()
        digest = hashlib.sha256()
        block = b"x" * CHUNK_BYTES
        for index, offset in enumerate(range(0, size, CHUNK_BYTES)):
            data = block if size - offset >= CHUNK_BYTES else block[:size - offset]
            digest.update(data)
            f.chunk(operation_id, index, data)
        f.a.checked(operation_id, f.owner, lambda: True, byte_count=size, sha256=digest.hexdigest())
        for index, offset in enumerate(range(0, size, CHUNK_BYTES)):
            data = block if size - offset >= CHUNK_BYTES else block[:size - offset]
            f.chunk(operation_id, index, data, phase="storing")
        finalize_start = time.monotonic()
        s = f.a.finalize(operation_id, f.owner, lambda: True)
        finalize_seconds = time.monotonic() - finalize_start
        path = f.path(operation_id, "ready")
        assert s["state"] == "ready" and path.stat().st_size == size
        independent = hashlib.sha256()
        with path.open("rb", buffering=0) as stream:
            while data := stream.read(64 * 1024):
                independent.update(data)
        assert independent.hexdigest() == s["sha256"] == digest.hexdigest()
        usage = f.refresh(f.a)
        assert usage.used_bytes == size and usage.reserved_bytes == 0
        _, traced_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert traced_peak <= 8 * 1024 * 1024, traced_peak
        print(json.dumps(dict(size=size, sha256=s["sha256"], ready=True,
                              traced_peak_bytes=traced_peak, finalize_seconds=finalize_seconds,
                              elapsed=time.monotonic() - start,
                              maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)), flush=True)
        if size == MAX_FILE_BYTES:
            over = f.begin(size=None)
            before = sorted(str(p) for p in (f.a.capacity.org_root / "threads").rglob("*"))
            try:
                for index, offset in enumerate(range(0, MAX_FILE_BYTES + 1, CHUNK_BYTES)):
                    data = block if MAX_FILE_BYTES + 1 - offset >= CHUNK_BYTES else block[:MAX_FILE_BYTES + 1 - offset]
                    f.chunk(over, index, data)
            except UploadError as error:
                assert error.code == UploadCode.TOO_LARGE
            else:
                raise AssertionError("counted 1000000001 admitted")
            assert f.status(over)["state"] == "failed"
            assert sorted(str(p) for p in (f.a.capacity.org_root / "threads").rglob("*")) == before
            print("COUNTED 1000000001: attachment_too_large, no new file", flush=True)
    finally:
        f.close()


def qualify() -> None:
    samples = []
    for size in (1, MAX_FILE_BYTES):
        process = subprocess.Popen([sys.executable, __file__, "--size", str(size)], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        peak_rss = peak_pss = 0
        while process.poll() is None:
            try:
                values = dict((k, int(v.strip().split()[0])) for k, v in
                              (line.split(":", 1) for line in Path(f"/proc/{process.pid}/smaps_rollup").read_text().splitlines()[1:]))
                peak_rss = max(peak_rss, values.get("Rss", 0))
                peak_pss = max(peak_pss, values.get("Pss", 0))
            except (OSError, ValueError):
                pass
            time.sleep(.1)
        stdout, stderr = process.communicate()
        print(stdout, end="")
        print(stderr, end="", file=sys.stderr)
        if process.returncode != 0:
            raise SystemExit(process.returncode)
        if sys.platform == "linux":
            assert peak_rss > 0 and peak_pss > 0, "Linux RSS/PSS sampling unavailable"
        samples.append(dict(size=size, sampled_rss_kib=peak_rss, sampled_pss_kib=peak_pss))
    print(json.dumps(dict(memory_samples=samples, interval_seconds=.1,
                         rss_delta_kib=samples[1]["sampled_rss_kib"] - samples[0]["sampled_rss_kib"],
                         pss_delta_kib=samples[1]["sampled_pss_kib"] - samples[0]["sampled_pss_kib"])), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--size"]:
        file_qualification(int(sys.argv[2]))
    elif sys.argv[1:2] == ["--qualify"]:
        qualify()
    else:
        unittest.main()
