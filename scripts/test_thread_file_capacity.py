"""Standalone A1 real-ledger capacity checks, disposable orgs only.

Run: uv run --frozen python scripts/test_thread_file_capacity.py -v
No live daemon, retired test suite, or upload lifecycle is exercised.
"""
from __future__ import annotations

import concurrent.futures
import json
import multiprocessing
import os
import signal
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.infrastructure.thread_file_capacity import (
    AbsenceProof, CapacityRefusal, FileAllocation, SMALL_FILE_BYTES, ThreadFileCapacity,
    UploadCode, UploadConfiguration, UploadError,
)
from runtime.infrastructure.thread_file_operations import install_thread_file_schema


def configuration(limit: int = 30_000_000, *, policy: str = "refuse_all_new_files",
                  floor: int = 4096, enabled: bool = True) -> UploadConfiguration:
    return UploadConfiguration.from_mapping({"private_thread_storage": {
        "limit_bytes": limit, "warning_bytes": limit - 1, "over_limit_policy": policy},
        "private_thread_free_disk_floor_bytes": floor, "large_thread_uploads_enabled": enabled})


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
    result = capacity.reserve("legacy-killed", 100, UploadConfiguration(), protocol=False)
    (capacity.org_root / "threads" / "legacy-killed").write_bytes(b"x" * 100)
    pipe.send((result.enforced, result.custody.recorded))
    signal.pause()


class CapacityChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="capacity-a1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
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
        # Unreceipted growth is indistinguishable from inode reuse. Refuse
        # instead of discounting another allocation against this reservation.
        path.write_bytes(b"seven!!")
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory)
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
        result = self.a.reserve("late-legacy", 100, UploadConfiguration(), protocol=False)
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
        self.a.reserve("replay", 1, configuration(), protocol=False)
        threads = self.a.org_root / "threads"
        threads.rename(threads.with_name("old-threads"))
        threads.mkdir()
        (threads / "replacement").write_bytes(b"x" * 100)
        checks = (
            lambda: self.a.reserve("next", 1, configuration(50), protocol=False),
            lambda: self.a.reserve("replay", 1, configuration(), protocol=False),
            lambda: self.a.usage(configuration()),
            lambda: self.a.check_write("replay", configuration()),
            lambda: self.a.inventory(),
        )
        for index, check in enumerate(checks):
            with self.subTest(use=index):
                self.error(UploadCode.USAGE_UNAVAILABLE, check)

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
        # Completing here may conservatively refuse the ambiguous allocation.
        try:
            self.scan_once_to_completion()
        except UploadError as error:
            self.assertEqual(error.code, UploadCode.USAGE_UNAVAILABLE)
        self.a.release("old", proof=proof)
        try:
            after = self.a.usage(configuration())
        except UploadError as error:
            self.assertEqual(error.code, UploadCode.USAGE_UNAVAILABLE)
            after = self.scan(self.a, restart=True)
        self.assertEqual(path.stat().st_size, 100)
        self.assertGreaterEqual(after.used_bytes, 100,
                                "release removed another file after inode reuse")

    def scan_once_to_completion(self) -> Any:
        # Small tree: bounded attempts, allowing a deliberate unsafe-epoch refusal.
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        return self.a.inventory()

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
        # Admission cannot discount the new occupant against old usage.
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory, restart=True)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.inventory)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "new", 100,
                   configuration(), protocol=False)
        # Registering an inode under another active usage also refuses.
        self.error(UploadCode.CONFLICT, self.publish, "new", path, complete=True)
        self.a.release("old", proof=proof)
        self.publish("new", path, complete=True)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 100)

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
                        result = self.admitted(self.a, "offline", 100, UploadConfiguration(), protocol=False)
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
        result = self.a.reserve("no-lock", 1, UploadConfiguration(), protocol=False)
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
        results = []
        for raw in ({}, {"private_thread_storage": {"limit_bytes": "invalid"}}):
            legacy = UploadConfiguration.from_mapping(raw, legacy=True)
            result = self.a.reserve("legacy", 100, legacy, protocol=False)
            results.append(result)
            self.assertFalse(result.enforced)
            self.error(UploadCode.UNCONFIGURED, self.a.reserve, "new", 100, legacy, protocol=True)
        path = self.a.org_root / "threads" / "unenforced"
        path.write_bytes(b"legacy")
        for result in results:
            self.finish_legacy(result)
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "later", 1, configuration(), protocol=False)
        self.assertEqual(self.scan(self.a, restart=True).used_bytes, 6)
        off = configuration(enabled=False)
        self.error(UploadCode.DISABLED, self.a.reserve, "off", 1, off, protocol=True)
        self.assertTrue(self.a.reserve("legacy-off", 1, off, protocol=False).enforced)
        self.b.db._conn.execute("DROP TABLE thread_file_usage_v1")
        self.b.db._conn.commit()
        self.error(UploadCode.USAGE_UNAVAILABLE, self.a.reserve, "peer", 1, configuration(), protocol=False)


if __name__ == "__main__":
    unittest.main()
