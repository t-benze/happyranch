"""Closed, bounded outstanding-cleanup records; no arming or recovery service.

One current obligation per attempt, not a launch history. Failed publications
retain their pending inode as uncertainty. Same-UID storage is not isolation.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import threading
from typing import Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.platform.session_backend import CleanupObservation, CleanupTarget

MAX_RECORD_BYTES = 32768
_ID = re.compile(r"[0-9a-f]{32}\Z")


class HostCleanupError(RuntimeError):
    """Missing, conflicting, unreadable or uncertain storage is never empty."""


class CleanupOwner(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    runtime: str = Field(min_length=1, max_length=4096)
    org: str = Field(min_length=1, max_length=128)
    database: str = Field(min_length=1, max_length=4096)
    agent_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    preparation_id: str = Field(min_length=1, max_length=128)
    attempt_id: str = Field(min_length=1, max_length=128)
    thread_id: str | None = Field(default=None, min_length=1, max_length=128)
    invocation_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def thread_pair(self) -> CleanupOwner:
        if (self.thread_id is None) != (self.invocation_id is None):
            raise ValueError("partial thread owner")
        for path in (self.runtime, self.database):
            if not path.startswith("/") or str(Path(path)) != path or ".." in Path(path).parts:
                raise ValueError("noncanonical owner path")
        return self


class CleanupCause(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    code: Literal["cleanup_incomplete", "measurement_failure", "cleanup_exception",
                  "publication_failure", "launch_uncertain", "preparation_uncertain"]
    generation: int = Field(ge=1)


class HostCleanupRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    version: int = Field(default=1, strict=True, ge=1, le=1)
    record_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    generation: int = Field(ge=1)
    phase: Literal["armed", "bound", "unresolved", "publish_pending", "retiring"]
    owner: CleanupOwner
    target: CleanupTarget
    causes: tuple[CleanupCause, ...] = Field(default=(), max_length=16)
    original_observation: CleanupObservation | None = None
    latest_observation: CleanupObservation | None = None
    retry_index: int = Field(default=0, ge=0, le=5)
    last_checked_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def observations(self) -> HostCleanupRecord:
        if len(set((c.code, c.generation) for c in self.causes)) != len(self.causes):
            raise ValueError("duplicate cleanup cause")
        for observation in (self.original_observation, self.latest_observation):
            if observation is not None and observation.unit != self.target.unit:
                raise ValueError("foreign cleanup observation")
        if self.phase == "bound" and self.target.invocation_id is None:
            raise ValueError("missing bound generation")
        if self.phase == "armed" and self.target.invocation_id is not None:
            raise ValueError("armed cleanup record is already bound")
        if self.phase == "unresolved" and not self.causes:
            raise ValueError("missing unresolved cause")
        if any(c.code == "cleanup_incomplete" for c in self.causes) and (
                self.original_observation is None or self.original_observation.quiescent):
            raise ValueError("missing original incomplete observation")
        return self

    def to_bytes(self) -> bytes:
        data = json.dumps(self.model_dump(mode="json"), sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(data) > MAX_RECORD_BYTES:
            raise HostCleanupError("cleanup record exceeds byte budget")
        return data

    @classmethod
    def parse(cls, data: bytes) -> HostCleanupRecord:
        def pairs(items: list[tuple[str, object]]) -> dict[str, object]:
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("duplicate cleanup key")
                result[key] = value
            return result

        try:
            if len(data) > MAX_RECORD_BYTES:
                raise ValueError("cleanup record exceeds byte budget")
            json.loads(data, object_pairs_hook=pairs)
            return cls.model_validate_json(data)
        except (ValueError, UnicodeError) as exc:
            raise HostCleanupError("invalid cleanup record") from exc


def _signature(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class HostCleanupStore:
    def __init__(self, daemon_home: Path, runtime: Path) -> None:
        self.home = Path(daemon_home)
        if not self.home.is_absolute() or self.home.resolve(strict=True) != self.home:
            raise HostCleanupError("noncanonical cleanup home")
        self.runtime = str(runtime.resolve(strict=True))
        self._lock = threading.Lock()

    @contextmanager
    def _directory(self) -> Iterator[int]:
        home = os.open(self.home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            home_info = os.fstat(home)
            if home_info.st_uid != os.getuid() or stat.S_IMODE(home_info.st_mode) & 0o022:
                raise HostCleanupError("unsafe cleanup home")
            try:
                os.mkdir("host-cleanup", 0o700, dir_fd=home)
                os.fsync(home)
            except FileExistsError:
                pass
            directory = os.open("host-cleanup", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=home)
            try:
                info = os.fstat(directory)
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise HostCleanupError("unsafe cleanup directory")
                yield directory
                current = os.stat("host-cleanup", dir_fd=home, follow_symlinks=False)
                current_home = os.stat(self.home, follow_symlinks=False)
                if ((info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)
                        or (home_info.st_dev, home_info.st_ino) != (current_home.st_dev, current_home.st_ino)):
                    raise HostCleanupError("changed cleanup directory")
            finally:
                os.close(directory)
        finally:
            os.close(home)

    def _read_at(self, directory: int, name: str) -> tuple[bytes, tuple[int, ...]]:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=directory)
        try:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                    or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink != 1
                    or before.st_size > MAX_RECORD_BYTES):
                raise HostCleanupError("unsafe cleanup record")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(MAX_RECORD_BYTES + 1)
            signature = _signature(before)
            if (signature != _signature(os.fstat(fd))
                    or signature != _signature(os.stat(name, dir_fd=directory, follow_symlinks=False))
                    or len(data) != before.st_size):
                raise HostCleanupError("changed cleanup record")
            return data, signature
        finally:
            os.close(fd)

    def _name(self, record_id: str) -> str:
        if not isinstance(record_id, str) or not _ID.fullmatch(record_id):
            raise HostCleanupError("invalid cleanup record id")
        return record_id + ".json"

    def _owned(self, data: bytes, record_id: str) -> HostCleanupRecord:
        record = HostCleanupRecord.parse(data)
        if record.record_id != record_id or record.owner.runtime != self.runtime:
            raise HostCleanupError("foreign cleanup record")
        return record

    def read(self, record_id: str) -> HostCleanupRecord:
        name = self._name(record_id)
        try:
            with self._lock, self._directory() as directory:
                try:
                    os.stat("." + name + ".pending", dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise HostCleanupError("pending cleanup publication")
                return self._owned(self._read_at(directory, name)[0], record_id)
        except OSError as exc:
            raise HostCleanupError("cleanup read unavailable") from exc

    def publish(self, record: HostCleanupRecord, *, expected: HostCleanupRecord | None = None) -> None:
        # Validate even model_copy/model_construct inputs before writing bytes.
        data = record.to_bytes()
        self._owned(data, record.record_id)
        if expected is None:
            if record.phase != "armed" or record.generation != 1:
                raise HostCleanupError("initial cleanup record must be armed")
        else:
            self._owned(expected.to_bytes(), expected.record_id)
            self._transition(expected, record)
        name = self._name(record.record_id)
        pending = "." + name + ".pending"
        try:
            with self._lock, self._directory() as directory:
                previous = None
                if expected is not None:
                    previous = self._read_at(directory, name)
                    if self._owned(previous[0], record.record_id) != expected:
                        raise HostCleanupError("stale cleanup generation")
                fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=directory)
                try:
                    created = os.fstat(fd)
                    with os.fdopen(fd, "wb", closefd=False) as stream:
                        if stream.write(data) != len(data):
                            raise HostCleanupError("partial cleanup write")
                        stream.flush()
                        os.fsync(fd)
                    readback, signature = self._read_at(directory, pending)
                    if readback != data or signature[:2] != (created.st_dev, created.st_ino):
                        raise HostCleanupError("cleanup publication changed")
                    if previous is None:
                        # No-clobber publication. Interrupted link/unlink leaves
                        # a pending entry which read/discovery must refuse.
                        os.link(pending, name, src_dir_fd=directory, dst_dir_fd=directory,
                                follow_symlinks=False)
                        os.unlink(pending, dir_fd=directory)
                    else:
                        if self._read_at(directory, name) != previous:
                            raise HostCleanupError("cleanup generation changed")
                        os.replace(pending, name, src_dir_fd=directory, dst_dir_fd=directory)
                    os.fsync(directory)
                    if self._owned(self._read_at(directory, name)[0], record.record_id) != record:
                        raise HostCleanupError("cleanup readback mismatch")
                finally:
                    os.close(fd)
                    # Never remove a failed pending publication as cleanup.
        except OSError as exc:
            raise HostCleanupError("cleanup publication unavailable") from exc

    @staticmethod
    def _transition(old: HostCleanupRecord, new: HostCleanupRecord) -> None:
        allowed = {"armed": {"bound", "unresolved", "retiring"},
                   "bound": {"unresolved", "retiring"},
                   "unresolved": {"unresolved", "publish_pending"},
                   "publish_pending": {"unresolved", "publish_pending", "retiring"},
                   "retiring": {"retiring"}}
        if (old.record_id != new.record_id or old.owner != new.owner
                or new.generation != old.generation + 1 or new.phase not in allowed[old.phase]
                or (old.original_observation is not None and old.original_observation != new.original_observation)
                or not set(old.causes).issubset(set(new.causes))):
            raise HostCleanupError("invalid cleanup transition")
        if old.target != new.target:
            fields = {"invocation_id", "cgroup_device", "cgroup_inode", "original_processes"}
            if (old.target.invocation_id is not None or new.target.invocation_id is None
                    or old.target.model_dump(exclude=fields) != new.target.model_dump(exclude=fields)):
                raise HostCleanupError("changed cleanup target")
