"""Thread-scoped attachment storage.

Files live under <runtime>/orgs/<slug>/threads/<thread_id>/attachments/<attachment_id>.
Metadata lives in the SQLite `thread_scoped_attachments` table.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from runtime.infrastructure.attachment_reader import AttachmentReader, SMALL_READ_BYTES


MAX_THREAD_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB hard cap


class ThreadScopedAttachmentStore:
    """File-backed store for thread-private attachments.

    Each thread's attachments live in its own subdirectory.
    Callers are responsible for authz (thread participation checks).
    """

    def __init__(self, threads_root: Path) -> None:
        self._root = threads_root

    def _attachments_dir(self, thread_id: str) -> Path:
        d = self._root / thread_id / "attachments"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def path_for(self, thread_id: str, attachment_id: str) -> Path:
        return self._attachments_dir(thread_id) / attachment_id

    def put(self, thread_id: str, attachment_id: str, content: bytes) -> int:
        """Write attachment content atomically. Returns size_bytes."""
        if len(content) > MAX_THREAD_ATTACHMENT_BYTES:
            raise ValueError(
                f"attachment too large: {len(content)}B > {MAX_THREAD_ATTACHMENT_BYTES}B"
            )
        target = self.path_for(thread_id, attachment_id)
        fd, tmp_path_str = tempfile.mkstemp(
            prefix=".tmp.", dir=str(target.parent)
        )
        tmp_path = Path(tmp_path_str)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(content)
            os.replace(tmp_path, target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return target.stat().st_size

    def open_reader(self, thread_id: str, attachment_id: str, *, size: int) -> AttachmentReader:
        return AttachmentReader.open(self._root, (thread_id, "attachments", attachment_id), size=size)

    def read_small(self, thread_id: str, attachment_id: str) -> bytes:
        """Compatibility read with its own frozen cap, independent of writer limits."""
        from runtime.infrastructure.attachment_reader import source_directory, file_identity
        parts = (thread_id, "attachments", attachment_id)
        try:
            with source_directory(self._root, parts) as directory:
                fd = os.open(attachment_id, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                before = file_identity(os.fstat(stream.fileno()))
                if before[2] > SMALL_READ_BYTES:
                    raise ValueError("small attachment read exceeds 10 MiB")
                content = stream.read(SMALL_READ_BYTES + 1)
                if len(content) != before[2] or file_identity(os.fstat(stream.fileno())) != before:
                    raise ValueError("small attachment source changed")
                return content
        except OSError:
            raise KeyError("attachment not found") from None

    # Existing genuine small callers retain the bounded compatibility API.
    read = read_small

    def delete(self, thread_id: str, attachment_id: str) -> None:
        path = self.path_for(thread_id, attachment_id)
        if path.exists() and not path.is_dir():
            path.unlink()
