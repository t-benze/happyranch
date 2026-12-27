"""Closed source intent and independent publication witness. Stdlib-only helper sibling."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Callable, Iterator

STATE = 'var/lib/happyranch-remote-access'
NAME = 'source-home.json'
ANCHOR = 'source-home.anchor'
MEMBERS = (NAME, ANCHOR)


# Several stores participate in one synchronous activation. Propagate only
# the veto to nested writers, never authority to borrow another owner's lock.
_release_checks = threading.local()


@contextmanager
def _admitted_operation(request: dict) -> Iterator[None]:
    """Carry a veto, never a lock, across the fixed lifecycle child boundary."""
    if request['step'] in ('capture', 'status', 'address', 'firewall'):
        yield
        return
    value = json.loads(request['expected'])
    if (type(value) is not list or len(value) != 4
            or any(type(n) is not int or not 0 <= n < 2**64 for n in value[:3])
            or not value[1] or (value[3] is not None if request['step'] == 'settlement'
                                else type(value[3]) is not str)
            or hasattr(_release_checks, 'admitted')):
        raise Conflict()
    request['expected'] = value[3]
    _release_checks.admitted = tuple(value[:3])
    try:
        yield
    finally:
        del _release_checks.admitted


def _check_admission(identity: os.stat_result, epoch: int) -> None:
    expected = getattr(_release_checks, 'admitted', None)
    if expected is not None and expected != (identity.st_dev, identity.st_ino, epoch):
        raise Conflict()


def _check_release() -> None:
    for _, check in getattr(_release_checks, 'active', ()):
        check()


def _require_release(directory: int) -> None:
    if not any(fd == directory for fd, _ in getattr(_release_checks, 'active', ())):
        raise Conflict()
    _check_release()


@contextmanager
def _guard_release(directory: int | None, check: Callable[[], None]) -> Iterator[None]:
    previous = getattr(_release_checks, 'active', ())
    _release_checks.active = (*previous, (directory, check))
    try:
        _check_release()
        yield
        _check_release()
    finally:
        _release_checks.active = previous


class Conflict(ValueError):
    def __init__(self):
        super().__init__('source ownership uncertain')


@dataclass(frozen=True, repr=False)
class Intent:
    uid: int
    boot: str
    pid: int
    start: int
    listener: int
    launch: str
    generation: int
    operation: str
    home_id: str
    control_plane_id: str
    connector_id: str
    phase: str = 'intent'

    def encode(self) -> bytes:
        if (any(type(n) is not int or not 0 < n < 2**63 for n in
                (self.uid, self.pid, self.start, self.listener, self.generation))
                or not 1000 <= self.uid < 2**32 - 1 or self.pid >= 2**31
                or self.phase not in ('intent', 'abandoned')
                or any(type(s) is not str or not re.fullmatch('[0-9a-f]{32}', s) for s in
                       (self.boot, self.launch, self.operation, self.home_id,
                        self.control_plane_id, self.connector_id))):
            raise Conflict()
        return json.dumps(dict(format='source-home@1', **asdict(self)),
                          sort_keys=True, separators=(',', ':')).encode()

    @classmethod
    def parse(cls, data: bytes) -> Intent:
        try:
            fields = json.loads(data)
            fields.pop('format')
            result = cls(**fields)
            if result.encode() == data:
                return result
        except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
            pass
        raise Conflict()

    def anchor(self) -> bytes:
        return hashlib.sha256(self.encode()).hexdigest().encode()


def _read(directory, owner, name):
    try:
        before = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 1024
            or stat.S_IMODE(before.st_mode) != 0o600 or (before.st_uid, before.st_gid) != owner):
        raise Conflict()
    pin = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    try:
        pinned = os.fstat(pin)
        if pinned[:7] != before[:7] or pinned.st_ctime_ns != before.st_ctime_ns:
            raise Conflict()
        fd = os.open(f'/proc/self/fd/{pin}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    finally:
        os.close(pin)
    try:
        opened = os.fstat(fd)
        if opened[:7] != before[:7] or opened.st_ctime_ns != before.st_ctime_ns:
            raise Conflict()
        data = os.read(fd, 1025)
        for info in (os.fstat(fd), os.stat(name, dir_fd=directory, follow_symlinks=False)):
            if (info[:7] != before[:7] or info.st_ctime_ns != before.st_ctime_ns
                    or info.st_mtime_ns != before.st_mtime_ns or len(data) != before.st_size):
                raise Conflict()
        return data
    finally:
        os.close(fd)


def current(directory, owner) -> Intent | None:
    try:
        for name in MEMBERS:
            try:
                os.stat('.' + name + '.pending', dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise Conflict()
        data = _read(directory, owner, NAME)
        anchor = _read(directory, owner, ANCHOR)
        if data is None and anchor is None:
            return None
        record = Intent.parse(data)
        if record.anchor() != anchor:
            raise Conflict()
        return record
    except OSError:
        raise Conflict() from None


def release_epoch(directory, owner):
    record = current(directory, owner)
    if record is None:
        return 0
    if record.phase != 'abandoned':
        raise Conflict()
    return record.generation
