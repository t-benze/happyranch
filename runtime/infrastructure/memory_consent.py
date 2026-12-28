"""Local Memory authority. One encrypted snapshot per installed org, no key cache."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import fcntl
import os
from pathlib import Path
import secrets
import stat
import threading
import time
from typing import Iterator

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, Field

from runtime.infrastructure.learnings_store import MemoryStore
from runtime.org_secrets.keyring import OSKeyring

_FILE = "memory-v1.bin"
_MAX_BYTES = 256 * 1024
_MAX_ENTRIES = 100_000


class ConsentError(Exception):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(code)


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(default_factory=lambda: secrets.token_hex(16))
    after: int = Field(ge=0)


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: str
    model: str
    region: str | None = None
    base_url: str | None = None
    dimensions: int = Field(ge=1, le=8192)
    version: int = Field(ge=1)


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    connection: Connection
    api_key: str = Field(repr=False, min_length=1)
    grants: dict[str, Grant] = Field(min_length=1, max_length=256)


# Check both directory identity and the atomically regenerated index. These
# detect changes, never establish a note's age or its eligibility.
Stamp = tuple[int, int, int, int, int]
Inventory = dict[Path, Stamp | None]


def _stamp(info: os.stat_result) -> Stamp:
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size


def _observe(path: Path) -> Stamp | None:
    try:
        return _stamp(path.lstat())
    except FileNotFoundError:
        return None


def read_agent_definition(path: Path, inventory: Inventory) -> str:
    """Bind the speculative read to the regular file checked again at publication."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ConsentError("history_unavailable")
        with path.open(encoding="utf-8") as stream:
            stamp = _stamp(os.fstat(stream.fileno()))
            if stamp != _stamp(info):
                raise ConsentError("history_unavailable")
            inventory[path] = stamp
            return stream.read()
    except FileNotFoundError:
        raise ConsentError("unknown_agent") from None


def check_inventory(inventory: Inventory) -> None:
    if any(_observe(path) != expected for path, expected in inventory.items()):
        raise ConsentError("history_unavailable")


def new_grants(root: Path, agents: set[str], inventory: Inventory) -> dict[str, Grant]:
    """Snapshot the allocator's published filenames without invoking migration.

    A first GET can migrate outside the note writer gate. Record absence as
    well as presence, then validate both names together before publication.
    """
    grants = {}
    remaining = _MAX_ENTRIES
    for agent in agents:
        workspace = root / "workspaces" / agent
        if workspace.resolve() != workspace:
            raise ConsentError("history_unavailable")
        # Migration can rename from parsed IDs, or skip an interrupted
        # destination. Only the active allocator is knowable from names.
        path = workspace / "memory"
        legacy = workspace / "learnings"
        high = 0
        try:
            directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        except FileNotFoundError:
            inventory[path] = None
        else:
            try:
                inventory[path] = _stamp(os.fstat(directory))
                index = path / "_index.md"
                inventory[index] = _observe(index)
                with os.scandir(directory) as entries:
                    for entry in entries:
                        remaining -= 1
                        if remaining < 0:
                            raise ConsentError("history_limit")
                        if entry.name.endswith(".md"):
                            match = MemoryStore._ID_FILE_RE.match(entry.name)
                            if match:
                                high = max(high, int(match[1]))
            finally:
                os.close(directory)
        # Require absence even if memory/ was missing. Recheck both names
        # together to catch a lazy first GET during this observation.
        if _observe(legacy) is not None:
            raise ConsentError("history_unavailable")
        inventory[legacy] = None
        grants[agent] = Grant(after=high)
    check_inventory(inventory)
    return grants


@contextmanager
def _directory(root: Path, *, write: bool) -> Iterator[int | None]:
    # Portability already excludes this directory. Neither store reads the
    # other's files. Use a distinct stable writer inode and no-follow opens.
    path = root / "secrets"
    if write:
        path.mkdir(mode=0o700, exist_ok=True)
    try:
        directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    except FileNotFoundError:
        if write:
            raise
        yield None
        return
    try:
        if not write:
            yield directory
            return
        lock = os.open("memory-v1.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=directory)
        try:
            info = os.fstat(lock)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ConsentError("storage_unavailable", 503)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield directory
        finally:
            os.close(lock)
    finally:
        os.close(directory)


def _read(directory: int | None) -> bytes:
    if directory is None:
        return b""
    try:
        fd = os.open(_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return b""
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= _MAX_BYTES:
            raise ConsentError("storage_unavailable", 503)
        data = file.read(_MAX_BYTES + 1)
        if len(data) != info.st_size:
            raise ConsentError("storage_unavailable", 503)
        return data


def snapshot(root: Path) -> bytes:
    with _directory(root, write=False) as directory:
        return _read(directory)


def _backend(root: Path) -> OSKeyring:
    ring = OSKeyring(root)
    ring.service = "HappyRanch memory v1"
    ring.account = "memory-v1:" + ring.account
    return ring


Cipher = tuple[AESGCM, bytes]


def open_consent(root: Path, data: bytes) -> tuple[Consent | None, Cipher | None]:
    if not data or (data[:1] == b"D" and len(data) == 33):
        return None, None
    try:
        ring = _backend(root)
        key = ring.read()
        if key is not None and data[:1] == b"M":
            aes, account = AESGCM(key), ring.account.encode()
            plain = aes.decrypt(data[1:13], data[13:], account)
            return Consent.model_validate_json(plain), (aes, account)
    except Exception:
        pass
    raise ConsentError("storage_unavailable", 503)


def initial_cipher(root: Path, expected: bytes) -> Cipher:
    """Run before entering the note writer interval. Never replace a lost key."""
    ring = _backend(root)
    with _directory(root, write=True) as directory:
        if _read(directory) != expected:
            raise ConsentError("stale_revision")
        key = ring.create()
    return AESGCM(key), ring.account.encode()


@dataclass
class Publication:
    directory: int
    temporary: str
    data: bytes
    replaced: bool = False
    _decision: threading.Lock = field(default_factory=threading.Lock, init=False)
    _aborted: bool = field(default=False, init=False)
    _renaming: bool = field(default=False, init=False)

    def abort(self) -> bool:
        """True iff it is safe to release the writer gates before drain."""
        with self._decision:
            if self._renaming:
                return False
            self._aborted = True
            return True

    def replace(self, deadline: float, inventory: Inventory) -> None:
        check_inventory(inventory)
        # No I/O in this critical section. Abort and the start of the
        # rename are mutually exclusive, even after executor dispatch.
        with self._decision:
            if self._aborted:
                raise ConsentError("disconnected", 400)
            if time.monotonic() >= deadline:
                raise TimeoutError
            self._renaming = True
        os.replace(self.temporary, _FILE, src_dir_fd=self.directory, dst_dir_fd=self.directory)
        self.replaced = True


@contextmanager
def stage(root: Path, expected: bytes, consent: Consent | None,
          cipher: Cipher | None) -> Iterator[Publication]:
    # A fresh tombstone invalidates stale tabs even across identical re-enable.
    if consent is None:
        data = b"D" + os.urandom(32)
    else:
        if cipher is None:
            raise ConsentError("storage_unavailable", 503)
        aes, account = cipher
        nonce = os.urandom(12)
        data = b"M" + nonce + aes.encrypt(nonce, consent.model_dump_json().encode(), account)
    if len(data) > _MAX_BYTES:
        raise ConsentError("storage_limit")
    with _directory(root, write=True) as directory:
        if directory is None or _read(directory) != expected:
            raise ConsentError("stale_revision")
        temporary = ".memory-" + secrets.token_hex(16)
        publication = Publication(directory, temporary, data)
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            if _read(directory) != expected:
                raise ConsentError("stale_revision")
            yield publication
        finally:
            if publication.replaced:
                try:
                    os.fsync(directory)
                except OSError:
                    raise ConsentError("check_status", 503) from None
            else:
                os.unlink(temporary, dir_fd=directory)
