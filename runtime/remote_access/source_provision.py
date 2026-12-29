"""Inert Linux source provisioning. The trusted verifier owns live proof and consent."""
from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import uuid
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import source_files as files, source_inventory as inventory, source_record as record
from .installer import InstallerError, ManagedInstaller
from .source_record import ANCHOR, NAME, PROVISION, STATE, Conflict, Identity, Intent, Stage


class _Residue(Conflict):
    def __init__(self, member: str) -> None:
        super().__init__()
        self.args = (f'source staging fenced at {member}',)


def _require(condition: bool) -> None:
    if not condition:
        raise Conflict()


def _identity(fd: int) -> Identity:
    return files.identity(os.fstat(fd))


def _named(parent: int, name: str) -> Identity:
    return files.signature(os.stat(name, dir_fd=parent, follow_symlinks=False))


def _checked(parent: int, name: str, identity: Identity, owner: Identity, mode: int, data: bytes) -> None:
    """Never open a substituted member for data, including during restart observation."""
    pin = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        info = os.fstat(pin)
        _require(files.signature(info) == identity and info.st_mode == stat.S_IFREG | mode
                 and info.st_nlink == 1 and (info.st_uid, info.st_gid) == owner
                 and info.st_size == len(data) and files._mount(pin) == files._mount(parent))
        with open(f'/proc/self/fd/{pin}', 'rb', buffering=0) as stream:
            _require(stream.read(len(data) + 1) == data)
        _require(files.signature(os.fstat(pin)) == _named(parent, name) == identity)
    finally:
        os.close(pin)


class _Writer:
    """One synchronous operation under both flocks. No restart of a writer."""

    def __init__(self, io: ManagedInstaller, held: int, claim: Intent,
                 verify: Callable[[], Intent], stack: ExitStack) -> None:
        self.io, self.state, self.claim, self.verify = io, held, claim, verify
        self.stack = stack
        self.pid = os.getpid()
        self.at = 'claim or witness'
        state, self.check_state = stack.enter_context(io._publication_parent(STATE))
        _require(_identity(state) == _identity(held))
        io._check_directory(state, STATE, (0o700, io.root_owner))
        self.etc, self.check_etc = stack.enter_context(io._publication_parent('etc'))
        self.dest: int | None = None
        self.pair = {key: _named(held, key) for key in record.MEMBERS}
        self.members: dict[str, Identity] = {}
        self.token_fd: int | None = None
        if 'happyranch' in inventory._names(self.etc):
            self._destination()

    def _destination(self) -> None:
        self.dest, self.check_dest = self.stack.enter_context(self.io._publication_parent('etc/happyranch'))
        self.check_etc()

    def _create_destination(self) -> None:
        self.at = 'configuration directory'
        self._check()
        fd = self.io._open_new_stage(self.etc, 'happyranch', self.stack)
        self.io._check_directory(fd, 'etc/happyranch', (0o700, self.io.root_owner))
        self._check(created=fd)
        os.fchmod(fd, 0o755)
        os.fsync(fd)
        os.fsync(self.etc)
        self._destination()
        _require(_identity(self.dest) == _identity(fd))

    def _survey(self, expected: Intent | Stage) -> Identity:
        try:
            package, accounts = inventory._survey(self.io.root / inventory.PREFIX, self.state, expected,
                                                  frozenset(self.members))
        except (LookupError, AttributeError, TypeError, ValueError, OverflowError, RecursionError,
                subprocess.SubprocessError):
            # A malformed manifest or incomplete native reply cannot establish ownership.
            raise _Residue('source inventory') from None
        _require(package == 'matching' and 'happyranch' in accounts)
        return accounts['happyranch']

    def _live(self) -> None:
        _require(self.pid == os.getpid() and os.geteuid() == 0)
        observed = self.verify()
        _require(type(observed) is Intent and observed.encode() == self.claim.encode())

    def _pin_source(self, expected: Stage | None) -> None:
        # Pin before the first slow survey, but open for data only after it
        # succeeds. A replacement cannot become the baseline on readback.
        uid = self.claim.uid
        self.path = Path(files.passwd_entry(uid).pw_dir) / '.happyranch'
        user_home = self.stack.enter_context(files.directory(self.path.parent, uid))
        self.user_home = _identity(user_home)
        parent = self.stack.enter_context(files.directory(self.path, uid, private=True))
        _require(not os.fstat(parent).st_mode & 0o077)
        self.home = _identity(parent)
        _require(_named(user_home, self.path.name)[:2] == self.home)
        self.token, _ = files.inspect_file(parent, 'daemon.token', uid)
        if expected is not None:
            _require((self.user_home, self.home, self.token) == (expected.user_home, expected.home, expected.token))
        self.pin = os.open('daemon.token', os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
        self.stack.callback(os.close, self.pin)
        _require(files.signature(os.fstat(self.pin)) == self.token and files._mount(self.pin) == files._mount(parent))

    def _account(self) -> None:
        _require(Path(files.passwd_entry(self.claim.uid).pw_dir) / '.happyranch' == self.path)

    def _token(self) -> None:
        uid = self.claim.uid
        with files.directory(self.path.parent, uid) as user_home, files.directory(self.path, uid, private=True) as parent:
            _require(_identity(user_home) == self.user_home and _named(user_home, self.path.name)[:2] == self.home)
            _require(self.home == _identity(parent) and not os.fstat(parent).st_mode & 0o077)
            signature, _ = files.inspect_file(parent, 'daemon.token', uid)
            _require(self.token == signature == files.signature(os.fstat(self.pin)))
            if self.token_fd is None:
                self.token_fd = os.open(f'/proc/self/fd/{self.pin}', os.O_RDONLY | os.O_NONBLOCK)
                self.stack.callback(os.close, self.token_fd)
                self.secret = os.pread(self.token_fd, 4097, 0)
                _require(len(self.secret) == signature[3] and bool(self.secret.decode().strip()))
            _require(os.pread(self.token_fd, 4097, 0) == self.secret
                     and files.signature(os.fstat(self.token_fd)) == signature
                     and _named(parent, 'daemon.token') == signature)

    def _custody(self, name: str) -> tuple[Identity, int]:
        if name in record.MEMBERS:
            return self.io.root_owner, 0o600
        if name == 'daemon.token':
            return self.service, 0o600
        return (self.io.root_owner[0], self.service[1]), 0o640

    def _paths(self, parent: int | None, pending: str, created: int | None) -> None:
        self.check_state()
        self.check_etc()
        names = set(record.MEMBERS)
        if parent == self.state:
            names.add(pending)
        inventory._state_members(self.state, names)
        for name, identity in self.pair.items():
            _require(_named(self.state, name) == identity)
        if created is not None:
            _require(_named(self.etc, 'happyranch')[:2] == _identity(created) and not os.listdir(created))
        elif self.dest is None:
            _require('happyranch' not in inventory._names(self.etc))
        else:
            self.check_dest()
            names = set(self.members)
            if parent == self.dest:
                names.add(pending)
            _require(inventory._names(self.dest) == names)
            for name, identity in self.members.items():
                try:
                    _require(_named(self.dest, name) == identity)
                except (Conflict, OSError):
                    raise _Residue(name) from None

    def _check(self, parent: int | None = None, pending: str = '', *,
               created: int | None = None, final: bool = False) -> None:
        self._live()
        self._paths(parent, pending, created)
        self._account()
        self._token()
        self._account()
        if final:
            # The full survey admitted a matching package. Neither flock
            # prevents a native start from queuing during sync or NSS.
            try:
                inventory._services('matching')
            except LookupError:
                raise _Residue('source inventory') from None
        # Finish native queries before asking for live proof. Recheck local
        # custody across the verifier without another blocking NSS lookup.
        self._live()
        if final:
            self.io._validate_configs(self.configs, staged=True)
        self._token()
        self._paths(parent, pending, created)

    def _publish(self, parent: int, name: str, data: bytes) -> None:
        """CAS the witnessed pair, no-replace the four files. Retain every uncertain entry."""
        self.at = name
        owner, mode = self._custody(name)
        pending = f'.{name}.pending'
        _require(0 < len(data) <= 65536)
        self._check()
        fd = os.open(pending, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            self._check(parent, pending)
            created = os.fstat(fd)
            _require(created.st_nlink == 1 and created.st_size == 0
                     and _named(parent, pending) == files.signature(created))
            _require(os.write(fd, data) == len(data))
            if parent != self.state:
                _require(inventory._accounts().get('happyranch') == self.service)
            self._check(parent, pending)
            _require(os.fstat(fd).st_nlink == 1 and _named(parent, pending) == files.signature(os.fstat(fd)))
            os.fchown(fd, *owner)
            os.fchmod(fd, mode)
            os.fsync(fd)
            signature = files.signature(os.fstat(fd))
            _checked(parent, pending, signature, owner, mode, data)
            if parent == self.state:
                # During the second CAS the new record is paired with the
                # previous witness. Check both bytes, then recheck the pins.
                for key, expected in self.expected.items():
                    _require(record._read(parent, self.io.root_owner, key) == expected)
            else:
                _require(inventory._accounts().get('happyranch') == self.service)
            self._check(parent, pending, final=True)
            _require(_named(parent, pending) == signature)
            self.io._rename_provision_entry(parent, pending, name, updating=parent == self.state)
            os.fsync(parent)
            final = files.signature(os.fstat(fd))
            _checked(parent, name, final, owner, mode, data)
            if parent == self.state:
                self.pair[name] = final
                self.expected[name] = data
            else:
                self.members[name] = final
            self._check()
        finally:
            os.close(fd)

    def _bind(self, binding: Stage) -> None:
        self._publish(self.state, NAME, binding.encode())
        self._publish(self.state, ANCHOR, binding.anchor())
        _require(record.current(self.state, self.io.root_owner) == binding)
        self._check()

    def _readback(self, binding: Stage) -> None:
        self.at = 'staged inventory'
        _require(self.dest is not None and self._survey(binding) == self.service)
        for name in PROVISION:
            self.at = name
            self._check()
            owner, mode = self._custody(name)
            _checked(self.dest, name, self.members[name], owner, mode, self.data[name])
        self.at = 'final proof and witness'
        _require(record.current(self.state, self.io.root_owner) == binding)
        self._check(final=True)

    def run(self, observe: bool) -> Stage:
        current = record.current(self.state, self.io.root_owner)
        if observe:
            self.at = 'incomplete or foreign binding'
            _require(isinstance(current, Stage) and current.phase == 'staged' and current.claim == self.claim)
            self.members = dict(zip(PROVISION, current.identities, strict=True))
            tenant, issued = current.tenant_id, current.issued_at
        else:
            _require(current == self.claim)
            tenant, issued = uuid.uuid4().hex, datetime.now(timezone.utc).isoformat()
        self.expected = {NAME: current.encode(), ANCHOR: current.anchor()}
        self.at = 'live claim and custody'
        self._live()
        self._pin_source(current if observe else None)
        self.service = self._survey(current)
        self._check()
        self.configs = self.io._identity_configs(tenant, self.claim.home_id, self.claim.connector_id,
                                                 self.claim.control_plane_id, issued)
        self.io._validate_configs(self.configs, staged=True)
        self.data = {**self.configs, 'daemon.token': self.secret}
        binding = Stage(self.claim, tenant, issued, self.service, _identity(self.state), _identity(self.etc),
                        _identity(self.dest) if self.dest is not None else (), self.user_home, self.home, self.token,
                        tuple(hashlib.sha256(self.data[name]).hexdigest() for name in PROVISION),
                        tuple(self.members.values()))
        if observe:
            _require(current == binding)
            # A former writer may have died after the last rename but before
            # the directory sync. Make the observed pair durable before return.
            os.fsync(self.state)
        else:
            self._bind(binding)
            if self.dest is None:
                self._create_destination()
            for name in PROVISION:
                _require(self._survey(binding) == self.service)
                self._publish(self.dest, name, self.data[name])
            self._readback(binding)
            binding = replace(binding, destination=_identity(self.dest), identities=tuple(self.members.values()))
            self._bind(binding)
        self._readback(binding)
        return binding


def _provision(io: ManagedInstaller, held: int, claim: Intent, verify: Callable[[], Intent],
               *, observe: bool) -> Stage:
    _require(os.geteuid() == 0 and type(claim) is Intent and claim.phase == 'intent'
             and io.root == inventory._ROOT and io.root_owner == inventory._OWNER)
    claim.encode()
    writer = None
    try:
        with ExitStack() as stack:
            writer = _Writer(io, held, claim, verify, stack)
            return writer.run(observe)
    except _Residue:
        raise
    except (OSError, ValueError, subprocess.SubprocessError, InstallerError, inventory._Stop):
        raise _Residue(writer.at if writer else 'claim or directory') from None
