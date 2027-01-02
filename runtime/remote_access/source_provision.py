"""Inert Linux source provisioning. The trusted verifier owns live proof and consent."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import uuid
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Protocol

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


class _Partial(Conflict):
    def __init__(self, member: str) -> None:
        super().__init__()
        self.args = (f'partial_cleanup: {member}',)


@dataclass(frozen=True, repr=False)
class _Watch:
    """Independent installed observations, never fields of a caller request.

    epoch covers continuous custody since before provisioning. Historical
    collections accumulate for that entire epoch, even after native exit.
    Unavailable samples must raise. No default means "nothing happened".
    """

    claim: Intent
    epoch: str
    checkpoint: str
    mode: str
    inhibited: tuple[str, ...]
    writers: tuple
    starts: tuple
    authority: tuple
    trust: tuple
    sidecar: tuple
    persistent: tuple
    gaps: tuple
    jobs: tuple
    restarts: tuple
    processes: tuple
    cgroups: tuple
    holders: tuple
    sockets: tuple
    transports: tuple


class _Guard(Protocol):
    def observe(self) -> _Watch:
        """Fresh under the held exclusion. Loss or discontinuity is terminal."""
        ...

    def effect(self) -> AbstractContextManager[_Watch]:
        """Serialize a fresh grant and one effect against veto and history loss.

        Keep inhibition and authority pinned through exit. Never suppress
        exceptions. Slow preparation and producer reads stay outside this grant.
        """
        ...

    def advance(self, previous: str, current: str) -> None:
        """Durable compare/exchange within the current effect grant."""
        ...


class _Owner(Protocol):
    def hold(self, *, withdraw: bool) -> AbstractContextManager[_Guard]:
        """The installed watcher/cleanup owner, bound independently to one operation.

        Inhibit native starts including sockets before staging. On independently
        authorized setup failure deny forward progress and persist the veto
        before waiting for any writer. Keep it across contention and restart.
        Drain writers before reporting quiescence. Never suppress exceptions.
        """
        ...


def _validate_watch(facts: _Watch, *, withdrawing: bool) -> _Watch:
    _require(type(facts) is _Watch and type(facts.claim) is Intent and facts.claim.phase == 'intent'
             and facts.mode == ('failed-setup' if withdrawing else 'forward')
             and re.fullmatch('[0-9a-f]{32}', facts.epoch)
             and facts.inhibited == (*inventory.INERT, *inventory.MANAGED))
    facts.claim.encode()
    # Count unknown, malformed and stale evidence as occupied.
    for events in (facts.starts, facts.authority, facts.trust, facts.sidecar, facts.persistent,
                   facts.gaps, facts.jobs, facts.restarts, facts.processes, facts.cgroups,
                   facts.holders, facts.sockets, facts.transports):
        _require(type(events) is tuple and not events)
    if withdrawing:
        _require(facts.writers == ())
    else:
        _require(type(facts.writers) is tuple and len(facts.writers) == 1)
    return facts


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
                 verify: Callable[[], Intent] | None, stack: ExitStack, guard: _Guard | None) -> None:
        self.io, self.state, self.claim, self.verify = io, held, claim, verify
        self.guard = guard
        self.epoch = self.checkpoint = ''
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

    def _fingerprint(self, binding: Stage, pending: Identity | None = None) -> str:
        # Bind both inodes as well as the witnessed bytes. Only the final
        # witness is checkpointed *before* its rename, which changes ctime.
        # Check its full signature on either side of the commit separately.
        witness = self.pair[ANCHOR] if pending is None else pending
        if binding.retired:
            witness = (*witness[:4], witness[5])
        pins = self.pair[NAME], witness
        return hashlib.sha256(binding.anchor() + repr(pins).encode()).hexdigest()

    def _advance(self, binding: Stage, pending: Identity | None = None) -> None:
        checkpoint = self._fingerprint(binding, pending)
        self.guard.advance(self.checkpoint, checkpoint)
        self.checkpoint = checkpoint

    def _attach(self, current: Intent | Stage) -> None:
        self.parent = ()
        if self.guard is None:
            _require(self.verify is not None and not (isinstance(current, Stage) and current.epoch))
            return
        base, self.check_base = self.stack.enter_context(self.io._publication_parent('var/lib'))
        self.parent = _identity(base)
        if isinstance(current, Stage):
            _require(current.epoch and current.parent == self.parent)
            self.epoch = current.epoch
            self.checkpoint = self._fingerprint(current)
        else:
            self.epoch = _validate_watch(self.guard.observe(), withdrawing=False).epoch
        self._control()

    def _control(self) -> None:
        if self.guard is not None:
            self._confirm(self.guard.observe())

    def _confirm(self, facts: _Watch) -> None:
        _require(self.pid == os.getpid() and os.geteuid() == 0)
        _validate_watch(facts, withdrawing=self.verify is None)
        _require(facts.claim == self.claim and facts.epoch == self.epoch and facts.checkpoint == self.checkpoint)
        self.check_base()

    @contextmanager
    def _effect(self, parent: int | None = None, pending: str = '', *,
                created: int | None = None) -> Iterator[None]:
        if self.guard is None:  # Historical, unmonitored staging only.
            yield
            return
        # A veto can land even during the last pread. Acquire the grant
        # afterwards, then re-resolve pins across any wait for the grant.
        with self.guard.effect() as facts:
            self._confirm(facts)
            self._token(pin_only=True)
            self._paths(parent, pending, created)
            if self.verify is not None:
                # The policy can expire while waiting for the forward grant.
                self._validate_configs()
            yield

    def _destination(self) -> None:
        self.dest, self.check_dest = self.stack.enter_context(self.io._publication_parent('etc/happyranch'))
        self.check_etc()

    def _create_destination(self) -> None:
        self.at = 'configuration directory'
        self._check()
        with self._effect():
            fd = self.io._open_new_stage(self.etc, 'happyranch', self.stack)
        self.io._check_directory(fd, 'etc/happyranch', (0o700, self.io.root_owner))
        self._check(created=fd)
        with self._effect(created=fd):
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
        if self.verify is not None:
            observed = self.verify()
            _require(type(observed) is Intent and observed.encode() == self.claim.encode())
        self._control()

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

    def _token(self, *, pin_only: bool = False) -> None:
        uid = self.claim.uid
        with files.directory(self.path.parent, uid) as user_home, files.directory(self.path, uid, private=True) as parent:
            _require(_identity(user_home) == self.user_home and _named(user_home, self.path.name)[:2] == self.home)
            _require(self.home == _identity(parent) and not os.fstat(parent).st_mode & 0o077)
            signature, _ = files.inspect_file(parent, 'daemon.token', uid)
            _require(self.token == signature == files.signature(os.fstat(self.pin)))
            if pin_only:
                _require(self.token_fd is not None and files.signature(os.fstat(self.token_fd)) == signature)
                return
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
        self._token()
        if self.guard is not None:
            self._control()
            self._token(pin_only=True)
        self._paths(parent, pending, created)
        if final:
            self._validate_configs()

    def _publish(self, parent: int, name: str, data: bytes, *, terminal: Stage | None = None) -> None:
        """CAS the witnessed pair, no-replace the four files. Retain every uncertain entry."""
        self.at = name
        owner, mode = self._custody(name)
        pending = f'.{name}.pending'
        _require(0 < len(data) <= 65536)
        self._check()
        fd = None
        try:
            with self._effect():
                fd = os.open(pending, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            self._check(parent, pending)
            with self._effect(parent, pending):
                created = os.fstat(fd)
                _require(created.st_nlink == 1 and created.st_size == 0
                         and _named(parent, pending) == files.signature(created))
                _require(os.write(fd, data) == len(data))
            if parent != self.state:
                _require(inventory._accounts().get('happyranch') == self.service)
            self._check(parent, pending)
            with self._effect(parent, pending):
                _require(os.fstat(fd).st_nlink == 1 and _named(parent, pending) == files.signature(os.fstat(fd)))
                os.fchown(fd, *owner)
            with self._effect(parent, pending):
                _require(_named(parent, pending) == files.signature(os.fstat(fd)))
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
            if terminal is not None:
                # The terminal witness rename releases exclusion. Complete
                # the protected CAS while the torn pair and pending name
                # still veto both writers, then renew every delayed check.
                self._check(parent, pending, final=True)
                with self._effect(parent, pending):
                    _require(_named(parent, pending) == signature == files.signature(os.fstat(fd)))
                    self._advance(terminal, signature)
            self._check(parent, pending, final=True)
            with self._effect(parent, pending):
                _require(_named(parent, pending) == signature == files.signature(os.fstat(fd)))
                self.io._rename_provision_entry(parent, pending, name, updating=parent == self.state)
            os.fsync(parent)
            final = files.signature(os.fstat(fd))
            _require(final[:4] == signature[:4] and final[5] == signature[5])
            _checked(parent, name, final, owner, mode, data)
            if parent == self.state:
                self.pair[name] = final
                self.expected[name] = data
            else:
                self.members[name] = final
            self._check()
        finally:
            if fd is not None:
                os.close(fd)

    def _bind(self, binding: Stage) -> None:
        self._publish(self.state, NAME, binding.encode())
        self._publish(self.state, ANCHOR, binding.anchor(), terminal=binding if binding.retired else None)
        _require(record.current(self.state, self.io.root_owner) == binding)
        self._check()
        if self.guard is not None and not binding.retired:
            with self._effect():
                self._advance(binding)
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

    def _validate_configs(self) -> None:
        # Only withdrawal has no live verifier. Reconstruct and validate
        # the original inert bytes even when their serving window has ended.
        self.io._validate_configs(self.configs, staged=True, require_current=self.verify is not None)

    def _render(self, tenant: str, issued: str) -> None:
        self.configs = self.io._identity_configs(tenant, self.claim.home_id, self.claim.connector_id,
                                                 self.claim.control_plane_id, issued)
        self._validate_configs()
        self.data = {**self.configs, 'daemon.token': self.secret}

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
        self._attach(current)
        self.expected = {NAME: current.encode(), ANCHOR: current.anchor()}
        self.at = 'live claim and custody'
        self._live()
        self._pin_source(current if observe else None)
        self.service = self._survey(current)
        self._check()
        self._render(tenant, issued)
        binding = Stage(self.claim, tenant, issued, self.service, _identity(self.state), _identity(self.etc),
                        _identity(self.dest) if self.dest is not None else (), self.user_home, self.home, self.token,
                        tuple(hashlib.sha256(self.data[name]).hexdigest() for name in PROVISION),
                        tuple(self.members.values()), self.epoch, self.parent)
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

    def _remaining(self, binding: Stage) -> None:
        """Check every surviving member before selecting even one for deletion."""
        self.at = 'inventory'
        _require(self._survey(binding) == self.service)
        for name, identity in self.members.items():
            self.at = name
            owner, mode = self._custody(name)
            _checked(self.dest, name, identity, owner, mode, self.data[name])
        self.at = 'record and witness'
        _require(record.current(self.state, self.io.root_owner) == binding)
        self._check(final=True)

    def _remove(self, name: str) -> None:
        self.at = name
        pin = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=self.dest)
        try:
            self._check(final=True)
            info = os.fstat(pin)
            owner, mode = self._custody(name)
            _require(info.st_nlink == 1 and info.st_mode == stat.S_IFREG | mode
                     and (info.st_uid, info.st_gid) == owner and files._mount(pin) == files._mount(self.dest)
                     and files.signature(info) == self.members[name] == _named(self.dest, name))
            # The independent read can block. Revalidate the literal
            # directory, pair and all names after it, including this pin.
            self._control()
            self._token()
            with self._effect():
                _require(files.signature(os.fstat(pin)) == self.members[name] == _named(self.dest, name))
                os.unlink(name, dir_fd=self.dest)
            _require(os.fstat(pin).st_nlink == 0)
            del self.members[name]
            self._paths(None, '', None)
            os.fsync(self.dest)
            self._check(final=True)
        finally:
            os.close(pin)

    def retire(self) -> None:
        current = record.current(self.state, self.io.root_owner)
        _require(isinstance(current, Stage) and current.claim == self.claim and current.identities
                 and self.dest is not None and current.destination == _identity(self.dest)
                 and current.etc == _identity(self.etc) and current.state == _identity(self.state))
        self._attach(current)
        self.expected = {NAME: current.encode(), ANCHOR: current.anchor()}
        remaining = len(PROVISION) - current.removed
        self.members = dict(zip(PROVISION[:remaining], current.identities[:remaining], strict=True))
        self.at = 'source custody'
        self._pin_source(current)
        self.at = 'staged inventory'
        self.service = current.service
        _require(self._survey(current) == self.service)
        self._check()
        self._render(current.tenant_id, current.issued_at)
        _require(current.digests == tuple(hashlib.sha256(self.data[n]).hexdigest() for n in PROVISION))
        self._remaining(current)
        if current.retired:
            # The last writer may have lost the reply just after rename.
            os.fsync(self.state)
            self._remaining(current)
            return
        while self.members:
            if not current.removing:
                current = replace(current, removing=True)
                self._bind(current)
            self._remaining(current)
            self._remove(next(reversed(self.members)))
            current = replace(current, removing=False, removed=current.removed + 1)
            self._bind(current)
            self._remaining(current)
        # The count-four witness still excludes both writers. Only publish
        # retirement after fresh durable absence, under the same guard.
        os.fsync(self.dest)
        os.fsync(self.state)
        self._remaining(current)
        self._bind(replace(current, retired=True))


def _withdraw(io: ManagedInstaller, held: int, guard: _Guard) -> None:
    writer = None
    try:
        _require(os.geteuid() == 0 and io.root == inventory._ROOT and io.root_owner == inventory._OWNER)
        watch = _validate_watch(guard.observe(), withdrawing=True)
        with ExitStack() as stack:
            writer = _Writer(io, held, watch.claim, None, stack, guard)
            writer.retire()
    except (OSError, ValueError, TypeError, LookupError, subprocess.SubprocessError, InstallerError, inventory._Stop):
        raise _Partial(writer.at if writer else 'control or ownership') from None


def _provision(io: ManagedInstaller, held: int, claim: Intent, verify: Callable[[], Intent],
               *, observe: bool, guard: _Guard | None) -> Stage:
    _require(os.geteuid() == 0 and callable(verify) and type(claim) is Intent and claim.phase == 'intent'
             and io.root == inventory._ROOT and io.root_owner == inventory._OWNER)
    claim.encode()
    writer = None
    try:
        with ExitStack() as stack:
            writer = _Writer(io, held, claim, verify, stack, guard)
            return writer.run(observe)
    except _Residue:
        raise
    except (OSError, ValueError, subprocess.SubprocessError, InstallerError, inventory._Stop):
        raise _Residue(writer.at if writer else 'claim or directory') from None
