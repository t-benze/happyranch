"""Standalone A1 real-ledger capacity checks, disposable orgs only.

Run: uv run --frozen python scripts/test_thread_file_capacity.py -v
No live daemon, retired test suite, or operation service is exercised.
"""
from __future__ import annotations

import concurrent.futures
import errno
import json
import multiprocessing
import os
import signal
import sqlite3
import stat
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.infrastructure.thread_file_capacity import (
    AbsenceProof, CapacityRefusal, FileAllocation, SMALL_FILE_BYTES, ThreadFileCapacity,
    UploadCode, UploadConfiguration, UploadError, PrivateThreadStorage,
)
from runtime.infrastructure.thread_file_operations import install_thread_file_schema


def configuration(limit: int = 30_000_000, *, policy: str = "refuse_all_new_files",
                  floor: int = 4096) -> UploadConfiguration:
    # Synthetic arithmetic fixtures use Pydantic's unchecked construction only
    # here. Validated production models accept only the founder-reserved policy.
    return UploadConfiguration.model_construct(private_thread_storage=PrivateThreadStorage.model_construct(
        limit_bytes=limit, warning_bytes=limit - 1, over_limit_policy=policy),
        private_thread_free_disk_floor_bytes=floor)


def historical_configuration() -> UploadConfiguration:
    # Retained fallback/custody regression, not an org configuration path.
    return UploadConfiguration.model_construct(private_thread_storage=None,
                                                private_thread_free_disk_floor_bytes=None)


SHIPPED_POLICY = {
    "private_thread_storage": {"limit_bytes": 50_000_000_000, "warning_bytes": 40_000_000_000,
                               "over_limit_policy": "refuse_files_over_10_mib"},
    "private_thread_free_disk_floor_bytes": 10_000_000_000,
    "large_thread_uploads_enabled": False,
}


def open_capacity(root: Path, name: str) -> ThreadFileCapacity:
    org = root / "orgs" / name
    conn = sqlite3.connect(org / "happyranch.db", timeout=2, check_same_thread=False)
    return ThreadFileCapacity(root, org, SimpleNamespace(_conn=conn, _lock=threading.RLock()))


def reserved_child(root: str, pipe: Any) -> None:
    capacity = open_capacity(Path(root), "alpha")
    capacity.reserve("killed", 100, configuration(), protocol=False)
    pipe.send("reserved")
    signal.pause()


def legacy_child(root: str, pipe: Any) -> None:
    capacity = open_capacity(Path(root), "alpha")
    result = capacity.reserve("legacy-killed", 100, historical_configuration(), protocol=False)
    (capacity.org_root / "threads" / "legacy-killed").write_bytes(b"x" * 100)
    pipe.send((result.enforced, result.custody.recorded))
    signal.pause()


@contextmanager
def released_close(root: Path, target: int) -> Any:
    original = os.close
    sentinels: list[int] = []
    calls: list[int] = []

    def close(fd: int) -> None:
        calls.append(fd)
        original(fd)
        if fd == target and calls.count(target) == 1:
            while True:
                unrelated = os.open(root / f"unrelated-{len(sentinels)}", os.O_CREAT | os.O_RDWR, 0o600)
                sentinels.append(unrelated)
                assert unrelated <= target, "released descriptor was not naturally reused"
                if unrelated == target:
                    break
            os.write(target, b"unrelated")
            raise OSError(errno.EIO, "synthetic released close")

    try:
        with patch("runtime.infrastructure.thread_file_capacity.os.close", close):
            yield calls
    finally:
        for fd in sentinels:
            try:
                original(fd)
            except OSError:
                pass


class CapacityChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="capacity-a1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.probe_count = 0
        self.capacities = []
        for name in ("alpha", "beta"):
            org = self.root / "orgs" / name
            (org / "threads").mkdir(parents=True)
            capacity = open_capacity(self.root, name)
            self.addCleanup(capacity.db._conn.close)
            install_thread_file_schema(capacity.db)
            self.capacities.append(capacity)
            self.scan(capacity)
        self.a, self.b = self.capacities

    def scan(self, capacity: ThreadFileCapacity, *, restart: bool = False) -> Any:
        for attempt in range(2000):
            try:
                return capacity.inventory(restart=restart and attempt == 0)
            except UploadError as error:
                if error.code != UploadCode.USAGE_UNAVAILABLE:
                    raise
        self.fail("inventory never completed")

    def error(self, code: UploadCode, call: Any, *args: Any, **kwargs: Any) -> UploadError:
        with self.assertRaises(UploadError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def admitted(self, capacity: ThreadFileCapacity, *args: Any, **kwargs: Any) -> Any:
        try:
            return capacity.reserve(*args, **kwargs)
        except UploadError as error:
            self.fail("admissible reservation refused: " + str(error.code))

    def row(self, usage_id: str) -> dict[str, Any]:
        return self.a._row(self.a.db._conn, usage_id)

    def absent(self, usage_id: str) -> AbsenceProof:
        row = self.row(usage_id)
        return AbsenceProof(usage_id, row["device"], row["inode"], row["materialized_bytes"], True, True, True)

    def fs(self, available: int, inodes: int = 1000) -> Any:
        return patch("runtime.infrastructure.thread_file_capacity.os.statvfs", return_value=SimpleNamespace(
            f_bavail=available, f_frsize=1, f_favail=inodes))

    def publish(self, usage_id: str, path: Path, *, complete: bool = False, rollback: bool = False) -> None:
        with self.a.fenced(), self.a.db._lock:
            conn = self.a.db._conn
            conn.execute("BEGIN IMMEDIATE")
            try:
                self.a.materialize(conn, usage_id, FileAllocation.from_stat(path.stat()), complete=complete)
            except BaseException:
                conn.rollback()
                raise
            if rollback:
                conn.rollback()
            else:
                conn.commit()

    def test_legacy_custody_close_error_is_still_idempotent(self) -> None:
        result = self.a.reserve("legacy-close", 1, historical_configuration(), protocol=False)
        custody = result.custody
        target = custody._fd
        with released_close(self.root, target) as calls:
            with self.assertRaises(OSError) as caught:
                custody.close()
            self.assertEqual(caught.exception.errno, errno.EIO)
            custody.close()
            self.assertEqual(calls.count(target), 1)
            self.assertIsNone(custody._fd)
            self.assertEqual(os.pread(target, 9, 0), b"unrelated")
            os.write(target, b"still works")

    def test_directory_parent_close_error_closes_child_once(self) -> None:
        original_open, original_close = os.open, os.close
        opened: list[int] = []

        def track(path: Any, *args: Any, **kwargs: Any) -> int:
            fd = original_open(path, *args, **kwargs)
            opened.append(fd)
            return fd

        # Retain the context before entering so its first root fd can be
        # targeted without guessing a descriptor number or changing production.
        target: list[int] = []
        original_close_calls: list[int] = []
        sentinels: list[int] = []

        def close(fd: int) -> None:
            original_close_calls.append(fd)
            original_close(fd)
            if not target:
                target.append(fd)
                while True:
                    other = original_open(self.root / f"parent-unrelated-{len(sentinels)}", os.O_CREAT | os.O_RDWR, 0o600)
                    sentinels.append(other)
                    self.assertLessEqual(other, fd)
                    if other == fd:
                        break
                os.write(fd, b"unrelated")
                raise OSError(errno.EIO, "synthetic released parent close")
            # A second released-but-error close must not mask the parent EIO.
            raise OSError(errno.ENOSPC, "synthetic released child close")

        try:
            with patch("runtime.infrastructure.thread_file_capacity.os.open", track), patch("runtime.infrastructure.thread_file_capacity.os.close", close):
                with self.assertRaises(OSError) as caught:
                    with self.a._directory(""):
                        self.fail("parent close error must refuse traversal")
                self.assertEqual(caught.exception.errno, errno.EIO)
                self.assertEqual(original_close_calls, opened)
                self.assertEqual(len(opened), 2)
                with self.assertRaises(OSError) as child_error:
                    os.fstat(opened[-1])
                self.assertEqual(child_error.exception.errno, errno.EBADF)
                self.assertEqual(os.pread(target[0], 9, 0), b"unrelated")
                os.write(target[0], b"still works")
        finally:
            for fd in set(opened + sentinels):
                try:
                    original_close(fd)
                except OSError:
                    pass

    def test_capacity_schema_contract(self) -> None:
        self.a.reserve("schema", 1, configuration(), protocol=False)
        row = self.row("schema")
        self.assertEqual(row["requested_bytes"], 1)
        self.assertGreater(row["disk_reserved_bytes"], 0)
        self.assertEqual(row["settlement"], "active")
        conn = self.a.db._conn
        for assignment in ("disk_reserved_bytes=-1", "inode_reserved=2", "disk_floor_bytes=-1",
                           "released=1,reserved_bytes=0,materialized_bytes=0,held_bytes=0,settlement='released'"):
            with self.subTest(assignment=assignment), self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE thread_file_usage_v1 SET " + assignment + " WHERE usage_id='schema'")
            conn.rollback()

    def test_limit_and_warning(self) -> None:
        for policy in ("refuse_all_new_files", "refuse_files_over_10_mib"):
            for delta in (-1, 0, 1):
                size = SMALL_FILE_BYTES + 1
                limit = size - delta
                config = configuration(limit, policy=policy)
                usage_id = f"{policy}:{delta}"
                if delta == 1:
                    error = self.error(UploadCode.QUOTA, self.a.reserve, usage_id, size, config, protocol=False)
                    self.assertIsInstance(error, CapacityRefusal)
                    self.assertEqual(error.detail(), {"code": "attachment_quota_exceeded", "max_bytes": None,
                        "retryable": False, "used_bytes": 0, "reserved_bytes": 0,
                        "requested_bytes": size, "limit_bytes": limit})
                else:
                    result = self.admitted(self.a, usage_id, size, config, protocol=False)
                    self.assertTrue(result.warning)
                    self.assertTrue(self.a.usage(config).warning)
                    self.assertEqual(result.reserved_bytes, size)
                    self.a.release(usage_id, proof=self.absent(usage_id))
        for size in (SMALL_FILE_BYTES - 1, SMALL_FILE_BYTES):
            result = self.a.reserve(f"small:{size}", size, configuration(1, policy="refuse_files_over_10_mib"), protocol=False)
            self.assertTrue(result.warning)
            self.a.release(f"small:{size}", proof=self.absent(f"small:{size}"))

        old = self.a.org_root / "threads" / "old"
        old.write_bytes(b"12345")
        self.scan(self.a, restart=True)
        config = configuration(10)
        self.a.reserve("existing", 3, config, protocol=False)
        self.a.reserve("exact-with-used", 2, config, protocol=False)
        error = self.error(UploadCode.QUOTA, self.a.reserve, "above-with-used", 1, config, protocol=False)
        self.assertEqual(error.detail()["used_bytes"], 5)
        self.assertEqual(error.detail()["reserved_bytes"], 5)
        self.assertEqual(error.detail()["requested_bytes"], 1)

    def test_shipped_decimal_warning_and_org_isolation(self) -> None:
        config = UploadConfiguration.from_mapping(SHIPPED_POLICY)
        old = self.a.org_root / "threads" / "synthetic-sparse"
        for used in (39_999_999_999, 40_000_000_000):
            with self.subTest(used=used):
                with old.open("wb") as stream:
                    stream.truncate(used)  # Logical fixture bytes; no 40 GB disk allocation.
                self.scan(self.a, restart=True)
                result = self.a.usage(config)
                self.assertEqual((result.used_bytes, result.reserved_bytes, result.warning),
                                 (used, 0, used >= 40_000_000_000))
                self.assertEqual((self.b.usage(config).used_bytes, self.b.usage(config).warning), (0, False))
        with old.open("wb") as stream:
            stream.truncate(39_999_999_999)
        self.scan(self.a, restart=True)
        with self.fs(10**12):
            self.a.reserve("warning-reservation", 1, config, protocol=False)
        self.assertTrue(self.a.usage(config).warning)
        self.assertFalse(self.b.usage(config).warning)

    def test_shipped_limit_small_exception_and_exact_total(self) -> None:
        config = UploadConfiguration.from_mapping(SHIPPED_POLICY)
        old = self.a.org_root / "threads" / "synthetic-sparse"
        for size in (10_485_760, 10_485_761):
            for used in (49_999_999_999, 50_000_000_000, 50_000_000_001,
                         50_000_000_000 - size - 1, 50_000_000_000 - size, 50_000_000_000 - size + 1):
                with self.subTest(size=size, used=used), self.fs(10**12):
                    usage_id = f"boundary:{size}:{used}"
                    with old.open("wb") as stream:
                        stream.truncate(used)
                    self.scan(self.a, restart=True)
                    if size > 10_485_760 and used + size > 50_000_000_000:
                        error = self.error(UploadCode.QUOTA, self.a.reserve, usage_id, size, config, protocol=False)
                        self.assertEqual(error.detail()["used_bytes"], used)
                        self.assertEqual(error.detail()["limit_bytes"], 50_000_000_000)
                    else:
                        result = self.admitted(self.a, usage_id, size, config, protocol=False)
                        self.assertEqual((result.used_bytes, result.reserved_bytes), (used, size))
                        self.a.release(usage_id, proof=self.absent(usage_id))
                    self.assertEqual(self.b.usage(config).used_bytes, 0)
                    self.assertEqual(old.stat().st_size, used, "admission never deletes existing bytes")

    def test_shipped_floor_equality_shared_filesystem_and_legacy_false_ignored(self) -> None:
        config = UploadConfiguration.from_mapping(SHIPPED_POLICY)
        self.assertEqual(config, UploadConfiguration())
        size = 10_485_761
        first = ThreadFileCapacity.disk_budget(77, 1)
        incoming = ThreadFileCapacity.disk_budget(size, 1)
        with self.fs(10**12):
            self.b.reserve("outstanding", 77, config, protocol=False)
        with self.fs(10_000_000_000 + first + incoming):
            self.admitted(self.a, "floor-equality", size, config, protocol=False)
        self.a.release("floor-equality", proof=self.absent("floor-equality"))
        with self.fs(10_000_000_000 + first + incoming - 1):
            self.error(UploadCode.DISK_UNAVAILABLE, self.a.reserve, "floor-below", size, config, protocol=False)

    def test_fresh_small_keeps_disk_inode_and_reservation_guards(self) -> None:
        root = self.root / "orgs" / "fresh"
        (root / "threads").mkdir(parents=True)
        capacity = open_capacity(self.root, "fresh")
        self.addCleanup(capacity.db._conn.close)
        install_thread_file_schema(capacity.db)
        config = UploadConfiguration()
        floor = config.private_thread_free_disk_floor_bytes
        size = SMALL_FILE_BYTES
        budget = capacity.disk_budget(size, 1)
        self.assertEqual(capacity.db._conn.execute(
            "SELECT count(*) FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()[0], 0)
        for protocol in (True, False):
            with self.subTest(protocol=protocol):
                usage_id = f"small:{protocol}"
                for available, inodes in ((floor + budget - 1, 1000), (floor + budget, 0)):
                    with self.fs(available, inodes):
                        self.error(UploadCode.DISK_UNAVAILABLE, capacity.reserve, "refused", size,
                                   config, protocol=protocol)
                with self.fs(floor + budget, 1):
                    result = capacity.reserve(usage_id, size, config, protocol=protocol)
                    self.assertTrue(result.enforced)
                    row = capacity._row(capacity.db._conn, usage_id)
                    self.assertEqual((row["reserved_bytes"], row["disk_reserved_bytes"], row["inode_reserved"]),
                                     (size, budget, 1))
                    capacity.reserve(usage_id, size, config, protocol=protocol)  # Exact replay.
                    capacity.check_write(usage_id, config)
                    self.error(UploadCode.DISK_UNAVAILABLE, capacity.reserve, "second", 1,
                               config, protocol=protocol)
                with self.fs(10**12, 1):
                    self.error(UploadCode.DISK_UNAVAILABLE, capacity.reserve, "second-inode", 1,
                               config, protocol=protocol)
                for available, inodes in ((floor + budget - 1, 1000), (floor + budget, 0)):
                    with self.fs(available, inodes):
                        self.error(UploadCode.DISK_UNAVAILABLE, capacity.check_write, usage_id, config)
                capacity.release(usage_id, proof=AbsenceProof(usage_id, None, None, 0, True, True, True))
        with self.fs(10**12):
            self.error(UploadCode.USAGE_UNAVAILABLE, capacity.reserve, "large", size + 1, config, protocol=True)
        self.error(UploadCode.USAGE_UNAVAILABLE, capacity.usage, config)

    def test_floor_and_inodes(self) -> None:
        config = configuration(floor=10)
        budget = ThreadFileCapacity.disk_budget(100, 1)
        with self.fs(budget + 10):
            self.admitted(self.a, "exact", 100, config, protocol=False)
            self.a.check_write("exact", config)
        self.a.release("exact", proof=self.absent("exact"))
        for available, inodes in ((budget + 9, 1000), (budget + 10, 0)):
            with self.fs(available, inodes):
                self.error(UploadCode.DISK_UNAVAILABLE, self.a.reserve, "no", 100, config, protocol=False)
        with self.fs(budget + 10):
            self.error(UploadCode.DISK_UNAVAILABLE, self.a.reserve, "one-byte-more", 101, config, protocol=False)
        self.a.reserve("chunk-check", 1, config, protocol=False)
        with self.fs(0):
            self.error(UploadCode.DISK_UNAVAILABLE, self.a.check_write, "chunk-check", config)
        with self.fs(10**9, 0):
            self.error(UploadCode.DISK_UNAVAILABLE, self.a.check_write, "chunk-check", config)
        self.a.release("chunk-check", proof=self.absent("chunk-check"))
        with self.fs(budget + 9):
            self.error(UploadCode.DISK_UNAVAILABLE, self.a.reserve, "small", 100,
                       configuration(1, floor=10, policy="refuse_files_over_10_mib"), protocol=False)

        with self.fs(118):
            self.a.reserve("higher-floor", 1, configuration(floor=100), protocol=False)
            self.error(UploadCode.DISK_UNAVAILABLE, self.b.reserve, "lower-floor", 1,
                       configuration(floor=1), protocol=False)
        self.a.release("higher-floor", proof=self.absent("higher-floor"))

        threads = self.a.org_root / "threads"
        saved = threads.with_name("threads-original")
        threads.rename(saved)
        threads.symlink_to(self.b.org_root / "threads", target_is_directory=True)
        try:
            self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "changed-root", 1,
                       config, protocol=False)
        finally:
            threads.unlink()
            saved.rename(threads)

    def test_two_org_race(self) -> None:
        barrier = threading.Barrier(8)
        config = configuration(floor=10)
        budget = ThreadFileCapacity.disk_budget(100, 1)
        def writer(index: int) -> str:
            capacity = open_capacity(self.root, "alpha" if index % 2 == 0 else "beta")
            try:
                barrier.wait(timeout=5)
                capacity.reserve(f"race:{index}", 100, config, protocol=False)
                return "won"
            except UploadError as error:
                return str(error.code)
            finally:
                capacity.db._conn.close()
        with self.fs(budget + 10), concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(writer, range(8)))
        self.assertEqual(results.count("won"), 1, results)
        self.assertEqual(results.count("disk_capacity_unavailable"), 7, results)
        totals = [c.db._conn.execute("SELECT sum(reserved_bytes),sum(disk_reserved_bytes) "
                  "FROM thread_file_usage_v1 WHERE kind='reservation'").fetchone() for c in self.capacities]
        self.assertEqual(sum(row[0] or 0 for row in totals), 100)
        self.assertEqual(sum(row[1] or 0 for row in totals), budget)

    def test_replay_rollback_and_hold(self) -> None:
        config = configuration()
        self.a.reserve("one", 100, config, protocol=False)
        self.a.reserve("one", 100, config, protocol=False)
        self.error(UploadCode.CONFLICT, self.a.reserve, "one", 101, config, protocol=False)
        self.assertEqual(self.row("one")["reserved_bytes"], 100)
        path = self.a.org_root / "threads" / "part"
        path.write_bytes(b"x" * 40)
        self.publish("one", path, rollback=True)
        self.assertEqual(self.row("one")["materialized_bytes"], 0)
        self.assertEqual(self.row("one")["reserved_bytes"], 100)
        self.publish("one", path)
        row = self.row("one")
        self.assertEqual((row["reserved_bytes"], row["materialized_bytes"]), (60, 40))
        self.assertLess(row["disk_reserved_bytes"], row["initial_disk_bytes"])
        self.publish("one", path)
        self.assertEqual(self.row("one"), row)
        self.a.release("one", proof=None)
        self.assertEqual(self.row("one")["settlement"], "held")
        self.assertEqual(self.row("one")["reserved_bytes"], 60)
        self.error(UploadCode.HELD, self.a.check_write, "one", config)
        proof = self.absent("one")
        path.unlink()
        self.a.release("one", proof=proof)
        self.a.release("one", proof=proof)
        self.assertEqual(self.row("one")["released"], 1)
        self.error(UploadCode.CONFLICT, self.a.release, "one", proof=None)

    def test_materialize_caller_transaction_and_identity(self) -> None:
        self.a.reserve("tx", 100, configuration(), protocol=False)
        path = self.a.org_root / "threads" / "part"
        path.write_bytes(b"first")
        allocation = FileAllocation.from_stat(path.stat())
        self.error(UploadCode.CONFLICT, self.a.materialize, self.a.db._conn, "tx", allocation)
        self.publish("tx", path)
        self.assertEqual((self.scan(self.a, restart=True).used_bytes, self.a.inventory().reserved_bytes), (5, 95))
        # Count the observed extent and retain the old outstanding allowance.
        path.write_bytes(b"seven!!")
        self.assert_census(95)
        self.publish("tx", path)
        result = self.scan(self.a, restart=True)
        self.assertEqual((result.used_bytes, result.reserved_bytes), (7, 93))
        before = self.row("tx")
        with self.a.fenced(), self.a.db._lock:
            conn = self.a.db._conn
            conn.execute("BEGIN IMMEDIATE")
            changed = FileAllocation(allocation.device, allocation.inode + 1, 5, allocation.allocated_bytes)
            self.error(UploadCode.CONFLICT, self.a.materialize, conn, "tx", changed)
            self.assertTrue(conn.in_transaction)
            conn.rollback()
        self.assertEqual(self.row("tx"), before)
        path.write_bytes(b"final content")
        self.publish("tx", path, complete=True)
        self.assertEqual((self.row("tx")["reserved_bytes"], self.row("tx")["disk_reserved_bytes"]), (0, 0))
        self.scan(self.a, restart=True)
        self.assertEqual(self.a.inventory().used_bytes, 13)

    def test_killed_reservation_reopen(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=reserved_child, args=(str(self.root), child))
        process.start()
        try:
            self.assertTrue(parent.poll(10), "child did not commit reservation")
            self.assertEqual(parent.recv(), "reserved")
            process.kill()
            process.join(10)
            self.assertEqual(process.exitcode, -signal.SIGKILL)
            reopened = open_capacity(self.root, "alpha")
            try:
                self.assertEqual(reopened.inventory().reserved_bytes, 100)
                self.assertEqual(reopened._row(reopened.db._conn, "killed")["released"], 0)
            finally:
                reopened.db._conn.close()
        finally:
            if process.is_alive():
                process.kill()
                process.join(10)
            parent.close()
            child.close()

    def test_inventory_historical_links_and_cursor(self) -> None:
        threads = self.a.org_root / "threads"
        for name, content in (("founder", b"aa"), ("agent", b"bbb"), ("guest", b"cccc"), (".upload-staging/held", b"12345")):
            path = threads / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        os.link(threads / "founder", threads / "alias")
        (self.a.org_root / "artifacts").mkdir()
        (self.a.org_root / "artifacts" / "excluded").write_bytes(b"q" * 100)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True, batch_entries=1)
        reopened = open_capacity(self.root, "alpha")
        try:
            result = self.scan(reopened)
        finally:
            reopened.db._conn.close()
        self.assertEqual(result.used_bytes, 14)
        (threads / "symlink").symlink_to(threads / "founder")
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "unsafe", 1, configuration(), protocol=False)

    def test_inventory_replacement_and_writer(self) -> None:
        path = self.a.org_root / "threads" / "old"
        path.write_bytes(b"old")
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        changed = path.with_name("replacement")
        changed.write_bytes(b"new")
        changed.replace(path)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "changed", 1, configuration(), protocol=False)
        self.scan(self.a, restart=True)
        self.a.reserve("writer", 20, configuration(), protocol=False)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True, batch_entries=1)
        def writer() -> None:
            path.write_bytes(b"writer bytes")
            self.publish("writer", path)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(writer).result(timeout=5)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory)
        result = self.scan(self.a, restart=True)
        self.assertEqual((result.used_bytes, result.reserved_bytes), (12, 8))

    def test_inventory_bounds(self) -> None:
        path = self.a.org_root / "threads"
        # Real directory entries, not a lowered production bound.
        for index in range(100_001):
            (path / str(index)).touch()
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.assertEqual(self.a._row(self.a.db._conn, "@inventory")["complete"], 0)
        self.assertEqual(json.loads(self.a._row(self.a.db._conn, "@inventory")["cursor_json"])["phase"], "invalid")
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "too-many", 1, configuration(), protocol=False)
        # The time source represents >60 s spent in the real walk's first unit.
        with patch("runtime.infrastructure.thread_file_capacity.time.monotonic", side_effect=[0, 61, 61]):
            self.error(UploadCode.USAGE_UNAVAILABLE, self.b.inventory, restart=True)
        self.assertEqual(self.b._row(self.b.db._conn, "@inventory")["complete"], 0)
        self.assertEqual(json.loads(self.b._row(self.b.db._conn, "@inventory")["cursor_json"])["phase"], "invalid")

    @staticmethod
    def finish_legacy(result: Any) -> None:
        # Baseline compatibility permits the same permanent case on review head.
        custody = getattr(result, "custody", None)
        if custody is not None:
            custody.close()

    def test_reviewer_unconfigured_inflight(self) -> None:
        result = self.a.reserve("late-legacy", 100, historical_configuration(), protocol=False)
        self.assertFalse(result.enforced)
        try:
            for index in range(3):
                self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory,
                           restart=index == 0, batch_entries=1)
            (self.a.org_root / "threads" / "late").write_bytes(b"x" * 100)
            self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, batch_entries=1)
        finally:
            self.finish_legacy(result)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)
        self.error(UploadCode.QUOTA, self.a.reserve, "next", 1, configuration(50), protocol=False)

    def test_reviewer_replaced_private_root(self) -> None:
        for capacity, config in ((self.a, configuration()), (self.b, UploadConfiguration())):
            with self.fs(10**12):
                for protocol in (True, False):
                    capacity.reserve(f"replay:{protocol}", 1024, config, protocol=protocol)
                threads = capacity.org_root / "threads"
                for phase in ("complete", "incomplete"):
                    if phase == "incomplete":
                        self.error(UploadCode.USAGE_UNAVAILABLE, capacity.inventory,
                                   restart=True, batch_entries=1)
                        self.assertEqual(capacity._row(capacity.db._conn, "@inventory")["complete"], 0)
                    original = threads.stat()
                    saved = threads.with_name("old-threads")
                    threads.rename(saved)
                    threads.mkdir()
                    self.assertEqual(threads.stat().st_dev, original.st_dev)
                    self.assertNotEqual(threads.stat().st_ino, original.st_ino)
                    (threads / "replacement").write_bytes(b"x" * 100)
                    checks = {
                        "preflight": lambda: capacity.preflight(1024, config),
                        "usage": lambda: capacity.usage(config),
                        "inventory": lambda: capacity.inventory(),
                    }
                    for protocol in (True, False):
                        checks.update({
                            f"new:{protocol}": lambda protocol=protocol: capacity.reserve(
                                f"next:{phase}:{protocol}", 1024, config, protocol=protocol),
                            f"replay:{protocol}": lambda protocol=protocol: capacity.reserve(
                                f"replay:{protocol}", 1024, config, protocol=protocol),
                            f"write:{protocol}": lambda protocol=protocol: capacity.check_write(
                                f"replay:{protocol}", config),
                        })
                    for name, check in checks.items():
                        with self.subTest(policy=config.private_thread_storage.over_limit_policy,
                                          phase=phase, use=name):
                            self.error(UploadCode.USAGE_UNAVAILABLE, check)
                    threads.rename(threads.with_name(f"replacement-{phase}"))
                    saved.rename(threads)

    def reused_inode(self, *, reserve_next: bool = False) -> tuple[Path, AbsenceProof]:
        path = self.a.org_root / "threads" / "old"
        self.a.reserve("old", 100, configuration(), protocol=False)
        path.write_bytes(b"o" * 40)
        self.publish("old", path, complete=True)
        proof = self.absent("old")
        if reserve_next:
            self.a.reserve("new", 100, configuration(), protocol=False)
        inode = path.stat().st_ino
        path.unlink()
        replacement = path.with_name("unrelated-new-file")
        for attempt in range(512):
            replacement.write_bytes(b"n" * 100)
            if replacement.stat().st_ino == inode:
                return replacement, proof
            replacement.unlink()
        self.fail("VENUE_NO_REUSE: filesystem did not reuse inode in 512 allocations; proof unavailable")

    def test_reviewer_reused_inode_release(self) -> None:
        path, proof = self.reused_inode()
        self.assert_census(0)
        self.a.release("old", proof=proof)
        try:
            after = self.a.usage(configuration())
        except UploadError as error:
            self.assertEqual(error.code, UploadCode.USAGE_UNAVAILABLE)
            after = self.scan(self.a, restart=True)
        self.assertEqual(path.stat().st_size, 100)
        self.assertGreaterEqual(after.used_bytes, 100,
                                "release removed another file after inode reuse")

    def test_release_observed_allocation(self) -> None:
        path = self.a.org_root / "threads" / "observed"
        self.a.reserve("observed", 100, configuration(), protocol=False)
        path.write_bytes(b"x" * 40)
        self.publish("observed", path, complete=True)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 40)
        proof = self.absent("observed")
        path.unlink()
        self.a.release("observed", proof=proof)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.usage, configuration())
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 0)

    def test_inventory_rows_are_not_releasable(self) -> None:
        path = self.a.org_root / "threads" / "historical"
        path.write_bytes(b"x" * 100)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)
        rows = self.a.db._conn.execute("SELECT usage_id,device,inode,materialized_bytes "
            "FROM thread_file_usage_v1 WHERE kind='object' AND materialized_bytes>0").fetchall()
        self.assertEqual(len(rows), 1)
        usage_id, device, inode, size = rows[0]
        self.error(UploadCode.CONFLICT, self.a.release, usage_id,
                   proof=AbsenceProof(usage_id, device, inode, size, True, True, True))
        self.error(UploadCode.CONFLICT, self.a.check_write, usage_id, configuration())
        self.assertEqual(self.a.usage(configuration()).used_bytes, path.stat().st_size)

    def test_reused_inode_before_release(self) -> None:
        path, proof = self.reused_inode(reserve_next=True)
        # Unknown new inode retains its FULL allowance beside observed bytes.
        self.assert_census(100)
        replay = self.a.reserve("new", 100, configuration(), protocol=False)
        self.assertEqual((replay.used_bytes, replay.reserved_bytes), (100, 100))
        # Registering an inode under another active usage also refuses.
        self.error(UploadCode.CONFLICT, self.publish, "new", path, complete=True)
        self.a.release("old", proof=proof)
        self.publish("new", path, complete=True)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)

    def physical_bytes(self) -> int:
        """Independent filesystem oracle: one logical extent per physical inode."""
        files = {}
        for directory, _, names in os.walk(self.a.org_root / "threads", followlinks=False):
            for name in names:
                info = (Path(directory) / name).lstat()
                self.assertTrue(stat.S_ISREG(info.st_mode))
                files[(info.st_dev, info.st_ino)] = info.st_size
        return sum(files.values())

    def assert_census(self, reserved: int, *, exact: bool = True) -> Any:
        result = self.scan(self.a, restart=True)
        physical = self.physical_bytes()
        self.assertGreaterEqual(result.used_bytes, physical)
        if exact:
            self.assertEqual(result.used_bytes, physical)
        self.assertEqual(result.reserved_bytes, reserved)
        cached = self.a.usage(configuration())
        self.assertEqual((cached.used_bytes, cached.reserved_bytes),
                         (result.used_bytes, reserved))
        # A second admission must work even before another writer's inode receipt.
        self.probe_count += 1
        probe = f"census-probe:{self.probe_count}"
        admitted = self.a.reserve(probe, 1, configuration(), protocol=False)
        self.assertEqual(admitted.used_bytes, result.used_bytes)
        self.assertEqual(admitted.reserved_bytes, reserved + 1)
        self.a.release(probe, proof=self.absent(probe))
        return result

    def test_publication_rename_and_compensation(self) -> None:
        path = self.a.org_root / "threads" / ".upload-staging" / "operation" / "ready"
        self.a.reserve("ready", 100, configuration(), protocol=False)
        path.parent.mkdir(parents=True)
        path.touch()
        self.publish("ready", path)
        self.a.check_write("ready", configuration())
        path.write_bytes(b"x" * 40)
        self.publish("ready", path)
        self.publish("ready", path, complete=True)
        self.assert_census(0)
        target = self.a.org_root / "threads" / "THR-synthetic" / "attachments" / "attachment"
        target.parent.mkdir(parents=True)
        inode = path.stat().st_ino
        for source, destination in ((path, target), (target, path)):
            source.rename(destination)
            self.assertEqual(destination.stat().st_ino, inode)
            self.assert_census(0)
            self.a.check_write("ready", configuration())
        # Same extent replay after chmod/fsync needs no signature replacement.
        path.chmod(0o600)
        with path.open("rb") as stream:
            os.fsync(stream.fileno())
        self.publish("ready", path, complete=True)
        self.assert_census(0)

    def test_scan_between_running_receipts(self) -> None:
        path = self.a.org_root / "threads" / "running"
        self.a.reserve("running", 100, configuration(), protocol=False)
        path.touch()
        self.publish("running", path)
        path.write_bytes(b"first")
        self.publish("running", path)
        with path.open("ab") as stream:
            stream.write(b"mid")
        self.assert_census(95)  # size 8 will never appear in a receipt
        self.a.check_write("running", configuration())
        with path.open("ab") as stream:
            stream.write(b"++")
        self.publish("running", path)
        current = self.a.usage(configuration())
        self.assertEqual((current.used_bytes, current.reserved_bytes), (10, 90))
        self.a.check_write("running", configuration())
        self.assert_census(90)
        self.publish("running", path, complete=True)
        self.assert_census(0)

    def test_upload_capacity_lifecycle(self) -> None:
        self.check_upload_lifecycle("bound")

    def test_cancel_capacity_lifecycle(self) -> None:
        self.check_upload_lifecycle("cancel")

    def test_held_capacity_lifecycle(self) -> None:
        self.check_upload_lifecycle("held")

    def check_upload_lifecycle(self, outcome: str) -> None:
        threads = self.a.org_root / "threads"
        path = threads / ".upload-staging" / outcome / "part"
        self.a.reserve(outcome, 100, configuration(), protocol=False)
        self.assert_census(100)
        path.parent.mkdir(parents=True)
        path.touch(mode=0o600)
        self.assert_census(100)
        self.publish(outcome, path)
        self.assert_census(100)
        count = 0
        for chunk in (b"abc", b"defgh", b"ijklmnopq"):
            self.a.check_write(outcome, configuration())
            with path.open("ab") as stream:
                stream.write(chunk)
            self.assert_census(100 - count)
            count += len(chunk)
            self.publish(outcome, path)
            self.assert_census(100 - count)
        path.chmod(0o600)
        self.assert_census(100 - count)
        with path.open("rb") as stream:
            os.fsync(stream.fileno())
        self.assert_census(100 - count)
        if outcome == "bound":
            self.a.check_write(outcome, configuration())
            self.publish(outcome, path, complete=True)
            self.assert_census(0)
            ready = path.with_name("ready")
            bound = threads / "THR-synthetic" / "attachments" / outcome
            bound.parent.mkdir(parents=True, exist_ok=True)
            for source, destination in ((path, ready), (ready, bound),
                                        (bound, ready), (ready, bound)):
                source.rename(destination)
                self.assert_census(0)
            path = bound
        elif outcome == "held":
            self.a.release(outcome, proof=None)
            self.assert_census(100 - count)
            self.error(UploadCode.HELD, self.a.check_write, outcome, configuration())
        proof = self.absent(outcome)  # synthetic drained/no-reference owner
        path.unlink()
        # Until release, absent receipt bytes may conservatively remain.
        self.assert_census(0 if outcome == "bound" else 100 - count, exact=False)
        self.a.release(outcome, proof=proof)
        self.assert_census(0)

    def test_rename_during_inventory(self) -> None:
        threads = self.a.org_root / "threads"
        for direction in ("unvisited-to-visited", "visited-to-unvisited"):
            with self.subTest(direction=direction):
                a, b = threads / "a", threads / "b"
                a.mkdir(exist_ok=True)
                b.mkdir(exist_ok=True)
                source, target = ((b / "file", a / "file") if direction == "unvisited-to-visited"
                                  else (a / "file", b / "file"))
                source.write_bytes(b"x" * 40)
                # Root, then a; reverse case also observes a/file before moving.
                steps = 2 if direction == "unvisited-to-visited" else 3
                for index in range(steps):
                    self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory,
                               restart=index == 0, batch_entries=1)
                source.rename(target)
                for _ in range(32):
                    try:
                        result = self.a.inventory(batch_entries=1)
                    except UploadError as error:
                        self.assertEqual(error.code, UploadCode.USAGE_UNAVAILABLE)
                        if json.loads(self.row("@inventory")["cursor_json"])["phase"] == "invalid":
                            break
                    else:
                        self.assertEqual(result.used_bytes, self.physical_bytes())
                        break
                else:
                    self.fail("scan neither completed nor invalidated")
                self.assert_census(0)
                target.unlink()
                self.assert_census(0)

    def test_reused_inode_orderings(self) -> None:
        for writer in ("configured", "unconfigured", "historical"):
            for old_state in ("partial", "complete", "held"):
                for scanned in ("before-unlink", "after-unlink", "after-reuse", "after-release"):
                    for size in (10, 100):
                        with self.subTest(writer=writer, old_state=old_state, scanned=scanned, size=size):
                            case = CapacityChecks("test_limit_and_warning")
                            case.setUp()
                            try:
                                case.check_reuse_ordering(writer, old_state, scanned, size)
                            finally:
                                case.doCleanups()

    def check_reuse_ordering(self, writer: str, old_state: str, scanned: str, size: int) -> None:
        path = self.a.org_root / "threads" / "old"
        self.a.reserve("old", 100, configuration(), protocol=False)
        path.write_bytes(b"o" * 40)
        self.publish("old", path, complete=old_state == "complete")
        if old_state == "held":
            self.a.release("old", proof=None)
        old_reserved = 0 if old_state == "complete" else 60
        new_reserved = 100 if writer == "configured" else 0
        if new_reserved:
            self.a.reserve("new", 100, configuration(), protocol=False)
        proof, inode = self.absent("old"), path.stat().st_ino
        if scanned == "before-unlink":
            self.assert_census(old_reserved + new_reserved)
        path.unlink()
        if scanned == "after-unlink":
            self.assert_census(old_reserved + new_reserved, exact=False)
        legacy = (self.a.reserve("new", 100, historical_configuration(), protocol=False)
                  if writer == "unconfigured" else None)
        replacement = path.with_name("replacement")
        try:
            for _ in range(512):
                replacement.write_bytes(b"n" * size)
                if replacement.stat().st_ino == inode:
                    break
                replacement.unlink()
            else:
                self.fail("VENUE_NO_REUSE: ordering proof unavailable after 512 allocations")
        finally:
            if legacy is not None:
                self.finish_legacy(legacy)
        if scanned == "after-reuse":
            counted = self.assert_census(old_reserved + new_reserved, exact=size >= 40)
            self.assertEqual(counted.used_bytes, max(40, size))
        if new_reserved:
            # Neither partial nor terminal/held old allocations can share custody.
            self.error(UploadCode.CONFLICT, self.publish, "new", replacement, complete=True)
        self.a.release("old", proof=proof)
        if scanned == "after-reuse":
            try:
                current = self.a.usage(configuration())
            except UploadError as error:
                self.assertEqual(error.code, UploadCode.USAGE_UNAVAILABLE)
            else:
                self.assertGreaterEqual(current.used_bytes, self.physical_bytes())
        if scanned == "after-release":
            self.assert_census(new_reserved)
        if new_reserved:
            self.publish("new", replacement, complete=True)
        self.assert_census(0)

    def test_legacy_custody_crash(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=legacy_child, args=(str(self.root), child))
        process.start()
        try:
            self.assertTrue(parent.poll(10), "child did not obtain writer custody")
            self.assertEqual(parent.recv(), (False, True))
            for index in range(6):
                self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=index == 0)
            process.kill()
            process.join(10)
            self.assertEqual(process.exitcode, -signal.SIGKILL)
            self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)
        finally:
            if process.is_alive():
                process.kill()
                process.join(10)
            parent.close()
            child.close()

    def test_legacy_during_walk_and_unavailable_storage(self) -> None:
        entered, resume = threading.Event(), threading.Event()
        observe = self.a._observe
        calls = 0
        def during_walk(relative: str) -> Any:
            nonlocal calls
            calls += 1
            if calls == 2:
                entered.set()
                self.assertTrue(resume.wait(5))
            return observe(relative)
        with patch.object(self.a, "_observe", side_effect=during_walk):
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                scan = pool.submit(self.a.inventory, restart=True)
                self.assertTrue(entered.wait(5))
                try:
                    self.a.db._conn.execute("ALTER TABLE thread_file_usage_v1 RENAME TO unavailable_usage")
                    self.a.db._conn.commit()
                    with patch.object(self.a, "_fence_path", self.root / "missing" / "lock"):
                        result = self.admitted(self.a, "offline", 100, historical_configuration(), protocol=False)
                    self.assertFalse(result.enforced)
                    self.assertTrue(result.custody.recorded)
                    (self.a.org_root / "threads" / "offline").write_bytes(b"x" * 100)
                    self.finish_legacy(result)
                    self.a.db._conn.execute("ALTER TABLE unavailable_usage RENAME TO thread_file_usage_v1")
                    self.a.db._conn.commit()
                finally:
                    resume.set()
                self.error(UploadCode.USAGE_UNAVAILABLE, scan.result, timeout=5)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)
        # No custody file: legacy still writes, and inventory cannot be trusted.
        self.a._writers_path.unlink()
        self.a._writers_path.mkdir()
        result = self.a.reserve("no-lock", 1, historical_configuration(), protocol=False)
        self.assertFalse(result.enforced)
        self.assertFalse(result.custody.recorded)
        (self.a.org_root / "threads" / "no-lock").write_bytes(b"x")
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.finish_legacy(result)
        # P5/P10's required drain and explicit restart, after storage is restored.
        self.a._writers_path.rmdir()
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 101)

    def test_root_binding_during_scan_and_normal_additions(self) -> None:
        # Ordinary directory mtime and link-count changes do not replace root.
        threads = self.a.org_root / "threads"
        (threads / "subdir").mkdir()
        (threads / "ordinary").write_bytes(b"abc")
        self.admitted(self.a, "normal", 1, configuration(), protocol=False)
        self.a.release("normal", proof=self.absent("normal"))
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True, batch_entries=1)
        threads.rename(threads.with_name("old-threads"))
        threads.mkdir()
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, batch_entries=1)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 0)
        # Replacement after the final root verification is also refused.
        for index in range(3):
            self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory,
                       restart=index == 0, batch_entries=1)
        threads.rename(threads.with_name("verified-old-threads"))
        threads.mkdir()
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, batch_entries=1)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 0)
        # Replacement after out-of-fence traversal is caught at checkpoint too.
        original = self.a._observe
        calls = 0
        def replace_after_observation(relative: str) -> Any:
            nonlocal calls
            result = original(relative)
            calls += 1
            if calls == 2:
                threads.rename(threads.with_name("second-old-threads"))
                threads.mkdir()
            return result
        with patch.object(self.a, "_observe", side_effect=replace_after_observation):
            self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 0)

    def test_configuration_and_unreadable_peer(self) -> None:
        for index, raw in enumerate(({}, {"private_thread_storage": {"limit_bytes": "invalid"}},
                                     {"large_thread_uploads_enabled": False}, SHIPPED_POLICY)):
            config = UploadConfiguration.from_mapping(raw, legacy=True)
            self.assertEqual(config, UploadConfiguration())
            self.assertEqual(config.require_begin().limit_bytes, 50_000_000_000)
            with self.fs(10**12):
                result = self.a.reserve(f"legacy:{index}", 10_485_761, config, protocol=False)
            self.assertTrue(result.enforced)
        self.b.db._conn.execute("DROP TABLE thread_file_usage_v1")
        self.b.db._conn.commit()
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "peer", 1, UploadConfiguration(), protocol=False)

    def test_reserved_non_orgs_allow_preflight_and_reservation(self) -> None:
        for name in ("_pending", "_archive"):
            (self.root / "orgs" / name).mkdir()
        config = UploadConfiguration()
        with self.fs(10**12):
            for size in (SMALL_FILE_BYTES, 20 * 1024 * 1024):
                for action in ("preflight", "reserve"):
                    with self.subTest(size=size, action=action):
                        if action == "preflight":
                            result = self.a.preflight(size, config)
                        else:
                            usage_id = f"reserved-dir:{size}"
                            result = self.a.reserve(usage_id, size, config, protocol=True)
                            row = self.row(usage_id)
                            self.assertEqual((row["reserved_bytes"], row["requested_bytes"]), (size, size))
                            self.assertGreater(row["disk_reserved_bytes"], size)
                        self.assertTrue(result.enforced)
                        self.assertEqual(result.requested_bytes, size)

    def test_missing_org_database_refuses_with_bounded_warning(self) -> None:
        (self.root / "orgs" / "missing-db").mkdir()
        config = UploadConfiguration()
        with self.fs(10**12), patch("runtime.infrastructure.thread_file_capacity.time.monotonic", return_value=0) as clock:
            with self.assertLogs("runtime.infrastructure.thread_file_capacity", level="WARNING") as logs:
                for size in (SMALL_FILE_BYTES, 20 * 1024 * 1024):
                    for action in ("preflight", "reserve"):
                        with self.subTest(size=size, action=action):
                            if action == "preflight":
                                error = self.error(UploadCode.USAGE_UNAVAILABLE, self.a.preflight, size, config)
                            else:
                                error = self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve,
                                                   "missing-db", size, config, protocol=True)
                            self.assertEqual(error.status, 503)
                clock.return_value = 59
                self.error(UploadCode.USAGE_UNAVAILABLE, self.a.preflight, 1, config)
                self.assertEqual(len(logs.records), 1)
                clock.return_value = 60
                self.error(UploadCode.USAGE_UNAVAILABLE, self.a.preflight, 1, config)
            self.assertEqual([record.getMessage() for record in logs.records], [
                "Thread upload disk-ledger scan refused; reason=disk_ledger_unavailable"] * 2)
            self.assertTrue(all(record.levelname == "WARNING" and record.exc_info is None
                                for record in logs.records))
        self.assertEqual(self.a.db._conn.execute(
            "SELECT count(*) FROM thread_file_usage_v1 WHERE kind='reservation'").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
