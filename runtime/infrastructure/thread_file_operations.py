"""Private thread upload custody, independent of HTTP and credential parsing.

All entry points in this module are synchronous worker work. HTTP adapters must
run them outside the event loop. An authenticated owner contains historical row
identities, never a bearer, invocation token, or other credential.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
import sqlite3
import struct
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from runtime.org_secrets.content import REFUSAL_CODE, refuse, snapshot_for
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError

MAX_FILE_BYTES = 1_000_000_000
CHUNK_BYTES = 2_097_152
MAX_CHUNKS = (MAX_FILE_BYTES + CHUNK_BYTES - 1) // CHUNK_BYTES
INACTIVITY_SECONDS = 120
CUSTODY_SECONDS = 24 * 60 * 60
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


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


class UploadState(StrEnum):
    CHECKING = "checking"
    STORING = "storing"
    FINALIZING = "finalizing"
    READY = "ready"
    BOUND = "bound"
    CANCELLING = "cancelling"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    HELD = "held"


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


PositiveInt = Annotated[int, Field(gt=0)]
NonnegativeInt = Annotated[int, Field(ge=0)]


class PrivateThreadStorage(_Closed):
    """No provisioned/default byte values. This is a model, not activation."""

    limit_bytes: PositiveInt
    warning_bytes: NonnegativeInt
    over_limit_policy: Literal["refuse_all_new_files", "refuse_files_over_10_mib"]

    @model_validator(mode="after")
    def _warning_within_limit(self) -> PrivateThreadStorage:
        if self.warning_bytes > self.limit_bytes:
            raise ValueError("capacity_unconfigured")
        return self


class UploadConfiguration(_Closed):
    private_thread_storage: PrivateThreadStorage | None = None
    private_thread_free_disk_floor_bytes: PositiveInt | None = None
    large_thread_uploads_enabled: bool = False

    @classmethod
    def from_mapping(cls, raw: object) -> UploadConfiguration:
        """Missing, malformed or unknown settings fail closed without echoing input."""
        try:
            return cls.model_validate(raw)
        except ValidationError:
            raise UploadError(UploadCode.UNCONFIGURED) from None

    def require_begin(self) -> PrivateThreadStorage:
        # This order is part of the manager-approved contract, even for 0 bytes.
        if self.private_thread_storage is None or self.private_thread_free_disk_floor_bytes is None:
            raise UploadError(UploadCode.UNCONFIGURED)
        if not self.large_thread_uploads_enabled:
            raise UploadError(UploadCode.DISABLED)
        return self.private_thread_storage


class UploadOwner(_Closed):
    """PR B creates this only after authenticating and resolving permanent IDs.

    invocation_id is the integer thread_invocations primary key, not its token.
    Revalidation must compare the original historical row as well as current
    authority. Receipt-only lookup uses the same immutable tuple.
    """

    actor_id: Annotated[str, Field(min_length=1, max_length=200)]
    kind: Literal["founder", "task", "invocation"]
    task_id: str | None = None
    session_id: str | None = None
    proof_thread_id: str | None = None
    invocation_id: PositiveInt | None = None

    @model_validator(mode="after")
    def _exact_binding(self) -> UploadOwner:
        task = self.task_id is not None and self.session_id is not None
        invocation = self.proof_thread_id is not None and self.invocation_id is not None
        if self.kind == "founder":
            valid = all(v is None for v in (self.task_id, self.session_id, self.proof_thread_id, self.invocation_id))
        elif self.kind == "task":
            valid = task and self.proof_thread_id is None and self.invocation_id is None
        else:
            valid = invocation and self.task_id is None and self.session_id is None
        if not valid or any(v == "" for v in (self.task_id, self.session_id, self.proof_thread_id)):
            raise ValueError("proof_invalid")
        return self


class UploadDestination(_Closed):
    kind: Literal["compose", "thread"]
    draft_id: str
    thread_id: str | None = None
    recipients: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def _closed_destination(self) -> UploadDestination:
        try:
            if str(UUID(self.draft_id)) != self.draft_id:
                raise ValueError
            if self.kind == "compose":
                recipients = self.recipients
                if (self.thread_id is not None or recipients is None or not 1 <= len(recipients) <= 100
                        or len(set(recipients)) != len(recipients)
                        or any(not r or len(r.encode("ascii")) > 200 for r in recipients)):
                    raise ValueError
                # Immutable canonical permanent recipient set.
                object.__setattr__(self, "recipients", tuple(sorted(recipients)))
            elif self.recipients is not None or not self.thread_id or len(self.thread_id) > 200:
                raise ValueError
        except (ValueError, UnicodeError):
            raise ValueError("invalid_request") from None
        return self


@dataclass(frozen=True, repr=False)
class CheckedFile:
    """Persistable only after successful whole-file admission."""

    size_bytes: int
    sha256: str
    manifest: bytes
    display_name: str
    content_type: str | None
    snapshot_revision: int
    snapshot_availability: str

    def chunk(self, index: int) -> tuple[int, bytes]:
        if type(index) is not int or index < 0 or (index + 1) * 36 > len(self.manifest):
            raise UploadError(UploadCode.INVALID_ORDER)
        offset = index * 36
        return struct.unpack_from(">I", self.manifest, offset)[0], self.manifest[offset + 4:offset + 36]

    def verify_chunk(self, index: int, data: bytes) -> None:
        length, digest = self.chunk(index)
        if type(data) is not bytes or len(data) != length or hashlib.sha256(data).digest() != digest:
            raise UploadError(UploadCode.SOURCE_CHANGED)


@dataclass(repr=False)
class WholeFileCheck:
    """RAM-only pass 1. Caller serializes operations; never serialize this object.

    An exact replay does not advance carry, digest, length or inactivity. A
    refused check becomes unusable and forgets its content. Manifest entries
    take 36 bytes (length + SHA-256); at most 477 entries, under 18 KiB.
    """

    snapshot: Snapshot = field(repr=False)
    display_name: str = field(repr=False)
    content_type: str | None = field(repr=False)
    declared_size: int | None = None
    byte_count: int = field(init=False, default=0)
    _manifest: bytearray = field(init=False, default_factory=bytearray, repr=False)
    _digest: Any = field(init=False, default_factory=hashlib.sha256, repr=False)
    _carry: bytes = field(init=False, default=b"", repr=False)
    _sealed: bool = field(init=False, default=False)
    _failed: bool = field(init=False, default=False)
    _checked: CheckedFile | None = field(init=False, default=None, repr=False)

    @classmethod
    def from_org(cls, root: Path, *, display_name: str, content_type: str | None,
                 declared_size: int | None) -> WholeFileCheck:
        """Select once, after the caller's authentication/configuration gates."""
        return cls(snapshot_for(root), display_name, content_type, declared_size)

    def __post_init__(self) -> None:
        if self.snapshot.availability not in ("available", "key_locked"):
            raise UploadError(UploadCode.STORE_UNAVAILABLE)
        values = self.snapshot.values
        if (len(values) > 128 or sum(map(len, values)) > 131_072
                or any(not v or len(v) > 65_536 for v in values)):
            raise UploadError(UploadCode.STORE_UNAVAILABLE)
        if (self.declared_size is not None
                and (type(self.declared_size) is not int or self.declared_size < 0)):
            raise UploadError(UploadCode.INVALID_REQUEST)
        if self.declared_size is not None and self.declared_size > MAX_FILE_BYTES:
            raise UploadError(UploadCode.TOO_LARGE)
        # Match existing filename validation, including all C0 controls.
        if (not isinstance(self.display_name, str) or not self.display_name
                or len(self.display_name) > 200 or "/" in self.display_name or "\\" in self.display_name
                or any(ord(c) < 32 for c in self.display_name)):
            raise UploadError(UploadCode.INVALID_METADATA)
        try:
            self.display_name.encode("utf-8")
        except UnicodeError:
            raise UploadError(UploadCode.INVALID_METADATA) from None
        if self.content_type is not None:
            try:
                if not isinstance(self.content_type, str):
                    raise ValueError
                if len(self.content_type.encode("ascii")) > 255:
                    raise ValueError
                mime = self.content_type.strip()
                if any(ord(c) < 32 or ord(c) == 127 for c in self.content_type):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise UploadError(UploadCode.INVALID_METADATA) from None
        else:
            mime = ""
        # Never turn normalization into an admission bypass. Fields, including
        # supplied and derived MIME, are matched independently.
        refuse(self.snapshot, self.display_name, self.content_type)
        self.content_type = mime or mimetypes.guess_type(self.display_name)[0]
        refuse(self.snapshot, self.content_type)

    def discard(self) -> None:
        self._failed = True
        self._carry = b""
        self._manifest.clear()
        self._digest = None
        self._checked = None
        self.display_name = ""
        self.content_type = None
        self.snapshot = Snapshot(0, "available", ())

    def add(self, index: int, data: bytes) -> bool:
        """True for new bytes, False for exact replay. Accept a bounded raw body.

        HTTP framing validation and cap+1 ingress belong to PR B; this boundary
        independently rejects a cap+1 body and actual total cap+1.
        """
        if self._failed:
            raise UploadError(UploadCode.EXPIRED)
        if self._checked is not None:
            raise UploadError(UploadCode.INVALID_ORDER)
        if type(index) is not int or index < 0 or type(data) is not bytes:
            raise UploadError(UploadCode.INVALID_REQUEST)
        count = len(self._manifest) // 36
        if len(data) > CHUNK_BYTES:
            self.discard()
            raise UploadError(UploadCode.TOO_LARGE if self.byte_count + len(data) > MAX_FILE_BYTES
                              else UploadCode.INVALID_REQUEST)
        digest = hashlib.sha256(data).digest()
        if index < count:
            old_length = struct.unpack_from(">I", self._manifest, index * 36)[0]
            if old_length == len(data) and self._manifest[index * 36 + 4:(index + 1) * 36] == digest:
                return False
            self.discard()
            raise UploadError(UploadCode.CHUNK_CONFLICT)
        if index != count or self._sealed or self._checked is not None or not data:
            raise UploadError(UploadCode.INVALID_ORDER)
        if self.byte_count + len(data) > MAX_FILE_BYTES:
            self.discard()
            raise UploadError(UploadCode.TOO_LARGE)
        if self.declared_size is not None and self.byte_count + len(data) > self.declared_size:
            self.discard()
            raise UploadError(UploadCode.SOURCE_CHANGED)
        # Matching's own 256 KiB windows carry within this call. The first
        # iterator item bridges the network boundary without copying 2 MiB.
        if self.snapshot.contains((self._carry, data)):
            self.discard()
            raise SecretError(REFUSAL_CODE, 409)
        overlap = max(map(len, self.snapshot.values), default=1) - 1
        if overlap:
            self._carry = data[-overlap:] if len(data) >= overlap else (self._carry + data)[-overlap:]
        self._digest.update(data)
        self._manifest.extend(struct.pack(">I", len(data)) + digest)
        self.byte_count += len(data)
        self._sealed = len(data) < CHUNK_BYTES
        return True

    def checked(self, byte_count: int, sha256: str) -> CheckedFile:
        if self._failed:
            raise UploadError(UploadCode.EXPIRED)
        if (type(byte_count) is not int or byte_count < 0
                or not isinstance(sha256, str) or not _SHA256.fullmatch(sha256)):
            raise UploadError(UploadCode.INVALID_REQUEST)
        if (byte_count != self.byte_count or sha256 != self._digest.hexdigest()
                or self.declared_size is not None and byte_count != self.declared_size):
            self.discard()
            raise UploadError(UploadCode.SOURCE_CHANGED)
        if self._checked is None:
            self._checked = CheckedFile(self.byte_count, sha256, bytes(self._manifest), self.display_name,
                                        self.content_type, self.snapshot.revision, self.snapshot.availability)
        return self._checked


_OPERATIONS_DDL = """CREATE TABLE thread_file_operations_v1 (
 operation_id TEXT NOT NULL PRIMARY KEY,
 actor_id TEXT NOT NULL,
 proof_kind TEXT NOT NULL CHECK(proof_kind IN ('founder','task','invocation')),
 task_id TEXT,
 session_id TEXT,
 proof_thread_id TEXT,
 invocation_id INTEGER,
 destination_json TEXT NOT NULL,
 draft_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('checking','storing','finalizing','ready','bound','cancelling','failed','cancelled','expired','held')),
 revision INTEGER NOT NULL CHECK(revision>=0),
 created_at REAL NOT NULL,
 last_byte_at REAL NOT NULL,
 expires_at REAL NOT NULL,
 reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>=0 AND reserved_bytes<=1000000000),
 check_bytes INTEGER NOT NULL CHECK(check_bytes>=0 AND check_bytes<=1000000000),
 store_bytes INTEGER NOT NULL CHECK(store_bytes>=0 AND store_bytes<=1000000000),
 error_code TEXT,
 metadata_json TEXT,
 size_bytes INTEGER,
 manifest BLOB,
 sha256 TEXT,
 snapshot_revision INTEGER,
 snapshot_availability TEXT,
 attachment_id TEXT UNIQUE,
 create_intent INTEGER NOT NULL CHECK(create_intent IN (0,1)),
 device INTEGER,
 inode INTEGER,
 extent_bytes INTEGER,
 mtime_ns INTEGER,
 ctime_ns INTEGER,
 cleanup_state TEXT NOT NULL CHECK(cleanup_state IN ('none','pending','absent','held')),
 writer_id TEXT,
 cancel_requested INTEGER NOT NULL CHECK(cancel_requested IN (0,1)),
 pinned_send_id TEXT,
 send_id TEXT,
 thread_id TEXT,
 message_seq INTEGER,
 CHECK((proof_kind='founder' AND task_id IS NULL AND session_id IS NULL AND proof_thread_id IS NULL AND invocation_id IS NULL)
    OR (proof_kind='task' AND task_id IS NOT NULL AND session_id IS NOT NULL AND proof_thread_id IS NULL AND invocation_id IS NULL)
    OR (proof_kind='invocation' AND task_id IS NULL AND session_id IS NULL AND proof_thread_id IS NOT NULL
        AND invocation_id IS NOT NULL AND invocation_id>0)),
 CHECK((manifest IS NULL AND metadata_json IS NULL AND size_bytes IS NULL AND sha256 IS NULL
        AND snapshot_revision IS NULL AND snapshot_availability IS NULL AND attachment_id IS NULL AND create_intent=0
        AND device IS NULL AND inode IS NULL AND extent_bytes IS NULL AND mtime_ns IS NULL AND ctime_ns IS NULL AND store_bytes=0)
    OR (manifest IS NOT NULL AND metadata_json IS NOT NULL AND size_bytes IS NOT NULL AND size_bytes>=0 AND size_bytes<=1000000000
        AND sha256 IS NOT NULL AND snapshot_revision IS NOT NULL AND snapshot_availability IS NOT NULL
        AND snapshot_availability IN ('available','key_locked')
        AND attachment_id IS NOT NULL AND typeof(manifest)='blob'
        AND length(manifest)=((size_bytes+2097151)/2097152)*36
        AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*' AND store_bytes<=size_bytes)),
 CHECK(state NOT IN ('storing','finalizing','ready','bound') OR manifest IS NOT NULL),
 CHECK(state!='bound' OR (send_id IS NOT NULL AND thread_id IS NOT NULL AND message_seq IS NOT NULL AND pinned_send_id IS NULL))
)"""

# A legacy/guest writer can own an opaque usage_id without inventing an upload
# operation. Only new-protocol reservations carry the optional operation FK.
_USAGE_DDL = """CREATE TABLE thread_file_usage_v1 (
 usage_id TEXT NOT NULL PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('epoch','reservation','object','cursor')),
 epoch INTEGER NOT NULL CHECK(epoch>=0),
 operation_id TEXT UNIQUE REFERENCES thread_file_operations_v1(operation_id),
 reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>=0),
 materialized_bytes INTEGER NOT NULL CHECK(materialized_bytes>=0),
 held_bytes INTEGER NOT NULL CHECK(held_bytes>=0),
 device INTEGER,
 inode INTEGER,
 extent_bytes INTEGER,
 identity_json TEXT,
 cursor_json TEXT,
 complete INTEGER NOT NULL CHECK(complete IN (0,1)),
 released INTEGER NOT NULL CHECK(released IN (0,1)),
 updated_at REAL NOT NULL,
 CHECK(released=0 OR (reserved_bytes=0 AND materialized_bytes=0 AND held_bytes=0))
)"""

_INDEX_DDL = (
    "CREATE INDEX thread_file_operations_v1_expiry ON thread_file_operations_v1(state,expires_at)",
    "CREATE UNIQUE INDEX thread_file_usage_v1_identity ON thread_file_usage_v1(epoch,device,inode) WHERE kind='object'",
)
_SCHEMA = {"thread_file_operations_v1": _OPERATIONS_DDL, "thread_file_usage_v1": _USAGE_DDL,
           "thread_file_operations_v1_expiry": _INDEX_DDL[0], "thread_file_usage_v1_identity": _INDEX_DDL[1]}


class UploadSchemaError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("thread_file_schema_mismatch")


def _sql_tokens(sql: str) -> tuple[str, ...]:
    # Whitespace/case-insensitive outside quoted literals; constraints, indexes,
    # FKs and partial-index predicates remain part of the validated layout.
    return tuple(token if token.startswith("'") else token.lower() for token in
                 re.findall(r"'(?:''|[^'])*'|[A-Za-z_]\w*|\d+|[^\s;]", sql))


def validate_thread_file_schema(conn: sqlite3.Connection) -> None:
    """Read-only observation. No GET or Database constructor installs tables."""
    rows = conn.execute("SELECT name,sql FROM sqlite_schema WHERE tbl_name IN "
                        "('thread_file_operations_v1','thread_file_usage_v1') AND sql IS NOT NULL").fetchall()
    actual = {row[0]: _sql_tokens(row[1]) for row in rows}
    if actual != {name: _sql_tokens(sql) for name, sql in _SCHEMA.items()}:
        raise UploadSchemaError()


def install_thread_file_schema(db: Any) -> None:
    """Explicit org initialization only. Reject partial/mismatched existing DDL.

    Never join/commit a caller's transaction and never repair an existing table.
    The shared database lock protects this short additive writer interval.
    """
    with db._lock:
        conn = db._conn
        if conn.in_transaction:
            raise UploadSchemaError()
        conn.execute("BEGIN IMMEDIATE")
        try:
            present = conn.execute("SELECT 1 FROM sqlite_schema WHERE name IN "
                                   "('thread_file_operations_v1','thread_file_usage_v1')").fetchone()
            if present is None:
                for ddl in _SCHEMA.values():
                    conn.execute(ddl)
            validate_thread_file_schema(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
