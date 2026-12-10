"""Atomic private-file send ownership, receipts and bounded crash settlement.

Only explicit org initialization installs these tables. Callers authenticate and
freeze routing first; SQL publication never scans content or stores live credentials.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from runtime.infrastructure.attachment_allocation_gauge import allocation_domain, gauge

from runtime.infrastructure.attachment_reader import AttachmentReader, AttachmentSourceChanged
from runtime.infrastructure.thread_archive import after_thread_invocations_commit
from runtime.infrastructure.shared_artifact_service import SharedArtifactError
from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError
from runtime.infrastructure.thread_file_operations import UploadDestination, UploadOwner, _sql_tokens
from runtime.infrastructure.thread_file_staging import StagingFile, identity
from runtime.infrastructure.thread_file_upload_service import _ManifestRow, _uuid
from runtime.models import ThreadAttachment
from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE, refuse, snapshot_for
from runtime.org_secrets.names import SecretError


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


_SCHEMA = {
    'thread_message_operations_v1': '''CREATE TABLE thread_message_operations_v1 (
        actor_id TEXT NOT NULL, send_id TEXT NOT NULL, owner_json TEXT NOT NULL,
        control_json TEXT NOT NULL, operation_ids_json TEXT NOT NULL,
        request_digest TEXT, state TEXT NOT NULL CHECK(state IN ('checking','committing','committed','failed','held')),
        thread_id TEXT, message_seq INTEGER, result_json TEXT, error_json TEXT, http_status INTEGER,
        PRIMARY KEY(actor_id,send_id),
        CHECK((state='committed' AND request_digest IS NOT NULL AND thread_id IS NOT NULL
            AND message_seq IS NOT NULL AND result_json IS NOT NULL AND http_status=200) OR state!='committed'))''',
    'thread_file_bind_intents_v1': '''CREATE TABLE thread_file_bind_intents_v1 (
        actor_id TEXT NOT NULL, send_id TEXT NOT NULL, operation_id TEXT NOT NULL,
        attachment_id TEXT NOT NULL, thread_id TEXT NOT NULL, identity_json TEXT NOT NULL,
        sha256 TEXT NOT NULL, phase TEXT NOT NULL CHECK(phase IN ('intent','committed','returned','held')),
        PRIMARY KEY(actor_id,send_id,operation_id),
        FOREIGN KEY(actor_id,send_id) REFERENCES thread_message_operations_v1(actor_id,send_id))''',
    'idx_thread_send_recovery_v1': '''CREATE INDEX idx_thread_send_recovery_v1
        ON thread_message_operations_v1(state,actor_id,send_id)''',
    'idx_thread_bind_operation_v1': '''CREATE INDEX idx_thread_bind_operation_v1
        ON thread_file_bind_intents_v1(operation_id,phase) WHERE phase!='returned' ''',
    'idx_thread_bind_attachment_v1': '''CREATE INDEX idx_thread_bind_attachment_v1
        ON thread_file_bind_intents_v1(attachment_id) WHERE phase!='returned' ''',
    'idx_thread_send_number_v1': '''CREATE INDEX idx_thread_send_number_v1
        ON thread_message_operations_v1(CAST(SUBSTR(thread_id,5) AS INTEGER))
        WHERE thread_id GLOB 'THR-[0-9]*' ''',
}


def validate_send_schema(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT name,sql FROM sqlite_schema WHERE tbl_name IN "
        "('thread_message_operations_v1','thread_file_bind_intents_v1') AND sql IS NOT NULL").fetchall()
    if {row[0]: _sql_tokens(row[1]) for row in rows} != {key: _sql_tokens(sql) for key, sql in _SCHEMA.items()}:
        raise RuntimeError('thread_send_schema_mismatch')


def install_send_schema(db: Any) -> None:
    with db._lock:
        conn = db._conn
        if conn.in_transaction:
            raise RuntimeError('thread_send_schema_transaction_owned')
        conn.execute('BEGIN IMMEDIATE')
        try:
            if conn.execute("SELECT 1 FROM sqlite_schema WHERE name IN "
                "('thread_message_operations_v1','thread_file_bind_intents_v1')").fetchone() is None:
                for sql in _SCHEMA.values():
                    conn.execute(sql)
            validate_send_schema(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


@dataclass
class _Attempt:
    signature: str
    lock: Any
    users: int = 1


class SendFailure(UploadError):
    def __init__(self, status: int, detail: dict[str, Any]) -> None:
        self.status, self.saved_detail = status, detail
        self.code = detail['code']
        RuntimeError.__init__(self, self.code)

    def detail(self, **_: Any) -> dict[str, Any]:
        return self.saved_detail


class _CommitUncertain(UploadError):
    def __init__(self) -> None:
        super().__init__(UploadCode.HELD)


@after_thread_invocations_commit('thread_id')
def _observed_publication(db: Any, *, thread_id: str, write: Callable[[], Any]) -> Any:
    # Existing delivery/archive observation surrounds the actual COMMIT, never
    # an uncommitted _in call. The legacy wrappers retain their own decorators.
    return write()


def _rename_exclusive(source_dir: int, source: str, dest_dir: int, dest: str) -> None:
    """Same-filesystem atomic move that cannot replace even a racing target."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'linux':
        call, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    elif sys.platform == 'darwin':
        call, flag = libc.renameatx_np, 4  # RENAME_EXCL
    else:
        raise UploadError(UploadCode.HELD)
    call.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    call.restype = ctypes.c_int
    if call(source_dir, source.encode(), dest_dir, dest.encode(), flag) != 0:
        raise OSError(ctypes.get_errno(), 'thread_bind_move_failed')


class ThreadMessageOperations:
    def __init__(self, db: Any) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._attempts: dict[tuple[str, str], _Attempt] = {}
        self._slots = threading.BoundedSemaphore(2)
        self._recovery_lock = threading.Lock()
        self.legacy_lock = threading.RLock()
        self._hashes: dict[tuple[str, str, str], tuple[AttachmentReader, Any]] = {}
        self._unpin_work: dict[tuple[str, str, str], Any] = {}
        self._unpin_proofs: dict[tuple[str, str, str], Any] = {}

    def close(self) -> None:
        with self._recovery_lock:
            first_error = None
            while self._hashes:
                _, (reader, _) = self._hashes.popitem()
                try:
                    reader.close()
                except OSError as error:
                    first_error = first_error or error
            while self._unpin_work:
                _, work = self._unpin_work.popitem()
                try:
                    work.close()
                except OSError as error:
                    first_error = first_error or error
            self._unpin_proofs.clear()
            if first_error is not None:
                raise first_error

    def _discard_work(self, key: tuple[str, str]) -> None:
        # A held journal retains file/accounting custody, not an unbounded RAM
        # descriptor cache. Pop before close and never retry a released number.
        for mapping in (self._hashes, self._unpin_work, self._unpin_proofs):
            for owned in [item for item in list(mapping) if item[:2] == key]:
                work = mapping.pop(owned, None)
                if work is None or mapping is self._unpin_proofs:
                    continue
                try:
                    (work[0] if isinstance(work, tuple) else work).close()
                except OSError:
                    pass  # closed once; the durable held receipt stays authoritative

    @contextmanager
    def _attempt(self, key: tuple[str, str], signature: str) -> Iterator[None]:
        with self._lock:
            attempt = self._attempts.get(key)
            if attempt is not None:
                if attempt.signature != signature:
                    raise UploadError(UploadCode.CONFLICT)
                attempt.users += 1
            else:
                if not self._slots.acquire(blocking=False):
                    raise UploadError(UploadCode.BUSY)
                attempt = self._attempts[key] = _Attempt(signature, threading.Lock())
        try:
            with attempt.lock:
                yield
        finally:
            with self._lock:
                attempt.users -= 1
                if not attempt.users:
                    del self._attempts[key]
                    self._slots.release()

    @contextmanager
    def publication(self, service: Any, *, materializations: tuple = ()) -> Iterator[sqlite3.Connection]:
        """P5-B seam: reserve/write first, then join all publication effects here.

        Each (usage_id, FileAllocation) is passed to capacity.materialize inside
        this SAME transaction. Retain original reserve custody until return.
        Ready protocol operations are already accounted; do not reserve again.
        No scan/hash/fsync is permitted inside this context.
        """
        with service.capacity.fenced(), self.db._lock:
            conn = self.db._conn
            if conn.in_transaction:
                raise UploadError(UploadCode.CONFLICT)
            conn.execute('BEGIN IMMEDIATE')
            try:
                yield conn
                for usage_id, allocation in materializations:
                    service.capacity.materialize(conn, usage_id, allocation, complete=True)
            except BaseException:
                conn.rollback()
                raise
            try:
                conn.commit()
            except BaseException:
                try:
                    conn.rollback()
                finally:
                    raise _CommitUncertain() from None

    def row(self, actor: str, send_id: str) -> dict | None:
        _uuid(send_id)
        with self.db._lock:
            row = self.db._conn.execute('SELECT * FROM thread_message_operations_v1 WHERE actor_id=? AND send_id=?',
                                       (actor, send_id)).fetchone()
            return dict(row) if row is not None else None

    def status(self, owner: UploadOwner, send_id: str) -> dict:
        # The same ID lock linearizes not_started with send admission. A live
        # scan need not finish before its already-durable checking status reads.
        with self._lock, self.db._lock:
            row = self.row(owner.actor_id, send_id)
            if row is None:
                # Do not distinguish another actor's UUID from absence.
                other = self.db._conn.execute('SELECT 1 FROM thread_message_operations_v1 WHERE send_id=?', (send_id,)).fetchone()
                if other is not None:
                    raise UploadError(UploadCode.NOT_FOUND)
            elif row['owner_json'] != canonical(owner.model_dump(mode='json')):
                raise UploadError(UploadCode.NOT_FOUND)
            elif (row['state'] == 'committed' and owner.kind != 'founder'
                    and not self.db.is_thread_participant(row['thread_id'], owner.actor_id)):
                raise UploadError(UploadCode.NOT_PARTICIPANT)
        return dict(version=1, send_id=send_id, state=row['state'] if row else 'not_started',
                    thread_id=row['thread_id'] if row and row['state'] == 'committed' else None,
                    message_seq=row['message_seq'] if row and row['state'] == 'committed' else None,
                    error=json.loads(row['error_json']) if row and row['error_json'] else None)

    def referenced(self, conn: sqlite3.Connection, operation_id: str, attachment_id: str | None) -> bool:
        validate_send_schema(conn)
        # The operation row's pin already protects checking inputs in P4's
        # same writer interval. Admitted/committed/held send references have
        # one indexed intent per operation; returned failed attempts do not.
        # Do not walk every retained message receipt's JSON for each cleanup.
        return conn.execute("SELECT 1 FROM thread_file_bind_intents_v1 i LEFT JOIN thread_message_operations_v1 s "
            "ON s.actor_id=i.actor_id AND s.send_id=i.send_id "
            "WHERE (i.operation_id=? OR i.attachment_id=?) AND i.phase!='returned' LIMIT 1",
            (operation_id, attachment_id)).fetchone() is not None

    @staticmethod
    @allocation_domain("send_scan")
    def _scan(reader: AttachmentReader, snapshot: Any, revalidate: Callable[[], Any]) -> str:
        digest = hashlib.sha256()
        def chunks() -> Iterator[bytes]:
            while True:
                revalidate()
                with gauge.lease("send_scan") as allocation:
                    data = reader.read(65_536)
                    allocation.buffers(data)
                    if not data:
                        break
                    digest.update(data)
                    try:
                        yield data
                    finally:
                        del data
        stream = chunks()
        try:
            if snapshot.contains(stream):
                raise SecretError(REFUSAL_CODE, 409)
            if not snapshot.values:
                for block in stream:
                    del block
        finally:
            stream.close()
        reader.verify()
        return digest.hexdigest()

    def send(self, service: Any, *, owner: UploadOwner, destination: UploadDestination,
             send_id: str, operation_ids: list[str], controls: dict, authored: dict, content: Any,
             revalidate: Callable[[], Any], select_legacy: Callable[[Any], tuple[list, list, Any, list[AttachmentReader]]],
             validate: Callable[[], Any], allocate: Callable[[sqlite3.Connection], str],
             publish: Callable[[sqlite3.Connection, str, list], tuple[dict, int]]) -> dict:
        _uuid(send_id)
        if not 1 <= len(operation_ids) <= 5 or len(set(operation_ids)) != len(operation_ids):
            raise UploadError(UploadCode.INVALID_REQUEST)
        for operation_id in operation_ids:
            _uuid(operation_id)
        key = (owner.actor_id, send_id)
        control = canonical(dict(owner=owner.model_dump(mode='json'), destination=destination.model_dump(mode='json'), **controls))
        signature = canonical(authored)
        digest = hashlib.sha256(signature.encode()).hexdigest()  # RAM ONLY until admission
        readers: list[AttachmentReader] = []
        pin_readers: list[AttachmentReader] = []
        outcome_known = False
        with service._admission(), self._attempt(key, canonical([control, signature])), gauge.lease("send_scan") as scan_allocation, allocation_domain("send_scan"):
            row = self.row(*key)
            if row is not None:
                if row['control_json'] != control or row['operation_ids_json'] != canonical(operation_ids):
                    raise UploadError(UploadCode.CONFLICT)
                if row['request_digest'] is not None and row['request_digest'] != digest:
                    raise UploadError(UploadCode.CONFLICT)
                if row['state'] == 'committed':
                    if owner.kind != 'founder' and not self.db.is_thread_participant(row['thread_id'], owner.actor_id):
                        raise UploadError(UploadCode.NOT_PARTICIPANT)
                    return json.loads(row['result_json'])
                if row['state'] == 'failed':
                    raise SendFailure(row['http_status'], json.loads(row['error_json']))
                raise UploadError(UploadCode.HELD)
            revalidate()
            pins = []
            try:
                # Persist content-free controls first, then atomically pin all
                # inputs. A pin-validation failure retains its send tombstone;
                # a scan failure never retires Ready operations.
                with self.publication(service) as conn:
                    conn.execute('INSERT INTO thread_message_operations_v1 '
                        '(actor_id,send_id,owner_json,control_json,operation_ids_json,state) VALUES(?,?,?,?,?,\'checking\')',
                        (*key, canonical(owner.model_dump(mode='json')), control, canonical(operation_ids)))
                with self.publication(service) as conn:
                    pins = [service.pin_in(conn, op, owner, destination, send_id, revalidate) for op in operation_ids]
                snapshot = snapshot_for(service.capacity.org_root)
                if (snapshot.availability not in ('available', 'key_locked') or len(snapshot.values) > 128
                        or sum(map(len, snapshot.values)) > 131_072
                        or any(not value or len(value) > 65_536 for value in snapshot.values)):
                    raise UploadError(UploadCode.STORE_UNAVAILABLE)
                scan_allocation.buffers(*snapshot.values)
                refuse(snapshot, content)
                validate()
                legacy, shared, shared_service, private_readers = select_legacy(snapshot)
                readers.extend([item.reader for item in shared] + private_readers)
                if len(legacy) + len(pins) > 5:
                    raise UploadError(UploadCode.TOO_MANY)
                for pin in pins:
                    reader = AttachmentReader.open(service.capacity.org_root,
                        ('threads', '.upload-staging', pin.operation_id, 'ready'), size=pin.size_bytes)
                    pin_readers.append(reader)
                    if reader.identity != pin.receipt:
                        raise UploadError(UploadCode.SOURCE_CHANGED)
                    refuse(snapshot, pin.display_name, pin.content_type)
                    if self._scan(reader, snapshot, revalidate) != pin.sha256:
                        raise UploadError(UploadCode.SOURCE_CHANGED)
                for item in shared:
                    refuse(snapshot, item.name)
                    item.sha256 = self._scan(item.reader, snapshot, revalidate)
                # Private legacy sources are supplied by the route with held
                # descriptors too. Shared readers already scanned above.
                for attachment in legacy:
                    refuse(snapshot, attachment.display_name, attachment.content_type)
                for reader in private_readers:
                    self._scan(reader, snapshot, revalidate)
                validate()
                revalidate()
                with self.publication(service) as conn:
                    revalidate()
                    validate()
                    for reader in readers + pin_readers:
                        reader.verify()
                    for selected in shared:
                        shared_service.validate_frozen_bind(conn, selected)
                    thread_id = allocate(conn)
                    conn.execute("UPDATE thread_message_operations_v1 SET request_digest=?,state='committing',thread_id=? "
                                 'WHERE actor_id=? AND send_id=?', (digest, thread_id, *key))
                    for pin in pins:
                        conn.execute('INSERT INTO thread_file_bind_intents_v1 VALUES(?,?,?,?,?,?,?,\'intent\')',
                            (*key, pin.operation_id, pin.attachment_id, thread_id, canonical(pin.receipt), pin.sha256))
                # Close new-file readers before rename; shared descriptors
                # remain frozen through both publication CAS observations.
                while pin_readers:
                    pin_readers.pop().close()
                for pin in pins:
                    self._move(service, pin.operation_id, pin.attachment_id, thread_id, pin.receipt)
                attachments = legacy + [ThreadAttachment(artifact_name='', display_name=p.display_name,
                    size_bytes=p.size_bytes, content_type=p.content_type, uploaded_by=owner.actor_id,
                    thread_attachment_id=p.attachment_id) for p in pins]
                def write() -> dict:
                    with self.publication(service) as conn, shared_service.frozen_bindings(shared):
                        revalidate()
                        validate()
                        for selected in shared:
                            shared_service.validate_frozen_bind(conn, selected)
                        for reader in private_readers:
                            reader.verify()
                        result, seq = publish(conn, thread_id, attachments)
                        for pin in pins:
                            service.bound_in(conn, pin.operation_id, owner, send_id, thread_id, seq)
                        result = dict(result, send_id=send_id, message_seq=seq)
                        conn.execute("UPDATE thread_file_bind_intents_v1 SET phase='committed' WHERE actor_id=? AND send_id=?", key)
                        conn.execute("UPDATE thread_message_operations_v1 SET state='committed',message_seq=?,result_json=?,http_status=200 "
                                     'WHERE actor_id=? AND send_id=?', (seq, canonical(result), *key))
                        revalidate()
                        validate()
                        for reader in private_readers:
                            reader.verify()
                        for selected in shared:
                            shared_service.validate_frozen_bind(conn, selected)
                    return result
                result = _observed_publication(self.db, thread_id=thread_id, write=write)
                outcome_known = True
                service.after_commit(operation_ids)
                return result
            except BaseException as error:
                # A COMMIT error or post-COMMIT close/hook error never grants
                # compensation. First inspect the atomic persisted receipt.
                current = self.row(*key)
                if current and current['state'] == 'committed':
                    outcome_known = True
                    return json.loads(current['result_json'])
                if current is not None:
                    if isinstance(error, _CommitUncertain):
                        with self.publication(service) as conn:
                            conn.execute("UPDATE thread_file_bind_intents_v1 SET phase='held' WHERE actor_id=? AND send_id=?", key)
                            conn.execute("UPDATE thread_message_operations_v1 SET state='held',error_json=?,http_status=503 "
                                         'WHERE actor_id=? AND send_id=?', (canonical(error.detail()), *key))
                        self._discard_work(key)
                        raise error
                    try:
                        if not self._return_files(service, current, deadline=time.monotonic() + 10):
                            raise UploadError(UploadCode.HELD)
                        if isinstance(error, SecretError) and error.code == REFUSAL_CODE:
                            detail, status = dict(code=REFUSAL_CODE, message=REFUSAL_MESSAGE), 409
                        elif isinstance(error, UploadError):
                            detail, status = error.detail(), error.status
                        elif isinstance(error, SharedArtifactError):
                            mapped = UploadError(UploadCode.SOURCE_CHANGED if error.status in (404, 409, 410) else UploadCode.STORE_UNAVAILABLE)
                            detail, status = mapped.detail(), mapped.status
                        elif isinstance(error, AttachmentSourceChanged):
                            detail, status = UploadError(UploadCode.SOURCE_CHANGED).detail(), 409
                        elif isinstance(error, OSError):
                            mapped = UploadError(UploadCode.DISK_FULL if error.errno == errno.ENOSPC else UploadCode.STORE_UNAVAILABLE)
                            detail, status = mapped.detail(), mapped.status
                        elif isinstance(error, SecretError):
                            detail, status = UploadError(UploadCode.STORE_UNAVAILABLE).detail(), 503
                        elif getattr(error, 'status_code', None) in (401, 403, 404, 409, 422, 503):
                            code = {401: UploadCode.PROOF_INVALID, 403: UploadCode.NOT_PARTICIPANT,
                                404: UploadCode.NOT_FOUND, 409: UploadCode.SOURCE_CHANGED,
                                422: UploadCode.INVALID_METADATA, 503: UploadCode.STORE_UNAVAILABLE}[error.status_code]
                            mapped = UploadError(code)
                            detail, status = mapped.detail(), mapped.status
                        else:
                            detail, status = UploadError(UploadCode.INVALID_REQUEST).detail(), 400
                        with self.publication(service) as conn:
                            conn.execute("UPDATE thread_message_operations_v1 SET state='failed',error_json=?,http_status=? "
                                         'WHERE actor_id=? AND send_id=?', (canonical(detail), status, *key))
                        outcome_known = True
                        raise SendFailure(status, detail) from None
                    except SendFailure:
                        raise
                    except BaseException:
                        with self.publication(service) as conn:
                            conn.execute("UPDATE thread_file_bind_intents_v1 SET phase='held' WHERE actor_id=? AND send_id=?", key)
                            conn.execute("UPDATE thread_message_operations_v1 SET state='held',error_json=?,http_status=503 "
                                         'WHERE actor_id=? AND send_id=?', (canonical(UploadError(UploadCode.HELD).detail()), *key))
                        self._discard_work(key)
                        raise UploadError(UploadCode.HELD) from None
                raise
            finally:
                first_error = None
                while readers or pin_readers:
                    reader = (readers if readers else pin_readers).pop()
                    try:
                        reader.close()
                    except OSError as error:
                        first_error = first_error or error
                if first_error is not None and not outcome_known:
                    raise first_error

    @staticmethod
    def _move(service: Any, operation_id: str, attachment_id: str, thread_id: str,
              receipt: tuple[int, ...], *, back: bool = False) -> None:
        cap = service.capacity
        stage = StagingFile(cap, operation_id)
        with cap._directory('') as root:
            try:
                os.mkdir(thread_id, 0o700, dir_fd=root)
            except FileExistsError:
                pass
            with cap._directory(thread_id) as thread:
                try:
                    os.mkdir('attachments', 0o700, dir_fd=thread)
                except FileExistsError:
                    pass
                os.fsync(thread)
            os.fsync(root)
        with stage.directories() as source, cap._directory(thread_id + '/attachments') as dest:
            source_dir, source_name, dest_dir, dest_name = (dest, attachment_id, source[-1], 'ready') if back else (source[-1], 'ready', dest, attachment_id)
            actual = identity(os.stat(source_name, dir_fd=source_dir, follow_symlinks=False))
            if actual[:4] != receipt[:4] or (not back and actual != receipt):
                raise UploadError(UploadCode.HELD)
            fd = os.open(source_name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source_dir)
            try:
                if identity(os.fstat(fd)) != actual:
                    raise UploadError(UploadCode.HELD)
                os.fsync(fd)
                _rename_exclusive(source_dir, source_name, dest_dir, dest_name)
                os.fsync(fd)
                os.fsync(source_dir)
                os.fsync(dest_dir)
            finally:
                os.close(fd)

    def _return_files(self, service: Any, row: dict, *, deadline: float) -> bool:
        key = (row['actor_id'], row['send_id'])
        with self.db._lock:
            if self.row(*key)['state'] == 'committed':
                return True
            intents = [dict(r) for r in self.db._conn.execute('SELECT * FROM thread_file_bind_intents_v1 WHERE actor_id=? AND send_id=?', key)]
        owner = UploadOwner.model_validate_json(row['owner_json'])
        for intent in intents:
            with self.db._lock:
                op_row = self.db._conn.execute('SELECT * FROM thread_file_operations_v1 WHERE operation_id=?', (intent['operation_id'],)).fetchone()
                op_row = _ManifestRow(dict(op_row)) if op_row is not None else None
                references = self.db._conn.execute('SELECT 1 FROM thread_scoped_attachments WHERE attachment_id=? UNION ALL '
                    'SELECT 1 FROM thread_message_attachments WHERE thread_attachment_id=? LIMIT 1',
                    (intent['attachment_id'], intent['attachment_id'])).fetchone()
            if (op_row is None or service._owner(dict(op_row)) != owner or references is not None
                    or op_row['state'] == 'bound'):
                raise UploadError(UploadCode.HELD)
            if intent['phase'] == 'returned':
                continue
            stage = StagingFile(service.capacity, intent['operation_id'])
            receipt = tuple(json.loads(intent['identity_json']))
            if not stage.absent():
                try:
                    with service.capacity._directory(intent['thread_id'] + '/attachments') as directory:
                        try:
                            os.stat(intent['attachment_id'], dir_fd=directory, follow_symlinks=False)
                        except FileNotFoundError:
                            pass
                        else:
                            raise UploadError(UploadCode.HELD)
                except FileNotFoundError:
                    pass
            else:
                # Retain a resumable descriptor/hash across bounded startup
                # slices. No writer custody is held during these reads.
                hash_key = (*key, intent['operation_id'])
                if hash_key not in self._hashes:
                    reader = AttachmentReader.open(service.capacity.org_root,
                        ('threads', intent['thread_id'], 'attachments', intent['attachment_id']), size=receipt[2])
                    if reader.identity[:4] != receipt[:4]:
                        reader.close()
                        raise UploadError(UploadCode.HELD)
                    self._hashes[hash_key] = (reader, hashlib.sha256())
                reader, digest = self._hashes[hash_key]
                while True:
                    with gauge.lease("send_scan") as allocation:
                        data = reader.read(65_536)
                        allocation.buffers(data)
                        if not data:
                            break
                        digest.update(data)
                        if time.monotonic() >= deadline:
                            return False
                        del data
                reader.verify()
                if digest.hexdigest() != intent['sha256']:
                    raise UploadError(UploadCode.HELD)
                del self._hashes[hash_key]
                reader.close()
                self._move(service, intent['operation_id'], intent['attachment_id'], intent['thread_id'], receipt, back=True)
        proofs = []
        for operation_id in json.loads(row['operation_ids_json']):
            with self.db._lock:
                op = self.db._conn.execute('SELECT * FROM thread_file_operations_v1 WHERE operation_id=?', (operation_id,)).fetchone()
                op = _ManifestRow(dict(op)) if op is not None else None
            if (op is not None and service._owner(dict(op)) == owner
                    and op['pinned_send_id'] == row['send_id'] and op['state'] == 'ready'):
                proof_key = (*key, operation_id)
                if proof_key not in self._unpin_proofs:
                    if proof_key not in self._unpin_work:
                        self._unpin_work[proof_key] = service.begin_unpin(operation_id, row['send_id'])
                    work = self._unpin_work[proof_key]
                    while True:
                        proof = service.step_unpin(work, max_seconds=max(0.0, min(10.0, deadline - time.monotonic())))
                        if proof is not None:
                            break
                        if time.monotonic() >= deadline:
                            return False
                    self._unpin_proofs[proof_key] = proof
                    del self._unpin_work[proof_key]
                    work.close()
                proofs.append(self._unpin_proofs[proof_key])
        with self.publication(service) as conn:
            if self.row(*key)['state'] == 'committed':
                raise UploadError(UploadCode.HELD)
            for proof in proofs:
                service.unpin_in(conn, proof.operation_id, row['send_id'], proof=proof)
            conn.execute("UPDATE thread_file_bind_intents_v1 SET phase='returned' WHERE actor_id=? AND send_id=?", key)
        for proof in proofs:
            self._unpin_proofs.pop((*key, proof.operation_id), None)
        service.after_commit(json.loads(row['operation_ids_json']))
        return True

    def pending(self) -> int:
        """Read-only startup/attach gate; never borrows recovery authority."""
        with self.db._lock:
            sends = self.db._conn.execute("SELECT COUNT(*) FROM thread_message_operations_v1 WHERE state IN ('checking','committing')").fetchone()[0]
            legacy = self.db._conn.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE operation='compose_private' "
                "AND phase='reserved' AND json_extract(metadata_json,'$.p5_legacy')=1").fetchone()[0]
            orphan = self.db._conn.execute("SELECT COUNT(*) FROM thread_file_usage_v1 u WHERE usage_id LIKE 'legacy:%' "
                "AND settlement='active' AND materialized_bytes=0 AND device IS NULL AND released=0 AND NOT EXISTS "
                "(SELECT 1 FROM shared_artifact_operations o WHERE u.usage_id='legacy:' || o.operation_id)").fetchone()[0]
            return sends + legacy + orphan

    def settle(self, service: Any, proof: Any, *, max_seconds: float = 1.0) -> int:
        from runtime.daemon.lifetime_lock import LockProof
        if type(proof) is not LockProof or proof.proven is not True:
            raise UploadError(UploadCode.HELD)
        deadline = time.monotonic() + min(max_seconds, 10.0)
        with self._recovery_lock:
            self.db.recover_private_uploads(service, deadline=deadline)
            with self.db._lock:
                rows = [dict(row) for row in self.db._conn.execute("SELECT * FROM thread_message_operations_v1 "
                    "WHERE state IN ('checking','committing') ORDER BY actor_id,send_id LIMIT 100")]
            for row in rows:
                with self._lock:
                    if (row['actor_id'], row['send_id']) in self._attempts:
                        continue  # startup cannot settle an admitted live command
                try:
                    if not self._return_files(service, row, deadline=deadline):
                        break
                    state, detail = 'failed', UploadError(UploadCode.EXPIRED).detail()
                except Exception:
                    state, detail = 'held', UploadError(UploadCode.HELD).detail()
                with self.publication(service) as conn:
                    conn.execute("UPDATE thread_message_operations_v1 SET state=?,error_json=?,http_status=? "
                                 "WHERE actor_id=? AND send_id=? AND state IN ('checking','committing')",
                                 (state, canonical(detail), 410 if state == 'failed' else 503, row['actor_id'], row['send_id']))
                if state == 'held':
                    self._discard_work((row['actor_id'], row['send_id']))
                if time.monotonic() >= deadline:
                    break
            return self.pending()
