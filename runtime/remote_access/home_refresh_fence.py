"""Root-owned, deny-only invitation admission during a home-address refresh.

The separate required marker survives loss of the record's whole directory.
Neither marker is removed by refresh; an open terminal record replaces a closed
record. Services only read.
Legacy installations with no marker retain their existing ceremony behavior.
"""
from __future__ import annotations

import json
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DIRECTORY = 'etc/happyranch/home-refresh'
RECORD = 'admission.json'
MARKER = 'home-refresh.required'
_REQUIRED = b'home-refresh-required@1\n'
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class FenceRefused(ValueError):
    def __init__(self) -> None:
        super().__init__('invite_admission_closed')


def _decode(data: bytes) -> dict:
    def pairs(items: list[tuple[str, object]]) -> dict:
        result: dict = {}
        for key, value in items:
            if key in result:
                raise FenceRefused()
            result[key] = value
        return result
    value = json.loads(data, object_pairs_hook=pairs)
    if (type(value) is not dict or value.keys() != {'format', 'operation_id', 'generation', 'state'}
            or value['format'] != 'home-refresh-admission@1'
            or type(value['operation_id']) is not str
            or re.fullmatch('[0-9a-f]{32}', value['operation_id']) is None
            or type(value['generation']) is not int or value['generation'] < 0
            or value['state'] not in ('closed', 'open')):
        raise FenceRefused()
    return value


class CeremonyFence:
    """One fixed location; root_owner/root are the installer's existing venue.

    Missing leaves, pending publication, wrong modes, symlinks, short reads and
    corrupt records close ceremonies. Once observed, expectation is sticky even
    if its directory disappears during this service's lifetime.
    """

    def __init__(self, *, root: Path = Path('/'), root_owner: tuple[int, int] = (0, 0)) -> None:
        self.root, self.owner = root, root_owner
        self.expected = False

    def _read_file(self, parent: int, name: str) -> bytes:
        descriptor = os.open(name, _FLAGS, dir_fd=parent)
        with os.fdopen(descriptor, 'rb') as stream:
            before = os.fstat(stream.fileno())
            named = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or (before.st_uid, before.st_gid) != self.owner
                    or stat.S_IMODE(before.st_mode) != 0o644
                    or (before.st_dev, before.st_ino) != (named.st_dev, named.st_ino)
                    or before.st_size > 1024):
                raise FenceRefused()
            data = stream.read(1025)
            after = os.fstat(stream.fileno())
            final = os.stat(name, dir_fd=parent, follow_symlinks=False)
            signature = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            if signature(before) != signature(after) or signature(before) != signature(final):
                raise FenceRefused()
            return data

    def _required(self, parent: int) -> bool:
        try:
            os.stat('.' + MARKER + '.pending', dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FenceRefused()
        try:
            data = self._read_file(parent, MARKER)
        except FileNotFoundError:
            return False
        if data != _REQUIRED:
            raise FenceRefused()
        return True

    @contextmanager
    def _directory(self) -> Iterator[int | None]:
        descriptor = os.open('/', _FLAGS | os.O_DIRECTORY)
        try:
            parts = (self.root / DIRECTORY).parts[1:]
            for index, part in enumerate(parts):
                if index == len(parts) - 1:
                    required = self._required(descriptor)
                    if self.expected and not required:
                        raise FenceRefused()
                    self.expected = self.expected or required
                try:
                    child = os.open(part, _FLAGS | os.O_DIRECTORY, dir_fd=descriptor)
                except FileNotFoundError:
                    if index == len(parts) - 1 and not self.expected:
                        yield None
                        return
                    raise FenceRefused() from None
                os.close(descriptor)
                descriptor = child
            if not required:
                raise FenceRefused()
            self.expected = True
            info = os.fstat(descriptor)
            if ((info.st_uid, info.st_gid) != self.owner or stat.S_IMODE(info.st_mode) != 0o755):
                raise FenceRefused()
            yield descriptor
        finally:
            os.close(descriptor)

    def read(self) -> dict | None:
        try:
            with self._directory() as parent:
                if parent is None:
                    return None
                try:
                    os.stat('.' + RECORD + '.pending', dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise FenceRefused()
                return _decode(self._read_file(parent, RECORD))
        except Exception:
            raise FenceRefused() from None

    def require_open(self) -> None:
        value = self.read()
        if value is not None and value['state'] != 'open':
            raise FenceRefused()


def require_inventory(io: object) -> None:
    """Recognize only a settled open fence in ordinary/post-Disable inventory.

    Recognition grants no removal or publication authority. The marker and
    exact bounded directory remain protected; unknown/pending contents refuse.
    """
    import base64
    from runtime.remote_access.home_address_refresh import read_record, refuse_unsettled
    from runtime.remote_access.home_activation import ACTIVATION_PATH, HomeActivationReceipt
    refuse_unsettled(io)
    record = read_record(io)
    fence = CeremonyFence(root=io.root, root_owner=io.root_owner)
    value = fence.read()
    if record is None and value is None:
        return  # Settled, never-started holder with genuine legacy fence absence.
    if record is None or record['phase'] not in ('committed', 'rolled_back'):
        raise FenceRefused()
    target = 'new' if record['phase'] == 'committed' else 'old'
    receipt = HomeActivationReceipt.parse(base64.b64decode(record['members'][ACTIVATION_PATH][target], validate=True))
    if (value is None or value['state'] != 'open' or value['operation_id'] != record['operation_id']
            or value['generation'] != receipt.activation_generation):
        raise FenceRefused()
    files = io._inventory_files(DIRECTORY, {RECORD: (io.root_owner, 0o644, False)})
    if files.keys() != {RECORD} or _decode(files[RECORD]) != value or fence.read() != value:
        raise FenceRefused()


def publish(io: object, *, operation_id: str, generation: int, state: str) -> None:
    """Private helper write, called only under the refresh journal's flock.

    No service writer, unlink-to-open convention, or permission change to any
    existing path. A failed first write leaves the expectation directory closed.
    """
    data = json.dumps(dict(format='home-refresh-admission@1', operation_id=operation_id,
                           generation=generation, state=state), sort_keys=True,
                      separators=(',', ':')).encode()
    _decode(data)
    if os.geteuid() not in (0, io.root_owner[0]):
        raise FenceRefused()
    reader = CeremonyFence(root=io.root, root_owner=io.root_owner)
    signature = lambda s: (s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode,
                           s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    with io._publication_parent() as (parent, check):
        marker_pending = '.' + MARKER + '.pending'
        retained = None
        try:
            before = os.stat(marker_pending, dir_fd=parent, follow_symlinks=False)
            retained = reader._read_file(parent, marker_pending)
        except FileNotFoundError:
            pass
        else:
            if not _REQUIRED.startswith(retained):
                raise FenceRefused()
        try:
            marker = io._read_file(parent, MARKER, owner=io.root_owner, mode=0o644)
        except FileNotFoundError:
            flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            if retained is None:
                flags |= os.O_CREAT | os.O_EXCL
            check()
            descriptor = os.open(marker_pending, flags, 0o644, dir_fd=parent)
            try:
                if retained is None:
                    check()
                    os.fchown(descriptor, *io.root_owner)
                    check()
                    os.fchmod(descriptor, 0o644)
                elif (signature(os.fstat(descriptor)) != signature(before)
                        or signature(os.stat(marker_pending, dir_fd=parent, follow_symlinks=False)) != signature(before)):
                    raise FenceRefused()
                # An interrupted empty/prefix temp remains the deny marker
                # until the complete constant replaces it. Unlinking first
                # would let a restarted service misread legacy absence.
                with os.fdopen(descriptor, 'wb', buffering=0, closefd=False) as stream:
                    check()
                    if stream.write(_REQUIRED) != len(_REQUIRED):
                        raise FenceRefused()
                    os.fsync(descriptor)
                check()
                os.replace(marker_pending, MARKER, src_dir_fd=parent, dst_dir_fd=parent)
                os.fsync(parent)
            finally:
                os.close(descriptor)
        else:
            if marker != _REQUIRED:
                raise FenceRefused()
            if retained is not None:
                if signature(os.stat(marker_pending, dir_fd=parent, follow_symlinks=False)) != signature(before):
                    raise FenceRefused()
                check()
                os.unlink(marker_pending, dir_fd=parent)
                os.fsync(parent)
        try:
            check()
            os.mkdir('home-refresh', mode=0o755, dir_fd=parent)
        except FileExistsError:
            pass
        else:
            child = os.open('home-refresh', _FLAGS | os.O_DIRECTORY, dir_fd=parent)
            try:
                check()
                os.fchown(child, *io.root_owner)
                check()
                os.fchmod(child, 0o755)
                os.fsync(child)
            finally:
                os.close(child)
            os.fsync(parent)
        check()
    with io._publication_parent(DIRECTORY) as (parent, check):
        info = os.fstat(parent)
        if stat.S_IMODE(info.st_mode) != 0o755:
            raise FenceRefused()
        pending = '.' + RECORD + '.pending'
        # A retained refresh owns this fixed, nonsecret pending record. Recovery
        # may replace it only after checking its exact protected file custody.
        try:
            reader._read_file(parent, pending)
        except FileNotFoundError:
            pass
        else:
            check()
            os.unlink(pending, dir_fd=parent)
            os.fsync(parent)
        try:
            io._read_file(parent, RECORD, owner=io.root_owner, mode=0o644)
        except FileNotFoundError:
            pass
        check()
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o644, dir_fd=parent)
        try:
            check()
            os.fchown(descriptor, *io.root_owner)
            check()
            os.fchmod(descriptor, 0o644)
            with os.fdopen(descriptor, 'wb', buffering=0, closefd=False) as stream:
                check()
                if stream.write(data) != len(data):
                    raise FenceRefused()
                os.fsync(descriptor)
            check()
            os.replace(pending, RECORD, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
            check()
        finally:
            os.close(descriptor)
