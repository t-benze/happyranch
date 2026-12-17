"""Synchronous private upload custody, recovery and caller-transaction binding.

PR B authenticates owners and runs EVERY call, including body admission/status,
on worker threads. P5 owns sends, move intents, renames and publication.
No HTTP, live settings, credential parsing or standard attachment publication.
"""
from __future__ import annotations

import errno
import functools
import hashlib
import json
import os
import sqlite3
import struct
import sys
import threading
import time
import weakref
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from runtime.infrastructure.attachment_allocation_gauge import gauge

from runtime.infrastructure.thread_file_capacity import (
    AbsenceProof, CapacityResult, FileAllocation, LargeAdmissionBarrier, SMALL_FILE_BYTES, ThreadFileCapacity, UploadCode,
    UploadConfiguration, UploadError,
)
from runtime.infrastructure.thread_file_operations import (
    CHUNK_BYTES, CUSTODY_SECONDS, INACTIVITY_SECONDS, MAX_FILE_BYTES, CheckedFile,
    UploadDestination, UploadOwner, WholeFileCheck,
    validate_thread_file_schema,
)
from runtime.infrastructure.thread_file_staging import StagingFile, disk_backed
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE

# True means current mutation authority. False means positively verified
# historical receipt authority only. Other refusals raise a closed UploadError.
Revalidate = Callable[[], bool]
ReferenceCheck = Callable[[sqlite3.Connection, str, str | None], bool]
_TERMINAL = {"failed", "cancelled", "expired", "bound"}


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _uuid(value: str) -> None:
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise UploadError(UploadCode.INVALID_REQUEST) from None


class _ManifestRow(dict):
    """Own Python BLOB copies returned by SQLite for this attachment row."""
    def __init__(self, values: Any) -> None:
        super().__init__(values)
        self._allocation = gauge.lease("bookkeeping")
        self._allocation.buffers(*(value for value in self.values() if isinstance(value, bytes)))


class _Draining(UploadError):
    def __init__(self) -> None:
        super().__init__(UploadCode.EXPIRED)


def _closed(call: Callable[..., Any], *, writer: bool = True) -> Callable[..., Any]:
    @functools.wraps(call)
    def bounded(*args: Any, **kwargs: Any) -> Any:
        candidate = args[1] if len(args) > 1 else kwargs.get("body")
        body = candidate if isinstance(candidate, BodyAdmission) else None
        if body is not None and not body.guard.acquire(blocking=False):
            raise UploadError(UploadCode.BUSY)
        owns_body = (body is not None and body.active and body.service is args[0]
                     and body.operation.body is body)
        try:
            try:
                return call(*args, **kwargs)
            except (UploadError, SecretError) as error:
                if (owns_body and (body.operation.effect_pending or isinstance(error, SecretError)
                        or error.code in (UploadCode.CHUNK_CONFLICT, UploadCode.SOURCE_CHANGED,
                                          UploadCode.TOO_LARGE, UploadCode.HELD, UploadCode.DISK_FULL))):
                    args[0]._fail(body.operation, str(error.code))
                raise
            except (OSError, sqlite3.Error) as error:
                disk_full = isinstance(error, OSError) and error.errno == errno.ENOSPC
                if owns_body:
                    if not disk_full:
                        body.operation.uncertain = True
                    args[0]._fail(body.operation, str(UploadCode.DISK_FULL if disk_full else UploadCode.HELD))
                raise UploadError(UploadCode.DISK_FULL if disk_full else UploadCode.HELD) from None
        finally:
            if body is not None:
                if owns_body:
                    body.operation.body_received_at = None
                    if body.consumed:
                        # New chunks committed their arrival; exact replays
                        # must not renew the previous accepted-byte deadline.
                        body.operation.last_ingress_at = None
                body.guard.release()
    return _admitted(bounded, writer=writer)


def _admitted(call: Callable[..., Any], *, writer: bool = True) -> Callable[..., Any]:
    @functools.wraps(call)
    def admitted(self: ThreadFileUploads, *args: Any, **kwargs: Any) -> Any:
        with self._admission(writer=writer):
            return call(self, *args, **kwargs)
    return admitted


def _body_lifetime(call: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(call)
    @contextmanager
    def admitted(self: ThreadFileUploads, *args: Any, **kwargs: Any) -> Iterator[BodyAdmission]:
        with self._admission(thread_bound=False), call(self, *args, **kwargs) as body:
            yield body
    return admitted


class _Slots:
    """Only counters under this lock; never SQLite, hashing, I/O or callbacks."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.live: dict[tuple[str, str], str] = {}
        self.scans: set[tuple[str, str]] = set()
        self.bodies: set[tuple[str, str]] = set()

    def claim(self, key: tuple[str, str], actor: str) -> None:
        with self.lock:
            if (len(self.live) >= 100 or sum(k[0] == key[0] for k in self.live) >= 20
                    or sum(a == actor for a in self.live.values()) >= 5
                    or len(self.scans) >= 2):
                raise UploadError(UploadCode.BUSY)
            self.live[key] = actor
            self.scans.add(key)

    def body(self, key: tuple[str, str]) -> None:
        with self.lock:
            if len(self.bodies) >= 2 or any(k[0] == key[0] for k in self.bodies):
                raise UploadError(UploadCode.BUSY)
            self.bodies.add(key)

    def release(self, key: tuple[str, str], *, terminal: bool = False) -> None:
        with self.lock:
            self.scans.discard(key)
            if terminal:
                self.live.pop(key, None)


_SLOTS = _Slots()
_SERVICES: weakref.WeakValueDictionary[str, ThreadFileUploads] = weakref.WeakValueDictionary()
_SERVICES_LOCK = threading.Lock()


@dataclass(repr=False)
class _Operation:
    operation_id: str
    owner: UploadOwner
    local: bool = True
    lock: Any = field(default_factory=threading.Lock)
    cancel: threading.Event = field(default_factory=threading.Event)
    begin_input: tuple[Any, ...] | None = None
    check: WholeFileCheck | None = None
    checked_file: CheckedFile | None = None
    staging: StagingFile | None = None
    written_hash: Any = field(default_factory=hashlib.sha256)
    written_bytes: int = 0
    cleanup_hash: Any = field(default_factory=hashlib.sha256)
    cleanup_bytes: int = 0
    terminal_target: str = "cancelled"
    uncertain: bool = False
    effect_pending: bool = False
    retirement_pending: bool = False
    begin_uncertain: bool = False
    body_received_at: float | None = None
    last_ingress_at: float | None = None
    body: BodyAdmission | None = None
    ready_committed: bool = False
    recovery_cleanup: bool = False
    cleanup_chunk_hash: Any = field(default_factory=hashlib.sha256)
    cleanup_chunk_bytes: int = 0
    cleanup_chunk_index: int = 0


@dataclass(repr=False)
class BodyAdmission:
    """Lexically held by PR B from BEFORE read through synchronous worker exit.

    Do not transfer to a task that can outlive the context or exit this context
    while its worker is still running. Cancellation must join that worker first.
    """

    service: ThreadFileUploads
    operation: _Operation
    phase: str
    revalidate: Revalidate
    active: bool = True
    consumed: bool = False
    guard: Any = field(default_factory=threading.RLock, repr=False)


@dataclass(frozen=True)
class RecoveryResult:
    proven: bool
    reason: str
    settled: int
    held: int
    pending: int
    pinned: int


@dataclass(frozen=True)
class PinnedFile:
    operation_id: str
    attachment_id: str
    display_name: str
    content_type: str | None
    size_bytes: int
    sha256: str
    receipt: tuple[int, ...]  # device, inode, length, mtime_ns, ctime_ns
    source: Path


@dataclass(frozen=True, repr=False)
class UnpinProof:
    operation_id: str
    send_id: str
    revision: int
    receipt: tuple[int, ...]
    issuer: object


@dataclass(repr=False)
class UnpinPreparation:
    operation_id: str
    send_id: str
    revision: int
    stage: StagingFile
    size_bytes: int
    sha256: str
    issuer: object
    needs_hash: bool
    offset: int = 0
    digest: Any = field(default_factory=hashlib.sha256)
    closed: bool = False

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.stage.close()


@dataclass(frozen=True)
class BoundReceipt:
    operation_id: str
    attachment_id: str
    send_id: str
    thread_id: str
    message_seq: int


class BeginStatus(dict):
    """Status mapping with an atomic, transport-only creation result."""

    def __init__(self, status: dict[str, Any]) -> None:
        super().__init__(status)
        self.created = True


class ThreadFileUploads:
    def __init__(self, runtime_root: Path, org_root: Path, db: Any,
                 configuration: UploadConfiguration, *, clock: Callable[[], float] = time.time,
                 reference_check: ReferenceCheck | None = None) -> None:
        self.capacity = ThreadFileCapacity(runtime_root, org_root, db)
        self.large_admission = LargeAdmissionBarrier()
        self.capacity.large_admission = self.large_admission
        self._large_recovery_completed = False
        self.db, self.configuration, self.clock = db, configuration, clock
        self.reference_check = reference_check
        self._unpin_issuer = object()
        self.org_key = str(org_root.absolute())
        self._lifetime = threading.Condition()
        self._callers = threading.local()
        self._active = 0
        self._closing = False
        self._closed = False
        self._map_lock = threading.Lock()
        self._ops: dict[str, _Operation] = {}
        self._retired: OrderedDict[str, None] = OrderedDict()
        # Register exclusively before reading rows; no SQLite under registry lock.
        with _SERVICES_LOCK:
            if self.org_key in _SERVICES:
                raise UploadError(UploadCode.CONFLICT)
            _SERVICES[self.org_key] = self
        with db._lock:
            validate_thread_file_schema(db._conn)
            cursor = db._conn.execute("SELECT * FROM thread_file_operations_v1 "
                                     "WHERE state NOT IN ('failed','cancelled','expired','bound')")
            with closing(cursor):
                columns = [d[0] for d in cursor.description]
                rows = [_ManifestRow(zip(columns, row)) for row in cursor]
        self._recovery = deque(row["operation_id"] for row in rows)
        self._recovery_lock = threading.Lock()
        self._recovery_counts = dict(settled=0, held=0, pinned=0)
        self._recovery_pins: set[str] = set()
        for row in rows:
            owner = self._owner(row)
            self._ops[row["operation_id"]] = _Operation(row["operation_id"], owner, local=False)
            if row["state"] not in _TERMINAL:
                with _SLOTS.lock:
                    _SLOTS.live[self._key(row["operation_id"])] = owner.actor_id

    @contextmanager
    def _admission(self, *, thread_bound: bool = True, writer: bool = True) -> Iterator[None]:
        # Nested public calls belong to the original worker. Close must allow
        # its bookkeeping to finish after admission has been fenced.
        depth = getattr(self._callers, "depth", 0)
        with self._lifetime:
            if self._closing and not depth:
                raise UploadError(UploadCode.EXPIRED)
            self._active += 1
            if thread_bound:
                self._callers.depth = depth + 1
            if writer:
                self.large_admission.enter_writer()
        try:
            yield
        finally:
            with self._lifetime:
                if thread_bound:
                    self._callers.depth = depth
                self._active -= 1
                if writer:
                    self.large_admission.leave_writer()
                self._lifetime.notify_all()

    def assert_idle(self) -> None:
        """Read-only removal preflight; a refusal never fences the service."""
        with self._lifetime:
            if self._active:
                raise UploadError(UploadCode.BUSY)

    def close(self) -> None:
        """Fence calls, join workers, retire local custody. No DB/file effects.

        Run off-loop if callers may still be active. No upload is failed,
        unlinked or released from accounting; the next process recovers it.
        """
        if getattr(self._callers, "depth", 0):
            raise UploadError(UploadCode.CONFLICT)
        with self._lifetime:
            if self._closing:
                while not self._closed:
                    self._lifetime.wait()
                return
            self._closing = True
            while self._active:
                self._lifetime.wait()
        try:
            for op in self._ops.values():
                if op.check is not None:
                    op.check.discard()
                    op.check = None
                self._close_ready(op)
            self._ops.clear()
            self._retired.clear()
        finally:
            with _SLOTS.lock:
                for key in tuple(_SLOTS.live):
                    if key[0] == self.org_key:
                        _SLOTS.live.pop(key)
                _SLOTS.scans.difference_update(k for k in tuple(_SLOTS.scans) if k[0] == self.org_key)
                _SLOTS.bodies.difference_update(k for k in tuple(_SLOTS.bodies) if k[0] == self.org_key)
            with _SERVICES_LOCK:
                if _SERVICES.get(self.org_key) is self:
                    del _SERVICES[self.org_key]
            with self._lifetime:
                self._closed = True
                self._lifetime.notify_all()

    def _binding_caller(self, conn: sqlite3.Connection) -> None:
        self.capacity._caller(conn)
        if not self.db._lock._is_owned():
            raise UploadError(UploadCode.CONFLICT)

    @staticmethod
    def _receipt(row: dict[str, Any]) -> tuple[int, ...]:
        return tuple(row[key] for key in ("device", "inode", "extent_bytes", "mtime_ns", "ctime_ns"))

    def _pinned_file(self, row: dict[str, Any]) -> PinnedFile:
        metadata = json.loads(row["metadata_json"])
        return PinnedFile(row["operation_id"], row["attachment_id"], metadata["display_name"],
                          metadata["content_type"], row["size_bytes"], row["sha256"], self._receipt(row),
                          self.capacity.org_root / "threads" / ".upload-staging" / row["operation_id"] / "ready")

    @staticmethod
    def _binding_update(conn: sqlite3.Connection, row: dict[str, Any], values: dict[str, Any]) -> None:
        assignments = ",".join(name + "=?" for name in values)
        changed = conn.execute("UPDATE thread_file_operations_v1 SET " + assignments +
                               ",revision=revision+1 WHERE operation_id=? AND revision=?",
                               (*values.values(), row["operation_id"], row["revision"]))
        if changed.rowcount != 1:
            raise UploadError(UploadCode.CONFLICT)

    def _binding_owned(self, row: dict[str, Any], owner: UploadOwner) -> None:
        if self._owner(row) != owner:
            raise UploadError(UploadCode.OWNER_MISMATCH)
        op = self._ops.get(row["operation_id"])
        if op is None or not op.local:
            raise UploadError(UploadCode.EXPIRED)

    def _ready_accounted(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        usage = self.capacity._row(conn, row["operation_id"])
        if (row["state"] != "ready" or row["cancel_requested"] or row["writer_id"] is not None
                or row["cleanup_state"] != "none" or row["send_id"] is not None
                or row["thread_id"] is not None or row["message_seq"] is not None
                or row["extent_bytes"] != row["store_bytes"] or row["store_bytes"] != row["size_bytes"]
                or usage["settlement"] != "complete" or usage["released"] or usage["held_bytes"]
                or usage["reserved_bytes"] or usage["disk_reserved_bytes"] or usage["inode_reserved"]
                or usage["materialized_bytes"] != row["size_bytes"]
                or (usage["device"], usage["inode"]) != (row["device"], row["inode"])):
            raise UploadError(UploadCode.NOT_READY)

    @_closed
    def pin_in(self, conn: sqlite3.Connection, operation_id: str, owner: UploadOwner,
               destination: UploadDestination, send_id: str, revalidate: Revalidate) -> PinnedFile:
        """Caller owns fence, db lock and transaction; rollback the whole send on refusal."""
        self._binding_caller(conn)
        _uuid(operation_id)
        _uuid(send_id)
        row = self._read(conn, operation_id)
        self._binding_owned(row, owner)
        self._live(owner, revalidate)
        if (row["draft_id"] != destination.draft_id
                or _json(json.loads(row["destination_json"])) != _json(destination.model_dump(mode="json"))):
            raise UploadError(UploadCode.CONFLICT)
        self._ready_accounted(conn, row)
        if self.clock() >= row["expires_at"]:
            raise UploadError(UploadCode.EXPIRED)
        if row["pinned_send_id"] is not None:
            if row["pinned_send_id"] != send_id:
                raise UploadError(UploadCode.CONFLICT)
            return self._pinned_file(row)
        # No operation-lock wait: finalize has completed every identity-changing
        # effect before Ready COMMIT; its remaining descriptor close is harmless.
        stage = StagingFile(self.capacity, operation_id)
        try:
            stage.open_ready(self._receipt(row))
        finally:
            stage.close()
        self._live(owner, revalidate)
        self._binding_update(conn, row, {"pinned_send_id": send_id})
        return self._pinned_file(row)

    @_closed
    def prepare_unpin(self, operation_id: str, send_id: str) -> UnpinProof:
        """Original blocking wrapper; P5 startup uses the same proof in slices."""
        work = self.begin_unpin(operation_id, send_id)
        try:
            if work.needs_hash:
                size, digest = work.stage.digest(lambda: None)
                if size != work.size_bytes or digest != work.sha256:
                    raise UploadError(UploadCode.HELD)
            receipt = work.stage.receipt
        finally:
            work.close()
        return UnpinProof(operation_id, send_id, work.revision, receipt, self._unpin_issuer)

    @_closed
    def begin_unpin(self, operation_id: str, send_id: str) -> UnpinPreparation:
        """Hold the returned Ready descriptor outside all writer custody.

        No live session or local-process ownership is required. P5 serializes
        settlement and must close this cursor. unpin_in still rejects stale
        revisions/stat proofs; this cursor alone grants no SQL authority.
        """
        if (getattr(self.capacity._local, "fenced", False) or self.db._lock._is_owned()
                or self.db.in_transaction):
            raise UploadError(UploadCode.CONFLICT)
        _uuid(operation_id)
        _uuid(send_id)
        row = self._row(operation_id)
        if row["state"] != "ready" or row["pinned_send_id"] != send_id:
            raise UploadError(UploadCode.CONFLICT)
        stage = StagingFile(self.capacity, operation_id)
        try:
            stage.open_returned(self._receipt(row))
            return UnpinPreparation(operation_id, send_id, row["revision"], stage,
                row["size_bytes"], row["sha256"], self._unpin_issuer, stage.receipt != self._receipt(row))
        except BaseException:
            stage.close()
            raise

    @_closed
    def step_unpin(self, work: UnpinPreparation, *, max_seconds: float = 1.0,
                   max_bytes: int = CHUNK_BYTES) -> UnpinProof | None:
        """Bounded cooperative proof hashing, with progress retained in RAM.

        Every slice permits one bounded pread. Individual native calls cannot
        be preempted. A crash discards only this cursor, never file ownership.
        """
        if (getattr(self.capacity._local, "fenced", False) or self.db._lock._is_owned()
                or self.db.in_transaction or type(work) is not UnpinPreparation
                or work.issuer is not self._unpin_issuer or work.closed
                or type(max_bytes) is not int or not 1 <= max_bytes <= CHUNK_BYTES
                or type(max_seconds) not in (int, float) or not 0 <= max_seconds <= 10):
            raise UploadError(UploadCode.CONFLICT)
        work.stage.verify()
        deadline = time.monotonic() + max_seconds
        remaining = max_bytes
        if work.needs_hash:
            while remaining:
                with gauge.lease("upload_processing") as allocation:
                    block = os.pread(work.stage.fd, min(65_536, remaining), work.offset)
                    allocation.buffers(block)
                    if not block:
                        work.stage.verify()
                        if work.offset != work.size_bytes or work.digest.hexdigest() != work.sha256:
                            raise UploadError(UploadCode.HELD)
                        work.needs_hash = False
                        break
                    work.offset += len(block)
                    remaining -= len(block)
                    work.digest.update(block)
                    del block
                if time.monotonic() >= deadline:
                    return None
            if work.needs_hash:
                return None
        return UnpinProof(work.operation_id, work.send_id, work.revision, work.stage.receipt, self._unpin_issuer)

    @_closed
    def unpin_in(self, conn: sqlite3.Connection, operation_id: str, send_id: str,
                 *, proof: UnpinProof | None = None) -> None:
        """Only the holding send may unpin; never hashes or mutates process state."""
        self._binding_caller(conn)
        _uuid(operation_id)
        _uuid(send_id)
        row = self._read(conn, operation_id)
        if row["state"] != "ready":
            raise UploadError(UploadCode.CONFLICT)
        if row["pinned_send_id"] is None:
            return
        if row["pinned_send_id"] != send_id:
            raise UploadError(UploadCode.CONFLICT)
        expected = self._receipt(row)
        if proof is not None:
            if (type(proof) is not UnpinProof or proof.issuer is not self._unpin_issuer
                    or (proof.operation_id, proof.send_id, proof.revision) !=
                       (operation_id, send_id, row["revision"]) or proof.receipt[:4] != expected[:4]):
                raise UploadError(UploadCode.CONFLICT)
            expected = proof.receipt
        stage = StagingFile(self.capacity, operation_id)
        try:
            stage.open_ready(expected)
            info = stage.verify()
        finally:
            stage.close()
        self._binding_update(conn, row, {**self._stat_values(info), "pinned_send_id": None})

    @_closed
    def bound_in(self, conn: sqlite3.Connection, operation_id: str, owner: UploadOwner,
                 send_id: str, thread_id: str, message_seq: int) -> BoundReceipt:
        """After P5's standard inserts, join its atomic message COMMIT, never publish alone."""
        self._binding_caller(conn)
        _uuid(operation_id)
        _uuid(send_id)
        if type(message_seq) is not int or message_seq < 1:
            raise UploadError(UploadCode.INVALID_REQUEST)
        row = self._read(conn, operation_id)
        if self._owner(row) != owner:
            raise UploadError(UploadCode.OWNER_MISMATCH)
        receipt = BoundReceipt(operation_id, row["attachment_id"], send_id, thread_id, message_seq)
        if row["state"] == "bound":
            if (row["send_id"], row["thread_id"], row["message_seq"]) != (send_id, thread_id, message_seq):
                raise UploadError(UploadCode.CONFLICT)
            return receipt
        self._binding_owned(row, owner)
        self._ready_accounted(conn, row)
        if row["pinned_send_id"] != send_id:
            raise UploadError(UploadCode.CONFLICT)
        destination = json.loads(row["destination_json"])
        if destination["kind"] == "thread" and destination["thread_id"] != thread_id:
            raise UploadError(UploadCode.CONFLICT)
        facts = self._pinned_file(row)
        # Standard projections and the actual message must already exist in
        # this transaction. P5 owns its send receipt and authority revalidation.
        common = (thread_id, facts.display_name, facts.size_bytes, facts.content_type, owner.actor_id)
        scoped = conn.execute("SELECT 1 FROM thread_scoped_attachments WHERE attachment_id=? AND thread_id=? "
                              "AND display_name=? AND size_bytes=? AND content_type IS ? AND uploaded_by=?",
                              (facts.attachment_id, *common)).fetchone()
        message = conn.execute("SELECT 1 FROM thread_message_attachments a JOIN thread_messages m "
                               "ON m.thread_id=a.thread_id AND m.seq=a.message_seq "
                               "WHERE a.thread_attachment_id=? AND a.thread_id=? AND a.display_name=? "
                               "AND a.size_bytes=? AND a.content_type IS ? AND a.uploaded_by=? AND a.message_seq=?",
                               (facts.attachment_id, *common, message_seq)).fetchone()
        if scoped is None or message is None:
            raise UploadError(UploadCode.CONFLICT)
        info = StagingFile(self.capacity, operation_id).bound_stat(facts.receipt, thread_id, facts.attachment_id)
        self._binding_update(conn, row, {**self._stat_values(info), "state": "bound", "pinned_send_id": None,
                                       "send_id": send_id, "thread_id": thread_id, "message_seq": message_seq})
        return receipt

    @_admitted
    def after_commit(self, operation_ids: Iterable[str]) -> None:
        """Idempotent stored-row bookkeeping after COMMIT, never transaction authority."""
        if getattr(self.capacity._local, "fenced", False) or self.db._lock._is_owned():
            raise UploadError(UploadCode.CONFLICT)
        # The connection is shared. Let another thread finish its transaction
        # before inspecting it; that writer is not this caller's custody.
        # Drop the DB lock before any operation lock/bookkeeping below.
        with self.db._lock:
            if self.db._conn.in_transaction:
                raise UploadError(UploadCode.CONFLICT)
        for operation_id in operation_ids:
            try:
                row = self._row(operation_id)
            except UploadError as error:
                if error.code != UploadCode.NOT_FOUND:
                    raise
                # An uncertain Begin may have no committed row. Its original
                # retirement path, not a publication notification, owns it.
                continue
            op = self._ops.get(operation_id)
            if row["state"] == "bound":
                if op is not None and op.lock.acquire(blocking=False):
                    try:
                        self._close_ready(op)
                        _SLOTS.release(self._key(operation_id), terminal=True)
                        self._retire(op)
                    finally:
                        op.lock.release()
            elif (row["state"] == "ready" and row["pinned_send_id"] is None
                  and op is not None and not op.local and self._recovery_lock.acquire(blocking=False)):
                try:
                    if operation_id in self._recovery_pins:
                        self._recovery_pins.remove(operation_id)
                        self._recovery_counts["pinned"] -= 1
                        self._recovery.append(operation_id)
                finally:
                    self._recovery_lock.release()

    @_admitted
    def recover(self, proof: Any, *, max_operations: int = 100,
                max_seconds: float = 10.0) -> RecoveryResult:
        """One bounded previous-process pass. Never inventories or admits bytes.

        Counts are cumulative for this constructor's snapshot. Held and pinned
        entries are examined once per instance, so neither can starve the queue.
        A paused hash rotates behind other rows and resumes with held custody.
        """
        from runtime.daemon.lifetime_lock import LockProof
        if (type(max_operations) is not int or not 1 <= max_operations <= 100
                or type(max_seconds) not in (int, float) or not 0 < max_seconds <= 10):
            raise UploadError(UploadCode.INVALID_REQUEST)

        def result(proven: bool, reason: str) -> RecoveryResult:
            if not proven:
                self.large_admission.recovery_deferred()
                self._large_recovery_completed = False
            if (proven and reason == "recovered" and not self._recovery
                    and not self._large_recovery_completed):
                self.large_admission.recovery_completed()
                self._large_recovery_completed = True
            return RecoveryResult(proven, reason, pending=len(self._recovery), **self._recovery_counts)

        if type(proof) is not LockProof or proof.proven is not True:
            return result(False, "lock_not_proven")
        # The owning startup adapter retains these fences throughout this call.
        # Synthetic/offline DBs need not have an attached runtime org fence.
        fence = getattr(self.db, "_org_access_fence", None)
        if fence is not None:
            try:
                fence.assert_held()
            except Exception:
                return result(False, "org_fence_not_held")
        if not self._recovery_lock.acquire(blocking=False):
            return result(True, "recovery_busy")
        stop = time.monotonic() + max_seconds
        try:
            for _ in range(min(max_operations, len(self._recovery))):
                if time.monotonic() >= stop:
                    break
                # Keep the selected row pending until its disposition is
                # known. Concurrent callers and unexpected errors must not
                # mistake an in-flight hash for an empty recovery queue.
                operation_id = self._recovery[0]
                op = self._ops.get(operation_id)
                if op is None or op.local:
                    self._recovery.popleft()
                    self._recovery_counts["settled"] += 1
                    continue
                if not op.lock.acquire(blocking=False):
                    self._recovery.rotate(-1)
                    continue
                try:
                    if fence is not None:
                        try:
                            fence.assert_held()
                        except Exception:
                            return result(False, "org_fence_not_held")
                    outcome = self._recover_one(op, stop)
                except (OSError, sqlite3.Error, UploadError):
                    self._hold(op)
                    try:
                        outcome = "held" if self._row(operation_id)["state"] == "held" else "pending"
                    except (OSError, sqlite3.Error, UploadError):
                        outcome = "pending"
                finally:
                    op.lock.release()
                if outcome == "pending":
                    self._recovery.rotate(-1)
                else:
                    self._recovery.popleft()
                    self._recovery_counts[outcome] += 1
                    if outcome == "pinned":
                        self._recovery_pins.add(operation_id)
            return result(True, "recovered")
        finally:
            self._recovery_lock.release()

    @staticmethod
    def _cleanup_outcome(row: dict[str, Any]) -> str:
        marker = row["writer_id"]
        if marker in ("cleanup:failed", "cleanup:expired", "cleanup:cancelled"):
            return marker.split(":", 1)[1]
        if row["state"] == "held":
            raise UploadError(UploadCode.HELD)
        if row["error_code"] is None:
            return "cancelled"
        if row["error_code"] != str(UploadCode.EXPIRED):
            return "failed"
        # Pre-A3 operation_expired could mean failed or expired. Do not invent
        # an outcome for an old ambiguous cancellation COMMIT.
        raise UploadError(UploadCode.HELD)

    def _recover_one(self, op: _Operation, deadline: float) -> str:
        row = self._row(op.operation_id)  # operation lock is already held
        if row["state"] in _TERMINAL:
            return "settled"
        if row["pinned_send_id"] is not None:
            return "pinned"
        _uuid(op.operation_id)  # Persisted names must still be generated UUID slots.
        stage = op.staging
        if stage is None:
            # A detached descriptor invalidates every process-local hash cursor.
            op.cleanup_hash = hashlib.sha256()
            op.cleanup_bytes = op.cleanup_chunk_bytes = op.cleanup_chunk_index = 0
            op.cleanup_chunk_hash = hashlib.sha256()
            stage = StagingFile(self.capacity, op.operation_id)
            op.staging = stage
            exists = stage.open_recovery(row, cleanup=True)
            cleanup_held = (row["state"] == "held" and row["cancel_requested"]
                            and row["writer_id"] in ("cleanup:failed", "cleanup:expired", "cleanup:cancelled"))
            if not exists and row["inode"] is not None and row["state"] != "cancelling" and not cleanup_held:
                raise UploadError(UploadCode.HELD)
        if (row["state"] in ("ready", "finalizing") and stage.fd is not None
                and stage.name == "ready" and not row["cancel_requested"]):
            # Ready cannot use the interrupted-write cleanup exception.
            if stage.receipt is None or stage.receipt[2] != row["size_bytes"]:
                raise UploadError(UploadCode.HELD)
            if not self._recovery_digest(op, row, deadline, cleanup=False):
                return "pending"
            stage.sync()
            info = stage.verify()
            with self._transaction() as conn:
                current = self._read(conn, op.operation_id)
                if current != row:
                    raise UploadError(UploadCode.HELD)
                if current["state"] != "ready":
                    # Existing reservation arithmetic, no capacity/config gate.
                    self.capacity.materialize(conn, op.operation_id, FileAllocation.from_stat(info), complete=True)
                    self._update(conn, op, {**self._stat_values(info), "state": "ready",
                                            "writer_id": None, "cleanup_state": "none", "error_code": None})
            op.written_hash, op.written_bytes = op.cleanup_hash.copy(), op.cleanup_bytes
            op.ready_committed = True
            self._close_ready(op)
            # Keep the original receipt/deadline; an already-expired Ready uses
            # the same cleanup as ordinary custody expiry before adoption ends.
            if self.clock() < row["expires_at"]:
                op.local = True
                return "settled"
            op.terminal_target = "expired"
            row = self._row(op.operation_id)
        elif row["state"] == "ready":
            # Ready at part or missing is unexpected, never an absence release.
            raise UploadError(UploadCode.HELD)
        elif row["state"] == "cancelling":
            op.terminal_target = self._cleanup_outcome(row)
        elif row["state"] == "held" and row["cancel_requested"]:
            op.terminal_target = self._cleanup_outcome(row)
        else:
            op.terminal_target = "failed"
        if row["state"] != "cancelling":
            with self._transaction() as conn:
                current = self._read(conn, op.operation_id)
                if current["state"] in _TERMINAL or current["pinned_send_id"] is not None:
                    raise UploadError(UploadCode.HELD)
                self._update(conn, op, {"state": "cancelling", "cancel_requested": 1,
                    "cleanup_state": "pending", "writer_id": "cleanup:" + op.terminal_target,
                    "error_code": str(UploadCode.EXPIRED) if op.terminal_target in ("failed", "expired")
                    and not current["cancel_requested"] else current["error_code"]})
        op.recovery_cleanup = True
        op.cancel.set()
        self._cleanup(op, deadline=deadline)
        state = self._row(op.operation_id)["state"]
        return "settled" if state in _TERMINAL else "held" if state == "held" else "pending"

    def _recovery_digest(self, op: _Operation, row: dict[str, Any], deadline: float | None,
                         *, cleanup: bool) -> bool:
        stage = op.staging
        if stage is None or stage.fd is None:
            raise UploadError(UploadCode.HELD)
        stage.verify()
        advanced = False
        while True:
            if advanced and deadline is not None and time.monotonic() >= deadline:
                return False
            with gauge.lease("upload_processing") as allocation:
                block = os.pread(stage.fd, 64 * 1024, op.cleanup_bytes)
                allocation.buffers(block)
                if not block:
                    break
                if cleanup and op.cleanup_bytes < row["store_bytes"]:
                    # Read boundaries are smaller than protocol chunks. Hash each
                    # fully receipted chunk independently against its clean manifest.
                    start = 0
                    while start < len(block) and op.cleanup_bytes + start < row["store_bytes"]:
                        offset = op.cleanup_chunk_index * 36
                        length = struct.unpack_from(">I", row["manifest"], offset)[0]
                        take = min(len(block) - start, length - op.cleanup_chunk_bytes,
                                   row["store_bytes"] - op.cleanup_bytes - start)
                        if take <= 0:
                            raise UploadError(UploadCode.HELD)
                        op.cleanup_chunk_hash.update(memoryview(block)[start:start + take])
                        op.cleanup_chunk_bytes += take
                        start += take
                        if op.cleanup_chunk_bytes == length:
                            if op.cleanup_chunk_hash.digest() != row["manifest"][offset + 4:offset + 36]:
                                raise UploadError(UploadCode.HELD)
                            op.cleanup_chunk_hash = hashlib.sha256()
                            op.cleanup_chunk_bytes = 0
                            op.cleanup_chunk_index += 1
                op.cleanup_hash.update(block)
                op.cleanup_bytes += len(block)
                advanced = True
                del block
        stage.verify()
        if op.cleanup_bytes != stage.receipt[2]:
            raise UploadError(UploadCode.HELD)
        if cleanup:
            if (op.cleanup_bytes < row["store_bytes"] or op.cleanup_chunk_bytes
                    or op.cleanup_bytes > min(row["size_bytes"], row["store_bytes"] + CHUNK_BYTES)):
                raise UploadError(UploadCode.HELD)
        if not cleanup or op.cleanup_bytes == row["size_bytes"] == row["store_bytes"]:
            if op.cleanup_bytes != row["size_bytes"] or op.cleanup_hash.hexdigest() != row["sha256"]:
                raise UploadError(UploadCode.HELD)
        return True

    def _key(self, operation_id: str) -> tuple[str, str]:
        return self.org_key, operation_id

    @staticmethod
    def _owner(row: dict[str, Any]) -> UploadOwner:
        return UploadOwner(actor_id=row["actor_id"], kind=row["proof_kind"], task_id=row["task_id"],
                           session_id=row["session_id"], proof_thread_id=row["proof_thread_id"],
                           invocation_id=row["invocation_id"])

    @staticmethod
    def _live(owner: UploadOwner, revalidate: Revalidate) -> None:
        if revalidate() is not True:
            raise UploadError(UploadCode.PROOF_CONSUMED if owner.kind == "invocation" else UploadCode.PROOF_INVALID)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        # The exact operation lock may already be held; no service-wide lock is.
        with self.capacity.fenced(), self.db._lock:
            conn = self.db._conn
            if conn.in_transaction:
                raise UploadError(UploadCode.CONFLICT)
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    @staticmethod
    def _read(conn: sqlite3.Connection, operation_id: str) -> dict[str, Any]:
        with closing(conn.execute("SELECT * FROM thread_file_operations_v1 WHERE operation_id=?", (operation_id,))) as cursor:
            row = cursor.fetchone()
            if row is None:
                raise UploadError(UploadCode.NOT_FOUND)
            return _ManifestRow(zip((d[0] for d in cursor.description), row))

    def _row(self, operation_id: str) -> dict[str, Any]:
        with self.db._lock:
            return self._read(self.db._conn, operation_id)

    def _get(self, operation_id: str, owner: UploadOwner, *, mutation: bool = True) -> _Operation:
        _uuid(operation_id)
        row = self._row(operation_id)
        if self._owner(row) != owner:
            raise UploadError(UploadCode.OWNER_MISMATCH)
        with self._map_lock:
            op = self._ops.get(operation_id)
        if mutation and (op is None or not op.local):
            raise UploadError(UploadCode.EXPIRED)
        if op is None:
            # Terminal historical rows need no resident process state.
            op = _Operation(operation_id, owner, local=False)
        return op

    def _expired(self, row: dict[str, Any], received_at: float | None = None,
                 last_ingress_at: float | None = None) -> bool:
        now = self.clock()
        last_byte = max(row["last_byte_at"], last_ingress_at or row["last_byte_at"])
        return (now >= row["expires_at"] or
                (row["state"] not in ("finalizing", "ready", "bound") and
                 (now if received_at is None else received_at) >= last_byte + INACTIVITY_SECONDS))

    def _checkpoint(self, op: _Operation, revalidate: Revalidate,
                    received_at: float | None = None) -> None:
        self._live(op.owner, revalidate)
        with self.db._lock:
            row = self._read(self.db._conn, op.operation_id)
            if op.cancel.is_set() or row["cancel_requested"]:
                raise _Draining()
            if row["state"] in _TERMINAL or row["state"] == "held":
                raise UploadError(UploadCode.HELD if row["state"] == "held" else UploadCode.EXPIRED)
            if self._expired(row, received_at, op.last_ingress_at):
                op.terminal_target = "expired"
                op.cancel.set()
                raise _Draining()

    def _update(self, conn: sqlite3.Connection, op: _Operation, values: dict[str, Any],
                revalidate: Revalidate | None = None, *, received_at: float | None = None) -> None:
        row = self._read(conn, op.operation_id)
        if revalidate is not None:
            self._live(op.owner, revalidate)
            if op.cancel.is_set() or row["cancel_requested"]:
                raise _Draining()
            if self._expired(row, received_at, op.last_ingress_at):
                op.terminal_target = "expired"
                op.cancel.set()
                raise _Draining()
        assignments = ",".join(name + "=?" for name in values)
        cursor = conn.execute("UPDATE thread_file_operations_v1 SET " + assignments +
                              ",revision=revision+1 WHERE operation_id=? AND revision=?",
                              (*values.values(), op.operation_id, row["revision"]))
        if cursor.rowcount != 1:
            raise UploadError(UploadCode.CONFLICT)

    def _status(self, row: dict[str, Any], *, capacity: bool) -> dict[str, Any]:
        counts = None
        if capacity:
            try:
                self.large_admission.require_ready()
                usage = self.capacity.usage(self.configuration)
                policy = self.configuration.private_thread_storage
                if policy is not None:
                    counts = dict(used_bytes=usage.used_bytes, reserved_bytes=usage.reserved_bytes,
                                  limit_bytes=policy.limit_bytes, warning_bytes=policy.warning_bytes,
                                  warning=usage.warning)
            except (UploadError, OSError, sqlite3.Error):
                pass
        error = None
        if row["error_code"]:
            try:
                error = UploadError(UploadCode(row["error_code"])).detail()
            except ValueError:
                # SecretError's fixed refusal code, without any match details.
                error = ({"code": REFUSAL_CODE, "message": REFUSAL_MESSAGE}
                         if row["error_code"] == REFUSAL_CODE else UploadError(UploadCode.HELD).detail())
        current_bytes = row["check_bytes"] if row["state"] == "checking" else row["store_bytes"]
        return dict(version=1, operation_id=row["operation_id"], state=row["state"],
                    check_bytes=row["check_bytes"], store_bytes=row["store_bytes"],
                    size_bytes=row["size_bytes"], chunk_bytes=CHUNK_BYTES,
                    next_index=(current_bytes + CHUNK_BYTES - 1) // CHUNK_BYTES,
                    expires_at=datetime.fromtimestamp(row["expires_at"], timezone.utc).isoformat(),
                    attachment_id=row["attachment_id"], sha256=row["sha256"], capacity=counts,
                    error=error, committed_message=None if row["state"] != "bound" else
                    dict(thread_id=row["thread_id"], message_seq=row["message_seq"], send_id=row["send_id"]))

    @functools.partial(_closed, writer=False)
    def status(self, operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]:
        # Caller verifies the historical row/participation even for False. No
        # snapshot, inventory or fresh capacity lookup in receipt-only mode.
        active = revalidate() is True
        self._get(operation_id, owner, mutation=False)
        return self._status(self._row(operation_id), capacity=active)

    def refresh_usage(self, *, restart: bool = False, batch_entries: int = 256) -> CapacityResult:
        """Only a post-recovery, post-drain restarted epoch may open admission."""
        with self._admission(writer=False):
            generation = self.large_admission.start_inventory(restart=restart)
            result = self.capacity.inventory(restart=restart, batch_entries=batch_entries)
            self.large_admission.finish_inventory(generation)
            return result

    @functools.partial(_closed, writer=False)
    def begin(self, operation_id: str, owner: UploadOwner, destination: UploadDestination,
              revalidate: Revalidate, *, display_name: str, content_type: str | None,
              size_bytes: int | None) -> dict[str, Any]:
        _uuid(operation_id)
        self._live(owner, revalidate)
        self.configuration.require_begin()
        if size_bytes is not None and (type(size_bytes) is not int or size_bytes < 0):
            raise UploadError(UploadCode.INVALID_REQUEST)
        if size_bytes is not None and size_bytes > MAX_FILE_BYTES:
            raise UploadError(UploadCode.TOO_LARGE)
        if size_bytes is None or size_bytes > SMALL_FILE_BYTES:
            self.large_admission.require_ready()
        signature = (destination, display_name, content_type, size_bytes)
        try:
            persisted = self._row(operation_id)
        except UploadError as error:
            if error.code != UploadCode.NOT_FOUND:
                raise
            persisted = None
        with self._map_lock:
            op = self._ops.get(operation_id)
            if op is None:
                if persisted is not None:
                    if self._owner(persisted) != owner:
                        raise UploadError(UploadCode.OWNER_MISMATCH)
                    raise UploadError(UploadCode.EXPIRED)
                op = _Operation(operation_id, owner, begin_input=signature)
                # Publish only after owning initialization. A duplicate sees
                # busy until the atomic owner/reservation row exists.
                op.lock.acquire()
                self._ops[operation_id] = op
                new = True
            else:
                new = False
        if not new:
            if op.owner != owner:
                raise UploadError(UploadCode.OWNER_MISMATCH)
            if not op.lock.acquire(blocking=False):
                raise UploadError(UploadCode.BUSY)
            try:
                self._get(operation_id, owner)
                if op.begin_input != signature:
                    raise UploadError(UploadCode.CONFLICT)
                self._live(owner, revalidate)
                return self._status(self._row(operation_id), capacity=True)
            finally:
                op.lock.release()
        claimed = committed = False
        try:
            _SLOTS.claim(self._key(operation_id), owner.actor_id)
            claimed = True
            requested = MAX_FILE_BYTES if size_bytes is None else size_bytes
            self.capacity.preflight(requested, self.configuration)
            with self.capacity._directory("") as private_root:
                disk_backed(private_root)
            op.check = WholeFileCheck.from_org(self.capacity.org_root, display_name=display_name,
                                               content_type=content_type, declared_size=size_bytes)
            now = self.clock()
            with self._transaction() as conn:
                self._live(owner, revalidate)
                values = dict(operation_id=operation_id, actor_id=owner.actor_id, proof_kind=owner.kind,
                              task_id=owner.task_id, session_id=owner.session_id,
                              proof_thread_id=owner.proof_thread_id, invocation_id=owner.invocation_id,
                              destination_json=destination.model_dump_json(), draft_id=destination.draft_id,
                              state="checking", revision=0, created_at=now, last_byte_at=now,
                              expires_at=now + CUSTODY_SECONDS, reserved_bytes=requested,
                              check_bytes=0, store_bytes=0, create_intent=0, cleanup_state="none",
                              cancel_requested=0)
                conn.execute("INSERT INTO thread_file_operations_v1 (" + ",".join(values) +
                             ") VALUES (" + ",".join("?" for _ in values) + ")", tuple(values.values()))
                self._live(owner, revalidate)
                self.capacity.reserve_in(conn, operation_id, requested, self.configuration,
                                         protocol=True, operation_id=operation_id)
                # Reservation admission can wait on SQLite/filesystem probes.
                self._live(owner, revalidate)
            committed = True
        except (OSError, sqlite3.Error):
            # A transport/storage exception after COMMIT may have committed. A
            # readable durable owner retains its slot/reservation, never an
            # ownerless allocation or a second Begin effect.
            try:
                self._row(operation_id)
            except UploadError as error:
                committed = error.code != UploadCode.NOT_FOUND
            except (OSError, sqlite3.Error):
                # An unreadable outcome cannot release a possibly committed
                # live slot. A later tick proves both rows absent or holds them.
                committed = True
                op.begin_uncertain = True
            else:
                committed = True
            if committed:
                op.uncertain = True
                op.cancel.set()
                self._hold(op)
            raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None
        finally:
            if not committed:
                if op.check is not None:
                    op.check.discard()
                if claimed:
                    _SLOTS.release(self._key(operation_id), terminal=True)
                with self._map_lock:
                    self._ops.pop(operation_id, None)
            op.lock.release()
        return BeginStatus(self._status(self._row(operation_id), capacity=True))

    @contextmanager
    def _worker(self, op: _Operation, revalidate: Revalidate, *, phases: tuple[str, ...],
                replay: tuple[str, ...] = ()) -> Iterator[dict[str, Any]]:
        if not op.lock.acquire(blocking=False):
            raise UploadError(UploadCode.BUSY)
        # No mutation/failure/retirement handling until phase admission from
        # this locked row. Early snapshots can only replay or refuse.
        try:
            row = self._row(op.operation_id)
            if self._owner(row) != op.owner:
                raise UploadError(UploadCode.OWNER_MISMATCH)
            self._live(op.owner, revalidate)
            if row["state"] not in phases and row["state"] not in replay:
                raise UploadError(UploadCode.EXPIRED if row["state"] == "cancelling"
                                  else UploadCode.INVALID_ORDER)
        except BaseException:
            op.lock.release()
            raise
        if row["state"] in replay:
            try:
                yield row
            finally:
                op.lock.release()
            return
        try:
            try:
                self._checkpoint(op, revalidate)
            except _Draining:
                raise UploadError(UploadCode.EXPIRED) from None
            with self._transaction() as conn:
                self._update(conn, op, {"writer_id": str(uuid4())}, revalidate)
            try:
                yield row
            except _Draining:
                pass
            except (SecretError, UploadError) as error:
                if not op.ready_committed and (op.effect_pending or isinstance(error, SecretError) or error.code in (
                        UploadCode.CHUNK_CONFLICT, UploadCode.SOURCE_CHANGED, UploadCode.TOO_LARGE,
                        UploadCode.HELD, UploadCode.DISK_FULL)):
                    self._fail(op, str(error.code))
                raise
            except (OSError, sqlite3.Error) as error:
                code = UploadCode.DISK_FULL if isinstance(error, OSError) and error.errno == errno.ENOSPC else UploadCode.HELD
                if not op.ready_committed:
                    op.uncertain = isinstance(error, sqlite3.Error)
                    self._fail(op, str(code))
                raise UploadError(code) from None
        except _Draining:
            raise UploadError(UploadCode.EXPIRED) from None
        except (OSError, sqlite3.Error):
            if not op.ready_committed:
                op.uncertain = True
            raise UploadError(UploadCode.HELD) from None
        finally:
            # We are the worker and all byte/hash/fsync work has returned. No
            # canceller ever closes this descriptor or releases these slots.
            released = False
            original_error = sys.exc_info()[0] is not None
            retirement_error = False
            try:
                # At most two passes: ordinary retirement, then a cancellation
                # that won the last-check race. Failed storage never spins.
                for attempt in range(2):
                    row = self._row(op.operation_id)
                    if op.uncertain:
                        self._hold(op)
                    elif op.cancel.is_set() or row["cancel_requested"]:
                        self._cleanup(op)
                    elif row["state"] not in _TERMINAL | {"held", "ready"}:
                        with self._transaction() as conn:
                            self._update(conn, op, {"writer_id": None})
                    with self.db._lock:
                        row = self._read(self.db._conn, op.operation_id)
                        if (not op.retirement_pending and attempt == 0
                                and row["state"] not in _TERMINAL | {"held"}
                                and (op.cancel.is_set() or row["cancel_requested"])):
                            continue
                        op.lock.release()
                        released = True
                        break
            except (OSError, sqlite3.Error, UploadError):
                retirement_error = True
                if not op.ready_committed:
                    op.retirement_pending = True
                    op.uncertain = True
                    op.cancel.set()
                    # Unknown pre-Ready effects remain conservatively held.
                    self._hold(op)
            finally:
                if not released:
                    op.lock.release()
            if retirement_error and not original_error:
                raise UploadError(UploadCode.HELD) from None

    @_body_lifetime
    @contextmanager
    def admit_body(self, operation_id: str, owner: UploadOwner, revalidate: Revalidate,
                   *, phase: str) -> Iterator[BodyAdmission]:
        """Take before reading. Hold through body read AND joined worker return."""
        self._live(owner, revalidate)
        op = self._get(operation_id, owner)
        if phase not in ("checking", "storing"):
            raise UploadError(UploadCode.INVALID_REQUEST)
        if self._row(operation_id)["state"] != phase:
            raise UploadError(UploadCode.INVALID_ORDER)
        key = self._key(operation_id)
        _SLOTS.body(key)
        body = BodyAdmission(self, op, phase, revalidate)
        try:
            with self._worker(op, revalidate, phases=(phase,)):
                op.body = body
                try:
                    yield body
                finally:
                    # Even an early adapter/context exit must join the actual
                    # chunk call before retiring descriptors or admission.
                    with body.guard:
                        body.active = False
                        op.body = None
        finally:
            body.active = False
            with _SLOTS.lock:
                _SLOTS.bodies.discard(key)

    @_admitted
    def body_progress(self, body: BodyAdmission) -> None:
        """Record actual ingress, never status polls or CPU scan progress.

        RAM-only until a chunk receipt; restart already expires checking rows.
        The adapter calls only for nonempty frames, before chunk consumption.
        """
        with body.guard:
            if (not body.active or body.consumed or body.service is not self
                    or body.operation.body is not body):
                raise UploadError(UploadCode.INVALID_ORDER)
            now = self.clock()
            self._checkpoint(body.operation, body.revalidate, now)
            body.operation.last_ingress_at = now

    def _body(self, body: BodyAdmission, phase: str, received_at: float) -> _Operation:
        if (not body.active or body.service is not self or body.phase != phase
                or body.operation.body is not body):
            raise UploadError(UploadCode.INVALID_ORDER)
        with body.guard:
            if body.consumed:
                raise UploadError(UploadCode.INVALID_ORDER)
            body.consumed = True
        op = body.operation
        op.body_received_at = received_at
        self._checkpoint(op, body.revalidate, received_at)
        if self._row(op.operation_id)["state"] != phase:
            raise UploadError(UploadCode.INVALID_ORDER)
        return op

    @_closed
    def check_chunk(self, body: BodyAdmission, index: int, data: bytes) -> dict[str, Any]:
        received_at = self.clock()
        op = self._body(body, "checking", received_at)
        if op.check is None:
            raise UploadError(UploadCode.EXPIRED)
        advanced = op.check.add(index, data)
        with self._transaction() as conn:
            self._update(conn, op, {"check_bytes": op.check.byte_count,
                                    **({"last_byte_at": received_at} if advanced else {})}, body.revalidate,
                         received_at=received_at)
        return self._status(self._row(op.operation_id), capacity=True)

    @_closed
    def checked(self, operation_id: str, owner: UploadOwner, revalidate: Revalidate,
                *, byte_count: int, sha256: str) -> dict[str, Any]:
        self._live(owner, revalidate)
        op = self._get(operation_id, owner)
        row = self._row(operation_id)
        if row["state"] in ("storing", "finalizing", "ready", "bound"):
            if type(byte_count) is not int or row["size_bytes"] != byte_count or row["sha256"] != sha256:
                raise UploadError(UploadCode.CONFLICT)
            return self._status(row, capacity=True)
        if row["state"] != "checking":
            raise UploadError(UploadCode.INVALID_ORDER)
        with self._worker(op, revalidate, phases=("checking",),
                          replay=("storing", "finalizing", "ready", "bound")) as row:
            if row["state"] != "checking":
                if type(byte_count) is not int or row["size_bytes"] != byte_count or row["sha256"] != sha256:
                    raise UploadError(UploadCode.CONFLICT)
                return self._status(row, capacity=True)
            if op.check is None:
                raise UploadError(UploadCode.EXPIRED)
            # An incomplete refresh/floor refusal must leave pass 1 retryable;
            # do not commit storing before the pre-create capacity gate passes.
            self.capacity.check_write(operation_id, self.configuration)
            receipt = op.check.checked(byte_count, sha256)
            with self._transaction() as conn:
                self._update(conn, op, dict(state="storing", metadata_json=_json({
                    "display_name": receipt.display_name, "content_type": receipt.content_type}),
                    size_bytes=receipt.size_bytes, manifest=receipt.manifest, sha256=receipt.sha256,
                    snapshot_revision=receipt.snapshot_revision, snapshot_availability=receipt.snapshot_availability,
                    attachment_id="att-" + str(uuid4()), create_intent=1), revalidate)
            op.effect_pending = True
            op.checked_file = receipt
            op.check.discard()
            op.check = None
            _SLOTS.release(self._key(operation_id))
            op.staging = StagingFile(self.capacity, operation_id)
            info = op.staging.create(lambda: self._checkpoint(op, revalidate))
            with self._transaction() as conn:
                self._update(conn, op, self._stat_values(info), revalidate)
                self._materialize(conn, op, info, revalidate)
            op.effect_pending = False
        return self._status(self._row(operation_id), capacity=True)

    def _materialize(self, conn: sqlite3.Connection, op: _Operation, info: os.stat_result,
                     revalidate: Revalidate, *, complete: bool = False) -> None:
        self._live(op.owner, revalidate)
        self.capacity.materialize(conn, op.operation_id, FileAllocation.from_stat(info), complete=complete)
        self._live(op.owner, revalidate)

    @staticmethod
    def _stat_values(info: os.stat_result) -> dict[str, Any]:
        return dict(device=info.st_dev, inode=info.st_ino, extent_bytes=info.st_size,
                    mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)

    @_closed
    def store_chunk(self, body: BodyAdmission, index: int, data: bytes) -> dict[str, Any]:
        received_at = self.clock()
        op = self._body(body, "storing", received_at)
        receipt, stage = op.checked_file, op.staging
        if receipt is None or stage is None or stage.fd is None:
            raise UploadError(UploadCode.HELD)
        row = self._row(op.operation_id)
        next_index = (row["store_bytes"] + CHUNK_BYTES - 1) // CHUNK_BYTES
        if type(index) is not int or index < 0 or type(data) is not bytes:
            raise UploadError(UploadCode.INVALID_REQUEST)
        if index > next_index:
            raise UploadError(UploadCode.INVALID_ORDER)
        receipt.verify_chunk(index, data)
        if index < next_index:
            return self._status(row, capacity=True)
        self.capacity.check_write(op.operation_id, self.configuration)
        stage.verify()
        self._checkpoint(op, body.revalidate, received_at)
        op.effect_pending = True
        written = os.write(stage.fd, data)
        op.written_hash.update(memoryview(data)[:written])
        op.written_bytes += written
        info = stage.wrote()
        if written != len(data):
            raise UploadError(UploadCode.DISK_FULL)
        with self._transaction() as conn:
            self._update(conn, op, {**self._stat_values(info), "store_bytes": op.written_bytes,
                                    "last_byte_at": received_at}, body.revalidate, received_at=received_at)
            self._materialize(conn, op, info, body.revalidate)
        op.effect_pending = False
        return self._status(self._row(op.operation_id), capacity=True)

    @_closed
    def finalize(self, operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]:
        self._live(owner, revalidate)
        op = self._get(operation_id, owner)
        row = self._row(operation_id)
        if row["state"] in ("ready", "bound"):
            return self._status(row, capacity=True)
        if row["state"] != "storing" or row["store_bytes"] != row["size_bytes"]:
            raise UploadError(UploadCode.INVALID_ORDER)
        with self._worker(op, revalidate, phases=("storing",), replay=("ready", "bound")) as row:
            if row["state"] in ("ready", "bound"):
                return self._status(row, capacity=True)
            if row["store_bytes"] != row["size_bytes"]:
                raise UploadError(UploadCode.INVALID_ORDER)
            stage = op.staging
            if stage is None:
                raise UploadError(UploadCode.HELD)
            self.capacity.check_write(operation_id, self.configuration)
            with self._transaction() as conn:
                self._update(conn, op, {"state": "finalizing"}, revalidate)
            op.effect_pending = True
            size, digest = stage.digest(lambda: self._checkpoint(op, revalidate))
            if size != row["size_bytes"] or digest != row["sha256"]:
                raise UploadError(UploadCode.SOURCE_CHANGED)
            stage.sync()
            stage.rename(lambda: self._checkpoint(op, revalidate))
            info = stage.verify()
            with self._transaction() as conn:
                self._update(conn, op, {**self._stat_values(info), "state": "ready", "writer_id": None}, revalidate)
                self._materialize(conn, op, info, revalidate, complete=True)
            op.effect_pending = False
            op.ready_committed = True
            # Closing descriptors is bookkeeping, never evidence against the
            # committed file. Descriptor numbers must never be retried.
            self._close_ready(op)
        return self._status(self._row(operation_id), capacity=True)

    @staticmethod
    def _close_ready(op: _Operation) -> None:
        stage, op.staging = op.staging, None
        try:
            if stage is not None:
                stage.close()
        except OSError:
            # Ready and accounting are committed. A released-but-error close
            # is no reason to hold the file or retry its descriptor number.
            pass

    def _fail(self, op: _Operation, code: str) -> None:
        try:
            with self._transaction() as conn:
                if op.cancel.is_set() or self._read(conn, op.operation_id)["cancel_requested"]:
                    return
                op.terminal_target = "failed"
                op.cancel.set()
                self._update(conn, op, {"state": "cancelling", "cancel_requested": 1,
                                        "cleanup_state": "pending", "error_code": code, "writer_id": "cleanup:failed"})
        except (OSError, sqlite3.Error, UploadError):
            # Durable reservation/create intent still count uncertainty. Cleanup
            # below cannot release without a successful final writer transaction.
            op.uncertain = True
            op.cancel.set()

    @_closed
    def cancel(self, operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]:
        self._live(owner, revalidate)
        _uuid(operation_id)
        stored = self._row(operation_id)
        if self._owner(stored) != owner:
            raise UploadError(UploadCode.OWNER_MISMATCH)
        if stored["state"] in _TERMINAL:
            return self._status(stored, capacity=True)
        op = self._get(operation_id, owner)
        cancel_effect = False
        try:
            with self._transaction() as conn:
                row = self._read(conn, operation_id)
                self._live(owner, revalidate)
                if row["state"] in _TERMINAL or row["state"] == "held":
                    return self._status(row, capacity=False)
                if row["pinned_send_id"] is not None:
                    raise UploadError(UploadCode.NOT_READY)
                cancel_effect = True
                self._update(conn, op, {"state": "cancelling", "cancel_requested": 1,
                                        "cleanup_state": "pending", "writer_id": row["writer_id"]
                                        if row["state"] == "cancelling" else "cleanup:cancelled"})
                op.cancel.set()
            if op.lock.acquire(blocking=False):
                try:
                    if op.uncertain:
                        self._hold(op)
                    else:
                        self._cleanup(op)
                finally:
                    op.lock.release()
        except (OSError, sqlite3.Error):
            if not cancel_effect:
                raise
            op.uncertain = True
            op.cancel.set()
            if op.lock.acquire(blocking=False):
                try:
                    self._hold(op)
                finally:
                    op.lock.release()
            raise
        return self._status(self._row(operation_id), capacity=True)

    def _unreferenced(self, conn: sqlite3.Connection, row: dict[str, Any]) -> bool:
        self._binding_caller(conn)
        if (row["state"] == "bound" or row["pinned_send_id"] is not None or row["send_id"] is not None
                or row["thread_id"] is not None or row["message_seq"] is not None):
            return False
        attachment = row["attachment_id"]
        # Missing standard queries fail closed even for a pre-clean operation.
        scoped = conn.execute("SELECT 1 FROM thread_scoped_attachments WHERE attachment_id=? LIMIT 1",
                              (attachment,)).fetchone()
        message = conn.execute("SELECT 1 FROM thread_message_attachments WHERE thread_attachment_id=? "
                               "OR artifact_name=? LIMIT 1", (attachment, attachment)).fetchone()
        p5 = conn.execute("SELECT 1 FROM sqlite_schema WHERE name IN "
                          "('thread_message_operations_v1','thread_file_bind_intents_v1')").fetchone()
        if scoped is not None or message is not None:
            return False
        if self.reference_check is None:
            return p5 is None
        try:
            # Exact False is positive no-reference proof. None/0/unknown fail
            # closed, as do query errors. P5 understands both of its tables.
            return self.reference_check(conn, row["operation_id"], attachment) is False
        except Exception:
            return False

    def _hold(self, op: _Operation) -> None:
        op.retirement_pending = True
        absent_begin = False
        terminal = False
        try:
            with self._transaction() as conn:
                if op.begin_uncertain:
                    try:
                        self._read(conn, op.operation_id)
                    except UploadError as error:
                        if error.code != UploadCode.NOT_FOUND:
                            raise
                        if conn.execute("SELECT 1 FROM thread_file_usage_v1 WHERE usage_id=?",
                                        (op.operation_id,)).fetchone() is not None:
                            raise UploadError(UploadCode.HELD) from None
                        absent_begin = True
                if not absent_begin:
                    terminal = self._read(conn, op.operation_id)["state"] in _TERMINAL
                if not absent_begin and not terminal:
                    current = self._read(conn, op.operation_id)
                    outcome = current["writer_id"] if str(current["writer_id"]).startswith("cleanup:") else None
                    self._update(conn, op, {"state": "held", "cleanup_state": "held",
                                            "writer_id": outcome, "error_code": current["error_code"]
                                            if outcome or current["cancel_requested"] else str(UploadCode.HELD)})
                    self.capacity.release_in(conn, op.operation_id, proof=None)
            op.retirement_pending = False
            op.begin_uncertain = False
            if terminal:
                # A later retirement read failure cannot undo an atomic
                # terminal/release receipt or schedule it for holding forever.
                _SLOTS.release(self._key(op.operation_id), terminal=True)
            if absent_begin:
                # Begin never created a file. Both atomic rows are proven absent
                # in the fenced writer interval, so no custody remains to count.
                _SLOTS.release(self._key(op.operation_id), terminal=True)
                with self._map_lock:
                    self._ops.pop(op.operation_id, None)
        except (OSError, sqlite3.Error, UploadError):
            # No false terminal receipt; old intent/reservation remains live.
            pass
        finally:
            if op.check is not None:
                op.check.discard()
                op.check = None
            _SLOTS.release(self._key(op.operation_id))
            stage, op.staging = op.staging, None
            if stage is not None:
                try:
                    stage.close()
                except OSError:
                    # Settlement can retry if its transaction failed; descriptor
                    # retirement cannot. Any real leak remains counted held.
                    op.uncertain = True

    def _retire(self, op: _Operation) -> None:
        # Persisted ID/owner/outcome tombstones are NEVER evicted or recycled.
        # Bound RAM retention only; older terminal Begin uses status to reconcile.
        op.checked_file = None
        with self._map_lock:
            self._retired[op.operation_id] = None
            self._retired.move_to_end(op.operation_id)
            while len(self._retired) > 100:
                old, _ = self._retired.popitem(last=False)
                self._ops.pop(old, None)

    def _cleanup(self, op: _Operation, *, deadline: float | None = None) -> None:
        """Called only by the actual drained worker or with its lock acquired."""
        # Cancellation admission can precede this lock. A different drainer
        # may already have settled held/terminal; never touch that custody.
        row = self._row(op.operation_id)
        if row["state"] != "cancelling":
            return
        stage = op.staging
        try:
            if op.check is not None:
                op.check.discard()
                op.check = None
            _SLOTS.release(self._key(op.operation_id))
            if stage is None:
                stage = StagingFile(self.capacity, op.operation_id)
                op.staging = stage
                if row["inode"] is not None:
                    stage.open_ready((row["device"], row["inode"], row["extent_bytes"],
                                      row["mtime_ns"], row["ctime_ns"]))
            if op.uncertain:
                raise UploadError(UploadCode.HELD)
            if stage.fd is not None:
                # A create without a committed receipt is uncertain even when
                # this process still has the descriptor: A3 reconciles it.
                if row["inode"] is None:
                    raise UploadError(UploadCode.HELD)
                stage.verify()
                if op.recovery_cleanup:
                    if not self._recovery_digest(op, row, deadline, cleanup=True):
                        return
                else:
                    advanced = False
                    while True:
                        # Retain hash progress and custody across ticks. Permit one
                        # read even if preceding bookkeeping consumed this budget,
                        # so a disk read slower than a tick still makes progress.
                        if advanced and deadline is not None and time.monotonic() >= deadline:
                            return
                        with gauge.lease("upload_processing") as allocation:
                            block = os.pread(stage.fd, 64 * 1024, op.cleanup_bytes)
                            allocation.buffers(block)
                            try:
                                if not block:
                                    break
                                op.cleanup_hash.update(block)
                                op.cleanup_bytes += len(block)
                                advanced = True
                            finally:
                                del block
                    stage.verify()
                    size, digest = op.cleanup_bytes, op.cleanup_hash.hexdigest()
                    expected = row["sha256"] if row["state"] == "ready" else op.written_hash.hexdigest()
                    expected_size = row["size_bytes"] if row["state"] == "ready" else op.written_bytes
                    if size != expected_size or digest != expected:
                        raise UploadError(UploadCode.HELD)
                with self._transaction() as conn:
                    current = self._read(conn, op.operation_id)
                    if not self._unreferenced(conn, current):
                        raise UploadError(UploadCode.HELD)
                    self._update(conn, op, {"state": "cancelling", "cleanup_state": "pending"})
                    stage.unlink()
                    stage.remove_empty_directory()
                stage.sync_absence()
            elif op.recovery_cleanup:
                if not stage.absent():
                    raise UploadError(UploadCode.HELD)
                stage.remove_absent_directory()
            # Retire BEFORE absence/release, in this actual worker. Detach
            # first so error handling cannot close the same numbers again.
            op.staging = None
            try:
                stage.close()
            except OSError:
                # A close error proves neither absence nor freed allocation.
                # Retain counted uncertainty even when unlink already succeeded.
                op.uncertain = True
                raise
            if not stage.absent():
                raise UploadError(UploadCode.HELD)
            with self._transaction() as conn:
                current = self._read(conn, op.operation_id)
                if not self._unreferenced(conn, current) or not stage.absent():
                    raise UploadError(UploadCode.HELD)
                usage = self.capacity._row(conn, op.operation_id)
                proof = AbsenceProof(op.operation_id, usage["device"], usage["inode"],
                                     usage["materialized_bytes"], True, True, True)
                self.capacity.release_in(conn, op.operation_id, proof=proof)
                self._update(conn, op, {"state": op.terminal_target, "cleanup_state": "absent",
                                        "writer_id": None, "error_code": str(UploadCode.EXPIRED)
                                        if op.terminal_target == "expired" else current["error_code"]})
            _SLOTS.release(self._key(op.operation_id), terminal=True)
            self._retire(op)
        except (OSError, sqlite3.Error, UploadError):
            self._hold(op)

    @_closed
    def expire_due(self, *, max_operations: int = 100, max_seconds: float = 10.0) -> int:
        """Bounded expiry plus missed post-COMMIT slot return/recovery requeue."""
        if (type(max_operations) is not int or not 1 <= max_operations <= 100
                or type(max_seconds) not in (int, float) or not 0 < max_seconds <= 10):
            raise UploadError(UploadCode.INVALID_REQUEST)
        stop = time.monotonic() + max_seconds
        with self._map_lock:
            completion_ids = tuple(self._ops)
        self.after_commit(completion_ids)
        with self._map_lock:
            local_ids = tuple(op.operation_id for op in self._ops.values() if op.local)
            pending_ids = tuple(op.operation_id for op in self._ops.values()
                                if op.local and op.retirement_pending)
        if not local_ids:
            return 0
        placeholders = ",".join("?" for _ in local_ids)
        with self.db._lock:
            ids = [r[0] for r in self.db._conn.execute(
                "SELECT operation_id FROM thread_file_operations_v1 WHERE operation_id IN (" + placeholders + ") AND state NOT IN "
                "('failed','cancelled','expired','bound','held') AND pinned_send_id IS NULL AND "
                "(state='cancelling' OR expires_at<=? OR "
                "(state NOT IN ('finalizing','ready') AND last_byte_at<=?)) ORDER BY expires_at LIMIT ?",
                (*local_ids, self.clock(), self.clock() - INACTIVITY_SECONDS, max_operations))]
        ids = list(dict.fromkeys((*pending_ids, *ids)))[:max_operations]
        with self._map_lock:
            operations = tuple(self._ops[i] for i in ids if i in self._ops)
        visited = 0
        for op in operations:
            if visited >= max_operations or time.monotonic() >= stop:
                break
            if not op.local:
                continue
            pending = op.retirement_pending
            if pending:
                visited += 1
                if op.lock.acquire(blocking=False):
                    try:
                        self._hold(op)
                    finally:
                        op.lock.release()
                continue
            row = self._row(op.operation_id)
            if (row["state"] in _TERMINAL or row["state"] == "held"
                    or (row["state"] != "cancelling" and not self._expired(row, op.body_received_at, op.last_ingress_at))):
                continue
            visited += 1
            with self._transaction() as conn:
                current = self._read(conn, op.operation_id)
                if (current["state"] in _TERMINAL | {"held"} or current["pinned_send_id"] is not None
                        or (current["state"] != "cancelling" and not self._expired(current, op.body_received_at, op.last_ingress_at))):
                    continue
                if not current["cancel_requested"]:
                    if not op.cancel.is_set():
                        op.terminal_target = "expired"
                    self._update(conn, op, {"state": "cancelling", "cancel_requested": 1,
                                            "cleanup_state": "pending", "error_code": str(UploadCode.EXPIRED),
                                            "writer_id": "cleanup:" + op.terminal_target})
                op.cancel.set()
            if op.lock.acquire(blocking=False):
                try:
                    self._cleanup(op, deadline=stop)
                finally:
                    op.lock.release()
        return visited
