"""Standalone P4 component checks; no daemon, live org or retired-suite imports.

Run: uv run --frozen python scripts/test_thread_file_uploads.py -v
This checkpoint does not exercise retained staging or begin-to-Ready uploads.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import threading
import tracemalloc
import unittest
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from runtime.infrastructure.thread_file_operations import (
    CHUNK_BYTES, MAX_FILE_BYTES, UploadCode, UploadConfiguration, UploadDestination,
    UploadError, UploadOwner, UploadSchemaError, WholeFileCheck,
    install_thread_file_schema, validate_thread_file_schema,
)
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.matching import BLOCK_BYTES, Snapshot
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import OrgSecrets, _STORES


class UploadComponents(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="thread-file-components-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.conn = sqlite3.connect(self.root / "synthetic.db")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.conn.close)
        self.db = SimpleNamespace(_conn=self.conn, _lock=threading.RLock())

    def error(self, code: UploadCode, call: Callable[..., object], *args: Any, **kwargs: Any) -> None:
        with self.assertRaises(UploadError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), str(code))

    def checker(self, *, values: tuple[bytes, ...] = (), size: int | None = None,
                mime: str | None = None, name: str = "synthetic.bin") -> WholeFileCheck:
        return WholeFileCheck(Snapshot(7, "available", tuple(values)), name, mime, size)

    def test_capacity_configuration_gate(self) -> None:
        """No numeric defaults; missing/invalid capacity precedes the off switch."""
        self.error(UploadCode.UNCONFIGURED, UploadConfiguration().require_begin)
        capacity = {"limit_bytes": 123_456, "warning_bytes": 123_455,
                    "over_limit_policy": "refuse_all_new_files"}
        complete = {"private_thread_storage": capacity, "private_thread_free_disk_floor_bytes": 1}
        for field, bad_values in (("limit_bytes", (True, "123456", 0, -1, 1.5)),
                                  ("warning_bytes", (False, "0", -1, 123_457)),
                                  ("over_limit_policy", ("unknown", True))):
            for bad in bad_values:
                with self.subTest(field=field, kind=type(bad).__name__):
                    self.error(UploadCode.UNCONFIGURED, UploadConfiguration.from_mapping,
                               {**complete, "private_thread_storage": {**capacity, field: bad}})
        for floor in (True, "1", 0, -1, 1.5):
            self.error(UploadCode.UNCONFIGURED, UploadConfiguration.from_mapping,
                       {**complete, "private_thread_free_disk_floor_bytes": floor})
        self.error(UploadCode.UNCONFIGURED, UploadConfiguration.from_mapping,
                   {**complete, "large_thread_uploads_enabled": "true"})
        self.error(UploadCode.UNCONFIGURED, UploadConfiguration.from_mapping,
                   {**complete, "unknown": 1})
        for raw in ({"large_thread_uploads_enabled": True},
                    {"private_thread_storage": capacity},
                    {"private_thread_free_disk_floor_bytes": 1}):
            self.error(UploadCode.UNCONFIGURED, UploadConfiguration.from_mapping(raw).require_begin)
        self.error(UploadCode.DISABLED, UploadConfiguration.from_mapping(complete).require_begin)
        enabled = UploadConfiguration.from_mapping({**complete, "large_thread_uploads_enabled": True})
        self.assertEqual(enabled.require_begin().limit_bytes, 123_456)
        self.assertIsNone(UploadConfiguration().private_thread_storage)
        self.assertIsNone(UploadConfiguration().private_thread_free_disk_floor_bytes)

    def test_typed_owner_and_destination(self) -> None:
        """Closed immutable binding stores a historical invocation ID, never its token."""
        for owner in ({"actor_id": "agent-id", "kind": "task", "task_id": "TASK-1"},
                      {"actor_id": "agent-id", "kind": "invocation", "proof_thread_id": "THR-1"},
                      {"actor_id": "founder", "kind": "founder", "session_id": "synthetic-session"},
                      {"actor_id": "agent-id", "kind": "invocation", "proof_thread_id": "THR-1",
                       "invocation_id": True},
                      {"actor_id": "agent-id", "kind": "invocation", "proof_thread_id": "THR-1",
                       "invocation_id": 3, "invocation_token": "synthetic-proof"}):
            with self.assertRaises(ValidationError):
                UploadOwner.model_validate(owner)
        task = UploadOwner(actor_id="agent-id", kind="task", task_id="TASK-1", session_id="synthetic-session")
        with self.assertRaises(ValidationError):
            task.session_id = "other-session"
        invocation = UploadOwner(actor_id="agent-id", kind="invocation", proof_thread_id="THR-1", invocation_id=3)
        self.assertEqual(invocation.invocation_id, 3)
        draft = str(uuid4())
        destination = UploadDestination(kind="compose", draft_id=draft, recipients=("z-id", "a-id"))
        self.assertEqual(destination.recipients, ("a-id", "z-id"))
        for fields in ({"recipients": ("same", "same")}, {"recipients": ()},
                       {"recipients": ("é",)}, {"recipients": ("x" * 201,)},
                       {"recipients": ("id",), "thread_id": "THR-1"}):
            with self.assertRaises(ValidationError):
                UploadDestination(kind="compose", draft_id=draft, **fields)

    def test_closed_error_envelopes(self) -> None:
        """Only busy/unavailable/disk errors can be retryable after certain effect status."""
        retryable = {"upload_busy", "store_unavailable", "usage_unavailable",
                     "disk_capacity_unavailable", "disk_full"}
        status = {
            400: {"invalid_request", "invalid_order"},
            401: {"authentication_required", "proof_invalid"},
            403: {"not_participant", "operation_owner_mismatch"},
            404: {"operation_not_found"},
            409: {"operation_conflict", "chunk_conflict", "source_changed", "proof_consumed",
                  "thread_not_open", "operation_not_ready"},
            410: {"operation_expired"},
            413: {"attachment_too_large", "attachment_quota_exceeded"},
            422: {"too_many_attachments", "invalid_metadata"},
            429: {"upload_busy"},
            503: {"store_unavailable", "large_uploads_disabled", "capacity_unconfigured",
                  "usage_unavailable", "disk_capacity_unavailable", "operation_held"},
            507: {"disk_full"},
        }
        self.assertEqual({str(code) for code in UploadCode}, set.union(*status.values()))
        for code in UploadCode:
            error = UploadError(code)
            self.assertIn(str(code), status[error.status])
            self.assertEqual(error.detail(), {"code": str(code), "max_bytes": 1_000_000_000
                                             if str(code) == "attachment_too_large" else None, "retryable": False})
            self.assertEqual(error.detail(certain=True)["retryable"], str(code) in retryable)

    def test_additive_schema(self) -> None:
        """Fresh/idempotent, rollback on mismatch, and read-only validation."""
        self.conn.execute("CREATE TABLE old_rows (id TEXT PRIMARY KEY, payload TEXT)")
        self.conn.execute("INSERT INTO old_rows VALUES ('original','synthetic')")
        self.conn.commit()
        install_thread_file_schema(self.db)
        schema = list(self.conn.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name"))
        install_thread_file_schema(self.db)
        self.assertEqual(list(self.conn.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name")), schema)
        self.assertEqual(list(self.conn.execute("SELECT * FROM old_rows")), [("original", "synthetic")])
        names = {row[0] for row in self.conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.assertEqual(names, {"old_rows", "thread_file_operations_v1", "thread_file_usage_v1"})
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(thread_file_operations_v1)")}
        self.assertTrue({"send_id", "pinned_send_id", "thread_id", "message_seq", "invocation_id"} <= columns)
        self.assertFalse({"token", "invocation_token", "bearer"} & columns)
        # SQL NULL must not bypass the before-clean metadata group constraint.
        base = {"operation_id": str(uuid4()), "actor_id": "founder", "proof_kind": "founder",
                "destination_json": "{}", "draft_id": str(uuid4()), "state": "checking", "revision": 0,
                "created_at": 1.0, "last_byte_at": 1.0, "expires_at": 2.0, "reserved_bytes": 1,
                "check_bytes": 0, "store_bytes": 0, "create_intent": 0, "cleanup_state": "none",
                "cancel_requested": 0}
        for authored in ("metadata_json", "manifest", "sha256", "attachment_id", "size_bytes", "inode"):
            values = {**base, authored: b"synthetic" if authored == "manifest" else 1 if authored == "size_bytes" else "synthetic"}
            with self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute("INSERT INTO thread_file_operations_v1 (" + ",".join(values) + ") VALUES (" +
                                  ",".join("?" for _ in values) + ")", tuple(values.values()))
            self.conn.rollback()
        with sqlite3.connect(f"file:{self.root / 'synthetic.db'}?mode=ro", uri=True) as readonly:
            validate_thread_file_schema(readonly)
            self.assertEqual(readonly.total_changes, 0)
        self.conn.execute("CREATE TRIGGER unexpected AFTER DELETE ON thread_file_usage_v1 BEGIN SELECT 1; END")
        self.conn.commit()
        changed = list(self.conn.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name"))
        with self.assertRaises(UploadSchemaError):
            install_thread_file_schema(self.db)
        self.assertEqual(list(self.conn.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name")), changed)
        with sqlite3.connect(self.root / "partial.db") as partial:
            partial.execute("CREATE TABLE thread_file_operations_v1(operation_id TEXT PRIMARY KEY)")
            partial.commit()
            with self.assertRaises(UploadSchemaError):
                install_thread_file_schema(SimpleNamespace(_conn=partial, _lock=threading.RLock()))
            self.assertIsNone(partial.execute("SELECT 1 FROM sqlite_schema WHERE name='thread_file_usage_v1'").fetchone())
        # A caller-owned transaction must not be committed or rolled back.
        self.conn.execute("BEGIN")
        with self.assertRaises(UploadSchemaError):
            install_thread_file_schema(self.db)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()

    def test_org_initialization_hook(self) -> None:
        """Real OrgState installs; generic Database and read-only opens do not."""
        from runtime.config import Settings
        from runtime.daemon.org_state import OrgState
        from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
        from runtime.infrastructure.thread_message_operations import validate_send_schema

        root = self.root / "runtime" / "orgs" / "scratch"
        (root / "org" / "agents").mkdir(parents=True)
        (root / "org" / "teams.yaml").write_text("teams: {}\n")
        (root / "org" / "config.yaml").write_text("reviewer_agents: []\n")
        home = self.root / "synthetic-home"
        home.mkdir()
        with (patch.dict(os.environ, {"HAPPYRANCH_DAEMON_HOME": str(home)}),
              patch.object(OSKeyring, "read", return_value=None)):
            db = initialize_fresh_org_database(root / "happyranch.db", expected_org_slug="scratch")
            self.assertIsNone(db._conn.execute("SELECT 1 FROM sqlite_schema WHERE name='thread_file_operations_v1'").fetchone())
            db.close()
            state = OrgState.load(slug="scratch", root=root, settings=Settings())
            try:
                self.assertIsNotNone(state.db._conn.execute("SELECT 1 FROM sqlite_schema WHERE name='thread_file_operations_v1'").fetchone())
                validate_thread_file_schema(state.db._conn)
                self.assertEqual(state.db._conn.execute("SELECT COUNT(*) FROM thread_file_operations_v1").fetchone()[0], 0)
                # The integrated P5 reference checker owns both send tables.
                validate_send_schema(state.db._conn)
                state.db._conn.execute("DROP INDEX thread_file_operations_v1_expiry")
                state.db._conn.commit()
            finally:
                state.close()
            with self.assertRaises(UploadSchemaError):
                OrgState.load(slug="scratch", root=root, settings=Settings())

    def test_whole_file_secret_admission(self) -> None:
        """Real matching across both boundaries; no component content persistence."""
        install_thread_file_schema(self.db)
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        for value in (b"synthetic-split-value", "空白\r\nvalue".encode(), b"z" * 65_536):
            for boundary in (BLOCK_BYTES, CHUNK_BYTES):
                for split in (1, len(value) - 1):
                    for mime in ("text/plain", "application/octet-stream"):
                        with self.subTest(boundary=boundary, split=split, mime=mime, length=len(value)):
                            payload = b"x" * (boundary - split) + value + b"suffix"
                            check = self.checker(values=(value,), mime=mime)
                            with self.assertRaises(SecretError) as caught:
                                for index, offset in enumerate(range(0, len(payload), CHUNK_BYTES)):
                                    check.add(index, payload[offset:offset + CHUNK_BYTES])
                            self.assertEqual(caught.exception.code, "org_secret_content_refused")
                            self.error(UploadCode.EXPIRED, check.checked, 0, hashlib.sha256(b"").hexdigest())
                            self.assertEqual(len(check._carry), 0)
        one_byte = self.checker(values=(b"\xff",))
        with self.assertRaises(SecretError):
            one_byte.add(0, b"x\xff")
        independent = self.checker(values=(b"abcdef",), name="abc", mime="def")
        independent.checked(0, hashlib.sha256(b"").hexdigest())
        for name in ("", "x" * 201, "a/b", "a\\b", "a\tb", "\ud800"):
            self.error(UploadCode.INVALID_METADATA, self.checker, name=name)
        for mime in ("é", "x" * 256, "text/plain\r\n", 1):
            self.error(UploadCode.INVALID_METADATA, self.checker, mime=mime)
        with self.assertRaises(SecretError):
            self.checker(values=(b"text/plain",), name="document.txt")
        self.assertEqual(sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")), before)
        for table in ("thread_file_operations_v1", "thread_file_usage_v1"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        print("pre-clean component census: unchanged files; operation rows=0; usage rows=0", flush=True)

        # An actual encrypted synthetic store establishes pinned revisions,
        # unavailable vs locked and retained-key behavior; no OS keyring call.
        keys = {}
        locked = [False]

        def read(backend: OSKeyring) -> bytes | None:
            if locked[0]:
                raise SecretError("key_locked", 423)
            return keys.get(backend.account)

        def create(backend: OSKeyring) -> bytes:
            keys[backend.account] = b"s" * 32
            return keys[backend.account]

        with ExitStack() as stack:
            stack.enter_context(patch.object(OSKeyring, "read", read))
            stack.enter_context(patch.object(OSKeyring, "create", create))
            secret_root = self.root / "synthetic-org"
            secret_root.mkdir()
            store = OrgSecrets(secret_root)
            _STORES[secret_root.resolve()] = store
            self.addCleanup(_STORES.pop, secret_root.resolve(), None)
            old_value = "synthetic-old-needle"
            store.mutate("create", "SYNTHETIC_VALUE", old_value, str(uuid4()))
            pinned = WholeFileCheck.from_org(secret_root, display_name="synthetic.bin", content_type=None, declared_size=None)
            store.mutate("replace", "SYNTHETIC_VALUE", "synthetic-new-needle", str(uuid4()))
            store.mutate("delete", "SYNTHETIC_VALUE", None, str(uuid4()))
            with self.assertRaises(SecretError):
                pinned.add(0, old_value.encode())
            store.mutate("create", "SYNTHETIC_VALUE", old_value, str(uuid4()))
            usable = WholeFileCheck.from_org(secret_root, display_name="synthetic.bin", content_type=None, declared_size=1)
            with patch.object(store, "_read", side_effect=SecretError("store_unavailable", 503)):
                usable.add(0, b"x")
                receipt = usable.checked(1, hashlib.sha256(b"x").hexdigest())
                self.assertEqual(receipt.snapshot_availability, "available")
                with self.assertRaises(SecretError) as caught:
                    WholeFileCheck.from_org(secret_root, display_name="synthetic.bin", content_type=None, declared_size=None)
                self.assertEqual(caught.exception.code, "store_unavailable")
            locked[0] = True
            self.assertEqual(store.content_snapshot().availability, "available")
            with self.assertRaises(SecretError):
                WholeFileCheck(store.content_snapshot(), "synthetic.bin", None).add(0, old_value.encode())
            cold = OrgSecrets(secret_root)
            gap = WholeFileCheck(cold.content_snapshot(), "synthetic.bin", None)
            gap.add(0, old_value.encode())
            self.assertEqual(gap.checked(len(old_value), hashlib.sha256(old_value.encode()).hexdigest()).snapshot_availability,
                             "key_locked")
        self.error(UploadCode.STORE_UNAVAILABLE, WholeFileCheck, Snapshot(0, "store_unavailable", ()), "synthetic.bin", None)
        for values in ((b"x" * 65_537,), (b"x",) * 129, (b"x" * 65_536,) * 3):
            self.error(UploadCode.STORE_UNAVAILABLE, WholeFileCheck, Snapshot(0, "available", values), "synthetic.bin", None)

    def test_pass_one_identity_and_manifest(self) -> None:
        """Sequential replay and whole-count/hash fence; pass 2 verifies before write."""
        data = b"x" * CHUNK_BYTES
        tail = b"tail"
        check = self.checker(size=len(data) + len(tail))
        self.error(UploadCode.INVALID_ORDER, check.add, 1, tail)
        self.assertTrue(check.add(0, data))
        self.assertFalse(check.add(0, data))
        self.assertEqual(check.byte_count, CHUNK_BYTES)
        self.assertTrue(check.add(1, tail))
        self.assertFalse(check.add(1, tail))
        self.error(UploadCode.INVALID_ORDER, check.add, 2, b"later")
        digest = hashlib.sha256(data + tail).hexdigest()
        receipt = check.checked(len(data) + len(tail), digest)
        self.assertIs(receipt, check.checked(len(data) + len(tail), digest))
        self.assertEqual((receipt.size_bytes, len(receipt.manifest)), (len(data) + len(tail), 72))
        receipt.verify_chunk(0, data)
        receipt.verify_chunk(1, tail)
        self.error(UploadCode.SOURCE_CHANGED, receipt.verify_chunk, 0, b"y" + data[1:])
        self.error(UploadCode.SOURCE_CHANGED, receipt.verify_chunk, 1, b"tails")
        self.error(UploadCode.SOURCE_CHANGED, receipt.verify_chunk, 1, bytearray(tail))
        self.error(UploadCode.INVALID_ORDER, receipt.verify_chunk, 2, b"anything")
        self.error(UploadCode.INVALID_ORDER, check.add, 0, data)
        changed = self.checker()
        changed.add(0, data)
        self.error(UploadCode.CHUNK_CONFLICT, changed.add, 0, b"y" + data[1:])
        self.error(UploadCode.EXPIRED, changed.add, 1, tail)
        for count, digest in ((1, hashlib.sha256(b"z").hexdigest()), (0, hashlib.sha256(tail).hexdigest())):
            check = self.checker()
            check.add(0, tail)
            self.error(UploadCode.SOURCE_CHANGED, check.checked, count, digest)
        check = self.checker(size=2)
        check.add(0, b"x")
        self.error(UploadCode.SOURCE_CHANGED, check.checked, 1, hashlib.sha256(b"x").hexdigest())
        check = self.checker(size=1)
        self.error(UploadCode.SOURCE_CHANGED, check.add, 0, b"xx")
        for bad in (True, "1", -1):
            self.error(UploadCode.INVALID_REQUEST, self.checker().add, bad, b"x")

    def test_pass_one_size_and_memory(self) -> None:
        """Actual 1 GB scanned in RAM with compact state; no retained-file claim."""
        self.error(UploadCode.TOO_LARGE, self.checker, size=1_000_000_001)
        for bad in (True, "1", -1):
            self.error(UploadCode.INVALID_REQUEST, self.checker, size=bad)
        self.error(UploadCode.INVALID_REQUEST, self.checker().add, 0, b"x" * (CHUNK_BYTES + 1))
        for size in (0, 1, 10 * 1024 * 1024, 100_000_000, 999_999_999, 1_000_000_000):
            with self.subTest(size=size):
                tracemalloc.start()
                check = self.checker()
                digest = hashlib.sha256()
                block = b"x" * CHUNK_BYTES
                for index, offset in enumerate(range(0, size, CHUNK_BYTES)):
                    part = block[:min(CHUNK_BYTES, size - offset)]
                    digest.update(part)
                    check.add(index, part)
                receipt = check.checked(size, digest.hexdigest())
                _, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                self.assertEqual(receipt.size_bytes, size)
                self.assertLessEqual(len(receipt.manifest), 477 * 36)
                self.assertLess(peak, 8 * 1024 * 1024)
                print(f"pass-one-only size={size} peak_python_bytes={peak} manifest_bytes={len(receipt.manifest)}", flush=True)
        # Count the true first byte over the maximum without declaring length.
        check = self.checker()
        block = b"x" * CHUNK_BYTES
        full_chunks, remainder = divmod(1_000_000_000, CHUNK_BYTES)
        for index in range(full_chunks):
            check.add(index, block)
        self.error(UploadCode.TOO_LARGE, check.add, full_chunks, b"x" * (remainder + 1))
        self.error(UploadCode.EXPIRED, check.checked, MAX_FILE_BYTES, "0" * 64)

class AllocationGaugeCases(unittest.IsolatedAsyncioTestCase):
    """Focused standalone checks of real owners, health wire and sampler."""

    def test_peak_alias_copy_and_exactly_once_release(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge, DOMAINS
        counter = AllocationGauge()
        original = bytearray(b"abcd")
        with counter.lease("upload_ingress") as old:
            old.buffers(original, original)
            self.assertEqual(counter.snapshot()["current_bytes"], 4)
            with counter.lease("upload_processing") as borrowed:
                borrowed.buffers(original)
                self.assertEqual(counter.snapshot()["current_bytes"], 4)
                copied = bytes(original)
                with counter.lease("upload_ingress") as new:
                    new.buffers(copied)
                    self.assertEqual(counter.snapshot()["current_bytes"], 8)
                    old.close()
                    old.close()
                    self.assertEqual(counter.snapshot()["current_bytes"], 8)
                self.assertEqual(counter.snapshot()["current_bytes"], 4)
            self.assertEqual(counter.snapshot()["current_bytes"], 0)
        observation = counter.snapshot()
        self.assertEqual(observation["peak_bytes"], 8)
        self.assertEqual(set(observation["domains"]), set(DOMAINS))
        self.assertEqual(sum(item["current_bytes"] for item in observation["domains"].values()), 0)
        with self.assertRaises(ValueError):
            counter.lease("unbounded-domain")
        # Mutable storage updates its one record, and snapshots cannot mutate it.
        with counter.lease("bookkeeping") as value:
            value.buffers(original)
            original.extend(b"ef")
            value.buffers(original)
            self.assertEqual(counter.snapshot()["current_bytes"], 6)
            counter.snapshot()["domains"].clear()
        self.assertEqual(counter.snapshot()["current_bytes"], 0)
        self.assertEqual(counter._buffers, {})  # no live-buffer history at idle

    def test_threaded_close_and_exception_balance(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge
        counter = AllocationGauge()
        allocation = counter.lease("stream_read")
        allocation.resize(17)
        barrier = threading.Barrier(9)
        def release() -> None:
            barrier.wait()
            allocation.close()
        workers = [threading.Thread(target=release) for _ in range(8)]
        for worker in workers:
            worker.start()
        barrier.wait()
        for worker in workers:
            worker.join(2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(counter.snapshot()["current_bytes"], 0)

        # Collect real cyclic leases on the very thread holding the real lock.
        # A child bounds the pre-fix deadlock without leaving a stuck GC thread.
        for operation in ("snapshot", "resize", "buffers", "close"):
            with self.subTest(finalizer_before=operation):
                source = textwrap.dedent("""
                    import gc
                    import sys
                    from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge

                    gc.disable()
                    counter = AllocationGauge()
                    payload = bytearray(b"alias")
                    numeric = counter.lease("upload_ingress")
                    numeric.resize(17)
                    original = counter.lease("stream_read")
                    original.buffers(payload)
                    alias = counter.lease("send_scan")
                    alias.buffers(payload, payload)
                    survivor = counter.lease("bookkeeping")
                    survivor.buffers(b"abc")
                    survivor.resize(3)  # numeric accounting forgets held buffers
                    cycle = [numeric, original]
                    cycle.append(cycle)
                    del numeric, original, cycle
                    with counter._lock:
                        gc.collect()
                    operation = sys.argv[1]
                    expected = {"snapshot": 8, "resize": 12, "buffers": 7, "close": 5}[operation]
                    if operation == "resize":
                        survivor.resize(7)
                    elif operation == "buffers":
                        survivor.buffers(b"xx")
                    else:
                        getattr(survivor if operation == "close" else counter, operation)()
                    # Check before another snapshot can mask a missing drain.
                    assert sum(counter._current.values()) == expected, counter._current
                    assert counter._buffers[id(payload)] == ("stream_read", 5, 1)
                    observation = counter.snapshot()
                    assert observation["current_bytes"] == expected, observation
                    assert observation["peak_bytes"] == 25, observation
                    assert observation["domains"]["stream_read"]["current_bytes"] == 5
                    assert observation["domains"]["send_scan"]["current_bytes"] == 0
                    gc.collect()
                    alias.close()
                    alias.close()
                    survivor.close()
                    survivor.close()
                    inactive = counter.lease()
                    inactive.resize(123)
                    inactive.buffers(payload)
                    del inactive
                    assert counter.snapshot()["current_bytes"] == 0
                    assert counter._buffers == {}
                    print(operation, "same-thread finalization and accounting PASS")
                """)
                try:
                    result = subprocess.run([sys.executable, "-c", source, operation],
                                            capture_output=True, text=True, timeout=5)
                except subprocess.TimeoutExpired:
                    self.fail(f"{operation}: same-thread lease finalizer deadlocked under gauge lock")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                print(result.stdout.strip())

        # Automatic cyclic GC must run inside the actual snapshot construction.
        # The callback observes that boundary; it never releases or edits owners.
        source = textwrap.dedent("""
            import gc
            import sys
            from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge

            gc.disable()
            gc.collect()
            counter = None
            events = []
            def on_gc(phase, info):
                if phase == "start" and counter is not None:
                    frame = sys._getframe(1)
                    events.append((frame.f_code.co_name, counter._lock.locked()))
            gc.callbacks.append(on_gc)
            gc.collect()
            events.clear()
            counter = AllocationGauge()
            lease = counter.lease("bookkeeping")
            lease.buffers(bytearray(17))
            cycle = [lease]
            cycle.append(cycle)
            del lease, cycle
            gc.set_threshold(gc.get_count()[0] + 1, 1_000_000, 1_000_000)
            gc.enable()
            observation = counter.snapshot()
            gc.disable()
            gc.callbacks.remove(on_gc)
            assert events == [("snapshot", True)], events
            assert observation["current_bytes"] == 0, observation
            assert observation["peak_bytes"] == 17, observation
            assert all(value["current_bytes"] == 0 for value in observation["domains"].values())
            assert observation["domains"]["bookkeeping"]["peak_bytes"] == 17
            assert counter._pending.empty()
            assert counter._buffers == {}
            print("snapshot in-construction cyclic GC and fresh accounting PASS")
        """)
        try:
            result = subprocess.run([sys.executable, "-c", source],
                                    capture_output=True, text=True, timeout=5)
        except subprocess.TimeoutExpired:
            self.fail("snapshot: in-construction cyclic GC deadlocked under gauge lock")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        print(result.stdout.strip())
        self.assertEqual(counter.snapshot()["peak_bytes"], 17)
        active, finish = threading.Barrier(9), threading.Barrier(9)
        def own(index: int) -> None:
            with counter.lease("upload_processing") as held:
                held.buffers(bytes([index]) * 8)
                active.wait(2)
                finish.wait(2)
        workers = [threading.Thread(target=own, args=(index,)) for index in range(8)]
        for worker in workers:
            worker.start()
        active.wait(2)
        try:
            self.assertEqual(counter.snapshot()["current_bytes"], 64)
        finally:
            finish.wait(2)
        for worker in workers:
            worker.join(2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(counter.snapshot()["current_bytes"], 0)
        self.assertEqual(counter.snapshot()["peak_bytes"], 64)
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            with counter.lease("send_scan") as owned:
                owned.resize(9)
                raise RuntimeError("synthetic")
        self.assertEqual(counter.snapshot()["current_bytes"], 0)

    def request(self, messages: list[dict]) -> Any:
        from starlette.requests import Request
        async def receive() -> dict:
            if messages:
                return messages.pop(0)
            await asyncio.Event().wait()
        return Request({"type": "http", "headers": [], "app": SimpleNamespace(
            state=SimpleNamespace(daemon=SimpleNamespace(_runner_shutdown=False)))}, receive)

    async def test_ingress_copy_and_worker_cancellation(self) -> None:
        from runtime.daemon.routes import thread_files
        from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge
        counter = AllocationGauge()
        entered, finish = threading.Event(), threading.Event()
        def worker(data: bytes) -> None:
            self.assertEqual(data, b"abcd")
            self.assertEqual(counter.snapshot()["current_bytes"], 4)
            entered.set()
            if not finish.wait(2):
                raise RuntimeError("worker test timed out")
        async def request() -> None:
            async with thread_files._read(self.request([
                {"type": "http.request", "body": b"ab", "more_body": True},
                {"type": "http.request", "body": b"cd", "more_body": False}]), 4) as data:
                self.assertEqual(counter.snapshot()["current_bytes"], 4)
                self.assertEqual(counter.snapshot()["peak_bytes"], 8)
                await thread_files._joined(worker, data)
        with patch.object(thread_files, "gauge", counter):
            task = asyncio.create_task(request())
            try:
                async with asyncio.timeout(2):
                    while not entered.is_set() and not task.done():
                        await asyncio.sleep(0)
                if task.done():
                    await task
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                self.assertEqual(counter.snapshot()["current_bytes"], 4)
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(counter.snapshot()["current_bytes"], 0)
        self.assertEqual(counter._buffers, {})

    async def test_ingress_exception_disconnect_and_receive_cancellation(self) -> None:
        from starlette.requests import ClientDisconnect
        from runtime.daemon.routes import thread_files
        from runtime.infrastructure.attachment_allocation_gauge import AllocationGauge
        for scenario in ("exception", "disconnect", "receive-cancel"):
            with self.subTest(scenario=scenario):
                counter = AllocationGauge()
                messages = [{"type": "http.request", "body": b"abc", "more_body": scenario != "exception"}]
                if scenario == "disconnect":
                    messages.append({"type": "http.disconnect"})
                async def read() -> None:
                    async with thread_files._read(self.request(messages), 4):
                        raise RuntimeError("synthetic")
                with patch.object(thread_files, "gauge", counter):
                    task = asyncio.create_task(read())
                    if scenario == "receive-cancel":
                        async with asyncio.timeout(2):
                            while counter.snapshot()["current_bytes"] == 0:
                                await asyncio.sleep(0)
                        task.cancel()
                    expected = {"exception": RuntimeError, "disconnect": ClientDisconnect,
                                "receive-cancel": asyncio.CancelledError}[scenario]
                    with self.assertRaises(expected):
                        await task
                self.assertEqual(counter.snapshot()["current_bytes"], 0)
                self.assertEqual(counter._buffers, {})

    async def test_retained_check_balance(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        baseline = gauge.snapshot()["current_bytes"]
        check = WholeFileCheck(Snapshot(1, "available", (b"synthetic-secret",)), "file.bin", None)
        check.add(0, b"abcd")
        receipt = check.checked(4, hashlib.sha256(b"abcd").hexdigest())
        self.assertGreater(gauge.snapshot()["current_bytes"], baseline)
        check.discard()
        self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 36)
        from runtime.infrastructure.thread_file_upload_service import _ManifestRow
        row = _ManifestRow({"manifest": receipt.manifest})
        self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 36)
        del receipt
        self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 36)
        del row
        self.assertEqual(gauge.snapshot()["current_bytes"], baseline)
    async def test_legacy_read_exception_balance(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        from runtime.daemon.routes import threads
        baseline = gauge.snapshot()["current_bytes"]
        class File:
            async def read(self, limit: int) -> bytes:
                return b"legacy-data"
        @threads._legacy_allocation
        async def operation() -> dict:
            data = await threads._legacy_read(File(), 100)
            self.assertEqual(data, b"legacy-data")
            self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 11)
            raise RuntimeError("legacy failed")
        with self.assertRaisesRegex(RuntimeError, "legacy failed"):
            await operation()
        self.assertEqual(gauge.snapshot()["current_bytes"], baseline)

        # Exercise the real upload and both compose admission boundaries. The
        # snapshot worker retains the content tuple even after cancellation.
        from runtime.models import ThreadStatus
        from runtime.org_secrets import content
        for boundary in ("upload", "compose", "compose-publication"):
            with self.subTest(boundary=boundary):
                entered, finish, retired = threading.Event(), threading.Event(), threading.Event()
                org = SimpleNamespace(root=Path("synthetic"), db=SimpleNamespace(
                    get_thread=lambda _: SimpleNamespace(status=ThreadStatus.OPEN)))
                def snapshot(root: Path) -> Snapshot:
                    entered.set()
                    try:
                        if not finish.wait(3):
                            raise RuntimeError("admission worker timed out")
                        return Snapshot(0, "available", ())
                    finally:
                        retired.set()
                @threads._legacy_allocation
                async def compose() -> dict:
                    data = await threads._legacy_read(File(), 100)
                    uploads = [("synthetic.bin", data, None)]
                    if boundary == "compose":
                        await threads._admit_message(org, "body", subject="subject", uploads=uploads)
                    else:
                        await threads._compose_shared("synthetic", org,
                            body=SimpleNamespace(subject="subject", body_markdown="body"),
                            speaker="founder", recipients=["@founder"], turn_cap=1,
                            attachments=[], private_uploads=uploads)
                    self.fail("cancelled admission reached publication")
                file = File()
                file.filename, file.content_type = "synthetic.bin", None
                with patch.object(content, "snapshot_for", snapshot):
                    task = asyncio.create_task(threads.upload_thread_attachment(
                        "synthetic", "THR-synthetic", org, None, file, "founder")
                        if boundary == "upload" else compose())
                    try:
                        async with asyncio.timeout(3):
                            while not entered.is_set() and not task.done():
                                await asyncio.sleep(0)
                        if task.done():
                            await task
                        self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 11)
                        task.cancel()
                        await asyncio.wait({task}, timeout=.02)
                        task.cancel()
                        await asyncio.wait({task}, timeout=.02)
                        self.assertFalse(retired.is_set())
                        self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 11,
                                         "unretired admission worker still owns the payload")
                    finally:
                        finish.set()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                        async with asyncio.timeout(3):
                            while not retired.is_set():
                                await asyncio.sleep(0)
                self.assertEqual(gauge.snapshot()["current_bytes"], baseline)

    async def test_legacy_referenced_content_balance(self) -> None:
        import inspect
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        from runtime.daemon.routes import threads
        from runtime.org_secrets import content
        from runtime.orchestrator._paths import OrgPaths
        baseline = gauge.snapshot()["current_bytes"]
        size = 1024 * 1024
        for kind in ("shared", "private"):
            for outcome in ("success", "cancel", "error"):
                with self.subTest(kind=kind, outcome=outcome), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    path = (OrgPaths(root).artifacts_dir / "reference.bin" if kind == "shared" else
                            OrgPaths(root).threads_dir / "THR-synthetic" / "attachments" / "ATT-1")
                    path.parent.mkdir(parents=True)
                    path.write_bytes(bytes(bytearray(size)))
                    refs = [SimpleNamespace(display_name=None, content_type=None,
                        attachment_id="ATT-1" if kind == "private" else None, artifact_name="reference.bin")]
                    org = SimpleNamespace(root=root, db=SimpleNamespace(get_thread_scoped_attachment=lambda *_:
                        SimpleNamespace(display_name="reference.bin", content_type=None)))
                    entered, finish, retired = threading.Event(), threading.Event(), threading.Event()
                    def snapshot(root: Path) -> Snapshot:
                        frame = inspect.currentframe().f_back
                        retained = sum(len(item) for item in frame.f_locals["content"] if isinstance(item, bytes))
                        del frame
                        if retained:
                            self.assertEqual(retained, size)
                            entered.set()
                            try:
                                if not finish.wait(3):
                                    raise RuntimeError("reference worker timed out")
                                if outcome == "error":
                                    raise OSError("synthetic scan failure")
                            finally:
                                retired.set()
                        return Snapshot(0, "available", ())
                    @threads._legacy_allocation
                    async def operation() -> dict:
                        await threads._admit_message(org, "body", refs, subject="subject", thread_id="THR-synthetic")
                        return {}
                    with patch.object(content, "snapshot_for", snapshot):
                        task = asyncio.create_task(operation())
                        try:
                            async with asyncio.timeout(3):
                                while not entered.is_set() and not task.done():
                                    await asyncio.sleep(0)
                            if task.done():
                                await task
                            self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, size,
                                             "referenced content must be counted with an empty secret snapshot")
                            if outcome == "cancel":
                                task.cancel()
                                await asyncio.wait({task}, timeout=.02)
                                self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, size)
                        finally:
                            if outcome == "cancel":
                                task.cancel()
                            finish.set()
                            expected = {"cancel": asyncio.CancelledError, "error": OSError}.get(outcome)
                            if expected:
                                with self.assertRaises(expected):
                                    await task
                            else:
                                await task
                            async with asyncio.timeout(3):
                                while not retired.is_set():
                                    await asyncio.sleep(0)
                    self.assertEqual(gauge.snapshot()["current_bytes"], baseline)

    async def health_body(self) -> dict:
        import httpx
        from fastapi import FastAPI
        from runtime.daemon.routes import health
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        app = FastAPI()
        app.include_router(health.router, prefix="/api/v1")
        app.state.daemon = SimpleNamespace(runtime=None, host_supervisor=None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with gauge.lease("bookkeeping") as held:
                held.resize(123)
                response = await client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_health_field_shape(self) -> None:
        from runtime.infrastructure.attachment_allocation_gauge import DOMAINS
        body = await self.health_body()
        self.assertIn("attachment_allocations", body)
        field = body["attachment_allocations"]
        self.assertEqual(field["current_bytes"], 123)
        self.assertGreaterEqual(field["peak_bytes"], 123)
        self.assertEqual(set(field["domains"]), set(DOMAINS))
        self.assertEqual(field["domains"]["bookkeeping"]["current_bytes"], 123)

    async def test_sampler_optional_field(self) -> None:
        import io
        from scripts.qa.mixed_load_campaign import Campaign
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        body = await self.health_body()
        field = body["attachment_allocations"]
        for present in (True, False):
            with self.subTest(present=present):
                campaign = Campaign.__new__(Campaign)
                campaign.sampler_stop = threading.Event()
                campaign.phase, campaign.samples, campaign.raw = "synthetic", 0, io.StringIO()
                campaign.args = SimpleNamespace(cadence_ms=1)
                campaign.proxy = SimpleNamespace(snapshot=lambda: [], lock=threading.Lock(), operations=set())
                def request(*args: Any, **kwargs: Any) -> dict:
                    campaign.sampler_stop.set()
                    return {"http_status": 200, "body": body if present else {"status": "ok"}}
                campaign.request = request
                with patch("scripts.qa.mixed_load_campaign.process_tree", return_value=[]):
                    campaign.sample()
                row = __import__("json").loads(campaign.raw.getvalue())
                self.assertEqual(row["attachment_live_bytes"], 123 if present else None)
                if present:
                    self.assertEqual(row["attachment_allocations"], field)
        self.assertEqual(gauge.snapshot()["current_bytes"], 0)

    async def test_stream_send_failure_and_worker_return(self) -> None:
        from runtime.daemon import attachment_response as response_module
        from runtime.infrastructure.attachment_allocation_gauge import gauge
        baseline = gauge.snapshot()["current_bytes"]
        from runtime.infrastructure.attachment_reader import AttachmentReader
        from starlette.requests import Request
        with tempfile.TemporaryDirectory(prefix="gauge-stream-") as directory:
            root = Path(directory)
            (root / "file").write_bytes(b"stream")
            request = Request({"type": "http", "method": "GET", "headers": []})
            def open_source() -> tuple:
                return AttachmentReader.open(root, ("file",), size=6), {}
            with patch.object(response_module, "_check_token", return_value=None):
                response = await response_module.attachment_response(request, open_source, lambda: None,
                    media_type="application/octet-stream", headers={})
            observed = []
            async def send(message: dict) -> None:
                if message["type"] == "http.response.body":
                    observed.append(gauge.snapshot()["current_bytes"] - baseline)
                    raise OSError("disconnected send")
            async def receive() -> dict:
                await asyncio.Event().wait()
            with patch.object(response_module, "_check_token", return_value=None), self.assertRaises(Exception):
                await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
            self.assertEqual(observed, [6])
            response.lease.end()
        self.assertEqual(gauge.snapshot()["current_bytes"], baseline)
        self.assertEqual(gauge._buffers, {})
        # A request ending while a worker owns a chunk must retain its bytes
        # and descriptor/slot until that actual worker returns.
        entered, finish = threading.Event(), threading.Event()
        closes: list[bool] = []
        self.assertTrue(response_module._slots.acquire(blocking=False))
        lease = response_module._AttachmentLease()
        lease.source = SimpleNamespace(read=lambda size: b"native", close=lambda: closes.append(True))
        def work() -> None:
            data = lease.read(6)
            entered.set()
            if not finish.wait(2):
                raise RuntimeError("worker timed out")
            del data
        worker = threading.Thread(target=lease.run, args=(work,))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            lease.end()
            self.assertEqual(gauge.snapshot()["current_bytes"] - baseline, 6)
            self.assertEqual(closes, [])
        finally:
            finish.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        lease.end()
        self.assertEqual(closes, [True])
        self.assertEqual(gauge.snapshot()["current_bytes"], baseline)


if __name__ == "__main__":
    unittest.main()
