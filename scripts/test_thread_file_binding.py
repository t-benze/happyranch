"""Caller-transaction binding with a disposable P5 stand-in and real SIGKILL.

Run: uv run --frozen python scripts/test_thread_file_binding.py -v
Written 1,000,000,000-byte move-back/unpin measurement: --qualify (durable job).
No daemon, live org, production P5 table installer or test-only production seam.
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
import tracemalloc
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError
from runtime.infrastructure.thread_file_operations import UploadDestination, UploadOwner
from runtime.infrastructure.thread_file_staging import StagingFile
from runtime.infrastructure.thread_scoped_attachment_store import ThreadScopedAttachmentStore
from runtime.infrastructure import thread_file_upload_service as module
from test_thread_file_service import Fixture
from test_thread_file_recovery import (DEST, OWNER, cold_proof, observation, open_service,
                                       refresh, run_child as recovery_child, upload)

THREAD = "THR-synthetic"
SEND = "00000000-0000-4000-8000-000000000010"
WINDOWS = ("pin", "subset-moves", "all-moves", "message", "returned", "unpin")


@contextmanager
def transaction(service: Any, *, rollback: bool = False) -> Iterator[sqlite3.Connection]:
    with service.capacity.fenced(), service.db._lock:
        conn = service.db._conn
        assert not conn.in_transaction
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.rollback() if rollback else conn.commit()
        except BaseException:
            conn.rollback()
            raise


def install_standin(service: Any) -> None:
    # Deliberately small TEST-ONLY projections. P5 owns its real schema/receipt.
    with transaction(service) as conn:
        conn.execute("CREATE TABLE thread_message_operations_v1 "
                     "(send_id TEXT,operation_id TEXT,attachment_id TEXT,state TEXT,PRIMARY KEY(send_id,operation_id))")
        conn.execute("CREATE TABLE thread_file_bind_intents_v1 "
                     "(send_id TEXT,operation_id TEXT,attachment_id TEXT,thread_id TEXT,PRIMARY KEY(send_id,operation_id))")


def references(conn: sqlite3.Connection, operation_id: str, attachment_id: str | None) -> bool:
    assert conn.in_transaction
    return (conn.execute("SELECT 1 FROM thread_message_operations_v1 WHERE operation_id=? OR attachment_id=?",
                         (operation_id, attachment_id)).fetchone() is not None
            or conn.execute("SELECT 1 FROM thread_file_bind_intents_v1 WHERE operation_id=? OR attachment_id=?",
                            (operation_id, attachment_id)).fetchone() is not None)


def pin(service: Any, ids: list[str], owner: UploadOwner, destination: UploadDestination,
        send: str = SEND, *, rollback: bool = False) -> list[Any]:
    with transaction(service, rollback=rollback) as conn:
        return [service.pin_in(conn, op, owner, destination, send, lambda: True) for op in ids]


def target(service: Any, facts: Any, thread: str = THREAD) -> Path:
    return service.capacity.org_root / "threads" / thread / "attachments" / facts.attachment_id


def move(service: Any, facts: Any, *, back: bool = False) -> None:
    dest = target(service, facts)
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    source, dest = (dest, facts.source) if back else (facts.source, dest)
    assert not dest.exists()
    source.rename(dest)
    # P5 owns both-directory durability and exclusive renames in production.
    for path in (dest, source.parent, dest.parent):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def projections(conn: sqlite3.Connection, facts: list[Any], owner: UploadOwner,
                *, thread: str = THREAD, seq: int = 1) -> None:
    conn.execute("INSERT OR IGNORE INTO threads(id,subject,started_at) VALUES (?,'synthetic','2026-01-01')", (thread,))
    conn.execute("INSERT INTO thread_messages(thread_id,seq,speaker,kind,created_at) VALUES (?,?,?,'message','2026-01-01')",
                 (thread, seq, owner.actor_id))
    for ordinal, fact in enumerate(facts):
        values = (fact.attachment_id, thread, fact.display_name, fact.size_bytes, fact.content_type, owner.actor_id)
        conn.execute("INSERT INTO thread_scoped_attachments "
                     "(attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at) "
                     "VALUES (?,?,?,?,?,?,'2026-01-01')", values)
        conn.execute("INSERT INTO thread_message_attachments "
                     "(thread_attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at,"
                     "message_seq,ordinal,artifact_name) VALUES (?,?,?,?,?,?,'2026-01-01',?,?,'')", (*values, seq, ordinal))


def publish(service: Any, ids: list[str], facts: list[Any], owner: UploadOwner,
            send: str = SEND, *, rollback: bool = False) -> list[Any]:
    with transaction(service, rollback=rollback) as conn:
        projections(conn, facts, owner)
        return [service.bound_in(conn, op, owner, send, THREAD, 1) for op in ids]


def overlap_at(service: Any, boundary: str, first: Any, second: Any,
               *, second_must_finish: bool = False) -> tuple[Any, Any]:
    """Park a real first caller while a second starts, without a product hook."""
    entered, resume, started = threading.Event(), threading.Event(), threading.Event()
    owner: list[int] = []
    original = getattr(service, boundary)

    def pause(*args: Any, **kwargs: Any) -> Any:
        if threading.get_ident() in owner and not entered.is_set():
            entered.set()
            assert resume.wait(5)
        return original(*args, **kwargs)

    def run(call: Any, is_first: bool) -> Any:
        owner.append(threading.get_ident()) if is_first else started.set()
        try:
            return call()
        except UploadError as error:
            return str(error.code)

    with patch.object(service, boundary, pause), concurrent.futures.ThreadPoolExecutor(2) as pool:
        a = pool.submit(run, first, True)
        try:
            assert entered.wait(5)
            b = pool.submit(run, second, False)
            assert started.wait(5)
            if second_must_finish:
                b.result(timeout=5)
        finally:
            resume.set()
        return a.result(timeout=10), b.result(timeout=10)


class BindingChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.f = Fixture()
        self.addCleanup(self.f.close)
        self.s = self.f.a

    def refused(self, call: Any, *args: Any, **kwargs: Any) -> UploadCode:
        with self.assertRaises(UploadError) as caught:
            call(*args, **kwargs)
        return caught.exception.code

    def pin(self, ids: list[str], send: str = SEND) -> list[Any]:
        return pin(self.s, ids, self.f.owner, self.f.destination, send)

    def totals(self) -> tuple[int, int]:
        with self.s.db._lock:
            return self.s.capacity._totals(self.s.db._conn)

    def test_five_files_atomic_bound_readable_and_freed_slots(self) -> None:
        ids = [self.f.ready(bytes([index + 1]) * (index + 1)) for index in range(5)]
        total = self.totals()
        self.assertEqual(self.refused(self.f.begin), UploadCode.BUSY)
        facts = self.pin(ids)
        self.assertEqual(self.pin(ids), facts)
        for op, fact in zip(ids, facts):
            self.assertEqual(self.f.status(op)["state"], "ready")
            move(self.s, fact)
        receipts = publish(self.s, ids, facts, self.f.owner)
        self.assertEqual(self.totals(), total)
        # Simulate a lost after_commit; the minute tick must return every slot.
        self.s.expire_due()
        self.assertEqual(sum(key[0] == self.s.org_key for key in module._SLOTS.live), 0)
        for op in ids:
            self.assertIsNone(self.s._ops[op].checked_file)
        self.assertEqual(self.totals(), total)
        self.f.begin(b"")  # sixth upload, zero-byte reservation leaves total unchanged
        self.assertEqual(self.totals(), total)
        self.s.after_commit(ids)  # notification replay after tick is harmless
        store = ThreadScopedAttachmentStore(self.s.capacity.org_root / "threads")
        for index, (op, fact, receipt) in enumerate(zip(ids, facts, receipts)):
            self.assertEqual(store.read_small(THREAD, fact.attachment_id), bytes([index + 1]) * (index + 1))
            self.assertEqual(self.f.status(op)["committed_message"],
                             {"send_id": SEND, "thread_id": THREAD, "message_seq": 1})
            with transaction(self.s) as conn:
                self.assertEqual(self.s.bound_in(conn, op, self.f.owner, SEND, THREAD, 1), receipt)
                self.refused(self.s.bound_in, conn, op, self.f.owner, str(uuid4()), THREAD, 1)
                self.refused(self.s.unpin_in, conn, op, SEND)
            self.assertEqual(self.s.cancel(op, self.f.owner, lambda: True)["state"], "bound")

    def test_unpin_return_proof_then_cancel_expire_or_new_send(self) -> None:
        for moved in (False, True):
            for outcome in ("cancel", "expire", "repin"):
                with self.subTest(moved=moved, outcome=outcome):
                    f = Fixture()
                    try:
                        s = f.a
                        op = f.ready(b"return proof")
                        fact = pin(s, [op], f.owner, f.destination)[0]
                        if moved:
                            move(s, fact)
                            move(s, fact, back=True)
                        digests = []
                        original = StagingFile.digest
                        def digest(stage: Any, checkpoint: Any) -> Any:
                            self.assertFalse(s.db._lock._is_owned())
                            self.assertFalse(s.db._conn.in_transaction)
                            self.assertFalse(getattr(s.capacity._local, "fenced", False))
                            digests.append(stage.operation_id)
                            return original(stage, checkpoint)
                        with patch.object(StagingFile, "digest", digest):
                            proof = s.prepare_unpin(op, SEND)
                        self.assertEqual(len(digests), int(moved))
                        with transaction(s) as conn:
                            s.unpin_in(conn, op, SEND, proof=proof)
                            row = s._read(conn, op)
                            s.unpin_in(conn, op, SEND)  # unchanged no-op
                            self.assertEqual(s._read(conn, op), row)
                        s.after_commit([op])
                        self.assertEqual(f.status(op)["state"], "ready")
                        if outcome == "repin":
                            new = str(uuid4())
                            pin(s, [op], f.owner, f.destination, new)
                            with transaction(s) as conn:
                                self.refused(s.unpin_in, conn, op, SEND, proof=proof)
                                self.assertEqual(s._read(conn, op)["pinned_send_id"], new)
                                s.unpin_in(conn, op, new)
                            s.cancel(op, f.owner, lambda: True)
                        elif outcome == "cancel":
                            s.cancel(op, f.owner, lambda: True)
                        else:
                            f.now = s._row(op)["expires_at"] + 1
                            s.expire_due()
                        self.assertEqual(s._row(op)["state"], "expired" if outcome == "expire" else "cancelled")
                        self.assertFalse(f.path(op, "ready").exists())
                        self.assertEqual(s.capacity._totals(s.db._conn), (0, 0))
                    finally:
                        f.close()

    def test_caller_rollback_after_each_call_and_five_file_failure(self) -> None:
        ids = [self.f.ready(b"rollback") for _ in range(5)]
        rows = [self.s._row(op) for op in ids]
        total = self.totals()
        pin(self.s, ids, self.f.owner, self.f.destination, rollback=True)
        self.assertEqual([self.s._row(op) for op in ids], rows)
        # A bad last file must roll back the earlier four successful CASes.
        with transaction(self.s) as conn:
            conn.execute("UPDATE thread_file_operations_v1 SET cancel_requested=1 WHERE operation_id=?", (ids[-1],))
        bad_rows = [self.s._row(op) for op in ids]
        self.refused(self.pin, ids)
        self.assertEqual([self.s._row(op) for op in ids], bad_rows)
        with transaction(self.s) as conn:
            conn.execute("UPDATE thread_file_operations_v1 SET cancel_requested=0 WHERE operation_id=?", (ids[-1],))
        facts = self.pin(ids)
        pinned = [self.s._row(op) for op in ids]
        with transaction(self.s, rollback=True) as conn:
            for op in ids:
                self.s.unpin_in(conn, op, SEND)
        self.assertEqual([self.s._row(op) for op in ids], pinned)
        def bad_unpin() -> None:
            with transaction(self.s) as conn:
                for index, op in enumerate(ids):
                    self.s.unpin_in(conn, op, SEND if index < 4 else str(uuid4()))
        self.refused(bad_unpin)
        self.assertEqual([self.s._row(op) for op in ids], pinned)
        for fact in facts:
            move(self.s, fact)
        publish(self.s, ids, facts, self.f.owner, rollback=True)
        self.assertEqual([self.s._row(op) for op in ids], pinned)
        self.assertEqual(self.s.db._conn.execute("SELECT count(*) FROM thread_messages").fetchone()[0], 0)
        # Fail the last bound file after earlier four bound updates, all rollback.
        target(self.s, facts[-1]).write_bytes(b"different")
        self.refused(publish, self.s, ids, facts, self.f.owner)
        self.assertEqual([self.s._row(op) for op in ids], pinned)
        self.assertEqual(self.totals(), total)
        self.assertEqual(len(self.s._ops), 5)

    def test_pin_refusals_leave_row_and_usage_unchanged(self) -> None:
        op = self.f.ready(b"guard")
        owner, dest = self.f.owner, self.f.destination
        wrong_owner = owner.model_copy(update={"session_id": "another-synthetic-session"})
        destinations = [dest.model_copy(update={"draft_id": str(uuid4())}),
                        UploadDestination(kind="thread", draft_id=dest.draft_id, thread_id=THREAD),
                        dest.model_copy(update={"recipients": ("another",)})]
        for who, where, authority in [(wrong_owner, dest, lambda: True),
                                     *((owner, d, lambda: True) for d in destinations),
                                     (owner, dest, lambda: False)]:
            with self.subTest(owner=who, destination=where):
                before, total = self.s._row(op), self.totals()
                with transaction(self.s) as conn:
                    self.refused(self.s.pin_in, conn, op, who, where, SEND, authority)
                self.assertEqual(self.s._row(op), before)
                self.assertEqual(self.totals(), total)
        for column, value in (("state", "held"), ("state", "storing"), ("cancel_requested", 1),
                              ("expires_at", 0), ("writer_id", "synthetic-worker"), ("cleanup_state", "held")):
            with self.subTest(column=column, value=value):
                with transaction(self.s, rollback=True) as conn:
                    conn.execute("UPDATE thread_file_operations_v1 SET " + column + "=? WHERE operation_id=?", (value, op))
                    before = self.s._read(conn, op)
                    self.refused(self.s.pin_in, conn, op, owner, dest, SEND, lambda: True)
                    self.assertEqual(self.s._read(conn, op), before)
        with transaction(self.s, rollback=True) as conn:
            conn.execute("UPDATE thread_file_usage_v1 SET settlement='held' WHERE usage_id=?", (op,))
            self.refused(self.s.pin_in, conn, op, owner, dest, SEND, lambda: True)
        self.s._ops[op].local = False
        self.refused(self.pin, [op])
        self.s._ops[op].local = True

    def test_file_guards_at_source_destination_and_return(self) -> None:
        for at in ("source", "destination", "return"):
            for fault in ("replace", "hardlink", "symlink", "bytes", "mode", "missing"):
                with self.subTest(at=at, fault=fault):
                    f = Fixture()
                    try:
                        s = f.a
                        op = f.ready(b"original")
                        facts = s._pinned_file(s._row(op))
                        if at != "source":
                            facts = pin(s, [op], f.owner, f.destination)[0]
                            move(s, facts)
                            if at == "return":
                                move(s, facts, back=True)
                        path = target(s, facts) if at == "destination" else facts.source
                        if fault == "replace":
                            path.unlink()
                            path.write_bytes(b"original")
                            path.chmod(0o600)
                        elif fault == "hardlink":
                            os.link(path, f.root / "unexpected-link")
                        elif fault == "symlink":
                            path.rename(f.root / "original")
                            path.symlink_to(f.root / "original")
                        elif fault == "bytes":
                            path.write_bytes(b"changed!")
                            if at == "return":
                                # Defeat mtime-only proof: full SHA must still refuse.
                                os.utime(path, ns=(path.stat().st_atime_ns, facts.receipt[3]))
                        elif fault == "mode":
                            path.chmod(0o644)
                        else:
                            path.unlink()
                        row, total = s._row(op), s.capacity._totals(s.db._conn)
                        if at == "source":
                            self.refused(pin, s, [op], f.owner, f.destination)
                        elif at == "destination":
                            self.refused(publish, s, [op], [facts], f.owner)
                        else:
                            self.refused(s.prepare_unpin, op, SEND)
                            with transaction(s) as conn:
                                self.refused(s.unpin_in, conn, op, SEND)
                        self.assertEqual(s._row(op), row)
                        self.assertEqual(s.capacity._totals(s.db._conn), total)
                    finally:
                        f.close()

    def test_unpin_stale_proof_changed_after_prepare_and_missing_proof(self) -> None:
        op = self.f.ready(b"proof bytes")
        fact = self.pin([op])[0]
        move(self.s, fact)
        move(self.s, fact, back=True)
        with transaction(self.s) as conn:
            self.refused(self.s.unpin_in, conn, op, SEND)
        proof = self.s.prepare_unpin(op, SEND)
        # A ctime-only change after preparation invalidates the frozen proof,
        # even though the file is once again 0600 with unchanged clean bytes.
        fact.source.chmod(0o644)
        fact.source.chmod(0o600)
        with transaction(self.s) as conn:
            before = self.s._read(conn, op)
            self.refused(self.s.unpin_in, conn, op, SEND, proof=proof)
            self.assertEqual(self.s._read(conn, op), before)

    def test_bound_projection_thread_and_pin_guards(self) -> None:
        self.f.destination = UploadDestination(kind="thread", draft_id=str(uuid4()), thread_id=THREAD)
        op = self.f.ready(b"bound guards")
        fact = self.pin([op])[0]
        with transaction(self.s) as conn:
            self.refused(self.s.bound_in, conn, op, self.f.owner, SEND, THREAD, 1)  # no projections
            projections(conn, [fact], self.f.owner)
            self.refused(self.s.bound_in, conn, op, self.f.owner, SEND, THREAD, 1)  # still at Ready
        move(self.s, fact)
        for changed, value in (("owner", self.f.owner.model_copy(update={"actor_id": "wrong"})),
                               ("send", str(uuid4())), ("thread", "THR-wrong"), ("seq", 2)):
            args = dict(owner=self.f.owner, send=SEND, thread=THREAD, seq=1)
            args[changed] = value
            with transaction(self.s) as conn:
                before = self.s._read(conn, op)
                self.refused(self.s.bound_in, conn, op, args["owner"], args["send"], args["thread"], args["seq"])
                self.assertEqual(self.s._read(conn, op), before)
        for table in ("thread_messages", "thread_message_attachments", "thread_scoped_attachments"):
            with transaction(self.s, rollback=True) as conn:
                conn.execute("DELETE FROM " + table)
                self.refused(self.s.bound_in, conn, op, self.f.owner, SEND, THREAD, 1)
        # A valid destination inode cannot hide a surviving Ready name.
        fact.source.symlink_to(target(self.s, fact))
        with transaction(self.s) as conn:
            self.refused(self.s.bound_in, conn, op, self.f.owner, SEND, THREAD, 1)
        fact.source.unlink()
        # Make every projection and the physical move agree on the WRONG
        # thread: only the original upload destination guard can refuse it.
        wrong = target(self.s, fact, "THR-wrong")
        wrong.parent.mkdir(parents=True, mode=0o700)
        target(self.s, fact).rename(wrong)
        try:
            with transaction(self.s, rollback=True) as conn:
                for table in ("thread_message_attachments", "thread_scoped_attachments", "thread_messages"):
                    conn.execute("DELETE FROM " + table)
                projections(conn, [fact], self.f.owner, thread="THR-wrong")
                self.refused(self.s.bound_in, conn, op, self.f.owner, SEND, "THR-wrong", 1)
        finally:
            wrong.rename(target(self.s, fact))
        # A pin remains valid after the custody deadline; P5 rechecks authority.
        self.f.now = self.s._row(op)["expires_at"] + 1
        with transaction(self.s) as conn:
            receipt = self.s.bound_in(conn, op, self.f.owner, SEND, THREAD, 1)
        self.assertEqual(receipt.thread_id, THREAD)

    def test_lock_and_transaction_requirements_and_no_operation_lock_wait(self) -> None:
        op = self.f.ready(b"locks")
        calls = [lambda c: self.s.pin_in(c, op, self.f.owner, self.f.destination, SEND, lambda: True),
                 lambda c: self.s.unpin_in(c, op, SEND),
                 lambda c: self.s.bound_in(c, op, self.f.owner, SEND, THREAD, 1)]
        conn = self.s.db._conn
        for call in calls:
            self.refused(call, conn)
            with self.s.db._lock:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    self.refused(call, conn)  # no filesystem fence
                finally:
                    conn.rollback()
            with self.s.capacity.fenced():
                conn.execute("BEGIN IMMEDIATE")
                try:
                    self.refused(call, conn)  # no db lock
                finally:
                    conn.rollback()
                with self.s.db._lock:
                    self.refused(call, conn)  # no transaction
        with self.s._ops[op].lock:
            fact = self.pin([op])[0]
            with transaction(self.s) as conn:
                self.s.unpin_in(conn, op, SEND)
            self.pin([op])
            move(self.s, fact)
            publish(self.s, [op], [fact], self.f.owner)
        # Hash preparation and post-COMMIT bookkeeping cannot enter a writer interval.
        with transaction(self.s):
            self.refused(self.s.prepare_unpin, op, SEND)
            self.refused(self.s.after_commit, [op])

    def test_reference_checker_fail_closed_and_standard_references_mandatory(self) -> None:
        for answer in ("missing", "raises", True, None, 0, False, "standard"):
            with self.subTest(answer=answer):
                def checker(conn: Any, operation: str, attachment: str | None) -> Any:
                    self.assertTrue(s.db._lock._is_owned())
                    self.assertTrue(getattr(s.capacity._local, "fenced", False))
                    self.assertTrue(conn.in_transaction)
                    self.assertEqual((operation, attachment), (op, fact.attachment_id))
                    if answer == "raises":
                        raise sqlite3.OperationalError("synthetic")
                    return False if answer == "standard" else answer
                callback = None if answer == "missing" else checker
                # Forward the real constructor argument through the existing
                # test-side factory, without mocking the service or checker.
                def factory(*args: Any, **kwargs: Any) -> Any:
                    return module.ThreadFileUploads(*args, **kwargs, reference_check=callback)
                with patch("test_thread_file_service.ThreadFileUploads", factory):
                    f = Fixture()
                try:
                    s = f.a
                    self.assertIs(s.reference_check, callback)
                    install_standin(s)
                    op = f.ready(b"reference")
                    fact = s._pinned_file(s._row(op))
                    if answer == "standard":
                        with transaction(s) as conn:
                            projections(conn, [fact], f.owner)
                    result = s.cancel(op, f.owner, lambda: True)
                    self.assertEqual(result["state"], "cancelled" if answer is False else "held")
                    self.assertEqual(f.path(op, "ready").exists(), answer is not False)
                    self.assertEqual(s.capacity._totals(s.db._conn), (0, 0) if answer is False else (9, 0))
                finally:
                    f.close()

    def test_pinned_cancel_expiry_status_and_nonstarvation(self) -> None:
        pinned = self.f.ready(b"pin")
        self.f.now += 1  # deterministic earlier deadline: pin must precede LIMIT
        other = self.f.ready(b"other")
        self.pin([pinned])
        row, total = self.s._row(pinned), self.totals()
        self.refused(self.s.cancel, pinned, self.f.owner, lambda: True)
        self.assertEqual(self.s._row(pinned), row)
        self.assertEqual(self.totals(), total)
        self.f.now = row["expires_at"] + 1
        self.s.expire_due(max_operations=1)
        self.assertEqual(self.s._row(other)["state"], "expired")
        self.assertEqual(self.s._row(pinned), row)
        self.assertEqual(self.f.status(pinned)["state"], "ready")
        with transaction(self.s) as conn:
            self.s.unpin_in(conn, pinned, SEND)
        self.s.expire_due()
        self.assertEqual(self.s._row(pinned)["state"], "expired")

    def test_overlaps_in_both_orders(self) -> None:
        # Real competing threads, parked at the first caller's writer CAS. The
        # second call starts while the first interval is open, then observes its commit.
        for other in ("cancel", "expiry", "finalize", "pin"):
            for pin_first in (True, False):
                with self.subTest(other=other, pin_first=pin_first):
                    f = Fixture()
                    try:
                        s = f.a
                        op = f.ready(b"overlap")
                        entered, release, second_started = threading.Event(), threading.Event(), threading.Event()
                        first_thread: list[int] = []
                        original = s._binding_update if pin_first else s._update
                        # Replay has no CAS. Park its first row read instead.
                        attribute = "_binding_update" if pin_first else "_update"
                        if not pin_first and other in ("finalize", "pin"):
                            attribute = "_read" if other == "finalize" else "_binding_update"
                            original = getattr(s, attribute)
                        def pause(*args: Any, **kwargs: Any) -> Any:
                            if threading.get_ident() in first_thread and not entered.is_set():
                                entered.set()
                                assert release.wait(5)
                            return original(*args, **kwargs)
                        def one_pin() -> Any:
                            return pin(s, [op], f.owner, f.destination)
                        def alternative() -> Any:
                            if other == "cancel":
                                return s.cancel(op, f.owner, lambda: True)
                            if other == "expiry":
                                f.now = s._row(op)["expires_at"] + 1
                                return s.expire_due()
                            if other == "finalize":
                                return s.finalize(op, f.owner, lambda: True)
                            return pin(s, [op], f.owner, f.destination, str(uuid4()))
                        def run(call: Any, first: bool) -> Any:
                            if first:
                                first_thread.append(threading.get_ident())
                            else:
                                second_started.set()
                            try:
                                return call()
                            except UploadError as error:
                                return str(error.code)
                        with patch.object(s, attribute, pause), concurrent.futures.ThreadPoolExecutor(2) as pool:
                            a = pool.submit(run, one_pin if pin_first else alternative, True)
                            self.assertTrue(entered.wait(5))
                            b = pool.submit(run, alternative if pin_first else one_pin, False)
                            self.assertTrue(second_started.wait(5))
                            release.set()
                            first_result = a.result(timeout=10)
                            second_result = b.result(timeout=10)
                        pin_result, other_result = ((first_result, second_result) if pin_first
                                                    else (second_result, first_result))
                        if other == "finalize":
                            self.assertIsInstance(pin_result, list)
                            self.assertIsInstance(other_result, dict)
                            self.assertEqual(other_result["attachment_id"], pin_result[0].attachment_id)
                        elif other == "pin":
                            self.assertEqual(sum(isinstance(r, list) for r in (pin_result, other_result)), 1)
                            self.assertIn(str(UploadCode.CONFLICT), (pin_result, other_result))
                        row = s._row(op)
                        if other in ("cancel", "expiry") and not pin_first:
                            self.assertIn(row["state"], ("cancelled", "expired"))
                            self.assertIsNone(row["pinned_send_id"])
                        else:
                            self.assertEqual(row["state"], "ready")
                            self.assertIsNotNone(row["pinned_send_id"])
                        self.assertEqual(f.status(op)["state"], row["state"])
                    finally:
                        f.close()

    def test_old_send_cannot_unpin_newer_pin_in_either_order(self) -> None:
        op = self.f.ready(b"pin generations")
        self.pin([op])
        proof = self.s.prepare_unpin(op, SEND)
        new = str(uuid4())
        self.refused(self.pin, [op], new)  # newer pin first cannot steal old custody
        def old_unpin() -> None:
            with transaction(self.s) as conn:
                self.s.unpin_in(conn, op, SEND, proof=proof)
        removed, new_pin = overlap_at(self.s, "_binding_update", old_unpin, lambda: self.pin([op], new))
        self.assertIsNone(removed)
        self.assertIsInstance(new_pin, list)
        _, late = overlap_at(self.s, "_read", lambda: self.pin([op], new), old_unpin)
        self.assertEqual(late, str(UploadCode.CONFLICT))
        with transaction(self.s) as conn:
            self.refused(self.s.unpin_in, conn, op, SEND)
            self.refused(self.s.unpin_in, conn, op, SEND, proof=proof)
            self.assertEqual(self.s._read(conn, op)["pinned_send_id"], new)

    def test_bound_against_cancel_and_expiry_in_both_orders(self) -> None:
        for other in ("cancel", "expiry"):
            for bound_first in (False, True):
                with self.subTest(other=other, bound_first=bound_first):
                    f = Fixture()
                    try:
                        s = f.a
                        op = f.ready(b"bound race")
                        fact = pin(s, [op], f.owner, f.destination)[0]
                        move(s, fact)
                        def opposing() -> None:
                            if other == "cancel":
                                try:
                                    result = s.cancel(op, f.owner, lambda: True)
                                except UploadError as error:
                                    self.assertEqual(error.code, UploadCode.NOT_READY)
                                else:
                                    # Bound may win after cancel's initial read;
                                    # the actual writer interval decides it.
                                    self.assertEqual(result["state"], "bound")
                            else:
                                f.now = s._row(op)["expires_at"] + 1
                                s.expire_due()
                        bind = lambda: publish(s, [op], [fact], f.owner)
                        if bound_first:
                            overlap_at(s, "_binding_update", bind, opposing)
                        else:
                            overlap_at(s, "_read", opposing, bind)
                        self.assertEqual(f.status(op)["state"], "bound")
                        self.assertEqual(target(s, fact).read_bytes(), b"bound race")
                    finally:
                        f.close()

    def test_sigkill_send_windows_and_cold_settlement_before_recover(self) -> None:
        for window in WINDOWS:
            with self.subTest(window=window), tempfile.TemporaryDirectory(prefix="binding-kill-") as tmp:
                root = Path(tmp)
                recovery_child("seed", root)
                run_binding_child("send", root, window, kill=True)
                result = run_binding_child("settle", root, window)
                obs = result["observation"]
                bound = window == "message"
                self.assertEqual([r["state"] for r in obs["rows"]], ["bound" if bound else "ready"] * 5)
                self.assertTrue(all(r["pinned_send_id"] is None for r in obs["rows"]))
                self.assertEqual(obs["total"], 5 * 17)
                self.assertEqual(obs["live"], 0 if bound else 5)
                self.assertEqual(len(obs["files"]), 5)
                for row in obs["rows"]:
                    name = THREAD + "/attachments/" + row["attachment_id"] if bound else ".upload-staging/" + row["operation_id"] + "/ready"
                    self.assertEqual(obs["files"][name], {"bytes": 17, "sha256": row["sha256"]})
                self.assertEqual(result["after_cleanup"]["total"], 85 if bound else 0)
                self.assertEqual(len(result["after_cleanup"]["files"]), 5 if bound else 0)
                self.assertEqual(result["after_cleanup"]["live"], 0)
                if not bound:
                    self.assertEqual(result["after_cleanup"]["directories"], [".upload-staging", THREAD, THREAD + "/attachments"]
                                     if window != "pin" else [".upload-staging"])

    def test_recover_pin_overlap_and_missed_unpin_callback_requeues(self) -> None:
        for recover_first in (False, True):
            with self.subTest(recover_first=recover_first), tempfile.TemporaryDirectory(prefix="binding-requeue-") as tmp:
                root = Path(tmp)
                recovery_child("seed", root)
                run_binding_child("send", root, "pin", kill=True)
                result = run_binding_child("requeue", root, "first" if recover_first else "later")
                self.assertEqual(result["result"]["pinned"], 0)
                self.assertEqual(result["result"]["pending"], 0)
                self.assertEqual(result["observation"]["live"], 5)
                self.assertTrue(all(r["state"] == "ready" for r in result["observation"]["rows"]))


def stop(window: str) -> None:
    print("KILL_WINDOW:" + window, flush=True)
    while True:
        signal.pause()


def run_binding_child(mode: str, root: Path, window: str, *, kill: bool = False) -> Any:
    args = [sys.executable, str(Path(__file__).resolve()), "--child", mode, str(root), window]
    if not kill:
        result = subprocess.run(args, capture_output=True, text=True, timeout=40)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert select.select([process.stdout], [], [], 30)[0], "send window timeout"
        line = process.stdout.readline()
        assert line.strip() == "KILL_WINDOW:" + window, (line, process.stderr.read())
        process.kill()
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == -signal.SIGKILL, (process.returncode, stdout, stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def settle(service: Any, ids: list[str], facts: list[Any], *, notify: bool = True) -> None:
    for op, fact in zip(ids, facts):
        row = service._row(op)
        if row["state"] == "bound":
            continue  # Committed message is never compensated.
        if target(service, fact).exists():
            info = target(service, fact).stat()
            assert (info.st_dev, info.st_ino, info.st_size) == fact.receipt[:3]
            move(service, fact, back=True)
        proof = service.prepare_unpin(op, SEND) if row["pinned_send_id"] is not None else None
        with transaction(service) as conn:
            service.unpin_in(conn, op, SEND, proof=proof)
            conn.execute("DELETE FROM thread_file_bind_intents_v1 WHERE operation_id=?", (op,))
            # Keep a content-free failed send tombstone, but positively remove
            # its file references before upload cleanup can be authorized.
            conn.execute("UPDATE thread_message_operations_v1 SET state='failed',operation_id=NULL,attachment_id=NULL "
                         "WHERE operation_id=?", (op,))
    if notify:
        service.after_commit(ids)


def child(mode: str, root: Path, window: str) -> None:
    with ExitStack() as stack:
        s = open_service(root, stack, initialize=mode == "send")
        if mode == "send":
            refresh(s)
            install_standin(s)
            ids = [str(uuid4()) for _ in range(5)]
            for op in ids:
                upload(s, 17, operation_id=op)
            with transaction(s) as conn:
                facts = [s.pin_in(conn, op, OWNER, DEST, SEND, lambda: True) for op in ids]
                for fact in facts:
                    conn.execute("INSERT INTO thread_message_operations_v1 VALUES (?,?,?,'checking')",
                                 (SEND, fact.operation_id, fact.attachment_id))
            if window == "pin":
                stop(window)
            with transaction(s) as conn:
                for fact in facts:
                    conn.execute("INSERT INTO thread_file_bind_intents_v1 VALUES (?,?,?,?)",
                                 (SEND, fact.operation_id, fact.attachment_id, THREAD))
            for index, fact in enumerate(facts):
                move(s, fact)
                if window == "subset-moves" and index == 1:
                    stop(window)
            if window == "all-moves":
                stop(window)
            if window == "message":
                with transaction(s) as conn:
                    projections(conn, facts, OWNER)
                    for op in ids:
                        s.bound_in(conn, op, OWNER, SEND, THREAD, 1)
                    conn.execute("UPDATE thread_message_operations_v1 SET state='committed'")
                    conn.execute("DELETE FROM thread_file_bind_intents_v1")
                stop(window)
            for fact in facts:
                move(s, fact, back=True)
            if window == "returned":
                stop(window)
            settle(s, ids, facts, notify=False)
            stop(window)  # unpin COMMIT, intentionally before process-local retirement
        s.reference_check = references
        lock = cold_proof(root)
        assert lock.proof.proven
        stack.callback(os.close, lock.fd)
        ids = [r[0] for r in s.db._conn.execute("SELECT operation_id FROM thread_file_operations_v1 ORDER BY operation_id")]
        facts = [s._pinned_file(s._row(op)) for op in ids]
        if mode == "requeue":
            if window == "first":
                prior = s.recover(lock.proof)
                assert prior.pinned == 5 and prior.pending == 0
            # Startup cannot pin before adoption, but may unpin without authority.
            try:
                pin(s, [ids[0]], OWNER, DEST, str(uuid4()))
            except UploadError:
                pass
            else:
                raise AssertionError("old process was allowed to pin")
            settle(s, ids, facts, notify=window != "first")
            if window == "first":
                assert not s._recovery  # callback was lost after unpin COMMIT
                s.expire_due()  # minute tick requeues the old-process rows
                assert len(s._recovery) == 5
            if window == "first":
                result = s.recover(lock.proof)
                # Pin first on an adopted row while a repeated recovery runs.
                _, repeated = overlap_at(s, "_binding_update", lambda: pin(s, [ids[0]], OWNER, DEST, str(uuid4())),
                                         lambda: s.recover(lock.proof))
                assert repeated == result
            else:
                # Recovery first: park before Ready adoption. Pin must refuse
                # this old-process row without waiting for its operation lock.
                adopting = s._recovery[0]
                result, refused = overlap_at(s, "_close_ready", lambda: s.recover(lock.proof),
                                             lambda: pin(s, [adopting], OWNER, DEST, str(uuid4())),
                                             second_must_finish=True)
                assert refused == str(UploadCode.EXPIRED), refused
                pin(s, [ids[0]], OWNER, DEST, str(uuid4()))  # adopted Ready can pin
            print(json.dumps({"result": asdict(result), "observation": observation(s)}))
            return
        settle(s, ids, facts)
        result = s.recover(lock.proof)
        obs = observation(s)
        for op in ids:
            s.cancel(op, OWNER, lambda: True)
        s.clock = lambda: time.time() + 100_000
        s.expire_due()
        print(json.dumps({"result": asdict(result), "observation": obs, "after_cleanup": observation(s)}))


def qualify() -> None:
    with tempfile.TemporaryDirectory(prefix="binding-billion-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        s = open_service(root, stack, initialize=True)
        refresh(s)
        tracemalloc.start()
        started = time.monotonic()
        op = str(uuid4())
        upload(s, 1_000_000_000, operation_id=op)
        facts = pin(s, [op], OWNER, DEST)[0]
        move(s, facts)
        move(s, facts, back=True)
        prepare_started = time.monotonic()
        proof = s.prepare_unpin(op, SEND)
        prepare_seconds = time.monotonic() - prepare_started
        with transaction(s) as conn:
            transaction_started = time.monotonic()
            s.unpin_in(conn, op, SEND, proof=proof)
            inside_seconds = time.monotonic() - transaction_started
        transaction_seconds = time.monotonic() - transaction_started
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        row = s._row(op)
        assert row["pinned_send_id"] is None and row["state"] == "ready"
        assert facts.source.stat().st_size == 1_000_000_000
        assert s.capacity._totals(s.db._conn) == (1_000_000_000, 0)
        digest = hashlib.sha256()
        with facts.source.open("rb") as stream:
            while block := stream.read(65536):
                digest.update(block)
        assert digest.hexdigest() == row["sha256"]
        print(json.dumps({"qualification": "written-billion-move-back-unpin", "bytes": 1_000_000_000,
                          "elapsed_seconds": time.monotonic() - started, "prepare_seconds": prepare_seconds,
                          "unpin_inside_transaction_seconds": inside_seconds, "transaction_through_commit_seconds": transaction_seconds,
                          "traced_peak_bytes": peak, "maxrss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          "sha256": row["sha256"], "usage_total": 1_000_000_000}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], Path(sys.argv[3]), sys.argv[4])
    elif sys.argv[1:2] == ["--qualify"]:
        qualify()
    else:
        unittest.main()
