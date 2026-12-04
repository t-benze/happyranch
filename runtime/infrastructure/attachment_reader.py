"""Held, no-follow attachment identities and the single-byte-range wire contract.

No authority lives here. The daemon revalidates the caller before preparation,
before headers, and during delivery. Cached values contain no file bytes.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
import threading
from typing import BinaryIO, Iterator

READ_BLOCK_BYTES = 64 * 1024
SMALL_READ_BYTES = 10 * 1024 * 1024
_MAX_INTEGER = (1 << 63) - 1
_DIGEST_CACHE_ENTRIES = 256
_digests: OrderedDict[tuple[str, tuple[str, ...], int | None], tuple[tuple[int, ...], str]] = OrderedDict()
_digest_lock = threading.Lock()


class AttachmentSourceChanged(OSError):
    """The exact authorized source cannot be proved unchanged."""


def file_identity(info: os.stat_result) -> tuple[int, ...]:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise AttachmentSourceChanged("unsafe attachment source")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def source_directory(root: Path, parts: tuple[str, ...]) -> Iterator[int]:
    """Walk literal directory components without following links or creating paths."""
    if not parts or any(not p or p in (".", "..") or "/" in p or "\\" in p for p in parts):
        raise AttachmentSourceChanged("invalid attachment source")
    opened: list[int] = []
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        opened.append(fd)
        for part in parts[:-1]:
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            opened.append(fd)
        yield fd
    finally:
        for fd in reversed(opened):
            os.close(fd)


class AttachmentReader:
    """One unbuffered descriptor, pinned to full stat identity and its logical path."""

    def __init__(self, stream: BinaryIO, root: Path, parts: tuple[str, ...], *, size: int,
                 generation: int | None = None) -> None:
        self.stream, self.root, self.parts = stream, root, parts
        self.generation = generation
        try:
            self.identity = file_identity(os.fstat(stream.fileno()))
            if self.identity[2] != size:
                raise AttachmentSourceChanged("attachment size changed")
            self.verify()
        except BaseException:
            stream.close()
            raise

    @classmethod
    def open(cls, root: Path, parts: tuple[str, ...], *, size: int) -> AttachmentReader:
        with source_directory(root, parts) as directory:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        return cls(os.fdopen(fd, "rb", buffering=0), root, parts, size=size)

    @property
    def size(self) -> int:
        return self.identity[2]

    @property
    def key(self) -> tuple[str, tuple[str, ...], int | None]:
        return (str(self.root.absolute()), self.parts, self.generation)

    def verify(self) -> None:
        if file_identity(os.fstat(self.stream.fileno())) != self.identity:
            raise AttachmentSourceChanged("attachment descriptor changed")
        with source_directory(self.root, self.parts) as directory:
            current = os.stat(self.parts[-1], dir_fd=directory, follow_symlinks=False)
        if file_identity(current) != self.identity:
            raise AttachmentSourceChanged("attachment path changed")

    def cached_digest(self) -> str | None:
        with _digest_lock:
            previous = _digests.get(self.key)
            if previous is None:
                return None
            # A known logical source is immutable. Never silently retarget it,
            # including a same-size replacement. Retain this refusal until LRU
            # eviction/restart; no persistent identity exists for legacy files.
            if previous[0] != self.identity:
                raise AttachmentSourceChanged("recorded attachment identity changed")
            _digests.move_to_end(self.key)
            return previous[1]

    def remember_digest(self, digest: str) -> None:
        self.verify()
        with _digest_lock:
            previous = _digests.get(self.key)
            if previous is not None and previous != (self.identity, digest):
                raise AttachmentSourceChanged("recorded attachment identity changed")
            _digests[self.key] = (self.identity, digest)
            _digests.move_to_end(self.key)
            while len(_digests) > _DIGEST_CACHE_ENTRIES:
                _digests.popitem(last=False)

    def read(self, size: int) -> bytes:
        return self.stream.read(min(size, READ_BLOCK_BYTES))

    def seek(self, offset: int) -> None:
        self.stream.seek(offset)

    def close(self) -> None:
        self.stream.close()


def byte_range(value: str, size: int) -> tuple[int, int]:
    """Return inclusive bounds; every malformed/unsupported form raises ValueError."""
    if len(value) > 256 or not value.isascii():
        raise ValueError("invalid range")
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", value)
    if match is None or size == 0:
        raise ValueError("invalid range")
    first, last = match.groups()
    if not first and not last:
        raise ValueError("invalid range")
    # Check width before conversion, including leading-zero forms.
    def number(raw: str) -> int:
        raw = raw.lstrip("0") or "0"
        if len(raw) > 19 or int(raw) > _MAX_INTEGER:
            raise ValueError("range overflow")
        return int(raw)
    if not first:
        suffix = number(last)
        if suffix == 0:
            raise ValueError("empty suffix")
        return max(0, size - suffix), size - 1
    start = number(first)
    end = number(last) if last else size - 1
    if start >= size or end < start:
        raise ValueError("unsatisfiable range")
    return start, min(end, size - 1)
