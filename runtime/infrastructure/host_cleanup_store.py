"""Closed, bounded outstanding-cleanup records and advancing discovery.

One current obligation per attempt, not a launch history. Failed publications
retain their pending inode as uncertainty. Same-UID storage is not isolation.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from enum import IntEnum
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from typing import Callable, Generator, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.platform.session_backend import (
    CleanupIdentity, CleanupObservation, CleanupStatus, CleanupTarget, Receipt, RunningHandle,
)

MAX_RECORD_BYTES = 32768
_ID = re.compile(r"[0-9a-f]{32}\Z")


class HostCleanupError(RuntimeError):
    """Missing, conflicting, unreadable or uncertain storage is never empty."""


class DiscoveryReason(IntEnum):
    """Entry priority within a scan. Directory trust gates every entry."""
    PERSISTENT_PENDING = 1
    READ_UNAVAILABLE = 2
    UNKNOWN_ENTRY = 3
    INVALID_RECORD = 4
    FOREIGN_RECORD = 5
    DIRECTORY_UNAVAILABLE = 6
    DIRECTORY_UNSAFE = 7
    SPOOL_MODE = 8
    SPOOL_OWNER = 9
    HOME_MODE = 10
    HOME_OWNER = 11


class DirectoryFailure(HostCleanupError):
    def __init__(self, reason: DiscoveryReason, *, home: bool = False, mode: int | None = None):
        super().__init__(reason.name)
        self.reason, self.home, self.mode = reason, home, mode


class ForeignRecord(HostCleanupError):
    pass


class UnreadableRecord(HostCleanupError):
    pass


class HostCleanupPending(HostCleanupError):
    def __init__(self, record: HostCleanupRecord, signature: tuple[int, ...]) -> None:
        super().__init__("pending cleanup publication")
        self.record, self.signature = record, signature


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


class TaskFinish(BaseModel):
    """Original Linux task finish only. Never synthesized from a later probe."""
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    version: int = Field(ge=1, le=1)
    generation: int = Field(ge=2)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    request_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    handle_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @staticmethod
    def digest(target: CleanupTarget, request_id: str) -> str:
        handle = dict(backend=target.backend, request_id=request_id, token=target.unit)
        return hashlib.sha256(json.dumps(handle, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @staticmethod
    def matches(record: HostCleanupRecord, running: RunningHandle) -> bool:
        target = record.target
        return (record.phase == "bound" and target is not None and target.invocation_id is not None
                and record.owner.thread_id is None and running.invocation_kind == "task"
                and (running.backend, running.token) == (target.backend, target.unit)
                and re.fullmatch(r"[0-9a-f]{64}", running.request_id) is not None
                and any((p.pid, p.start_identity) == (running.root_pid, running.start_identity)
                        for p in target.original_processes))


class TaskCleanFinish(TaskFinish):
    task_id: str = Field(min_length=1, max_length=128)

    @staticmethod
    def covers(target: CleanupTarget, observation: CleanupObservation | None) -> bool:
        if (observation is None or not observation.quiescent or observation.unit != target.unit
                or observation.boot_id != target.boot_id
                or tuple(check.original for check in observation.original_checks) != target.original_processes):
            return False
        if observation.unit_result == "not_found":
            return observation.cgroup_result == "absent"
        return (observation.invocation_id == target.invocation_id
                and (observation.cgroup_result == "absent" or
                     (observation.control_group, observation.cgroup_device, observation.cgroup_inode) ==
                     (target.expected_cgroup, target.cgroup_device, target.cgroup_inode)))

    @classmethod
    def observe(cls, record: HostCleanupRecord, running: RunningHandle, receipt: Receipt,
                task_id: str) -> TaskCleanFinish | None:
        observation = receipt.cleanup_observation
        if (not cls.matches(record, running) or receipt.backend != running.backend
                or receipt.cleanup_status not in (CleanupStatus.CLEAN, CleanupStatus.TERM, CleanupStatus.KILL)
                or receipt.survivors or not receipt.quiescent or not cls.covers(record.target, observation)):
            return None
        return cls(version=1, generation=record.generation + 1, task_id=task_id,
                   request_id=running.request_id, handle_digest=cls.digest(record.target, running.request_id))


class TaskTeardownFailure(TaskFinish):
    code: Literal["task_teardown_exception", "task_teardown_survivors"]

    @staticmethod
    def survivors(target: CleanupTarget, observation: CleanupObservation | None) -> set[tuple[int, str]]:
        if (observation is None or not observation.identity_matches or observation.unit != target.unit
                or observation.boot_id != target.boot_id):
            return set()
        # An original identity can outlive its unit. New members need the
        # original bound cgroup, never just a recycled path or PID.
        live = {p.original for p in observation.original_checks
                if p.result == "live" and p.original in target.original_processes}
        if ((observation.invocation_id, observation.control_group,
             observation.cgroup_device, observation.cgroup_inode) ==
                (target.invocation_id, target.expected_cgroup, target.cgroup_device, target.cgroup_inode)):
            live.update(observation.members)
            live.update(p.original for p in observation.survivor_checks if p.result == "live")
        return {(p.pid, p.start_identity) for p in live}

    @classmethod
    def observe(cls, record: HostCleanupRecord, running: RunningHandle, receipt: Receipt | None,
                *, teardown_raised: bool) -> TaskTeardownFailure | None:
        target = record.target
        if not cls.matches(record, running):
            return None
        if receipt is None:
            if not teardown_raised:
                return None
            code = "task_teardown_exception"
        else:
            if (receipt.backend != target.backend or receipt.quiescent
                    or receipt.cleanup_status != CleanupStatus.INCOMPLETE or not receipt.survivors):
                return None
            live = cls.survivors(target, receipt.cleanup_observation)
            if not any(s.backend == target.backend and (s.pid, s.start_identity) in live for s in receipt.survivors):
                return None
            code = "task_teardown_survivors"
        return cls(version=1, generation=record.generation + 1, code=code,
                   request_id=running.request_id, handle_digest=cls.digest(target, running.request_id))


class HostCleanupRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    version: int = Field(default=1, strict=True, ge=1, le=1)
    record_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    generation: int = Field(ge=1)
    phase: Literal["preparing", "armed", "bound", "unresolved", "publish_pending", "retiring"]
    owner: CleanupOwner
    target: CleanupTarget | None = None
    reserved_unit: str | None = Field(default=None,
        pattern=r"^happyranch-session-[A-Za-z0-9_.-]+\.scope$", max_length=255)
    prelaunch_closed: bool = False
    remembered_processes: tuple[CleanupIdentity, ...] = Field(default=(), max_length=1024)
    remembered_complete: bool = True
    task_clean: TaskCleanFinish | None = None
    binding_pending: bool = False
    causes: tuple[CleanupCause | TaskTeardownFailure, ...] = Field(default=(), max_length=16)
    original_observation: CleanupObservation | None = None
    latest_observation: CleanupObservation | None = None
    retry_index: int = Field(default=0, ge=0, le=5)
    last_checked_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def observations(self) -> HostCleanupRecord:
        if self.target is None:
            if (self.phase != "preparing" or self.reserved_unit is None
                    or self.original_observation is not None or self.latest_observation is not None
                    or self.remembered_processes):
                raise ValueError("unowned cleanup preparation")
        elif self.phase == "preparing" or self.reserved_unit not in (None, self.target.unit):
            raise ValueError("changed cleanup reservation")
        if self.prelaunch_closed and (self.reserved_unit is None or self.phase not in ("preparing", "retiring")):
            raise ValueError("invalid no-launch closure")
        if self.prelaunch_closed and self.target is not None and self.target.invocation_id is not None:
            raise ValueError("no-launch closure has a launch binding")
        if len(set(self.remembered_processes)) != len(self.remembered_processes):
            raise ValueError("duplicate remembered identity")
        if len(set((c.code, c.generation) for c in self.causes)) != len(self.causes):
            raise ValueError("duplicate cleanup cause")
        failures = [c for c in self.causes if isinstance(c, TaskTeardownFailure)]
        if self.binding_pending and not (self.task_clean or (failures and failures[0].task_id)):
            raise ValueError("missing interrupted binding owner")
        clean = self.task_clean
        if clean is not None:
            if (failures or self.owner.thread_id is not None or self.target is None
                    or not self.target.invocation_id or self.phase != "retiring" or self.prelaunch_closed
                    or clean.generation > self.generation or not clean.covers(self.target, self.original_observation)
                    or clean.generation == self.generation and (self.causes or self.original_observation != self.latest_observation)
                    or clean.digest(self.target, clean.request_id) != clean.handle_digest):
                raise ValueError("invalid original clean task finish")
        if failures:
            failure = failures[0]
            raised = failure.code == "task_teardown_exception"
            why = "cleanup_exception" if raised else "cleanup_incomplete"
            if (len(failures) != 1 or self.owner.thread_id is not None or self.target is None
                    or not self.target.invocation_id or self.phase not in ("unresolved", "publish_pending", "retiring")
                    or failure.generation > self.generation
                    or CleanupCause(code=why, generation=failure.generation) not in self.causes
                    or failure.digest(self.target, failure.request_id) != failure.handle_digest
                    or (self.original_observation is not None if raised else
                        not failure.survivors(self.target, self.original_observation))):
                raise ValueError("invalid original task teardown")
        for observation in (self.original_observation, self.latest_observation):
            if observation is not None and (self.target is None or observation.unit != self.target.unit):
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

    @property
    def unit(self) -> str:
        return self.target.unit if self.target is not None else self.reserved_unit

    def to_bytes(self) -> bytes:
        # UNKNOWN snapshots discard optional latest data. Omitting its null
        # fields leaves room for the coverage marker even at the old byte cap.
        value = self.model_dump(mode="json", exclude_none=not self.remembered_complete)
        if self.task_clean is None:
            value.pop("task_clean", None)
        if not self.binding_pending:
            value.pop("binding_pending")
        data = json.dumps(value, sort_keys=True,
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
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise HostCleanupError("invalid cleanup record") from exc


def _signature(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True)
class CleanupInventoryPage:
    records: tuple[HostCleanupRecord, ...]
    complete: bool
    unavailable: bool = False
    pending: tuple[HostCleanupRecord, ...] = ()
    pending_sightings: tuple[tuple[tuple[int, ...], float], ...] = ()
    problem: DiscoveryReason | None = None
    unreadable: bool = False
    unreadable_pending: tuple[str, ...] = ()


@dataclass
class _InventoryCheck:
    """A scan is provisional until both final spool samples match."""
    before: tuple[int, ...] = ()
    stable: bool = False


class HostCleanupStore:
    def __init__(self, daemon_home: Path, runtime: Path) -> None:
        self.home = Path(daemon_home)
        if not self.home.is_absolute() or self.home.resolve(strict=True) != self.home:
            raise HostCleanupError("noncanonical cleanup home")
        self.runtime = str(runtime.resolve(strict=True))
        self._lock = threading.Lock()
        self._inventory_generation = 0

    def discover(
        self, *, monotonic: Callable[[], float] = time.monotonic,
    ) -> Generator[CleanupInventoryPage, None, bool]:
        """Return stable coverage only on normal descriptor-validated exhaustion.

        A stable scan may still contain invalid entries. It can exclude an
        earlier diagnosis but only a clean complete page can lead to clearance.
        """
        check = _InventoryCheck()
        with self._directory(inventory=check) as directory:
            check.before = _signature(os.fstat(directory))
            epoch = self._inventory_generation
            with os.scandir(directory) as entries:
                batch, pending, sightings = [], [], []
                size, count, started = 0, 0, time.monotonic()
                invalid = False
                unreadable = False
                unreadable_pending = []
                problem = None
                for entry in entries:
                    count += 1
                    fault = None
                    try:
                        if re.fullmatch(r"\.[0-9a-f]{32}\.json\.pending", entry.name):
                            raise self._pending_at(directory, entry.name[1:33])
                        if not re.fullmatch(r"[0-9a-f]{32}\.json", entry.name):
                            fault = DiscoveryReason.UNKNOWN_ENTRY
                        else:
                            record, shadowed = self._inventory_record(entry.name[:-5])
                            size += len(record.to_bytes())
                            if shadowed:
                                invalid = True
                            else:
                                batch.append(record)
                    except DirectoryFailure:
                        raise
                    except HostCleanupPending as exc:
                        observed_at = monotonic()
                        invalid = True
                        try:
                            size += len(exc.record.to_bytes())
                        except HostCleanupError:
                            fault = DiscoveryReason.INVALID_RECORD
                        else:
                            pending.append(exc.record)
                            sightings.append((exc.signature, observed_at))
                    except ForeignRecord:
                        fault = DiscoveryReason.FOREIGN_RECORD
                    except (UnreadableRecord, OSError):
                        # A higher-ranked fault can mask missing content evidence.
                        unreadable = True
                        if entry.name.startswith("."):
                            unreadable_pending.append(entry.name[1:33])
                        fault = DiscoveryReason.READ_UNAVAILABLE
                    except HostCleanupError:
                        fault = DiscoveryReason.INVALID_RECORD
                    if fault is not None:
                        invalid = True
                        problem = max(problem or fault, fault)
                    if count >= 64 or size >= 2 * 1024 * 1024 or time.monotonic() - started >= 0.1:
                        yield CleanupInventoryPage(tuple(batch), False, invalid, tuple(pending),
                                                   tuple(sightings), problem, unreadable,
                                                   tuple(unreadable_pending))
                        batch, pending, sightings, unreadable_pending = [], [], [], []
                        unreadable = False
                        size, count, started = 0, 0, time.monotonic()
                stable = check.before == _signature(os.fstat(directory)) and epoch == self._inventory_generation
                clean = stable and not invalid
                yield CleanupInventoryPage(tuple(batch), clean, not clean, tuple(pending),
                                           tuple(sightings), problem, unreadable,
                                           tuple(unreadable_pending))
            stable = stable and check.before == _signature(os.fstat(directory))
        return stable and check.stable and epoch == self._inventory_generation

    def reconcile_pending(self, record: HostCleanupRecord, observation: CleanupObservation) -> None:
        """Finish an exact valid publication only after new native absence proof."""
        if observation.unit != record.unit or not observation.quiescent:
            raise HostCleanupError("pending cleanup lacks fresh proof")
        name = self._name(record.record_id)
        pending = "." + name + ".pending"
        try:
            with self._lock, self._directory() as directory:
                raw, signature = self._read_at(directory, pending)
                if self._owned(raw, record.record_id) != record:
                    raise HostCleanupError("pending cleanup changed")
                try:
                    previous = self._owned(self._read_at(directory, name)[0], record.record_id)
                except FileNotFoundError:
                    if record.phase not in ("preparing", "armed") or record.generation != 1:
                        raise HostCleanupError("pending cleanup lost predecessor")
                else:
                    if previous != record:
                        self._transition(previous, record)
                if self._read_at(directory, pending) != (raw, signature):
                    raise HostCleanupError("pending cleanup changed")
                if signature[5] == 2:
                    # rename over the same inode is a no-op on POSIX. Finish
                    # the original link/unlink publication explicitly.
                    os.unlink(pending, dir_fd=directory)
                else:
                    os.replace(pending, name, src_dir_fd=directory, dst_dir_fd=directory)
                self._inventory_generation += 1
                os.fsync(directory)
                if self._owned(self._read_at(directory, name)[0], record.record_id) != record:
                    raise HostCleanupError("pending cleanup readback mismatch")
        except OSError as exc:
            raise HostCleanupError("pending cleanup reconciliation unavailable") from exc

    def retire(self, record: HostCleanupRecord) -> None:
        """Unlink only the exact durably retiring generation; preserve doubt."""
        if record.phase != "retiring":
            raise HostCleanupError("cleanup retirement not committed")
        try:
            with self._lock, self._directory() as directory:
                if self._owned(self._read_at(directory, self._name(record.record_id))[0], record.record_id) != record:
                    raise HostCleanupError("stale cleanup retirement")
                os.unlink(self._name(record.record_id), dir_fd=directory)
                self._inventory_generation += 1
                os.fsync(directory)
        except OSError as exc:
            raise HostCleanupError("cleanup retirement unavailable") from exc

    @staticmethod
    def _trust(info: os.stat_result, *, home: bool) -> None:
        mode = stat.S_IMODE(info.st_mode)
        if not stat.S_ISDIR(info.st_mode):
            raise DirectoryFailure(DiscoveryReason.DIRECTORY_UNSAFE, home=home)
        if info.st_uid != os.getuid():
            reason = DiscoveryReason.HOME_OWNER if home else DiscoveryReason.SPOOL_OWNER
            raise DirectoryFailure(reason, home=home, mode=mode)
        if (mode & 0o022 if home else mode != 0o700):
            reason = DiscoveryReason.HOME_MODE if home else DiscoveryReason.SPOOL_MODE
            raise DirectoryFailure(reason, home=home, mode=mode)

    @contextmanager
    def _trusted_directory(self, parent: int | None = None) -> Iterator[tuple[int, os.stat_result]]:
        home = parent is None
        name = self.home if home else "host-cleanup"
        fd = None
        try:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                             dir_fd=parent)
                original = os.fstat(fd)
                self._trust(original, home=home)
            except OSError as exc:
                reason = (DiscoveryReason.DIRECTORY_UNSAFE if exc.errno in (errno.ELOOP, errno.ENOTDIR)
                          else DiscoveryReason.DIRECTORY_UNAVAILABLE)
                raise DirectoryFailure(reason, home=home) from exc
            yield fd, original
        finally:
            if fd is not None:
                os.close(fd)

    def _revalidate(self, fd: int, original: os.stat_result,
                    parent: int | None = None) -> tuple[os.stat_result, os.stat_result]:
        home = parent is None
        name = self.home if home else "host-cleanup"
        try:
            pinned = os.fstat(fd)
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except OSError as exc:
            raise DirectoryFailure(DiscoveryReason.DIRECTORY_UNAVAILABLE, home=home) from exc
        if not os.path.samestat(original, pinned) or not os.path.samestat(original, current):
            raise DirectoryFailure(DiscoveryReason.DIRECTORY_UNSAFE, home=home)
        self._trust(pinned, home=home)
        self._trust(current, home=home)
        return pinned, current

    @contextmanager
    def _directory(self, *, inventory: _InventoryCheck | None = None) -> Iterator[int]:
        with self._trusted_directory() as (home, home_info):
            try:
                os.mkdir("host-cleanup", 0o700, dir_fd=home)
                os.fsync(home)
            except FileExistsError:
                pass
            except OSError as exc:
                raise DirectoryFailure(DiscoveryReason.DIRECTORY_UNAVAILABLE) from exc
            with self._trusted_directory(home) as (directory, info):
                yield directory
                self._revalidate(home, home_info)
                pinned, named = self._revalidate(directory, info, home)
                if inventory is not None:
                    inventory.stable = inventory.before == _signature(pinned) == _signature(named)

    def _inventory_record(self, record_id: str) -> tuple[HostCleanupRecord, bool]:
        """Validate the listed name even if ordinary read would prefer its pending peer."""
        name = self._name(record_id)
        with self._lock, self._directory() as directory:
            data, signature = self._read_at(directory, name)
            record = self._owned(data, record_id)
            if signature[5] == 2:
                # _read_at proved this is the authentic interrupted link pair.
                raise HostCleanupPending(record, signature)
            try:
                os.stat("." + name + ".pending", dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return record, False
            # A distinct predecessor is evidence only. Its successor gets
            # its own slot and must still pass normal pending reconciliation.
            return record, True

    def _pending_at(self, directory: int, record_id: str) -> HostCleanupPending:
        data, signature = self._read_at(directory, "." + self._name(record_id) + ".pending")
        return HostCleanupPending(self._owned(data, record_id), signature)

    def _read_at(self, directory: int, name: str) -> tuple[bytes, tuple[int, ...]]:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=directory)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise HostCleanupError("unsafe cleanup record") from exc
            raise
        try:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                    or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink not in (1, 2)
                    or before.st_size > MAX_RECORD_BYTES):
                raise HostCleanupError("unsafe cleanup record")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(MAX_RECORD_BYTES + 1)
            signature = _signature(before)
            if before.st_nlink == 2:
                match = re.fullmatch(r"\.?([0-9a-f]{32})\.json(?:\.pending)?", name)
                if match is None:
                    raise HostCleanupError("foreign cleanup alias")
                record_id = match[1]
                committed = self._name(record_id)
                pending = "." + committed + ".pending"
                if name not in (committed, pending):
                    raise HostCleanupError("foreign cleanup alias")
                peer = pending if name == committed else committed
                try:
                    peer_info = os.stat(peer, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError as exc:
                    raise HostCleanupError("missing cleanup alias") from exc
                if _signature(peer_info) != signature:
                    raise HostCleanupError("foreign cleanup alias")
                record = self._owned(data, record_id)
                if record.generation != 1 or record.phase not in ("preparing", "armed"):
                    raise HostCleanupError("invalid linked cleanup publication")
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
            raise ForeignRecord("foreign cleanup record")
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
                    raise self._pending_at(directory, record_id)
                return self._owned(self._read_at(directory, name)[0], record_id)
        except OSError as exc:
            raise UnreadableRecord("cleanup read unavailable") from exc

    def publish(self, record: HostCleanupRecord, *, expected: HostCleanupRecord | None = None) -> None:
        # Validate even model_copy/model_construct inputs before writing bytes.
        data = record.to_bytes()
        self._owned(data, record.record_id)
        if expected is None:
            if record.phase not in ("preparing", "armed") or record.generation != 1:
                raise HostCleanupError("initial cleanup record must be preparing or armed")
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
                    self._inventory_generation += 1
                    if self._owned(self._read_at(directory, name)[0], record.record_id) != record:
                        raise HostCleanupError("cleanup readback mismatch")
                finally:
                    os.close(fd)
                    # Never remove a failed pending publication as cleanup.
        except OSError as exc:
            raise HostCleanupError("cleanup publication unavailable") from exc

    @staticmethod
    def _transition(old: HostCleanupRecord, new: HostCleanupRecord) -> None:
        allowed = {"preparing": {"preparing", "armed", "retiring"},
                   "armed": {"bound", "unresolved", "retiring"},
                   "bound": {"unresolved", "retiring"},
                   "unresolved": {"unresolved", "publish_pending"},
                   "publish_pending": {"unresolved", "publish_pending", "retiring"},
                   "retiring": {"retiring"}}
        if (old.record_id != new.record_id or old.owner != new.owner
                or new.generation != old.generation + 1
                or (new.phase not in allowed[old.phase]
                    and not (new.phase == old.phase and not new.remembered_complete))
                or (old.original_observation is not None and old.original_observation != new.original_observation)
                or old.reserved_unit != new.reserved_unit
                or old.prelaunch_closed and not new.prelaunch_closed
                or new.prelaunch_closed != old.prelaunch_closed and old.phase not in ("preparing", "armed")
                or not old.remembered_complete and new.remembered_complete
                or not set(old.remembered_processes).issubset(set(new.remembered_processes))
                or not set(old.causes).issubset(set(new.causes))):
            raise HostCleanupError("invalid cleanup transition")
        if old.task_clean != new.task_clean and (
                old.task_clean is not None or old.phase != "bound" or new.phase != "retiring"
                or new.task_clean.generation != new.generation or new.causes
                or new.original_observation != new.latest_observation):
            raise HostCleanupError("changed original clean finish")
        if old.binding_pending != new.binding_pending and (
                old.phase != "bound" or not new.binding_pending or new.phase not in ("retiring", "unresolved")):
            raise HostCleanupError("changed task binding state")
        for cause in new.causes:
            if isinstance(cause, TaskTeardownFailure) and cause not in old.causes and (
                    old.phase != "bound" or new.phase != "unresolved" or cause.generation != new.generation):
                raise HostCleanupError("late task teardown cause")
        if old.target != new.target:
            if old.target is None:
                if new.target is None or new.target.unit != old.reserved_unit or new.target.invocation_id is not None:
                    raise HostCleanupError("changed cleanup reservation")
                if new.phase == "retiring" and not new.prelaunch_closed:
                    raise HostCleanupError("missing original no-launch closure")
                return
            fields = {"invocation_id", "cgroup_device", "cgroup_inode", "original_processes"}
            if (old.target.invocation_id is not None or new.target.invocation_id is None
                    or old.target.model_dump(exclude=fields) != new.target.model_dump(exclude=fields)):
                raise HostCleanupError("changed cleanup target")
