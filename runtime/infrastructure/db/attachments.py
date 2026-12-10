from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import stat
from typing import Any, Iterator
from uuid import uuid4

from runtime.infrastructure.db._shared import _synchronized
from runtime.infrastructure.thread_file_capacity import AbsenceProof, FileAllocation
from runtime.models import TaskAttachmentRecord, ThreadScopedAttachment, ThreadAttachment


class AttachmentsMixin:
    # --- Attachments ---

    @_synchronized
    def next_thread_attachment_id(self) -> str:
        cursor = self._conn.execute(
            "SELECT COALESCE(MAX(MAX(id, CASE WHEN SUBSTR(attachment_id,5) NOT GLOB '*[^0-9]*' "
            "THEN CAST(SUBSTR(attachment_id,5) AS INTEGER) ELSE 0 END)),0) + 1 FROM thread_scoped_attachments"
        )
        row = cursor.fetchone()
        n = row[0] if row else 1
        # Pending private writers have durable custody but no published row yet.
        pending = self._conn.execute(
            "SELECT MAX(CAST(SUBSTR(json_extract(metadata_json,'$.attachment_id'),5) AS INTEGER)) "
            "FROM shared_artifact_operations WHERE operation='compose_private' "
            "AND phase NOT IN ('committed','aborted')"
        ).fetchone()[0]
        n = max(n, (pending or 0) + 1)
        return f"att-{n:03d}"

    @contextmanager
    def private_thread_uploads(
        self, service: Any, *, uploads: list[tuple[str, bytes, str | None]],
        speaker: str, thread_id: str | None = None,
    ) -> Iterator[tuple[str, list[dict], tuple]]:
        """Reserve, journal and finish small files before caller publication.

        Existing compose_private receipts own recovery; no message/idempotency
        receipt is invented for legacy requests. The original capacity custody
        spans all file effects and the caller's actual COMMIT.
        """
        from runtime.infrastructure.attachment_reader import source_directory
        from runtime.infrastructure.thread_scoped_attachment_store import ThreadScopedAttachmentStore, MAX_THREAD_ATTACHMENT_BYTES

        owner = self._thread_message_operations
        store = ThreadScopedAttachmentStore(self.db_path.parent / 'threads')
        if any(len(content) > MAX_THREAD_ATTACHMENT_BYTES for _, content, _ in uploads):
            raise ValueError('attachment too large')
        written: list[dict] = []
        with service._admission(), owner.legacy_lock:
            try:
                for filename, content, content_type in uploads:
                    operation = str(uuid4())
                    usage = 'legacy:' + operation
                    result = service.capacity.reserve(usage, len(content), service.configuration,
                                                      protocol=False)
                    written.append(dict(operation_id=operation, usage_id=usage, result=result,
                        filename=filename, content=content, content_type=content_type,
                        identity=None, path=None, thread_id=None, attachment_id=None))
                # Content hashing is outside both publication and DB custody.
                for item in written:
                    item['sha256'] = hashlib.sha256(item['content']).hexdigest()
                with owner.publication(service) as conn:
                    thread_id = thread_id or self.next_thread_id()
                    for item in written:
                        aid = self.next_thread_attachment_id()
                        item.update(thread_id=thread_id, attachment_id=aid)
                        metadata = dict(owner=speaker, size_bytes=len(item['content']),
                            sha256=item['sha256'], thread_id=thread_id, attachment_id=aid,
                            p5_legacy=True, capacity_usage_id=item['usage_id'] if item['result'].enforced else None)
                        stamp = datetime.now(timezone.utc).isoformat()
                        conn.execute("INSERT INTO shared_artifact_operations "
                            "(operation_id,name,generation,operation,phase,reserved_bytes,created_at,updated_at,metadata_json) "
                            "VALUES(?,?,1,'compose_private','reserved',0,?,?,?)",
                            (item['operation_id'], f'thread-private:{thread_id}/{aid}', stamp, stamp, json.dumps(metadata)))
                for item in written:
                    aid = item['attachment_id']
                    # Direct exclusive publication has one name and no hidden
                    # temporary file. Readers still require a committed row.
                    item['path'] = store.path_for(thread_id, aid)
                    with source_directory(store._root, (thread_id, 'attachments', aid)) as directory:
                        fd = os.open(aid, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                     0o600, dir_fd=directory)
                        with os.fdopen(fd, 'wb') as stream:
                            info = os.fstat(stream.fileno())
                            item['identity'] = (info.st_dev, info.st_ino)
                            with owner.publication(service) as conn:
                                conn.execute('UPDATE shared_artifact_operations SET filesystem_identity=? WHERE operation_id=?',
                                    (json.dumps(dict(device=info.st_dev, inode=info.st_ino)), item['operation_id']))
                                if item['result'].enforced:
                                    # The zero-byte create receipt binds custody
                                    # to this inode without consuming byte quota.
                                    service.capacity.materialize(conn, item['usage_id'], FileAllocation.from_stat(info))
                            if item['result'].enforced:
                                service.capacity.check_write(item['usage_id'], service.configuration)
                            stream.write(item['content'])
                            stream.flush()
                            os.fsync(stream.fileno())
                            info = os.fstat(stream.fileno())
                            item['allocation'] = FileAllocation.from_stat(info)
                            item['final_identity'] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                        os.fsync(directory)
                    if item['result'].enforced:
                        service.capacity.check_write(item['usage_id'], service.configuration)
                materializations = tuple((item['usage_id'], item['allocation']) for item in written
                                         if item['result'].enforced)
                yield thread_id, written, materializations
            except BaseException as error:
                for item in written:
                    try:
                        self._settle_private_upload(service, item)
                    except BaseException as cleanup_error:
                        error.add_note(f'private upload custody retained: {type(cleanup_error).__name__}')
                raise
            finally:
                for item in written:
                    custody = item['result'].custody
                    if custody is not None:
                        try:
                            custody.close()
                        except OSError:
                            pass  # descriptor retired once; never override COMMIT/primary error

    def publish_private_uploads_in(self, conn: Any, written: list[dict], speaker: str) -> list[ThreadAttachment]:
        """Join private rows and custody retirement to the message COMMIT."""
        stamp = datetime.now(timezone.utc).isoformat()
        attachments = []
        for item in written:
            from runtime.infrastructure.attachment_reader import source_directory
            from runtime.infrastructure.thread_file_capacity import UploadError, UploadCode
            with source_directory(self.db_path.parent / 'threads',
                    (item['thread_id'], 'attachments', item['attachment_id'])) as directory:
                info = os.stat(item['attachment_id'], dir_fd=directory, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != item['final_identity']):
                raise UploadError(UploadCode.SOURCE_CHANGED)
            size = item['allocation'].size_bytes
            conn.execute('INSERT INTO thread_scoped_attachments '
                '(attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?)',
                (item['attachment_id'], item['thread_id'], item['filename'], size, item['content_type'], speaker, stamp))
            conn.execute('DELETE FROM shared_artifact_operations WHERE operation_id=?', (item['operation_id'],))
            attachments.append(ThreadAttachment(artifact_name='', display_name=item['filename'], size_bytes=size,
                content_type=item['content_type'], uploaded_by=speaker, thread_attachment_id=item['attachment_id']))
        return attachments

    def _settle_private_upload(self, service: Any, item: dict) -> None:
        """Only an owned, unreferenced inode or proven absence can release."""
        owner = self._thread_message_operations
        tid, aid = item['thread_id'], item['attachment_id']
        with self._lock:
            referenced = tid is not None and self._conn.execute(
                'SELECT 1 FROM thread_scoped_attachments WHERE thread_id=? AND attachment_id=? '
                'UNION ALL SELECT 1 FROM thread_message_attachments WHERE thread_id=? AND thread_attachment_id=? LIMIT 1',
                (tid, aid, tid, aid)).fetchone() is not None
        # Includes a COMMIT that took effect and then raised. Never compensate it.
        if referenced:
            return
        absent = tid is None or self._remove_private_upload(tid, aid, item['identity'])
        with owner.publication(service) as conn:
            usage = conn.execute('SELECT * FROM thread_file_usage_v1 WHERE usage_id=?', (item['usage_id'],)).fetchone()
            if usage is not None and not usage['released']:
                proof = AbsenceProof(item['usage_id'], usage['device'], usage['inode'], usage['materialized_bytes'],
                                     True, True, True) if absent else None
                service.capacity.release_in(conn, item['usage_id'], proof=proof)
            if absent:
                conn.execute('DELETE FROM shared_artifact_operations WHERE operation_id=?', (item['operation_id'],))
            else:
                conn.execute("UPDATE shared_artifact_operations SET phase='uncertain',failure='compose_compensation_unproven' "
                             'WHERE operation_id=?', (item['operation_id'],))

    def _remove_private_upload(self, tid: str, aid: str, identity: tuple) -> bool:
        """Prove durable absence from held no-follow surviving directories."""
        from contextlib import ExitStack

        if not re.fullmatch(r'THR-[0-9]+', tid) or not re.fullmatch(r'att-[0-9]+', aid):
            return False
        with ExitStack() as stack:
            directory = os.open(self.db_path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, directory)
            parents = [(None, self.db_path.parent, directory)]
            def synced_absence(name: str) -> bool:
                os.fsync(directory)
                # A sync of a detached/replaced directory is ambiguous.
                for parent, part, held in parents:
                    current = os.stat(part, dir_fd=parent, follow_symlinks=False)
                    original = os.fstat(held)
                    if (not stat.S_ISDIR(current.st_mode)
                            or (current.st_dev, current.st_ino) != (original.st_dev, original.st_ino)):
                        return False
                try:
                    os.stat(name, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    return True
                return False
            for part in ('threads', tid, 'attachments'):
                try:
                    child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                except FileNotFoundError:
                    return synced_absence(part)
                stack.callback(os.close, child)
                parents.append((directory, part, child))
                directory = child
            try:
                info = os.stat(aid, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or (info.st_dev, info.st_ino) != identity):
                    return False
                os.unlink(aid, dir_fd=directory)
            # ENOENT alone cannot retire an earlier failed unlink sync.
            return synced_absence(aid)

    def recover_private_uploads(self, service: Any, *, deadline: float) -> None:
        """Called only by the send owner's positively proven cold-start slice."""
        import time

        owner = self._thread_message_operations
        if not owner.legacy_lock.acquire(blocking=False):
            return
        try:
            with self._lock:
                rows = [dict(row) for row in self._conn.execute(
                    "SELECT * FROM shared_artifact_operations WHERE operation='compose_private' "
                    "AND json_extract(metadata_json,'$.p5_legacy')=1 AND phase='reserved' LIMIT 100")]
            for row in rows:
                metadata = json.loads(row['metadata_json'])
                tid, aid = metadata['thread_id'], metadata['attachment_id']
                if not re.fullmatch(r'THR-[0-9]+', tid) or not re.fullmatch(r'att-[0-9]+', aid):
                    continue
                observed = json.loads(row['filesystem_identity'] or '{}')
                self._settle_private_upload(service, dict(operation_id=row['operation_id'],
                    usage_id='legacy:' + row['operation_id'], thread_id=tid, attachment_id=aid,
                    identity=(observed.get('device'), observed.get('inode'))))
                if time.monotonic() >= deadline:
                    return
            # A crash before the custody INSERT cannot have created a file.
            with owner.publication(service) as conn:
                for row in conn.execute("SELECT u.* FROM thread_file_usage_v1 u WHERE u.usage_id LIKE 'legacy:%' "
                        "AND u.settlement='active' AND u.materialized_bytes=0 AND u.device IS NULL AND u.released=0 AND NOT EXISTS "
                        "(SELECT 1 FROM shared_artifact_operations o WHERE u.usage_id='legacy:' || o.operation_id) LIMIT 100").fetchall():
                    service.capacity.release_in(conn, row['usage_id'], proof=AbsenceProof(
                        row['usage_id'], row['device'], row['inode'], row['materialized_bytes'], True, True, True))
        finally:
            owner.legacy_lock.release()

    @_synchronized
    def get_thread_scoped_attachment(
        self, thread_id: str, attachment_id: str
    ) -> ThreadScopedAttachment | None:
        cursor = self._conn.execute(
            "SELECT * FROM thread_scoped_attachments "
            "WHERE thread_id = ? AND attachment_id = ?",
            (thread_id, attachment_id),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return ThreadScopedAttachment(
            attachment_id=row["attachment_id"],
            thread_id=row["thread_id"],
            display_name=row["display_name"],
            size_bytes=row["size_bytes"],
            content_type=row["content_type"],
            uploaded_by=row["uploaded_by"],
            created_at=row["created_at"],
        )

    @_synchronized
    def list_thread_scoped_attachments(
        self, thread_id: str
    ) -> list[ThreadScopedAttachment]:
        cursor = self._conn.execute(
            "SELECT * FROM thread_scoped_attachments "
            "WHERE thread_id = ? ORDER BY created_at",
            (thread_id,),
        )
        return [
            ThreadScopedAttachment(
                attachment_id=row["attachment_id"],
                thread_id=row["thread_id"],
                display_name=row["display_name"],
                size_bytes=row["size_bytes"],
                content_type=row["content_type"],
                uploaded_by=row["uploaded_by"],
                created_at=row["created_at"],
            )
            for row in cursor.fetchall()
        ]

    @_synchronized
    def delete_thread_scoped_attachment(
        self, thread_id: str, attachment_id: str
    ) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM thread_scoped_attachments "
            "WHERE thread_id = ? AND attachment_id = ?",
            (thread_id, attachment_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    @_synchronized
    def next_task_attachment_id(self) -> str:
        cursor = self._conn.execute(
            "SELECT COALESCE(MAX(id), 0) + 1 FROM task_attachments"
        )
        n = cursor.fetchone()[0]
        return f"ta-{n:04d}"

    @_synchronized
    def get_task_attachment(
        self, task_id: str, storage_key: str
    ) -> TaskAttachmentRecord | None:
        cursor = self._conn.execute(
            "SELECT * FROM task_attachments "
            "WHERE task_id = ? AND storage_key = ?",
            (task_id, storage_key),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return TaskAttachmentRecord(
            id=row["id"],
            task_id=row["task_id"],
            ordinal=row["ordinal"],
            storage_key=row["storage_key"],
            display_name=row["display_name"],
            size_bytes=row["size_bytes"],
            content_type=row["content_type"],
            uploaded_by=row["uploaded_by"],
            created_at=row["created_at"],
            legacy_status=row["legacy_status"] if "legacy_status" in row.keys() else None,
        )

    @_synchronized
    def list_task_attachments(self, task_id: str) -> list[TaskAttachmentRecord]:
        cursor = self._conn.execute(
            "SELECT * FROM task_attachments "
            "WHERE task_id = ? ORDER BY ordinal",
            (task_id,),
        )
        return [
            TaskAttachmentRecord(
                id=row["id"],
                task_id=row["task_id"],
                ordinal=row["ordinal"],
                storage_key=row["storage_key"],
                display_name=row["display_name"],
                size_bytes=row["size_bytes"],
                content_type=row["content_type"],
                uploaded_by=row["uploaded_by"],
                created_at=row["created_at"],
                legacy_status=row["legacy_status"] if "legacy_status" in row.keys() else None,
            )
            for row in cursor.fetchall()
        ]

    @_synchronized
    def resolve_ancestor_attachments(
        self, task_id: str, max_hops: int = 20
    ) -> list[TaskAttachmentRecord]:
        """Walk the parent_task_id chain and union OWN + ancestor attachments.

        Returns the spawning task's own attachments plus every ancestor's
        attachments up to root, in deterministic order (own first, then
        nearest ancestor to root). No rows are copied into child tasks.
        The owning task_id is preserved per record so callers know which
        task each attachment came from.
        """
        result: list[TaskAttachmentRecord] = []
        # 1. Own attachments first.
        own = self.list_task_attachments(task_id)
        result.extend(own)
        # 2. Walk up to root, unioning ancestor attachments.
        seen: set[str] = {task_id}
        current_id = task_id
        for _ in range(max_hops):
            row = self._conn.execute(
                "SELECT parent_task_id FROM tasks WHERE id = ?",
                (current_id,),
            ).fetchone()
            if row is None:
                break
            parent_id = row["parent_task_id"]
            if parent_id is None or parent_id in seen:
                break
            seen.add(parent_id)
            # Collect attachments from this ancestor.
            attachments = self.list_task_attachments(parent_id)
            result.extend(attachments)
            current_id = parent_id
        return result

    @_synchronized
    def delete_task_attachment(
        self, task_id: str, storage_key: str
    ) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM task_attachments "
            "WHERE task_id = ? AND storage_key = ?",
            (task_id, storage_key),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    @_synchronized
    def count_task_attachments(self, task_id: str) -> int:
        cursor = self._conn.execute(
            "SELECT COUNT(*) FROM task_attachments WHERE task_id = ?",
            (task_id,),
        )
        return cursor.fetchone()[0]

    @_synchronized
    def get_task_attachment_by_storage_key(
        self, storage_key: str
    ) -> TaskAttachmentRecord | None:
        cursor = self._conn.execute(
            "SELECT * FROM task_attachments WHERE storage_key = ?",
            (storage_key,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return TaskAttachmentRecord(
            id=row["id"],
            task_id=row["task_id"],
            ordinal=row["ordinal"],
            storage_key=row["storage_key"],
            display_name=row["display_name"],
            size_bytes=row["size_bytes"],
            content_type=row["content_type"],
            uploaded_by=row["uploaded_by"],
            created_at=row["created_at"],
            legacy_status=row["legacy_status"] if "legacy_status" in row.keys() else None,
        )
