"""Private B13 ready-to-ready transaction, owned by the fixed root helper.

The activation operation is retained: it owns the consumed node enrollment.
This separate journal owns address publication/undo, never trust or issuer undo.
Only a durable terminal decision permits the root helper to open the fence.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import sys
import socket
import ssl
import stat
import subprocess
import time
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from runtime.remote_access.source_record import _check_release, _require_release
from runtime.remote_access import headscale_service as headscale, home_refresh_fence
from runtime.remote_access.home_activation import ACTIVATION_PATH, HomeActivationReceipt, _signature
from runtime.remote_access.home_activation_txn import (
    TRANSACTION_PATH, Effect, HomeActivationTransaction, HomeActivationTransactionStore,
)
from runtime.remote_access.home_firewall_record import FirewallRecord
from runtime.remote_access.home_headscale import select_lan_dial_ip
from runtime.remote_access.installer import HOME_ISSUER, ManagedInstaller

DIRECTORY = 'var/lib/happyranch-remote-access'
NAME = 'home-refresh-txn.json'
_HOLDER_NAME = 'home-refresh-custody.json'
PATH = '/' + DIRECTORY + '/' + NAME
_PUBLICATION = '/' + DIRECTORY + '/headscale-publication.json'
_SIDECAR = '/etc/happyranch/sidecar.json'
_ISSUER = '/etc/happyranch/invite-issuer.json'
_STAGING = '/' + headscale.HOME_CA
_SERVED = '/' + headscale.CUSTODY[0]
MEMBERS = (ACTIVATION_PATH, TRANSACTION_PATH, _PUBLICATION,
           _SERVED + '/config.yaml', _SERVED + '/derp.yaml', _SIDECAR, _ISSUER,
           _STAGING + '/leaf.key', _STAGING + '/leaf.pem',
           _SERVED + '/server.key', _SERVED + '/server.crt')
_UNITS = ('happyranch-headscale.service', 'happyranch-managed.target', 'happyranch-tsnet-sidecar.service',
          'happyranch-connector.service', 'happyranch-release-verifier.socket',
          'happyranch-release-verifier.service')
_TERMINAL = ('committed', 'rolled_back')

# Private refresh runner only. The existing UFW holder owns this worker's
# process group and inherits the SAME activation-directory flock. It sends no
# result until native descendants have settled, including after backend death.
_NATIVE_WORKER = r'''
import base64, json, os, subprocess, sys, time
request = json.load(sys.stdin)
data = request['input']
process = subprocess.Popen(request['argv'],
    stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
if data is not None:
    process.stdin.write(base64.b64decode(data, validate=True))
    process.stdin.close()
os.set_blocking(process.stdout.fileno(), False)
output = b''
while True:
    try:
        chunk = os.read(process.stdout.fileno(), 4096)
    except BlockingIOError:
        chunk = b''
    output += chunk
    if len(output) > 65536:
        raise RuntimeError('native output')
    if process.poll() is not None:
        while len(output) <= 65536:
            try:
                chunk = os.read(process.stdout.fileno(), 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            output += chunk
        break
    time.sleep(.01)
if len(output) > 65536:
    raise RuntimeError('native output')
code = process.wait()
print(json.dumps(dict(code=code, output=base64.b64encode(output).decode('ascii'))))
'''


def run_native(argv: list[str], *, timeout: float, deadline: float, custody_fd: int,
               input_bytes: bytes | None = None) -> tuple[int, str | bytes]:
    """Retain refresh custody independently of the killable backend process."""
    from runtime.remote_access.home_firewall import _SUPERVISOR
    until = min(deadline, time.monotonic() + timeout)
    if (until <= time.monotonic() or type(custody_fd) is not int
            or (input_bytes is not None and len(input_bytes) > 65536)):
        raise RefreshRefused()
    _check_release()
    process = subprocess.Popen(('/usr/bin/python3', '-I', '-c', _SUPERVISOR,
        _NATIVE_WORKER, str(os.getpid()), '100000',
        str(Path(__file__).with_name('helper_custody.py'))), stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(custody_fd,),
        start_new_session=True,
        env={'LC_ALL': 'C', 'LANG': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}, cwd='/')
    try:
        output, _ = process.communicate(_json(dict(argv=argv, deadline=until,
            input=None if input_bytes is None else _encode(input_bytes))),
            timeout=max(.001, until - time.monotonic()))
    except BaseException:
        # Never kill the holder. It retains custody until its subreaper has
        # positively waited for every descendant, even beyond the effect budget.
        process.terminate()
        process.communicate()
        raise
    if process.returncode != 0 or len(output) > 100000 or time.monotonic() >= until:
        raise RefreshRefused()
    value = json.loads(output)
    if (type(value) is not dict or value.keys() != {'code', 'output'}
            or type(value['code']) is not int or type(value['output']) is not str):
        raise RefreshRefused()
    data = _bytes(value['output'])
    if len(data) > 65536:
        raise RefreshRefused()
    return value['code'], data if input_bytes is not None else data.decode('utf-8', errors='strict')


class RefreshRefused(ValueError):
    def __init__(self) -> None:
        super().__init__('home_refresh_refused')


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _encode(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


def _bytes(data: str) -> bytes:
    return base64.b64decode(data, validate=True)


def _json(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _journal_pending(io: ManagedInstaller, parent: int, *, name: str = NAME,
                     maximum: int = 65536) -> tuple[int, ...] | None:
    """Inspect only the fixed, nonauthoritative journal temp, including empty IO.

    Its final record, never these bytes, owns every effect and recovery choice.
    Keep the ordinary final-file reader strict. A crash can precede the first
    write; this allowance changes neither ownership nor the required 0600 mode.
    """
    name = '.' + name + '.pending'
    try:
        named = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
            or (named.st_uid, named.st_gid) != io.root_owner
            or stat.S_IMODE(named.st_mode) != 0o600 or named.st_size > maximum):
        raise RefreshRefused()
    _check_release()
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
    try:
        before = os.fstat(descriptor)
        if _signature(before) != _signature(named):
            raise RefreshRefused()
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            data = stream.read(maximum + 1)
        if (len(data) != named.st_size or _signature(os.fstat(descriptor)) != _signature(named)
                or _signature(os.stat(name, dir_fd=parent, follow_symlinks=False)) != _signature(named)):
            raise RefreshRefused()
        return _signature(named)
    finally:
        os.close(descriptor)


def read_record(io: ManagedInstaller) -> dict | None:
    """Read only the final protected decision; never interpret pending as commit."""
    with io._publication_parent(DIRECTORY) as (parent, check):
        try:
            data = io._read_file(parent, NAME, owner=io.root_owner, mode=0o600)
        except FileNotFoundError:
            pending = _journal_pending(io, parent)
            # Before the first final intent, no effect has been authorized.
            # Bootstrap only from genuine legacy fence absence; loss of a
            # previously expected decision is not an unstarted invocation.
            try:
                with io._publication_parent() as (_, fence_check):
                    if home_refresh_fence.CeremonyFence(root=io.root, root_owner=io.root_owner).read() is not None:
                        raise RefreshRefused()
                    fence_check()
            except FileNotFoundError:
                # Ordinary first Enable also consults this reader before its
                # configuration parent exists. It has no refresh temp/intent.
                if pending is not None:
                    raise RefreshRefused() from None
            check()
            return None
        record = io._json(data)
        if (record.keys() != {'format', 'operation_id', 'capture', 'uid', 'phase', 'selection',
                             'members', 'units', 'renewal', 'renewal_custody', 'cancelled', 'cancel_attempted', 'issuer', 'firewall'}
                or record['format'] != 'home-refresh-txn@1'
                or type(record['operation_id']) is not str or len(record['operation_id']) != 32
                or any(c not in '0123456789abcdef' for c in record['operation_id'])
                or type(record['uid']) is not int or record['uid'] < 1000
                or record['phase'] not in ('owned', 'renewing', 'publishing', 'verifying',
                                           'rollback', *_TERMINAL)
                or type(record['capture']) is not str or len(record['capture']) > 2048
                or type(record['members']) is not dict or set(record['members']) != set(MEMBERS)
                or type(record['units']) is not dict or set(record['units']) != set(_UNITS)
                or type(record['renewal']) is not bool or type(record['cancelled']) is not bool
                or type(record['cancel_attempted']) is not bool
                or type(record['firewall']) is not dict):
            raise RefreshRefused()
        custody = record['renewal_custody']
        if custody is not None:
            if (not record['renewal'] or type(custody) is not dict
                    or custody.keys() != {'directory', 'ca.pem', 'ca.key', 'started'}
                    or type(custody['started']) is not bool
                    or any(type(custody[key]) is not list or len(custody[key]) != length
                           or any(type(value) is not int or value < 0 for value in custody[key])
                           for key, length in (('directory', 5), ('ca.pem', 9), ('ca.key', 9)))):
                raise RefreshRefused()
        for path, member in record['members'].items():
            if (type(member) is not dict or member.keys() != {'owner', 'mode', 'old', 'new', 'signature'}
                    or type(member['owner']) is not list or len(member['owner']) != 2
                    or any(type(v) is not int or v < 0 for v in member['owner'])
                    or type(member['mode']) is not int or member['mode'] not in (0o600, 0o640)
                    or type(member['signature']) is not list or len(member['signature']) != 9
                    or not 0 < len(_bytes(member['old'])) <= 65536
                    or (member['new'] is not None and not 0 < len(_bytes(member['new'])) <= 65536)):
                raise RefreshRefused()
        previous = HomeActivationReceipt.parse(_bytes(record['members'][ACTIVATION_PATH]['old']))
        if previous.phase != 'ready' or previous.release_uid != record['uid']:
            raise RefreshRefused()
        if any(value not in ('active', 'inactive', 'absent') for value in record['units'].values()):
            raise RefreshRefused()
        check()
        return record


def refuse_unsettled(io: ManagedInstaller) -> None:
    try:
        record = read_record(io)
        _refresh_pending(io)
        if getattr(io, '_home_refresh_custody_fd', None) is None:
            holder = _holder_record(io)
            if not _holder_settled(io, record, holder, legacy=True):
                raise RefreshRefused()
    except FileNotFoundError:
        return  # Legacy clean installation before the protected parent exists.
    if (record is not None and record['phase'] not in _TERMINAL
            and getattr(io, '_active_home_refresh', None) != record['operation_id']):
        raise RefreshRefused()


def _holder_record(io: ManagedInstaller) -> dict | None:
    """Original outer-owner proof, never inferred from a free flock or PID."""
    with io._publication_parent(DIRECTORY) as (parent, check):
        try:
            data = io._read_file(parent, _HOLDER_NAME, owner=io.root_owner, mode=0o600)
        except FileNotFoundError:
            check()
            return None
        value = io._json(data)
        if (len(data) > 4096 or set(value) not in ({'format', 'owner', 'state', 'record'},
                {'format', 'owner', 'state', 'record', 'boot_id'})
                or value['format'] != 'home-refresh-custody@1'
                or type(value['owner']) is not str or len(value['owner']) != 32
                or any(c not in '0123456789abcdef' for c in value['owner'])
                or ('boot_id' in value and (type(value['boot_id']) is not str
                    or _BOOT_ID.fullmatch((value['boot_id'] + '\n').encode('utf-8')) is None))
                or value['state'] not in ('running', 'settled')
                or (value['record'] is not None and (type(value['record']) is not str
                    or len(value['record']) != 64
                    or any(c not in '0123456789abcdef' for c in value['record'])))):
            raise RefreshRefused()
        check()
        return value


_BOOT_ID = re.compile(rb'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\n')


def _boot_id(io: ManagedInstaller) -> str:
    # Fixed kernel path; ManagedInstaller.root also owns the synthetic venue.
    descriptor = os.open(io.root / 'proc/sys/kernel/random/boot_id',
                         os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        value = stream.read(38)
    if _BOOT_ID.fullmatch(value) is None:
        raise RefreshRefused()
    return value[:-1].decode('ascii')


def _holder_settled(io: ManagedInstaller, record: dict | None, holder: dict | None,
                    *, legacy: bool = False) -> bool:
    if holder is None:
        return legacy and record is None
    if holder['state'] == 'settled':
        return holder['record'] == (None if record is None else _hash(_json(record)))
    boot = holder.get('boot_id')
    if type(boot) is not str or _BOOT_ID.fullmatch((boot + '\n').encode('utf-8')) is None:
        return False
    # A different positively read kernel boot proves the entire original
    # process tree gone, even if its journal advanced after running publication.
    # It grants no unit settlement, restore, start or terminal decision.
    try:
        return _boot_id(io) != boot
    except (OSError, ValueError):
        return False


def _refresh_pending(io: ManagedInstaller, *, retire: bool = False) -> None:
    """Validate both fixed temps before retiring either under the held flock.

    The caller must prove original settlement (or own the current holder) before
    retirement. These bytes never select a decision or authorize an effect.
    """
    with io._publication_parent(DIRECTORY) as (parent, check):
        pending = [(name, _journal_pending(io, parent, name=name, maximum=maximum))
                   for name, maximum in ((NAME, 65536), (_HOLDER_NAME, 4096))]
        check()
        if retire:
            for name, signature in pending:
                if signature is not None:
                    leaf = '.' + name + '.pending'
                    check()
                    if _signature(os.stat(leaf, dir_fd=parent, follow_symlinks=False)) != signature:
                        raise RefreshRefused()
                    _check_release()
                    os.unlink(leaf, dir_fd=parent)
            # Repeat durability even after an interrupted unlink acknowledgement.
            os.fsync(parent)
            check()


def _holder_digest(io: ManagedInstaller) -> str | None:
    record = read_record(io)
    return None if record is None else _hash(_json(record))


def _address_recovery_status(io: ManagedInstaller, uid: int) -> str | None:
    """Display retained recovery without entering mutation admission or locking.

    Keep pinned parents and every consulted leaf stable through the observation.
    Pending bytes prove custody only; the final journal and original holder own
    the recovery predicate. No PID/free-lock inference and no retirement here.
    """
    from runtime.remote_access.home_activation import HomeActivationStore
    with ExitStack() as stack:
        checks: list[Callable[[], None]] = []
        def parent(relative: str) -> int:
            descriptor, check = stack.enter_context(io._publication_parent(relative))
            checks.append(check)
            return descriptor

        def leaf(directory: int, name: str, *, owners: tuple, modes: tuple,
                 maximum: int) -> bytes | None:
            try:
                before = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                def absent() -> None:
                    try:
                        os.stat(name, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        return
                    raise RefreshRefused()
                checks.append(absent)
                return None
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or (before.st_uid, before.st_gid) not in owners
                    or stat.S_IMODE(before.st_mode) not in modes or before.st_size > maximum):
                raise RefreshRefused()
            _check_release()
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                                 dir_fd=directory)
            with os.fdopen(descriptor, 'rb') as stream:
                if _signature(os.fstat(stream.fileno())) != _signature(before):
                    raise RefreshRefused()
                data = stream.read(maximum + 1)
                if len(data) != before.st_size or _signature(os.fstat(stream.fileno())) != _signature(before):
                    raise RefreshRefused()
            def unchanged() -> None:
                if _signature(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _signature(before):
                    raise RefreshRefused()
            unchanged()
            checks.append(unchanged)
            return data

        try:
            journal_parent = parent(DIRECTORY)
        except FileNotFoundError:
            # A pristine installation has no refresh records or fence.
            if home_refresh_fence.CeremonyFence(root=io.root, root_owner=io.root_owner).read() is not None:
                raise RefreshRefused()
            return None
        for name, maximum in ((NAME, 65536), (_HOLDER_NAME, 4096)):
            leaf(journal_parent, name, owners=(io.root_owner,), modes=(0o600,), maximum=maximum)
            leaf(journal_parent, '.' + name + '.pending', owners=(io.root_owner,),
                 modes=(0o600,), maximum=maximum)
        record, holder = read_record(io), _holder_record(io)
        _refresh_pending(io)
        if record is not None and record['uid'] != uid:
            raise RefreshRefused()
        if holder is None and record is not None:
            raise RefreshRefused()
        observed_boot = None
        if holder is not None and holder['state'] == 'running':
            if 'boot_id' not in holder:
                raise RefreshRefused()
            observed_boot = _boot_id(io)  # Missing/malformed boot supplies no safe offer.
        settled = _holder_settled(io, record, holder, legacy=True)
        if holder is not None and holder['state'] == 'settled' and not settled:
            raise RefreshRefused()
        answer = None
        if not settled:
            answer = 'refreshing'
        elif record is not None:
            config_parent = parent('etc/happyranch')
            marker = leaf(config_parent, home_refresh_fence.MARKER, owners=(io.root_owner,),
                          modes=(0o644,), maximum=1024)
            pending_marker = leaf(config_parent, '.' + home_refresh_fence.MARKER + '.pending',
                                  owners=(io.root_owner,), modes=(0o644,), maximum=1024)
            if ((marker is not None and marker != home_refresh_fence._REQUIRED)
                    or (pending_marker is not None and not home_refresh_fence._REQUIRED.startswith(pending_marker))):
                raise RefreshRefused()
            admission = pending_admission = None
            try:
                fence_parent = parent(home_refresh_fence.DIRECTORY)
            except FileNotFoundError:
                pass  # First closure may not have created its directory yet.
            else:
                if stat.S_IMODE(os.fstat(fence_parent).st_mode) != 0o755:
                    raise RefreshRefused()
                admission = leaf(fence_parent, home_refresh_fence.RECORD, owners=(io.root_owner,),
                                 modes=(0o644,), maximum=1024)
                pending_admission = leaf(fence_parent, '.' + home_refresh_fence.RECORD + '.pending',
                                         owners=(io.root_owner,), modes=(0o644,), maximum=1024)
                if marker is None and pending_marker is None:
                    raise RefreshRefused()
            for path, item in record['members'].items():
                relative, name = path.lstrip('/').rsplit('/', 1)
                directory = parent(relative)
                data = leaf(directory, '.refresh-' + record['operation_id'] + '-' + name,
                            owners=(io.root_owner, tuple(item['owner'])), modes=(0o600, item['mode']), maximum=65536)
                if data is not None and not any(_bytes(item[key]).startswith(data)
                        for key in ('old', 'new') if item[key] is not None):
                    raise RefreshRefused()
            custody = record['renewal_custody']
            if custody is not None:
                staging = parent(headscale.HOME_CA)
                if (list(_signature(os.fstat(staging))[:5]) != custody['directory']
                        or any(list(_signature(os.stat(name, dir_fd=staging, follow_symlinks=False))) != custody[name]
                               for name in ('ca.pem', 'ca.key'))):
                    raise RefreshRefused()
                names = set()
                with os.scandir(staging) as entries:
                    for entry in entries:
                        names.add(entry.name)
                        if len(names) > 8:
                            raise RefreshRefused()
                allowed = {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'}
                if custody['started']:
                    allowed |= {'.leaf.key.pending', '.leaf.pem.pending'}
                    allowed |= {'.refresh-' + record['operation_id'] + '-' + n for n in ('leaf.key', 'leaf.pem')}
                if not {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'} <= names or not names <= allowed:
                    raise RefreshRefused()
                for name in ('leaf.key', 'leaf.pem'):
                    if leaf(staging, name, owners=(io.root_owner,), modes=(0o600,), maximum=4096) in (None, b''):
                        raise RefreshRefused()
                    leaf(staging, '.' + name + '.pending', owners=(io.root_owner,), modes=(0o600,), maximum=4096)
                def staging_unchanged() -> None:
                    if (list(_signature(os.fstat(staging))[:5]) != custody['directory']
                            or any(list(_signature(os.stat(n, dir_fd=staging, follow_symlinks=False))) != custody[n]
                                   for n in ('ca.pem', 'ca.key'))):
                        raise RefreshRefused()
                    observed = set()
                    with os.scandir(staging) as entries:
                        for entry in entries:
                            observed.add(entry.name)
                            if len(observed) > 8:
                                raise RefreshRefused()
                    if observed != names:
                        raise RefreshRefused()
                checks.append(staging_unchanged)
            leaf(journal_parent, ACTIVATION_PATH.rsplit('/', 1)[1], owners=(io.root_owner,),
                 modes=(0o600,), maximum=65536)
            receipt = HomeActivationStore(root=io.root, root_owner=io.root_owner).current()
            if receipt is not None and receipt.release_uid != uid:
                raise RefreshRefused()
            if record['phase'] not in _TERMINAL:
                if admission is not None:
                    home_refresh_fence._decode(admission)
                answer = 'uncertain'
            elif receipt is not None:
                target = 'new' if record['phase'] == 'committed' else 'old'
                if receipt.to_bytes() == _bytes(record['members'][ACTIVATION_PATH][target]):
                    try:
                        fence = home_refresh_fence._decode(admission) if admission is not None else None
                    except (ValueError, TypeError, UnicodeError):
                        fence = None  # Safe custody, corrupt payload: accepted R1.
                    if (marker is None or pending_marker is not None or pending_admission is not None
                            or fence is None or fence['state'] != 'open'
                            or fence['operation_id'] != record['operation_id']
                            or fence['generation'] != receipt.activation_generation):
                        answer = 'uncertain'
            if HomeActivationStore(root=io.root, root_owner=io.root_owner).current() != receipt:
                raise RefreshRefused()
        if read_record(io) != record or _holder_record(io) != holder:
            raise RefreshRefused()
        if observed_boot is not None and _boot_id(io) != observed_boot:
            raise RefreshRefused()
        for check in checks:
            check()
        return answer


def original_settled(io: ManagedInstaller, uid: int) -> bool:
    """Read-only slot proof; never a terminal outcome or recovery authority."""
    try:
        with HomeActivationTransactionStore(root=io.root, root_owner=io.root_owner).locked():
            record, holder = read_record(io), _holder_record(io)
            if record is not None and record['uid'] != uid:
                return False
            # A free flock, legacy absence or pending bytes prove nothing.
            # Require original settled publication or positive different-boot proof.
            _refresh_pending(io)
            return _holder_settled(io, record, holder)
    except Exception:
        return False


def _write_holder(io: ManagedInstaller, value: dict, *, expected: dict | None) -> None:
    """File+parent-fsynced evidence under the original directory flock."""
    with io._publication_parent(DIRECTORY) as (parent, check):
        if _holder_record(io) != expected:
            raise RefreshRefused()
        pending = '.' + _HOLDER_NAME + '.pending'
        signature = _journal_pending(io, parent, name=_HOLDER_NAME, maximum=4096)
        if signature is not None:
            check()
            if _signature(os.stat(pending, dir_fd=parent, follow_symlinks=False)) != signature:
                raise RefreshRefused()
            _check_release()
            os.unlink(pending, dir_fd=parent)
            os.fsync(parent)
        _check_release()
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=parent)
        try:
            os.fchown(descriptor, *io.root_owner)
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, 'wb', closefd=False) as stream:
                stream.write(_json(value))
                stream.flush()
                os.fsync(descriptor)
            check()
            if _holder_record(io) != expected:
                raise RefreshRefused()
            _check_release()
            os.replace(pending, _HOLDER_NAME, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
            check()
        finally:
            os.close(descriptor)


def _settle_unstarted_holder(io: ManagedInstaller, ownership: dict, previous: dict | None) -> None:
    """Only the still-live pre-fork owner knows no producer was created."""
    settled = dict(ownership, state='settled')
    while True:
        try:
            observed = _holder_record(io)
            if observed not in (previous, ownership, settled):
                raise RefreshRefused()
            _write_holder(io, settled, expected=observed)
            return
        except Exception:
            # This is proof persistence, never new effect authority. Keep the
            # original flock on an unknown/failed durable publication.
            time.sleep(.05)


def hold_refresh(io: ManagedInstaller, deadline: float, dispatch: Callable[[], int]) -> int:
    """Own the fixed child's flock independently of its forked producer.

    Only live-check frames cross before settlement. The producer inherits the
    original stdin for commit acknowledgements; its terminal frame is withheld
    until all descendants are reaped and recorded owned-unit work is settled.
    Cancellation/death of the public helper requests cleanup, not holder death.
    """
    from runtime.remote_access.helper_custody import Custody
    with ExitStack() as setup:
        opened = []
        ownership = None
        try:
            custody = Custody(os.getppid())
            directory = setup.enter_context(HomeActivationTransactionStore(
                root=io.root, root_owner=io.root_owner)._exclusive())
            bind_producer = setup.enter_context(io._pin_release(directory))
            io._home_refresh_outer_fd = io._home_refresh_custody_fd = directory
            reader, writer = os.pipe2(os.O_CLOEXEC)
            opened.extend((reader, writer))
            ready_reader, ready_writer = os.pipe2(os.O_CLOEXEC)
            opened.extend((ready_reader, ready_writer))
            parent = os.getpid()
            # Flush pre-fork buffers; no prior result may be duplicated.
            sys.stdout.flush()
            if custody.cancelled or time.monotonic() >= deadline:
                raise RefreshRefused()
            _require_release(directory)
            original, digest = _holder_record(io), _holder_digest(io)
            if not _holder_settled(io, read_record(io), original, legacy=True):
                raise RefreshRefused()
            _refresh_pending(io, retire=True)
            ownership = dict(format='home-refresh-custody@1', owner=secrets.token_hex(16),
                             state='running', record=digest, boot_id=_boot_id(io))
            _write_holder(io, ownership, expected=original)
        except Exception:
            for fd in opened:
                os.close(fd)
            if ownership is not None:
                _settle_unstarted_holder(io, ownership, original)
            # Positive control flow: no producer was ever created by this call.
            # This clears no prior refresh/fence and settles no other operation.
            print('{"result":"not_started"}', flush=True)
            return 0
        try:
            pid = os.fork()
        except OSError:
            # A failed fork syscall created no child. Other post-fork exceptions
            # must remain unknown; never infer this proof from a missing PID.
            for fd in opened:
                os.close(fd)
            _settle_unstarted_holder(io, ownership, original)
            print('{"result":"not_started"}', flush=True)
            return 0
        if pid == 0:
            code = 1
            try:
                os.close(reader)
                os.close(ready_reader)
                Custody.child(parent)
                os.dup2(writer, sys.stdout.fileno())
                os.close(writer)
                os.write(ready_writer, b'1')
                os.close(ready_writer)
                bind_producer()
                code = dispatch()
                sys.stdout.flush()
            except BaseException:
                pass  # No private exception or certificate material is logged.
            os._exit(code)
        os.close(writer)
        os.close(ready_writer)
        result, buffered, terminal = None, bytearray(), False
        try:
            # setsid precedes readiness: cancellation never signals an unowned
            # process group, including the fork/startup race.
            if os.read(ready_reader, 1) != b'1':
                custody.cancelled = True
            os.set_blocking(reader, False)
            while not custody.cancelled and time.monotonic() < deadline:
                if select.select([reader], [], [], min(.05, max(0, deadline - time.monotonic())))[0]:
                    chunk = os.read(reader, 4097)
                    buffered.extend(chunk)
                    if len(buffered) > 4096:
                        raise RefreshRefused()
                    while b'\n' in buffered:
                        line, _, rest = buffered.partition(b'\n')
                        buffered = bytearray(rest)
                        value = io._json(bytes(line))
                        if value == {'result': 'ready'} and not terminal:
                            try:
                                print('{"result":"ready"}', flush=True)
                            except BrokenPipeError:
                                custody.cancelled = True
                        elif (not terminal and set(value) == {'outcome'}
                              and value['outcome'] in ('complete', 'rolled_back', 'uncertain')):
                            result, terminal = value, True
                        else:
                            raise RefreshRefused()
                    if not chunk:
                        break
                # Keep the leader unreaped until reap_group has signalled its
                # private group. A returned frame is not descendant settlement.
                if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                    # A final write can race the observation; drain the pipe on
                    # the next iteration before treating EOF as completion.
                    if not select.select([reader], [], [], 0)[0]:
                        break
        except Exception:
            custody.cancelled = True
        finally:
            os.close(reader)
            os.close(ready_reader)
            code = custody.reap_group(pid)
        # The deadline continues to forbid all writes/compensation. Only the
        # fixed read-only runner below may outlive it to prove PID-1 settlement.
        io._home_refresh_read_only = True
        observer = HomeAddressRefresh(io, deadline=deadline, before_commit=lambda: None)
        while True:
            try:
                record = read_record(io)
                if record is None or all(observer._unit_settled(name, observer._unit_properties(name))
                        for name in _UNITS if record['units'][name] != 'absent'):
                    settled = dict(ownership, state='settled', record=_holder_digest(io))
                    # Only positive original reaping+unit settlement reaches
                    # this publication. A lost reply or parent then remains
                    # recoverable by the same fresh-authorized method.
                    observed = _holder_record(io)
                    if observed not in (ownership, settled):
                        raise RefreshRefused()
                    _write_holder(io, settled, expected=observed)
                    break
            except Exception:
                pass  # Unknown custody/Job/process observations retain the lock.
            time.sleep(.05)
        _require_release(directory)
        outcome = (result['outcome'] if result is not None and not buffered and code == 0
                   and not custody.cancelled and time.monotonic() < deadline else 'uncertain')
        try:
            print(json.dumps(dict(result='settled', outcome=outcome), separators=(',', ':')), flush=True)
        except BrokenPipeError:
            # Python's shutdown flush would otherwise fail again (exit 120).
            # No parent can receive a result; positive native settlement stands.
            null = os.open(os.devnull, os.O_WRONLY | os.O_CLOEXEC)
            try:
                os.dup2(null, sys.stdout.fileno())
            finally:
                os.close(null)
        return 0


class HomeAddressRefresh:
    def __init__(self, io: ManagedInstaller, *, deadline: float,
                 before_commit: Callable[[], None]) -> None:
        from runtime.remote_access.home_activation_backend import HomeActivationBackend
        self.io, self.deadline, self.live = io, deadline, before_commit
        self.backend = HomeActivationBackend(io=io, deadline=deadline)
        self.record: dict | None = None
        self.directory: int | None = None

    @contextmanager
    def _custody(self) -> Iterator[int]:
        outer = getattr(self.io, '_home_refresh_outer_fd', None)
        if outer is not None:
            # Only the root fixed holder supplies this inherited descriptor.
            # Validate the SAME protected directory before borrowing its lock;
            # do not reacquire a different open-file description or unlock it.
            if outer != getattr(self.io, '_home_refresh_custody_fd', None):
                raise RefreshRefused()
            _require_release(outer)
            with self.backend._transactions._parent(TRANSACTION_PATH) as (parent, check):
                if _signature(os.fstat(parent)) != _signature(os.fstat(outer)):
                    raise RefreshRefused()
                check()
                self.backend._transactions._directory = outer
                self.backend._transactions._depth = 1
                try:
                    with self.backend._transactions.locked() as directory:
                        yield directory
                finally:
                    self.backend._transactions._directory = None
                    self.backend._transactions._depth = 0
            return
        with self.backend._transactions.locked() as directory:
            self.io._home_refresh_custody_fd = directory
            try:
                yield directory
            finally:
                self.io._home_refresh_custody_fd = None

    def _budget(self, maximum: float = 30.0) -> float:
        remaining = min(maximum, self.deadline - time.monotonic())
        if remaining <= 0:
            raise RefreshRefused()
        return remaining

    def _live(self) -> None:
        self._budget()
        self.live()
        _check_release()
        self._budget()

    @staticmethod
    def _selection() -> dict:
        from runtime.remote_access.home_firewall import selected_subnet
        interfaces, routes = headscale.collect_lan_inventory()
        address = select_lan_dial_ip(interfaces, routes)
        selected = [route for route in routes if route.source_ip == address]
        if len(selected) != 1:
            raise RefreshRefused()
        interface = next(i for i in interfaces if i.index == selected[0].interface_index)
        subnet = selected_subnet(address)
        if subnet is None:
            raise RefreshRefused()
        return dict(address=address, index=interface.index, up=interface.up,
                    prefixes=list(interface.prefix_lengths), addresses=list(interface.addresses), subnet=subnet)

    @staticmethod
    def _terminal_outcome(io: ManagedInstaller, record: dict | None,
                          receipt: HomeActivationReceipt | None, selection: dict) -> str | None:
        """History never selects recovery; only the current result can reopen."""
        if record is None or record['phase'] not in _TERMINAL or receipt is None:
            return None
        committed = record['phase'] == 'committed'
        target = 'new' if committed else 'old'
        if receipt.to_bytes() != _bytes(record['members'][ACTIVATION_PATH][target]):
            return None
        if committed and selection == record['selection']:
            return 'complete'
        try:
            fence = home_refresh_fence.CeremonyFence(root=io.root, root_owner=io.root_owner).read()
        except home_refresh_fence.FenceRefused:
            fence = None
        if (fence is None or fence['state'] != 'open') and (not committed or selection['address'] == receipt.dial_ip):
            return 'complete' if committed else 'rolled_back'
        return None

    @staticmethod
    def capture(io: ManagedInstaller, uid: int) -> str:
        from runtime.remote_access.home_activation import HomeActivationStore
        record = read_record(io)
        if record is not None:
            if record['uid'] != uid:
                raise RefreshRefused()
            if record['phase'] not in _TERMINAL:
                return record['capture']
        receipt = HomeActivationStore(root=io.root, root_owner=io.root_owner).current()
        if receipt is None or receipt.phase != 'ready' or receipt.release_uid != uid:
            raise RefreshRefused()
        selection = HomeAddressRefresh._selection()
        if HomeAddressRefresh._terminal_outcome(io, record, receipt, selection) is not None:
            # Stable across our own publication and outer terminal settlement.
            return record['capture']
        if selection['address'] == receipt.dial_ip:
            raise RefreshRefused()
        return _json(dict(uid=uid, receipt=_hash(receipt.to_bytes()), selection=selection)).decode()

    def _write_record(self) -> None:
        data = _json(self.record)
        if len(data) > 65536:
            raise RefreshRefused()
        with self.io._publication_parent(DIRECTORY) as (parent, check):
            pending = '.' + NAME + '.pending'
            signature = _journal_pending(self.io, parent)
            if signature is not None:
                # No member effect runs before its write-ahead record returns.
                # The final record remains authoritative after an interrupted
                # journal replacement, including a lost terminal-write reply.
                check()
                if _signature(os.stat(pending, dir_fd=parent, follow_symlinks=False)) != signature:
                    raise RefreshRefused()
                _check_release()
                os.unlink(pending, dir_fd=parent)
                os.fsync(parent)
            _check_release()
            descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                 0o600, dir_fd=parent)
            try:
                os.fchown(descriptor, *self.io.root_owner)
                os.fchmod(descriptor, 0o600)
                with os.fdopen(descriptor, 'wb', closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(descriptor)
                check()
                _check_release()
                os.replace(pending, NAME, src_dir_fd=parent, dst_dir_fd=parent)
                os.fsync(parent)
                check()
            finally:
                os.close(descriptor)

    def _phase(self, phase: str) -> None:
        self.record['phase'] = phase
        self._write_record()

    def _member(self, path: str, *, new: bool) -> bytes:
        return _bytes(self.record['members'][path]['new' if new else 'old'])

    def _read_member(self, path: str) -> tuple[bytes, tuple[int, ...]]:
        item = self.record['members'][path]
        relative, name = path.lstrip('/').rsplit('/', 1)
        with self.io._publication_parent(relative) as (parent, check):
            data = self.io._read_file(parent, name, owner=tuple(item['owner']), mode=item['mode'])
            signature = _signature(os.stat(name, dir_fd=parent, follow_symlinks=False))
            check()
            return data, signature

    def _discard_member_pending(self, parent: int, pending: str, item: dict,
                                check: Callable[[], None]) -> None:
        """Discard only this operation's interrupted member write.

        A crash can precede chown, chmod or the first byte. The fixed final
        member still has its ordinary strict reader; only this operation-named
        temp permits the creator's identity and an empty/partial known payload.
        """
        try:
            named = os.stat(pending, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or (named.st_uid, named.st_gid) not in (self.io.root_owner, tuple(item['owner']))
                or stat.S_IMODE(named.st_mode) not in (0o600, item['mode'])
                or named.st_size > 65536):
            raise RefreshRefused()
        _check_release()
        descriptor = os.open(pending, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
        try:
            info = os.fstat(descriptor)
            if _signature(info) != _signature(named):
                raise RefreshRefused()
            with os.fdopen(descriptor, 'rb', closefd=False) as stream:
                data = stream.read(65537)
            if (_signature(os.fstat(descriptor)) != _signature(named)
                    or _signature(os.stat(pending, dir_fd=parent, follow_symlinks=False)) != _signature(named)
                    or len(data) != named.st_size
                    or not any(_bytes(item[key]).startswith(data)
                               for key in ('old', 'new') if item[key] is not None)):
                raise RefreshRefused()
            check()
            if _signature(os.stat(pending, dir_fd=parent, follow_symlinks=False)) != _signature(named):
                raise RefreshRefused()
            _check_release()
            os.unlink(pending, dir_fd=parent)
            os.fsync(parent)
            check()
        finally:
            os.close(descriptor)

    def _publish_member(self, path: str, *, new: bool) -> None:
        self._budget()
        item = self.record['members'][path]
        target = self._member(path, new=new)
        other = item['old' if new else 'new']
        current, signature = self._read_member(path)
        if current != target and (other is None or current != _bytes(other)):
            raise RefreshRefused()  # Never overwrite a foreign replacement.
        if new and current != target and list(signature) != item['signature']:
            raise RefreshRefused()
        relative, name = path.lstrip('/').rsplit('/', 1)
        pending = '.refresh-' + self.record['operation_id'] + '-' + name
        with self.io._publication_parent(relative) as (parent, check):
            self._discard_member_pending(parent, pending, item, check)
            if current == target:
                check()
                return
            _check_release()
            descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                 item['mode'], dir_fd=parent)
            try:
                os.fchown(descriptor, *item['owner'])
                os.fchmod(descriptor, item['mode'])
                with os.fdopen(descriptor, 'wb', closefd=False) as stream:
                    stream.write(target)
                    stream.flush()
                    os.fsync(descriptor)
                check()
                observed = self.io._read_file(parent, name, owner=tuple(item['owner']), mode=item['mode'])
                if (observed != current or _signature(os.stat(name, dir_fd=parent, follow_symlinks=False)) != signature):
                    raise RefreshRefused()
                self.io._rename_provision_entry(parent, pending, name, updating=True)
                os.fsync(parent)
                check()
            finally:
                os.close(descriptor)
        if self._read_member(path)[0] != target:
            raise RefreshRefused()

    def _certificate(self, receipt: HomeActivationReceipt) -> None:
        """Validate a usable rollback pair, independently of renewal scheduling."""
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from cryptography.x509.oid import ExtendedKeyUsageOID
        ca = self.io._headscale_ca_sources()
        if ca is None or set(ca) != {'ca.pem', 'leaf.pem', 'leaf.key'}:
            raise RefreshRefused()
        root = x509.load_pem_x509_certificate(ca['ca.pem'])
        leaf = x509.load_pem_x509_certificate(ca['leaf.pem'])
        key = serialization.load_pem_private_key(ca['leaf.key'], password=None)
        now = datetime.now(timezone.utc)
        if (not root.not_valid_before_utc <= leaf.not_valid_before_utc <= now < leaf.not_valid_after_utc <= root.not_valid_after_utc
                or leaf.not_valid_after_utc <= now + timedelta(seconds=self._budget(480))
                or leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
                or not leaf.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature
                or list(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
                    != [x509.DNSName('control.happyranch.invalid')]
                or list(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
                    != [ExtendedKeyUsageOID.SERVER_AUTH]
                or leaf.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
                    != key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
                or _hash(root.public_bytes(serialization.Encoding.DER)) != receipt.ca_der_sha256):
            raise RefreshRefused()
        leaf.verify_directly_issued_by(root)
        with self.io._publication_parent(headscale.CUSTODY[0]) as (parent, check):
            for name, source in (('server.key', 'leaf.key'), ('server.crt', 'leaf.pem')):
                if self.io._read_file(parent, name, owner=self.io._headscale_owner, mode=0o600) != ca[source]:
                    raise RefreshRefused()
            check()

    def _capture_members(self, receipt: HomeActivationReceipt) -> dict:
        owners = self.io._headscale_members()
        owners.update({_SIDECAR: ((self.io.root_owner[0], self.io._service_owner[1]), 0o640)})
        result = {}
        for path in MEMBERS:
            owner, mode = owners.get(path, (self.io.root_owner, 0o600))
            relative, name = path.lstrip('/').rsplit('/', 1)
            with self.io._publication_parent(relative) as (parent, check):
                self.io._headscale_no_pending(parent, name)
                data = self.io._read_file(parent, name, owner=owner, mode=mode)
                signature = list(_signature(os.stat(name, dir_fd=parent, follow_symlinks=False)))
                check()
            result[path] = dict(owner=list(owner), mode=mode, old=_encode(data), new=_encode(data), signature=signature)
        return result

    def _units(self) -> dict:
        result = {}
        for name in _UNITS:
            props = self._unit_properties(name)
            if props.get('LoadState') == 'not-found' and self._unit_settled(name, props, inactive=True):
                result[name] = 'absent'
            elif (props.get('LoadState') == 'loaded' and props['ActiveState'] in ('active', 'inactive')
                  and self._unit_settled(name, props)):
                result[name] = props['ActiveState']
            else:
                raise RefreshRefused()
        if any(result[n] != 'active' for n in _UNITS[:-1]):
            raise RefreshRefused()
        return result

    def _begin(self, uid: int, expected: str) -> None:
        from runtime.remote_access.home_admission import HomeProfileAdmission
        from runtime.remote_access.helper_invite_backend import HelperInviteBackend
        from runtime.remote_access.invite_issuer import HomeInviteIssuer
        admitted = HomeProfileAdmission(self.io).require()
        receipt = admitted.receipt
        if receipt.release_uid != uid:
            raise RefreshRefused()
        txn = self.backend._transactions.read_optional()
        if txn is None or txn.phase != 'joined' or not txn.matches(receipt):
            raise RefreshRefused()
        self._certificate(receipt)
        status = self.io._headscale_materializer('status')
        if status['ca_fingerprint'] != receipt.ca_der_sha256:
            raise RefreshRefused()
        # Existing homeca.MinimumLeafLifetime: a known-impossible renewal
        # refuses before closing ceremonies or irreversibly cancelling one.
        if (status['renewal_due'] and datetime.strptime(status['ca_not_after'], '%Y-%m-%dT%H:%M:%SZ')
                .replace(tzinfo=timezone.utc) < datetime.now(timezone.utc) + timedelta(days=30)):
            raise RefreshRefused()
        selection = self._selection()
        if selection['address'] == receipt.dial_ip or self.capture(self.io, uid) != expected:
            raise RefreshRefused()
        invite_backend = HelperInviteBackend(self.io)
        _, config = invite_backend._config(uid)
        issuer = HomeInviteIssuer(config=config, minter=None, pairing=None,
            state_dir=self.io.root / HOME_ISSUER, refresh_lineage=invite_backend._lineage())
        if issuer.observe().phase in ('minting', 'uncertain'):
            raise RefreshRefused()
        previous_issuer = (self.record['issuer'] if self.record is not None and receipt.to_bytes() in (
            _bytes(self.record['members'][ACTIVATION_PATH][key]) for key in ('old', 'new')) else None)
        self.record = dict(format='home-refresh-txn@1', operation_id=secrets.token_hex(16), capture=expected,
            uid=uid, phase='owned', selection=selection, members=self._capture_members(receipt),
            units=self._units(), renewal=status['renewal_due'],
            renewal_custody=self._renewal_snapshot() if status['renewal_due'] else None, cancelled=False,
            cancel_attempted=False, issuer=previous_issuer,
            firewall=dict(old=None if txn.firewall is None else txn.firewall.to_dict(), new=None,
                          added=[False, False], removed=[False, False]))
        # Size/custody/readback failure here precedes any native/address effect.
        self._write_record()
        if read_record(self.io) != self.record:
            raise RefreshRefused()

    def _fence(self, *, opening: bool, receipt: HomeActivationReceipt) -> None:
        home_refresh_fence.publish(self.io, operation_id=self.record['operation_id'],
                                  generation=receipt.activation_generation, state='open' if opening else 'closed')

    def _ack(self, receipt: HomeActivationReceipt, *, reopening: bool) -> None:
        from runtime.remote_access.helper_control import ControlClient
        self._live()
        ControlClient().refresh_fence(self.record['operation_id'], receipt.activation_generation,
            reopening=reopening, deadline=time.monotonic() + self._budget(110), before_commit=self._live)

    def _cancel(self) -> None:
        from runtime.remote_access.helper_invite_backend import HelperInviteBackend
        from runtime.remote_access.invite_issuer import HomeInviteIssuer
        backend = HelperInviteBackend(self.io)
        uid = self.record['uid']
        _, config = backend._config(uid)
        issuer = HomeInviteIssuer(config=config, minter=None, pairing=None,
            state_dir=self.io.root / HOME_ISSUER, refresh_lineage=backend._lineage())
        phase = issuer.observe().phase
        method = 'CancelInvite'
        if phase == 'minting' or (phase == 'uncertain' and not self.record['cancel_attempted']):
            raise RefreshRefused()
        if phase == 'uncertain':
            # Only this durable cancellation intent may select existing B11
            # cleanup after a lost B10 reply. Fresh refresh authorization, the
            # closed fence and shared lock still bind every recovery effect.
            method = 'RecoverInvite'
        self.record['cancel_attempted'] = True
        self._write_record()
        result = backend.dispatch(method, uid, 'recover', backend.capture(uid),
            deadline=time.monotonic() + self._budget(110), before_commit=self._live)
        expected = (dict(outcome='complete', invite='recovered', cleanup='complete'),) if method == 'RecoverInvite' else (
            dict(outcome='complete', invite='cancelled', cleanup='complete'),
            dict(outcome='complete', invite='none', cleanup='not_needed'))
        if result not in expected:
            # The existing B11 owner alone proves cancellation/key cleanup.
            raise RefreshRefused()
        self.record['cancelled'] = True
        _, config = backend._config(uid)

        def check_issuer() -> None:
            _check_release()
            backend._check_admission()
            self._budget()  # The enclosing refresh has its own original deadline.

        issuer = HomeInviteIssuer(config=config, minter=None, pairing=None,
            state_dir=self.io.root / HOME_ISSUER, refresh_lineage=backend._lineage(),
            check_admission=check_issuer)
        with issuer._recovery_record() as (_, current):
            if current is not None and current['outcome'] != 'recovered':
                raise RefreshRefused()
            self.record['issuer'] = current
        self._write_record()

    def _unit_properties(self, name: str) -> dict:
        if name not in _UNITS:
            raise RefreshRefused()
        process = (('MainPID', 'ControlPID', 'ControlGroup') if name.endswith('.service') else
                   ('ControlPID', 'ControlGroup') if name.endswith('.socket') else ())
        keys = ('LoadState', 'FragmentPath', 'DropInPaths', 'NeedDaemonReload',
                'ActiveState', 'SubState', 'Job', *process)
        props = self.io.manager.show_properties(name, keys)
        loaded = props.get('LoadState') == 'loaded'
        if (set(props) != set(keys) or props['LoadState'] not in ('loaded', 'not-found')
                or props['FragmentPath'] != (str(self.io.root / 'etc/systemd/system' / name) if loaded else '')
                or props['DropInPaths'] != '' or props['NeedDaemonReload'] != 'no'):
            raise RefreshRefused()
        return props

    @staticmethod
    def _unit_settled(name: str, props: dict, *, inactive: bool = False) -> bool:
        if props['Job'] != '' or props.get('ControlPID', '0') != '0':
            return False
        if props['ActiveState'] in ('inactive', 'failed'):
            # A completed failed job with positively empty process custody is
            # settled enough to STOP, never permission to restore/start yet.
            # The inactive=True observation after stop still requires dead.
            state = (props['ActiveState'] == 'inactive' and props['SubState'] == 'dead'
                     or not inactive and props['ActiveState'] == 'failed' and props['SubState'] == 'failed')
            return (state and props.get('ControlGroup', '') == ''
                    and (not name.endswith('.service') or props['MainPID'] == '0'))
        return (not inactive and props['ActiveState'] == 'active'
                and (not name.endswith('.service') or props['MainPID'].isascii()
                     and props['MainPID'].isdigit() and int(props['MainPID']) > 0))

    def _settle_unit(self, name: str, *, inactive: bool = False) -> dict:
        while True:
            self._live()
            props = self._unit_properties(name)
            if self._unit_settled(name, props, inactive=inactive):
                return props
            # A systemctl client's exit does not settle a PID-1-owned job.
            # Observe only this exact fixed unit, within the ORIGINAL budget.
            time.sleep(min(.05, self._budget(.05)))

    def _quiesce(self) -> None:
        for name in reversed(_UNITS):
            if self.record['units'][name] == 'absent':
                continue
            props = self._settle_unit(name)
            if props['ActiveState'] == 'inactive':
                continue
            _check_release()
            self.io.manager.stop(name, timeout=self._budget(50))
            self._settle_unit(name, inactive=True)
        # Dependency-induced work on an earlier unit cannot authorize restore.
        for name in _UNITS:
            if self.record['units'][name] != 'absent':
                self._settle_unit(name, inactive=True)

    def _render(self) -> HomeActivationReceipt:
        from runtime.remote_access.home_live_config import _addition
        old = HomeActivationReceipt.parse(self._member(ACTIVATION_PATH, new=False))
        address = self.record['selection']['address']
        new = replace(old, activation_generation=old.activation_generation + 1, dial_ip=address)
        rendered = self.io._headscale_config(address)
        for name, data in rendered.items():
            self.record['members'][_SERVED + '/' + name]['new'] = _encode(data)
        issuer = self.io._json(self._member(_ISSUER, new=False))
        issuer['dial_ip'] = address
        self.record['members'][_ISSUER]['new'] = _encode(_json(issuer))
        sidecar = self._member(_SIDECAR, new=False)
        end, addition = sidecar.rindex(b'}'), _addition(old)
        if sidecar[end-len(addition):end] != addition:
            raise RefreshRefused()
        self.record['members'][_SIDECAR]['new'] = _encode(sidecar[:end-len(addition)] + _addition(new) + sidecar[end:])
        digests = dict(old.member_digests)
        for path in digests:
            if path in self.record['members']:
                digests[path] = _hash(self._member(path, new=True))
        new = replace(new, member_digests=digests)
        self.record['members'][ACTIVATION_PATH]['new'] = _encode(new.to_bytes())
        publication = self.io._json(self._member(_PUBLICATION, new=False))
        publication['dial_ip'] = address
        for path in publication['files']:
            if path in self.record['members']:
                publication['files'][path] = _hash(self._member(path, new=True))
        self.record['members'][_PUBLICATION]['new'] = _encode(_json(publication))
        txn = HomeActivationTransaction.parse(self._member(TRANSACTION_PATH, new=False))
        effects = tuple(Effect(e.name, e.state, {p: _hash(self._member(p, new=True))
            if p in self.record['members'] else e.member_digests[p] for p in e.member_digests}) for e in txn.effects)
        firewall = FirewallRecord.parse(self.record['firewall']['new'])
        updated = replace(txn, activation_generation=new.activation_generation, dial_ip=address,
                          effects=effects, firewall=firewall)
        self.record['members'][TRANSACTION_PATH]['new'] = _encode(updated.to_bytes())
        return new

    def _renewal_snapshot(self) -> dict:
        """Capture metadata only; the CA private key is never opened."""
        with self.io._publication_parent(headscale.HOME_CA) as (parent, check):
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            names = set()
            with os.scandir(parent) as entries:
                for entry in entries:
                    names.add(entry.name)
                    if len(names) > 4:
                        raise RefreshRefused()
            if names != {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'}:
                raise RefreshRefused()
            result = dict(started=False, directory=list(_signature(os.fstat(parent))[:5]),
                **{name: list(_signature(os.stat(name, dir_fd=parent, follow_symlinks=False)))
                   for name in ('ca.pem', 'ca.key')})
            check()
            return result

    def _renew(self) -> None:
        if not self.record['renewal']:
            return
        if self._renewal_snapshot() != self.record['renewal_custody']:
            raise RefreshRefused()
        for path in (_STAGING + '/leaf.key', _STAGING + '/leaf.pem'):
            data, signature = self._read_member(path)
            if data != self._member(path, new=False) or list(signature) != self.record['members'][path]['signature']:
                raise RefreshRefused()
        # This write-ahead flag, never renewal scheduling alone, owns residue.
        self.record['renewal_custody']['started'] = True
        self._phase('renewing')
        self._live()
        status = self.io._headscale_materializer('renew-leaf')
        old = HomeActivationReceipt.parse(self._member(ACTIVATION_PATH, new=False))
        if status['ca_fingerprint'] != old.ca_der_sha256 or status['renewal_due']:
            raise RefreshRefused()
        sources = self.io._headscale_ca_sources()
        if sources is None:
            raise RefreshRefused()
        for staging, served in (('leaf.key', 'server.key'), ('leaf.pem', 'server.crt')):
            self.record['members'][_STAGING + '/' + staging]['new'] = _encode(sources[staging])
            self.record['members'][_SERVED + '/' + served]['new'] = _encode(sources[staging])
        self._write_record()

    def _discard_renewal_pending(self) -> None:
        """Undo only the settled materializer's two write-ahead-owned temps.

        The producer deliberately preserves atomicWrite residue. Its protected
        directory was empty of temps before the durable renewing intent; that
        original directory and both untouched CA inodes must still be present.
        No final reader, ordinary materializer recovery or CA authority changes.
        """
        custody = self.record['renewal_custody']
        if custody is None:
            return  # This operation never authorized a materializer producer.
        if not custody['started']:
            if self._renewal_snapshot() != custody:
                raise RefreshRefused()
            return
        self._budget()
        with self.io._publication_parent(headscale.HOME_CA) as (parent, check):
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (list(_signature(os.fstat(parent))[:5]) != custody['directory']
                    or any(list(_signature(os.stat(name, dir_fd=parent, follow_symlinks=False))) != custody[name]
                           for name in ('ca.pem', 'ca.key'))):
                raise RefreshRefused()
            pending = {'.leaf.key.pending', '.leaf.pem.pending'}
            restoring = {'.refresh-' + self.record['operation_id'] + '-' + name: name
                         for name in ('leaf.key', 'leaf.pem')}
            names = set()
            with os.scandir(parent) as entries:
                for entry in entries:
                    names.add(entry.name)
                    if len(names) > 8:
                        raise RefreshRefused()
            if (not {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'} <= names
                    or names - pending - restoring.keys() != {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'}):
                raise RefreshRefused()
            for name in ('leaf.key', 'leaf.pem'):
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or (info.st_uid, info.st_gid) != self.io.root_owner
                        or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= 4096):
                    raise RefreshRefused()
            # An earlier compensation can itself crash before its staging
            # rename. These exact operation-owned temps use the member writer's
            # custody and known-payload checks, never the native producer's
            # arbitrary partial-byte allowance. All other names still refuse.
            for temporary in sorted(names & restoring.keys()):
                self._budget()
                item = self.record['members'][_STAGING + '/' + restoring[temporary]]
                self._discard_member_pending(parent, temporary, item, check)
            for name in sorted(names & pending):
                self._budget()
                named = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                        or (named.st_uid, named.st_gid) != self.io.root_owner
                        or stat.S_IMODE(named.st_mode) != 0o600 or named.st_size > 4096):
                    raise RefreshRefused()
                _check_release()
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
                try:
                    if _signature(os.fstat(descriptor)) != _signature(named):
                        raise RefreshRefused()
                    check()
                    if _signature(os.stat(name, dir_fd=parent, follow_symlinks=False)) != _signature(named):
                        raise RefreshRefused()
                    self._budget()
                    _check_release()
                    os.unlink(name, dir_fd=parent)
                    os.fsync(parent)
                    check()
                finally:
                    os.close(descriptor)
            # Repeat this durability boundary even if an earlier unlink lost
            # its fsync acknowledgement and there is no longer a named temp.
            self._budget()
            os.fsync(parent)
            check()

    def _firewall(self, *, undo: bool) -> None:
        from runtime.remote_access import home_firewall
        from runtime.remote_access.home_audit import AUDIT_PATH, Event, HomeAudit, Outcome
        record = self.record['firewall']
        old_receipt = HomeActivationReceipt.parse(self._member(ACTIVATION_PATH, new=False))
        old = None if record['old'] is None else FirewallRecord.parse(record['old'])
        new = None if record['new'] is None else FirewallRecord.parse(record['new'])
        if not undo:
            if self._selection() != self.record['selection']:
                raise RefreshRefused()
            available = home_firewall.host_firewall.observe_ufw(timeout=self._budget(2)).availability
            if available in ('absent', 'inactive'):
                if old is not None and any(state in ('added', 'add_intent', 'remove_intent', 'unverified')
                                           for state in old.states):
                    # Unavailable UFW proves no removal. Keep the old tuple's
                    # ownership for compensation/Turn off instead of replacing
                    # it with a new-generation no-effect skip.
                    raise RefreshRefused()
                record['new'] = FirewallRecord(self.record['selection']['subnet'],
                    ('skipped_ufw_' + available,) * 2).to_dict()
                self._write_record()
                return
            if available != 'active':
                raise RefreshRefused()
            record['new'] = FirewallRecord(self.record['selection']['subnet'], ('added', 'added')).to_dict()
            self._write_record()
            new = FirewallRecord.parse(record['new'])
        operations = ((old, old_receipt.dial_ip, 'add', 'removed'),
                      (new, self.record['selection']['address'], 'remove', 'added')) if undo else (
                      (new, self.record['selection']['address'], 'add', 'added'),
                      (old, old_receipt.dial_ip, 'remove', 'removed'))
        for spec, address, action, key in operations:
            if spec is None or spec.subnet is None:
                continue
            for index in range(2):
                owned = spec.states[index] == 'added'
                if not owned or undo and not record[key][index]:
                    continue
                self._budget()
                if not undo and self._selection() != self.record['selection']:
                    raise RefreshRefused()
                if not undo and action == 'add' and not record[key][index]:
                    observed = home_firewall._ufw('inspect', spec.subnet, address, index,
                        timeout=self._budget(8), deadline=self.deadline, custody_fd=self.directory)
                    if not observed['active'] or observed['states'][index] != 'missing':
                        raise RefreshRefused()  # Never adopt a pre-existing new tuple.
                # Intent survives lost CLI reply; worker verifies exact tuples
                # under UFW's lock and retains our activation-directory custody.
                record[key][index] = True
                self._write_record()
                audit = HomeAudit(self.io.root / str(AUDIT_PATH).lstrip('/'), uid=self.io.root_owner[0],
                                  gid=self.io.root_owner[1], directory_fd=self.directory)
                suffix = ''.join(secrets.choice('ghjkmnpqrstuvwxyz') for _ in range(12))
                intent = audit.intent(Event.REFRESH, intent_id='intent-firewall-' + suffix,
                    operation_id='op-firewall-' + suffix,
                    subject_id='subject-home-firewall-' + home_firewall.PORTS[index][1])
                try:
                    result = home_firewall._ufw(action, spec.subnet, address, index,
                        timeout=self._budget(8), deadline=self.deadline, custody_fd=self.directory)
                    if action == 'add' and (not result['active'] or result['states'][index] not in ('missing', 'owned')):
                        raise RefreshRefused()
                    if undo:
                        record[key][index] = False
                        self._write_record()
                    audit.outcome(intent, Outcome.SUCCEEDED)
                except Exception:
                    audit.uncertain(intent)
                    raise

    def _restart(self) -> None:
        for name in _UNITS:
            if self.record['units'][name] != 'absent':
                self._settle_unit(name)
        for name in _UNITS:
            if self.record['units'][name] != 'active':
                continue
            self._live()
            if self._settle_unit(name)['ActiveState'] == 'active':
                continue
            _check_release()
            self.io.manager.start(name, timeout=self._budget(250))
            if self._settle_unit(name)['ActiveState'] != 'active':
                raise RefreshRefused()

    def _verify(self, receipt: HomeActivationReceipt, *, old: bool) -> None:
        from runtime.remote_access.home_admission import HomeProfileAdmission
        if HomeProfileAdmission(self.io).require().receipt != receipt:
            raise RefreshRefused()
        firewall = self.record['firewall']['old' if old else 'new']
        if firewall is not None:
            from runtime.remote_access import home_firewall
            expected = FirewallRecord.parse(firewall)
            if any(state == 'added' for state in expected.states):
                actual = home_firewall._ufw('inspect', expected.subnet, receipt.dial_ip, 0,
                    timeout=self._budget(8), deadline=self.deadline, custody_fd=self.directory)
                if not actual['active'] or any(state == 'added' and actual['states'][index] != 'owned'
                                               for index, state in enumerate(expected.states)):
                    raise RefreshRefused()
        self._certificate(receipt)
        coordinator, _, observer = self.backend._compose(receipt, allow_due_leaf=old)
        # Due scheduling is separate from validity. The rollback pair was
        # independently validated above and must remain usable, even if due.
        if not coordinator._owner.verify('joined', receipt) or not coordinator._owner.verify('owned_ports', receipt):
            raise RefreshRefused()
        observation = observer.observe(receipt, expected_generation=receipt.activation_generation)
        if (observation.stable_id, observation.home_endpoint) != (receipt.local_node_stable_id, receipt.home_endpoint):
            raise RefreshRefused()
        # Independently observe the certificate actually loaded by Headscale.
        context = ssl.create_default_context(cadata=self.io._headscale_ca_sources()['ca.pem'].decode('ascii'))
        with socket.create_connection((receipt.dial_ip, 28443), timeout=self._budget(5)) as connection:
            with context.wrap_socket(connection, server_hostname='control.happyranch.invalid') as tls:
                expected = ssl.PEM_cert_to_DER_cert(self.io._headscale_ca_sources()['leaf.pem'].decode('ascii'))
                if tls.getpeercert(binary_form=True) != expected:
                    raise RefreshRefused()
        self._live()

    def _rollback(self) -> None:
        old = HomeActivationReceipt.parse(self._member(ACTIVATION_PATH, new=False))
        self._fence(opening=False, receipt=old)
        if not self.record['cancelled']:
            self._cancel()
        self._phase('rollback')
        self._quiesce()
        self._discard_renewal_pending()
        # A renewal may have interrupted between staging key and certificate.
        # Only the original, settled materializer's fixed staging pair belongs
        # to this intent. No CA, issuer, trust, DB or consumed record is undone.
        for path in MEMBERS:
            if (path.startswith(_STAGING + '/') and self.record['renewal_custody'] is not None
                    and self.record['renewal_custody']['started']):
                data, signature = self._read_member(path)
                self.record['members'][path]['new'] = _encode(data)
        self._write_record()
        for path in reversed(MEMBERS):
            self._publish_member(path, new=False)
        self._firewall(undo=True)
        self._restart()
        self._verify(old, old=True)
        self._ack(old, reopening=True)
        self._phase('rolled_back')
        self._fence(opening=True, receipt=old)

    def run(self, uid: int, expected: str) -> dict:
        if os.geteuid() not in (0, self.io.root_owner[0]) or self.capture(self.io, uid) != expected:
            raise RefreshRefused()
        with self._custody() as directory:
            self.directory = directory
            self.record = read_record(self.io)
            _refresh_pending(self.io, retire=True)
            if self.record is not None and self.record['phase'] not in _TERMINAL:
                self.io._active_home_refresh = self.record['operation_id']
                try:
                    self._rollback()
                    return dict(outcome='rolled_back')
                finally:
                    self.io._active_home_refresh = None
            from runtime.remote_access.home_activation import HomeActivationStore
            current = HomeActivationStore(root=self.io.root, root_owner=self.io.root_owner).current()
            outcome = self._terminal_outcome(self.io, self.record, current, self._selection())
            if outcome is not None:
                self._verify(current, old=outcome == 'rolled_back')
                self._fence(opening=True, receipt=current)
                return dict(outcome=outcome)
            self._begin(uid, expected)
            self.io._active_home_refresh = self.record['operation_id']
            old = HomeActivationReceipt.parse(self._member(ACTIVATION_PATH, new=False))
            try:
                self._fence(opening=False, receipt=old)
                self._ack(old, reopening=False)
                self._cancel()
                if self._selection() != self.record['selection']:
                    raise RefreshRefused()
                self._quiesce()
                self._renew()
                self._firewall(undo=False)
                new = self._render()
                self._phase('publishing')
                for path in reversed(MEMBERS):
                    self._live()
                    if self._selection() != self.record['selection']:
                        raise RefreshRefused()
                    self._publish_member(path, new=True)
                self._phase('verifying')
                self._restart()
                self._verify(new, old=False)
                if self._selection() != self.record['selection']:
                    raise RefreshRefused()
                self._fence(opening=False, receipt=new)
                self._ack(new, reopening=True)
                self._verify(new, old=False)
                if self._selection() != self.record['selection']:
                    raise RefreshRefused()
                self._live()
                self._phase('committed')
                self._fence(opening=True, receipt=new)
                return dict(outcome='complete')
            except Exception:
                # Readback, never a returned write call, chooses the target.
                retained = read_record(self.io)
                if retained is not None and retained['phase'] == 'committed':
                    raise RefreshRefused() from None
                if retained is not None:
                    self.record = retained
                if self.record['cancel_attempted'] and not self.record['cancelled']:
                    return dict(outcome='uncertain')
                try:
                    self._rollback()
                except Exception:
                    return dict(outcome='uncertain')
                return dict(outcome='rolled_back')
            finally:
                self.io._active_home_refresh = None
