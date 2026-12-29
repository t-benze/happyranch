"""Closed source records and independent publication witness. Stdlib-only helper sibling."""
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


PROVISION = ('connector.json', 'sidecar.json', 'policy.json', 'daemon.token')
Identity = tuple[int, ...]


@dataclass(frozen=True, repr=False)
class Stage:
    """A binding is a veto even when none of its intended members exist yet."""

    claim: Intent
    tenant_id: str
    issued_at: str
    service: Identity
    state: Identity
    etc: Identity
    destination: Identity
    user_home: Identity
    home: Identity
    token: Identity
    digests: tuple[str, ...]
    identities: tuple[Identity, ...] = ()

    # Only a watch established before any staging effect can issue @2.
    epoch: str = ''
    parent: Identity = ()
    removed: int = 0
    removing: bool = False
    retired: bool = False

    @property
    def phase(self) -> str:
        if self.retired:
            return 'retired'
        if self.removing:
            return 'removing'
        if self.removed:
            return 'withdrawing'
        return 'staged' if self.identities else 'staging'

    def encode(self) -> bytes:
        if (self.claim.phase != 'intent' or not re.fullmatch('[0-9a-f]{32}', self.tenant_id)
                or not re.fullmatch(r'[0-9T:.+-]{25,32}', self.issued_at)
                or len(self.service) != 2 or not all(101 <= n < 1000 for n in self.service)
                or len(self.digests) != len(PROVISION)
                or not all(re.fullmatch('[0-9a-f]{64}', d) for d in self.digests)
                or (self.identities and (not self.destination or len(self.identities) != len(PROVISION)))):
            raise Conflict()
        for values, size in ((self.service, 2), (self.state, 2), (self.etc, 2),
                             (self.destination, 2 if self.destination else 0), (self.user_home, 2), (self.home, 2),
                             (self.token, 6), *((v, 6) for v in self.identities)):
            if len(values) != size or any(type(n) is not int or not 0 <= n < 2**64 for n in values):
                raise Conflict()
        extra = {}
        if self.epoch:
            if (not re.fullmatch('[0-9a-f]{32}', self.epoch) or len(self.parent) != 2
                    or any(type(n) is not int or not 0 <= n < 2**64 for n in self.parent)
                    or type(self.removed) is not int or not 0 <= self.removed <= len(PROVISION)
                    or type(self.removing) is not bool or type(self.retired) is not bool
                    or ((self.removing or self.removed) and not self.identities)
                    or (self.removing and self.removed == len(PROVISION))
                    or (self.retired and self.removed != len(PROVISION))):
                raise Conflict()
            extra = dict(epoch=self.epoch, parent=self.parent, removed=self.removed,
                         removing=self.removing, retired=self.retired)
        elif self.parent or self.removed or self.removing or self.retired:
            raise Conflict()
        members = {name: dict(digest=self.digests[i], identity=self.identities[i] if self.identities else None)
                   for i, name in enumerate(PROVISION)}
        return json.dumps(dict(format='source-stage@2' if extra else 'source-stage@1', **extra,
                               phase=self.phase, claim=json.loads(self.claim.encode()),
                               tenant_id=self.tenant_id, issued_at=self.issued_at, service=self.service,
                               state=self.state, etc=self.etc, destination=self.destination,
                               user_home=self.user_home, home=self.home,
                               token=self.token, members=members), sort_keys=True, separators=(',', ':')).encode()

    @classmethod
    def parse(cls, data: bytes) -> Stage:
        try:
            obj = json.loads(data)
            claim = Intent.parse(json.dumps(obj['claim'], sort_keys=True, separators=(',', ':')).encode())
            items = [obj['members'][name] for name in PROVISION]
            progress = ()
            if obj['format'] == 'source-stage@2':
                progress = (obj['epoch'], tuple(obj['parent']), obj['removed'], obj['removing'], obj['retired'])
            result = cls(claim, obj['tenant_id'], obj['issued_at'],
                         *(tuple(obj[k]) for k in ('service', 'state', 'etc', 'destination', 'user_home', 'home', 'token')),
                         tuple(item['digest'] for item in items),
                         tuple(tuple(item['identity']) for item in items) if obj['phase'] != 'staging' else (),
                         *progress)
            if result.encode() == data:
                return result
        except (ValueError, AttributeError, TypeError, KeyError, RecursionError, OverflowError):
            pass
        raise Conflict()

    def anchor(self) -> bytes:
        return hashlib.sha256(self.encode()).hexdigest().encode()


def _read(directory, owner, name):
    limit = 4096 if name == NAME else 1024
    try:
        before = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit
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
        data = os.read(fd, limit + 1)
        for info in (os.fstat(fd), os.stat(name, dir_fd=directory, follow_symlinks=False)):
            if (info[:7] != before[:7] or info.st_ctime_ns != before.st_ctime_ns
                    or info.st_mtime_ns != before.st_mtime_ns or len(data) != before.st_size):
                raise Conflict()
        return data
    finally:
        os.close(fd)


def current(directory, owner) -> Intent | Stage | None:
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
        try:
            record = Intent.parse(data)
        except Conflict:
            record = Stage.parse(data)
        if record.anchor() != anchor:
            raise Conflict()
        if isinstance(record, Stage) and record.epoch:
            state = os.fstat(directory)
            parent = os.stat('..', dir_fd=directory, follow_symlinks=False)
            if (record.state != (state.st_dev, state.st_ino)
                    or record.parent != (parent.st_dev, parent.st_ino)):
                raise Conflict()
        return record
    except OSError:
        raise Conflict() from None


def release_epoch(directory, owner):
    record = current(directory, owner)
    if record is None:
        return 0
    if isinstance(record, Stage) and record.retired:
        # A publisher can die after the terminal witness rename. Never use
        # that generation until the completed publication is durable.
        try:
            os.fsync(directory)
        except OSError:
            raise Conflict() from None
        if current(directory, owner) != record:
            raise Conflict()
        return record.claim.generation
    if record.phase != 'abandoned':
        raise Conflict()
    return record.generation
