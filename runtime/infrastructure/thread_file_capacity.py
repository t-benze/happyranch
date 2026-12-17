"""Private thread capacity owner; synchronous, no upload protocol dependency.

See docs/agent-guides/contracts/thread-file-uploads.md for caller ownership.
"""
from __future__ import annotations

import fcntl
import heapq
import itertools
import json
import logging
import os
import sqlite3
import stat
import sys
import threading
import time
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Callable, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field

from runtime.runtime import _RESERVED_ORG_SLUGS

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 1_000_000_000
SMALL_FILE_BYTES = 10 * 1024 * 1024
INVENTORY_ENTRIES = 100_000
INVENTORY_SECONDS = 60


class UploadCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    INVALID_ORDER = "invalid_order"
    AUTHENTICATION_REQUIRED = "authentication_required"
    PROOF_INVALID = "proof_invalid"
    NOT_PARTICIPANT = "not_participant"
    OWNER_MISMATCH = "operation_owner_mismatch"
    NOT_FOUND = "operation_not_found"
    CONFLICT = "operation_conflict"
    CHUNK_CONFLICT = "chunk_conflict"
    SOURCE_CHANGED = "source_changed"
    TASK_THREAD_FORWARD_REFUSED = "task_thread_forward_refused"
    PROOF_CONSUMED = "proof_consumed"
    THREAD_NOT_OPEN = "thread_not_open"
    NOT_READY = "operation_not_ready"
    EXPIRED = "operation_expired"
    TOO_LARGE = "attachment_too_large"
    QUOTA = "attachment_quota_exceeded"
    TOO_MANY = "too_many_attachments"
    INVALID_METADATA = "invalid_metadata"
    BUSY = "upload_busy"
    STORE_UNAVAILABLE = "store_unavailable"
    DISABLED = "large_uploads_disabled"
    UNCONFIGURED = "capacity_unconfigured"
    USAGE_UNAVAILABLE = "usage_unavailable"
    DISK_UNAVAILABLE = "disk_capacity_unavailable"
    HELD = "operation_held"
    DISK_FULL = "disk_full"


_HTTP_STATUS = {
    **dict.fromkeys((UploadCode.INVALID_REQUEST, UploadCode.INVALID_ORDER), 400),
    **dict.fromkeys((UploadCode.AUTHENTICATION_REQUIRED, UploadCode.PROOF_INVALID), 401),
    **dict.fromkeys((UploadCode.NOT_PARTICIPANT, UploadCode.OWNER_MISMATCH), 403),
    UploadCode.NOT_FOUND: 404,
    **dict.fromkeys((UploadCode.CONFLICT, UploadCode.CHUNK_CONFLICT, UploadCode.SOURCE_CHANGED,
                     UploadCode.PROOF_CONSUMED, UploadCode.THREAD_NOT_OPEN, UploadCode.NOT_READY), 409),
    UploadCode.TASK_THREAD_FORWARD_REFUSED: 409,
    UploadCode.EXPIRED: 410,
    **dict.fromkeys((UploadCode.TOO_LARGE, UploadCode.QUOTA), 413),
    **dict.fromkeys((UploadCode.TOO_MANY, UploadCode.INVALID_METADATA), 422),
    UploadCode.BUSY: 429,
    **dict.fromkeys((UploadCode.STORE_UNAVAILABLE, UploadCode.DISABLED, UploadCode.UNCONFIGURED,
                     UploadCode.USAGE_UNAVAILABLE, UploadCode.DISK_UNAVAILABLE, UploadCode.HELD), 503),
    UploadCode.DISK_FULL: 507,
}


class UploadError(RuntimeError):
    """Closed, content-free domain refusal. SecretError keeps its fixed envelope."""

    def __init__(self, code: UploadCode) -> None:
        self.code = code
        self.status = _HTTP_STATUS[code]
        super().__init__(str(code))

    def detail(self, *, certain: bool = False) -> dict[str, object]:
        return {"code": str(self.code),
                "max_bytes": MAX_FILE_BYTES if self.code == UploadCode.TOO_LARGE else None,
                "retryable": certain and self.code in (
                    UploadCode.BUSY, UploadCode.STORE_UNAVAILABLE, UploadCode.USAGE_UNAVAILABLE,
                    UploadCode.DISK_UNAVAILABLE, UploadCode.DISK_FULL)}


class _AggregateUsageUnavailable(UploadError):
    """No completed inventory; distinct from failed custody/epoch validation."""

    def __init__(self) -> None:
        super().__init__(UploadCode.USAGE_UNAVAILABLE)


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


PositiveInt = Annotated[int, Field(gt=0)]


class PrivateThreadStorage(_Closed):
    """Founder-reserved policy. No settings, environment or API override."""

    limit_bytes: Literal[50_000_000_000] = 50_000_000_000
    warning_bytes: Literal[40_000_000_000] = 40_000_000_000
    over_limit_policy: Literal["refuse_files_over_10_mib"] = "refuse_files_over_10_mib"


class UploadConfiguration(_Closed):
    private_thread_storage: PrivateThreadStorage = PrivateThreadStorage()
    private_thread_free_disk_floor_bytes: Literal[10_000_000_000] = 10_000_000_000

    @classmethod
    def from_mapping(cls, raw: object, *, legacy: bool = False) -> UploadConfiguration:
        """Compatibility reader: all legacy values are ignored, without I/O."""
        return cls()

    def require_begin(self) -> PrivateThreadStorage:
        return self.private_thread_storage


class LargeAdmissionBarrier:
    """One service attachment's recovery, fresh epoch and writer-drain proof.

    Only counters are locked here; never hold this lock during DB/filesystem I/O.
    A failed custody record cannot be persisted, so every attachment starts closed.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready = False
        self._recovered = False
        self._generation = 0
        self._writers = 0
        self._inventory: int | None = None

    def require_ready(self) -> None:
        with self._lock:
            if not self._ready:
                raise UploadError(UploadCode.USAGE_UNAVAILABLE)

    def invalidate(self) -> None:
        with self._lock:
            self._ready = False
            self._generation += 1
            self._inventory = None

    def recovery_completed(self) -> None:
        with self._lock:
            self._recovered = True
            self._ready = False
            self._generation += 1
            self._inventory = None

    def recovery_deferred(self) -> None:
        with self._lock:
            self._recovered = False
            self._ready = False
            self._generation += 1
            self._inventory = None

    def enter_writer(self) -> None:
        with self._lock:
            self._writers += 1
            self._generation += 1

    def leave_writer(self) -> None:
        with self._lock:
            self._writers -= 1

    def start_inventory(self, *, restart: bool) -> int | None:
        with self._lock:
            if restart:
                self._inventory = (self._generation if self._recovered and self._writers == 0 else None)
            return self._inventory

    def finish_inventory(self, generation: int | None) -> None:
        with self._lock:
            if (generation is not None and generation == self._inventory == self._generation
                    and self._recovered and self._writers == 0):
                self._ready = True


@dataclass(frozen=True)
class CapacityResult:
    enforced: bool
    warning: bool = False
    used_bytes: int = 0
    reserved_bytes: int = 0
    requested_bytes: int = 0
    custody: LegacyWriterCustody | None = None


class LegacyWriterCustody:
    """P5 retains until write AND publication finish; close is idempotent.

    recorded=False closes the owning service's automatic admission barrier.
    Never duplicate or pass this descriptor to another process.
    """

    def __init__(self, fd: int | None, *, recorded: bool, on_close: Callable[[], None] | None = None) -> None:
        self._fd = fd
        self.recorded = recorded
        self._on_close = on_close

    def close(self) -> None:
        fd, self._fd = self._fd, None
        on_close, self._on_close = self._on_close, None
        try:
            if fd is not None:
                os.close(fd)
        finally:
            if on_close is not None:
                on_close()


class CapacityRefusal(UploadError):
    def __init__(self, used: int, reserved: int, requested: int, limit: int) -> None:
        super().__init__(UploadCode.QUOTA)
        self.accounting = (used, reserved, requested, limit)

    def detail(self, *, certain: bool = False) -> dict[str, object]:
        used, reserved, requested, limit = self.accounting
        return {"code": str(self.code), "max_bytes": None, "retryable": False,
                "used_bytes": used, "reserved_bytes": reserved,
                "requested_bytes": requested, "limit_bytes": limit}


@dataclass(frozen=True)
class FileAllocation:
    """Caller captures fstat after its completed write, before publication."""
    device: int
    inode: int
    size_bytes: int
    allocated_bytes: int

    @classmethod
    def from_stat(cls, info: os.stat_result) -> FileAllocation:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise UploadError(UploadCode.USAGE_UNAVAILABLE)
        return cls(info.st_dev, info.st_ino, info.st_size, info.st_blocks * 512)


@dataclass(frozen=True)
class AbsenceProof:
    """Explicit caller proof, never inferred from an absent attachment row."""
    usage_id: str
    device: int | None
    inode: int | None
    materialized_bytes: int
    all_paths_absent: bool
    no_writer: bool
    no_references: bool


# flock is also required for independent processes; the RLock closes flock's
# same-process/thread ambiguity. Keys use the canonical fence path.
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _integer(value: int) -> None:
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise UploadError(UploadCode.INVALID_REQUEST)


def _signature(info: os.stat_result) -> list[int]:
    return [info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns]


class ThreadFileCapacity:
    """One org ledger behind one runtime/filesystem fence.

    Caller supplies an initialized org DB and an exhaustive runtime orgs tree.
    Never use this against a live org during development. No configuration is
    read here. The daemon/P5 must route every private writer through this seam.
    """

    def __init__(self, runtime_root: Path, org_root: Path, db: Any) -> None:
        self.runtime_root = runtime_root.absolute()
        self.org_root = org_root.absolute()
        if self.org_root.parent != self.runtime_root / "orgs":
            raise UploadError(UploadCode.USAGE_UNAVAILABLE)
        self.db = db
        self.device = self.org_root.lstat().st_dev
        self._writers_path = self.org_root / ".thread-file-writers.lock"
        self._local = threading.local()
        self._next_disk_warning = 0.0
        # Installed by the upload service before exposing this owner to writers.
        self.large_admission: LargeAdmissionBarrier | None = None
        self._fence_path = self.runtime_root / f".thread-file-capacity-{self.device}.lock"
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(str(self._fence_path), threading.RLock())

    @contextmanager
    def fenced(self) -> Iterator[None]:
        """Take before db._lock / BEGIN; release after caller COMMIT/ROLLBACK.

        Never retain this context across transfer, scan, hash or fsync.
        Non-reentrant so nested callers cannot accidentally unlock custody.
        """
        if getattr(self._local, "fenced", False):
            raise UploadError(UploadCode.CONFLICT)
        with self._lock:
            fd = os.open(self._fence_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_uid != os.getuid()):
                    raise UploadError(UploadCode.USAGE_UNAVAILABLE)
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._local.fenced = True
                try:
                    yield
                finally:
                    self._local.fenced = False
                    fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    # Unlock already completed. A lock-file close error says
                    # nothing about data committed by the caller; never turn
                    # that COMMIT into an apparent transaction failure or retry.
                    pass

    def _writers_file(self) -> int:
        fd = os.open(self._writers_path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()):
            os.close(fd)
            raise UploadError(UploadCode.USAGE_UNAVAILABLE)
        return fd

    def _legacy_custody(self) -> LegacyWriterCustody:
        # No DB access, filesystem fence wait, or scan wait on the legacy path.
        # The append-only admission sequence survives a writer's crash/close and
        # invalidates epochs even when the capacity tables/fence are unavailable.
        fd = None
        barrier = self.large_admission
        if barrier is not None:
            barrier.enter_writer()
        on_close = barrier.leave_writer if barrier is not None else None
        try:
            fd = self._writers_file()
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            if os.write(fd, b"1") != 1:
                raise OSError
            os.fsync(fd)
            return LegacyWriterCustody(fd, recorded=True, on_close=on_close)
        except (OSError, UploadError):
            # Keep any acquired descriptor: even uncertain admission may retain
            # useful exclusion. Never trust a cached epoch after this interval.
            if barrier is not None:
                barrier.invalidate()
            return LegacyWriterCustody(fd, recorded=False, on_close=on_close)

    @contextmanager
    def _writers_idle(self) -> Iterator[list[int]]:
        fd = None
        try:
            fd = self._writers_file()
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(fd)
            yield [info.st_dev, info.st_ino, info.st_size]
        except OSError:
            raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None
        finally:
            if fd is not None:
                os.close(fd)

    def _validate_epoch(self, state: dict[str, Any], writers: list[int]) -> None:
        info = self._observe("")
        # Directory mtime/link count change normally; only stable root identity
        # belongs to the epoch. Missing bindings from old cursors fail closed.
        if (state.get("root") != [info.st_dev, info.st_ino]
                or info.st_dev != self.device or state.get("writers") != writers):
            raise UploadError(UploadCode.USAGE_UNAVAILABLE)

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self.fenced(), self.db._lock:
            conn = self.db._conn
            if conn.in_transaction:
                raise UploadError(UploadCode.CONFLICT)
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException as error:
                conn.rollback()
                if isinstance(error, (OSError, sqlite3.Error)):
                    raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None
                raise

    def _caller(self, conn: sqlite3.Connection) -> None:
        if (not getattr(self._local, "fenced", False) or conn is not self.db._conn
                or not conn.in_transaction):
            raise UploadError(UploadCode.CONFLICT)

    @staticmethod
    def _row(conn: sqlite3.Connection, usage_id: str) -> dict[str, Any]:
        with closing(conn.execute("SELECT * FROM thread_file_usage_v1 WHERE usage_id=?", (usage_id,))) as cursor:
            row = cursor.fetchone()
            if row is None:
                raise UploadError(UploadCode.CONFLICT)
            return dict(zip((column[0] for column in cursor.description), row))

    @staticmethod
    def _generation(conn: sqlite3.Connection, *, advance: bool = False) -> int:
        conn.execute("INSERT OR IGNORE INTO thread_file_usage_v1 "
                     "(usage_id,kind,epoch,reserved_bytes,materialized_bytes,held_bytes,complete,released,updated_at) "
                     "VALUES ('@generation','epoch',0,0,0,0,0,0,0)")
        if advance:
            conn.execute("UPDATE thread_file_usage_v1 SET epoch=epoch+1 WHERE usage_id='@generation'")
        return conn.execute("SELECT epoch FROM thread_file_usage_v1 WHERE usage_id='@generation'").fetchone()[0]

    def _totals(self, conn: sqlite3.Connection) -> tuple[int, int]:
        with self._writers_idle() as writers:
            return self._idle_totals(conn, writers)

    def _idle_totals(self, conn: sqlite3.Connection, writers: list[int]) -> tuple[int, int]:
        try:
            inventory = self._row(conn, "@inventory")
        except UploadError:
            raise _AggregateUsageUnavailable() from None
        self._validate_epoch(json.loads(inventory["cursor_json"]), writers)
        if not inventory["complete"]:
            raise _AggregateUsageUnavailable()
        # At most one physical file occupies a device/inode. Receipts may refer
        # to an older occupant, so retain the larger extent. Outstanding intent
        # is ALWAYS added separately, never discounted by this union. Release
        # preserves observations and invalidates any colliding epoch.
        epoch = inventory["epoch"]
        unknown = reserved = 0

        def allocations() -> Iterator[tuple[int, int, int]]:
            nonlocal unknown, reserved
            with closing(conn.execute(
                    "SELECT device,inode,materialized_bytes,held_bytes,reserved_bytes "
                    "FROM thread_file_usage_v1 WHERE kind='reservation' AND released=0 ORDER BY device,inode")) as statement_rows:
                for device, inode, materialized, held, outstanding in statement_rows:
                    used = max(materialized, held)
                    reserved += outstanding
                    if device is None or inode is None:
                        unknown += used
                    else:
                        yield device, inode, used

        # Both cursors use partial identity indexes. Keep only one group at a
        # time: a body must not allocate a 100,000-object inventory dictionary.
        def key(row: Any) -> tuple[int, int]:
            return row[0], row[1]

        with closing(conn.execute(
            "SELECT device,inode,materialized_bytes FROM thread_file_usage_v1 "
            "WHERE kind='object' AND epoch=? ORDER BY device,inode", (epoch,))) as objects, closing(allocations()) as reservations:
            used = sum(max(row[2] for row in group) for _, group in itertools.groupby(
                heapq.merge(objects, reservations, key=key), key=key))
        return unknown + used, reserved

    def _disk(self, conn: sqlite3.Connection, floor: int, incoming: int = 0,
              incoming_inodes: int = 0) -> None:
        """Fence held; all same-filesystem org ledgers must be readable."""
        outstanding = inodes = 0
        effective_floor = floor
        try:
            # A cached epoch cannot authorize a replaced/mounted private root.
            with self._directory("") as directory:
                if os.fstat(directory).st_dev != self.device:
                    raise UploadError(UploadCode.USAGE_UNAVAILABLE)
            with os.scandir(self.runtime_root / "orgs") as entries:
                for index, entry in enumerate(entries):
                    if index >= 1000:
                        raise UploadError(UploadCode.USAGE_UNAVAILABLE)
                    if entry.name in _RESERVED_ORG_SLUGS:
                        continue
                    if not entry.is_dir(follow_symlinks=False):
                        raise UploadError(UploadCode.USAGE_UNAVAILABLE)
                    if entry.stat(follow_symlinks=False).st_dev != self.device:
                        continue
                    root = Path(entry.path)
                    if root == self.org_root:
                        totals = conn.execute("SELECT coalesce(sum(disk_reserved_bytes),0),"
                                              "coalesce(sum(inode_reserved),0),coalesce(max(disk_floor_bytes),0) FROM thread_file_usage_v1 "
                                              "WHERE kind='reservation' AND released=0").fetchone()
                    else:
                        path = root / "happyranch.db"
                        info = path.lstat()
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                            raise UploadError(UploadCode.USAGE_UNAVAILABLE)
                        other = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)
                        try:
                            totals = other.execute("SELECT coalesce(sum(disk_reserved_bytes),0),"
                                                   "coalesce(sum(inode_reserved),0),coalesce(max(disk_floor_bytes),0) FROM thread_file_usage_v1 "
                                                   "WHERE kind='reservation' AND released=0").fetchone()
                        finally:
                            other.close()
                    if any(type(v) is not int or v < 0 for v in totals):
                        raise UploadError(UploadCode.USAGE_UNAVAILABLE)
                    outstanding += totals[0]
                    inodes += totals[1]
                    effective_floor = max(effective_floor, totals[2])
            fs = os.statvfs(self.org_root)
            if (fs.f_bavail * fs.f_frsize - outstanding - incoming < effective_floor
                    or fs.f_favail <= 0 or fs.f_favail - inodes - incoming_inodes < 0):
                raise UploadError(UploadCode.DISK_UNAVAILABLE)
        except (OSError, sqlite3.Error, UploadError) as error:
            if isinstance(error, UploadError) and error.code != UploadCode.USAGE_UNAVAILABLE:
                raise
            # The filesystem fence serializes this owner's warning budget.
            # No paths, org names, authored metadata or exception strings.
            now = time.monotonic()
            if now >= self._next_disk_warning:
                self._next_disk_warning = now + 60
                logger.warning("Thread upload disk-ledger scan refused; reason=disk_ledger_unavailable")
            raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None

    @staticmethod
    def disk_budget(requested_bytes: int, block_bytes: int) -> int:
        """One rounded copy + 16 metadata/journal blocks + one block/chunk."""
        return ((requested_bytes + block_bytes - 1) // block_bytes
                + 16 + (requested_bytes + 2_097_151) // 2_097_152) * block_bytes

    def reserve(self, usage_id: str, requested_bytes: int, configuration: UploadConfiguration,
                *, protocol: bool, operation_id: str | None = None) -> CapacityResult:
        """Own short transaction; durable before the caller creates any file."""
        _integer(requested_bytes)
        if (type(protocol) is not bool or not isinstance(usage_id, str) or not usage_id
                or usage_id.startswith(("@", "scan:")) or len(usage_id) > 200):
            raise UploadError(UploadCode.INVALID_REQUEST)
        # Legacy custody is deliberately outside the configured writer interval.
        if not protocol and (configuration.private_thread_storage is None
                             or configuration.private_thread_free_disk_floor_bytes is None):
            if requested_bytes > SMALL_FILE_BYTES:
                raise UploadError(UploadCode.UNCONFIGURED)
            return CapacityResult(False, custody=self._legacy_custody())
        with self._write() as conn:
            return self.reserve_in(conn, usage_id, requested_bytes, configuration,
                                   protocol=protocol, operation_id=operation_id)

    def reserve_in(self, conn: sqlite3.Connection, usage_id: str, requested_bytes: int,
                   configuration: UploadConfiguration, *, protocol: bool,
                   operation_id: str | None = None) -> CapacityResult:
        """Reserve in the caller's fenced transaction, atomically with its owner.

        Never starts, commits or rolls back. Caller rolls back ALL work on error.
        Configured writers only; the public reserve wrapper owns legacy custody.
        """
        self._caller(conn)
        _integer(requested_bytes)
        if type(protocol) is not bool or not isinstance(usage_id, str):
            raise UploadError(UploadCode.INVALID_REQUEST)
        if not usage_id or usage_id.startswith("@") or usage_id.startswith("scan:") or len(usage_id) > 200:
            raise UploadError(UploadCode.INVALID_REQUEST)
        policy = configuration.private_thread_storage
        floor = configuration.private_thread_free_disk_floor_bytes
        if protocol:
            configuration.require_begin()
            if requested_bytes > SMALL_FILE_BYTES and self.large_admission is not None:
                self.large_admission.require_ready()
        if policy is None or floor is None:
            raise UploadError(UploadCode.UNCONFIGURED)
        request = _json([requested_bytes, operation_id, protocol])
        existing = conn.execute("SELECT reserve_json FROM thread_file_usage_v1 WHERE usage_id=?",
                                (usage_id,)).fetchone()
        if existing is not None:
            if existing[0] != request:
                raise UploadError(UploadCode.CONFLICT)
            used, reserved = self._write_totals(conn, requested_bytes, policy)
            return CapacityResult(True, used + reserved >= policy.warning_bytes,
                                  used, reserved, requested_bytes)
        admission, budget = self._admission(conn, requested_bytes, configuration)
        used, reserved = admission.used_bytes, admission.reserved_bytes
        conn.execute("INSERT INTO thread_file_usage_v1 "
                     "(usage_id,kind,epoch,operation_id,reserved_bytes,materialized_bytes,held_bytes,"
                     "requested_bytes,disk_reserved_bytes,initial_disk_bytes,inode_reserved,disk_floor_bytes,reserve_json,"
                     "complete,released,updated_at) VALUES (?,'reservation',0,?,?,0,0,?,?,?,?,?,?,0,0,?)",
                     (usage_id, operation_id, requested_bytes, requested_bytes, budget, budget,
                      1, floor, request, time.time()))
        self._generation(conn, advance=True)
        return CapacityResult(True, used + reserved + requested_bytes >= policy.warning_bytes,
                              used, reserved + requested_bytes, requested_bytes)

    def preflight(self, requested_bytes: int, configuration: UploadConfiguration) -> CapacityResult:
        """Content-free settings/usage/floor gate before snapshot or row allocation.

        Does not walk files or reserve. reserve_in repeats these checks at COMMIT.
        """
        _integer(requested_bytes)
        configuration.require_begin()
        with self.fenced(), self.db._lock:
            return self._admission(self.db._conn, requested_bytes, configuration)[0]

    def _write_totals(self, conn: sqlite3.Connection, requested_bytes: int,
                      policy: PrivateThreadStorage) -> tuple[int, int]:
        try:
            return self._totals(conn)
        except _AggregateUsageUnavailable:
            if (requested_bytes > SMALL_FILE_BYTES
                    or policy.over_limit_policy != "refuse_files_over_10_mib"):
                raise
            # Only absent/incomplete aggregate usage is optional for small
            # writes; custody and root/epoch validation failures still refuse.
            # Advisory counts grant no disk/inode allowance: callers still
            # reserve and probe _disk. usage() continues to refuse unavailable
            # epochs, so no status reports these counts as healthy usage.
            return 0, 0

    def _admission(self, conn: sqlite3.Connection, requested_bytes: int,
                   configuration: UploadConfiguration) -> tuple[CapacityResult, int]:
        policy = configuration.private_thread_storage
        floor = configuration.private_thread_free_disk_floor_bytes
        if policy is None or floor is None:
            raise UploadError(UploadCode.UNCONFIGURED)
        used, reserved = self._write_totals(conn, requested_bytes, policy)
        if (used + reserved + requested_bytes > policy.limit_bytes
                and (policy.over_limit_policy == "refuse_all_new_files"
                     or requested_bytes > SMALL_FILE_BYTES)):
            raise CapacityRefusal(used, reserved, requested_bytes, policy.limit_bytes)
        block = os.statvfs(self.org_root).f_frsize
        if block <= 0:
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
        budget = self.disk_budget(requested_bytes, block)
        _integer(budget)
        self._disk(conn, floor, budget, 1)
        return CapacityResult(True, used + reserved + requested_bytes >= policy.warning_bytes,
                              used, reserved, requested_bytes), budget

    def usage(self, configuration: UploadConfiguration) -> CapacityResult:
        """Selection/status warning; large-upload switch does not gate this read."""
        policy = configuration.private_thread_storage
        if policy is None or configuration.private_thread_free_disk_floor_bytes is None:
            raise UploadError(UploadCode.UNCONFIGURED)
        try:
            with self.fenced(), self.db._lock:
                used, reserved = self._totals(self.db._conn)
                return CapacityResult(True, used + reserved >= policy.warning_bytes, used, reserved)
        except (OSError, sqlite3.Error):
            raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None

    def check_write(self, usage_id: str, configuration: UploadConfiguration) -> None:
        """A2 calls before EACH chunk and finalize; never grants write custody."""
        floor = configuration.private_thread_free_disk_floor_bytes
        if floor is None or configuration.private_thread_storage is None:
            raise UploadError(UploadCode.UNCONFIGURED)
        with self.fenced(), self.db._lock:
            row = self._row(self.db._conn, usage_id)
            if row["kind"] != "reservation":
                raise UploadError(UploadCode.CONFLICT)
            if row["released"] or row["settlement"] == "held":
                raise UploadError(UploadCode.HELD)
            self._write_totals(self.db._conn, row["requested_bytes"], configuration.private_thread_storage)
            self._disk(self.db._conn, floor)

    def materialize(self, conn: sqlite3.Connection, usage_id: str, allocation: FileAllocation,
                    *, complete: bool = False) -> None:
        """Caller owns transaction and fence; NO commit/rollback, even on error.

        Cumulative completed byte count, never a promised future write. Exact
        receipts replay without effects; different receipts at that count refuse.
        """
        self._caller(conn)
        if type(complete) is not bool:
            raise UploadError(UploadCode.INVALID_REQUEST)
        for value in (allocation.device, allocation.inode, allocation.size_bytes, allocation.allocated_bytes):
            _integer(value)
        row = self._row(conn, usage_id)
        receipt = _json([asdict(allocation), complete])
        history = json.loads(row["materializations_json"])
        key = f"{allocation.size_bytes}:{int(complete)}"
        if key in history:
            if history[key] != receipt:
                raise UploadError(UploadCode.CONFLICT)
            return
        if (row["kind"] != "reservation" or row["released"] or row["settlement"] in ("held", "complete")
                or allocation.device != self.device
                or allocation.size_bytes < row["materialized_bytes"]
                or allocation.size_bytes > row["requested_bytes"]
                or allocation.allocated_bytes > row["initial_disk_bytes"]
                or (row["inode"] is not None and (row["device"], row["inode"])
                    != (allocation.device, allocation.inode)) or len(history) >= 1000
                or conn.execute("SELECT 1 FROM thread_file_usage_v1 WHERE kind='reservation' "
                                "AND released=0 AND device=? AND inode=? AND usage_id!=?",
                                (allocation.device, allocation.inode, usage_id)).fetchone() is not None):
            raise UploadError(UploadCode.CONFLICT)
        history[key] = receipt
        block = os.statvfs(self.org_root).f_frsize
        if block <= 0:
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
        landed = ((allocation.size_bytes + block - 1) // block) * block
        outstanding = 0 if complete else max(0, row["initial_disk_bytes"] - landed)
        # Sparse/compressed bytes cannot discount more space than actually allocated.
        if not complete:
            outstanding = max(outstanding, row["initial_disk_bytes"] - allocation.allocated_bytes)
        conn.execute("UPDATE thread_file_usage_v1 SET reserved_bytes=?,materialized_bytes=?,"
                     "disk_reserved_bytes=?,inode_reserved=0,device=?,inode=?,extent_bytes=?,"
                     "materializations_json=?,settlement=?,updated_at=? WHERE usage_id=?",
                     (0 if complete else row["requested_bytes"] - allocation.size_bytes,
                      allocation.size_bytes, outstanding, allocation.device, allocation.inode,
                      allocation.allocated_bytes, _json(history), "complete" if complete else "active",
                      time.time(), usage_id))
        self._generation(conn, advance=True)

    def release(self, usage_id: str, *, proof: AbsenceProof | None) -> None:
        """Own transaction. None/uncertain proof holds all remaining accounting."""
        with self._write() as conn:
            self.release_in(conn, usage_id, proof=proof)

    def release_in(self, conn: sqlite3.Connection, usage_id: str,
                   *, proof: AbsenceProof | None) -> None:
        """Settle in the caller's fenced transaction with its terminal receipt."""
        self._caller(conn)
        row = self._row(conn, usage_id)
        if row["kind"] != "reservation":
            raise UploadError(UploadCode.CONFLICT)
        receipt = _json(asdict(proof)) if proof is not None else None
        if row["released"]:
            if receipt != row["release_json"]:
                raise UploadError(UploadCode.CONFLICT)
            return
        certain = (proof is not None and proof.usage_id == usage_id
                   and proof.device == row["device"] and proof.inode == row["inode"]
                   and proof.materialized_bytes == row["materialized_bytes"]
                   and proof.all_paths_absent is True and proof.no_writer is True
                   and proof.no_references is True)
        if not certain:
            conn.execute("UPDATE thread_file_usage_v1 SET settlement='held',"
                         "held_bytes=max(held_bytes,materialized_bytes) WHERE usage_id=?", (usage_id,))
        else:
            conn.execute("UPDATE thread_file_usage_v1 SET released=1,settlement='released',"
                         "reserved_bytes=0,materialized_bytes=0,held_bytes=0,disk_reserved_bytes=0,"
                         "inode_reserved=0,release_json=? WHERE usage_id=?", (receipt, usage_id))
            if conn.execute("SELECT 1 FROM thread_file_usage_v1 WHERE kind='object' AND device=? AND inode=?",
                            (row["device"], row["inode"])).fetchone():
                # Never delete an observation on a reusable inode number.
                # A rescan handles both our deleted file and a new occupant.
                conn.execute("UPDATE thread_file_usage_v1 SET complete=0 WHERE usage_id='@inventory'")
        self._generation(conn, advance=True)

    @contextmanager
    def _directory(self, relative: str) -> Iterator[int]:
        """Every ancestor is descriptor-relative O_NOFOLLOW, including orgs."""
        parts = ("orgs", self.org_root.name, "threads", *Path(relative).parts)
        fd = os.open(self.runtime_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in parts:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                parent, fd = fd, child
                os.close(parent)
            yield fd
        finally:
            # If parent close failed, fd already owns the child. Preserve the
            # first error while still closing that child, never the parent twice.
            unwinding = sys.exc_info()[0] is not None
            try:
                os.close(fd)
            except OSError:
                if not unwinding:
                    raise

    def _observe(self, relative: str) -> os.stat_result:
        if relative == "":
            with self._directory("") as fd:
                return os.fstat(fd)
        path = Path(relative)
        with self._directory(str(path.parent) if path.parent != Path('.') else "") as fd:
            return os.stat(path.name, dir_fd=fd, follow_symlinks=False)

    def inventory(self, *, restart: bool = False, batch_entries: int = 256) -> CapacityResult:
        try:
            return self._inventory(restart=restart, batch_entries=batch_entries)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            raise UploadError(UploadCode.USAGE_UNAVAILABLE) from None

    def _inventory(self, *, restart: bool, batch_entries: int) -> CapacityResult:
        """Bounded persisted walk/verification. Incomplete raises usage_unavailable.

        Retry without restart resumes. A failed/changed epoch requires restart.
        All filesystem work happens OUTSIDE the fence and DB writer interval.
        No file is opened for content, moved, migrated or deleted.
        """
        if type(batch_entries) is not int or not 1 <= batch_entries <= 256:
            raise UploadError(UploadCode.INVALID_REQUEST)
        with ExitStack() as custody, self._write() as conn:
            writers = custody.enter_context(self._writers_idle())
            root = self._observe("")
            old = conn.execute("SELECT cursor_json FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()
            generation = self._generation(conn)
            if restart or old is None:
                epoch = time.time_ns()
                state = {"pending": [""], "count": 0, "elapsed": 0.0, "phase": "walk",
                         "after": "", "generation": generation, "epoch": epoch,
                         "deadline": time.time() + INVENTORY_SECONDS,
                         "root": [root.st_dev, root.st_ino], "writers": writers}
                conn.execute("DELETE FROM thread_file_usage_v1 WHERE kind='object'")
                conn.execute("INSERT OR REPLACE INTO thread_file_usage_v1 "
                             "(usage_id,kind,epoch,reserved_bytes,materialized_bytes,held_bytes,cursor_json,"
                             "complete,released,updated_at) VALUES ('@inventory','cursor',?,0,0,0,?,0,0,?)",
                             (epoch, _json(state), time.time()))
            else:
                state = json.loads(old[0])
                self._validate_epoch(state, writers)
                if state["phase"] == "complete":
                    used, reserved = self._idle_totals(conn, writers)
                    return CapacityResult(True, used_bytes=used, reserved_bytes=reserved)
                if state["phase"] == "invalid" or state["generation"] != generation:
                    raise UploadError(UploadCode.USAGE_UNAVAILABLE)
            snapshot = _json(state)
            if state["phase"] == "verify":
                records = conn.execute("SELECT usage_id,identity_json FROM thread_file_usage_v1 "
                                       "WHERE kind='object' AND epoch=? AND usage_id>? ORDER BY usage_id LIMIT ?",
                                       (state["epoch"], state["after"], batch_entries)).fetchall()
            else:
                records = []
        started = time.monotonic()
        observations: list[tuple[str, os.stat_result]] = []
        failure = False
        try:
            if state["phase"] == "walk":
                for _ in range(batch_entries):
                    if not state["pending"]:
                        state["phase"] = "verify"
                        break
                    relative = state["pending"].pop()
                    info = self._observe(relative)
                    if info.st_dev != self.device or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                        raise ValueError
                    observations.append((relative, info))
                    if stat.S_ISDIR(info.st_mode):
                        children = []
                        with self._directory(relative) as fd, os.scandir(fd) as entries:
                            for entry in entries:
                                state["count"] += 1
                                if (state["count"] > INVENTORY_ENTRIES
                                        or time.monotonic() - started + state["elapsed"] >= INVENTORY_SECONDS
                                        or time.time() >= state["deadline"]):
                                    raise ValueError
                                children.append(str(Path(relative) / entry.name))
                            if _signature(os.fstat(fd)) != _signature(info):
                                raise ValueError
                        state["pending"].extend(sorted(children, reverse=True))
                    if time.monotonic() - started + state["elapsed"] >= INVENTORY_SECONDS:
                        raise ValueError
            else:
                for key, raw in records:
                    identity = json.loads(raw)
                    for path in identity["paths"]:
                        if _signature(self._observe(path)) != identity["signature"]:
                            raise ValueError
                    if stat.S_ISREG(identity["signature"][2]) and len(identity["paths"]) != identity["signature"][3]:
                        raise ValueError  # unproven outside hardlink: hold admission
                    state["after"] = key
                    if time.monotonic() - started + state["elapsed"] >= INVENTORY_SECONDS:
                        raise ValueError
                if len(records) < batch_entries:
                    state["phase"] = "complete"
        except (OSError, ValueError):
            failure = True
        state["elapsed"] += time.monotonic() - started
        if failure or state["elapsed"] >= INVENTORY_SECONDS or time.time() >= state["deadline"]:
            state["phase"] = "invalid"
        encoded = _json(state)
        if len(encoded) > 16 * 1024 * 1024:
            state = {**state, "pending": [], "phase": "invalid"}
            encoded = _json(state)
        with ExitStack() as custody, self._write() as conn:
            # Keep exclusion until AFTER COMMIT, including the final checkpoint.
            writers = custody.enter_context(self._writers_idle())
            self._validate_epoch(state, writers)
            current = self._row(conn, "@inventory")
            if current["cursor_json"] != snapshot or self._generation(conn) != state["generation"]:
                raise UploadError(UploadCode.USAGE_UNAVAILABLE)
            for path, info in observations:
                key = f"scan:{state['epoch']}:{info.st_dev}:{info.st_ino}"
                previous = conn.execute("SELECT identity_json FROM thread_file_usage_v1 WHERE usage_id=?", (key,)).fetchone()
                identity = {"signature": _signature(info), "paths": [path]}
                if previous:
                    identity = json.loads(previous[0])
                    if identity["signature"] != _signature(info) or path in identity["paths"]:
                        state["phase"] = "invalid"
                    else:
                        identity["paths"].append(path)
                conn.execute("INSERT OR REPLACE INTO thread_file_usage_v1 "
                             "(usage_id,kind,epoch,reserved_bytes,materialized_bytes,held_bytes,device,inode,"
                             "identity_json,complete,released,updated_at) VALUES (?,'object',?,0,?,0,?,?,?,0,0,?)",
                             (key, state["epoch"], info.st_size if stat.S_ISREG(info.st_mode) else 0,
                              info.st_dev, info.st_ino, _json(identity), time.time()))
            conn.execute("UPDATE thread_file_usage_v1 SET cursor_json=?,complete=? WHERE usage_id='@inventory'",
                         (_json(state), int(state["phase"] == "complete")))
            if state["phase"] == "complete":
                # Unknown writer inodes keep their full outstanding allowance;
                # any observed extent is counted independently until receipt.
                used, reserved = self._idle_totals(conn, writers)
                return CapacityResult(True, used_bytes=used, reserved_bytes=reserved)
        raise UploadError(UploadCode.USAGE_UNAVAILABLE)
