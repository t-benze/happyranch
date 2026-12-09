"""Suite-owned, unprivileged disk images; never mount or detach a user's disk."""
from __future__ import annotations

import ctypes
import os
import platform
import plistlib
import stat
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def _hdiutil(arguments: list[str], receipt: dict[str, Any]) -> bytes:
    row: dict[str, Any] = dict(subcommand=arguments[0], argv=['/usr/bin/hdiutil', *arguments],
                              exit_code=None, timeout_seconds=30, stderr='')
    receipt.setdefault('commands', []).append(row)
    try:
        result = subprocess.run(row['argv'], capture_output=True, timeout=30, check=False)
        row.update(exit_code=result.returncode,
                   stderr=result.stderr[:4096].decode(errors='replace').encode()[:4096].decode(errors='ignore'),
                   stderr_bytes=len(result.stderr), stderr_truncated=len(result.stderr) > 4096)
        if result.returncode or len(result.stdout) > 1024 * 1024:
            raise RuntimeError('hdiutil ' + arguments[0] + ' failed')
        return result.stdout
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        row['error'] = type(error).__name__
        if isinstance(error, OSError):
            row['stderr'] = str(error).encode()[:4096].decode(errors='ignore')
        if isinstance(error, subprocess.TimeoutExpired):
            raw = error.stderr or b''
            row.update(stderr=raw[:4096].decode(errors='replace').encode()[:4096].decode(errors='ignore'),
                       stderr_bytes=len(raw), stderr_truncated=len(raw) > 4096)
        raise


def _devices(image: Path, receipt: dict[str, Any]) -> list[str]:
    info = plistlib.loads(_hdiutil(['info', '-plist'], receipt))
    if not isinstance(info, dict) or not isinstance(info.get('images', []), list):
        raise ValueError('hdiutil info plist has no images array')
    devices = []
    for row in info.get('images', []):
        if not isinstance(row, dict):
            raise ValueError('hdiutil info image is not a dictionary')
        if row.get('image-path') == str(image):
            entities = row.get('system-entities', [])
            if not isinstance(entities, list) or any(not isinstance(entity, dict) for entity in entities):
                raise ValueError('hdiutil info image has no system-entities array')
            for entity in entities:
                if 'dev-entry' in entity:
                    device = entity['dev-entry']
                    if not isinstance(device, str) or not device.startswith('/dev/disk'):
                        raise ValueError('hdiutil info device entry is invalid')
                    devices.append(device)
    # Whole device first; detaching it removes its partition entries too.
    return sorted(set(devices), key=len)


def _statfs(mount: Path) -> dict[str, Any]:
    # Darwin LP64 sys/mount.h (__DARWIN_STRUCT_STATFS64). Do not call this
    # through Linux's unrelated statfs ABI; portable tests stub this OS seam.
    class StatFS(ctypes.Structure):
        _fields_ = [('f_bsize', ctypes.c_uint32), ('f_iosize', ctypes.c_int32),
                    *[(name, ctypes.c_uint64) for name in ('f_blocks', 'f_bfree', 'f_bavail', 'f_files', 'f_ffree')],
                    ('f_fsid', ctypes.c_int32 * 2),
                    *[(name, ctypes.c_uint32) for name in ('f_owner', 'f_type', 'f_flags', 'f_fssubtype')],
                    ('f_fstypename', ctypes.c_char * 16), ('f_mntonname', ctypes.c_char * 1024),
                    ('f_mntfromname', ctypes.c_char * 1024), ('f_reserved', ctypes.c_uint32 * 8)]
    if platform.system() != 'Darwin':
        raise RuntimeError('Darwin statfs requires macOS')
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, 'statfs$INODE64' if platform.machine() == 'x86_64' else 'statfs')
    function.argtypes = [ctypes.c_char_p, ctypes.POINTER(StatFS)]
    function.restype = ctypes.c_int
    value = StatFS()
    if function(os.fsencode(mount), ctypes.byref(value)):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return dict(f_fstypename=value.f_fstypename.decode(errors='replace'), f_flags=value.f_flags,
                read_only=bool(value.f_flags & 1), available_bytes=value.f_bavail * value.f_bsize)


def _mount_facts(mount: Path) -> dict[str, Any]:
    facts: dict[str, Any] = dict(effective_uid=os.geteuid(), effective_gid=os.getegid())
    for key, action in [('mount_stat', lambda: dict(uid=mount.stat().st_uid, gid=mount.stat().st_gid,
                                                   mode=oct(stat.S_IMODE(mount.stat().st_mode)))),
                        ('statfs', lambda: _statfs(mount))]:
        try:
            facts[key] = action()
        except (OSError, AttributeError, RuntimeError) as error:
            facts[key] = dict(errno=getattr(error, 'errno', None), error=type(error).__name__)
    probe = facts['write_probe'] = dict(created=False, removed=False, errno=0)
    # Unique, exclusively created own file; a failed open never removes a file.
    path = mount / '.happyranch-fixture-write-probe'
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        probe['created'] = True
        os.close(fd)
        path.unlink()
        probe['removed'] = True
    except OSError as error:
        probe['errno'] = error.errno
    return facts


def _prepare_full_volume(mount: Path, receipt: dict[str, Any]) -> None:
    # Use actual allocated bytes, not truncate/sparse space. Keep ample room for
    # preflight and existing.txt, but less than the 64 MiB generated transfer.
    before = shutil.disk_usage(mount).free
    receipt['full_volume'] = dict(available_before=before, filler_bytes=0, transfer_bytes=64 * 1024 * 1024)
    with (mount / 'fixture-filler.bin').open('xb', buffering=0) as stream:
        for _ in range(128):
            if shutil.disk_usage(mount).free <= 16 * 1024 * 1024:
                break
            stream.write(bytes(1024 * 1024))
            receipt['full_volume']['filler_bytes'] += 1024 * 1024
        os.fsync(stream.fileno())
    free = shutil.disk_usage(mount).free
    receipt['full_volume']['available_after'] = free
    if not 4 * 1024 * 1024 <= free <= 16 * 1024 * 1024:
        raise RuntimeError('APFS fixture must leave 4-16 MiB free before 64 MiB Save')


@contextmanager
def scratch(parent: Path) -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix='app-scheme-', dir=parent)).resolve()
    try:
        yield root
    finally:
        # Never recurse through a mount or erase an image whose detach was
        # uncertain. Keep this exact scratch tree for operator recovery.
        if (root / 'attachment-cleanup-uncertain').exists() or any(os.path.ismount(root / name / 'mount') or (root / name / 'disk.dmg').exists()
               for name in ('attachment-full-volume', 'attachment-unsupported-volume')):
            raise RuntimeError('attachment image cleanup uncertain; preserved scratch: ' + str(root))
        shutil.rmtree(root)


@contextmanager
def volume(root: Path, name: str, filesystem: str, size: str, receipt: dict[str, Any]) -> Iterator[Path]:
    folder = root / name
    folder.mkdir()
    image, mount = folder / 'disk.dmg', folder / 'mount'
    mount.mkdir(mode=0o700)
    receipt['mount_before_attach'] = dict(uid=mount.stat().st_uid, gid=mount.stat().st_gid, mode=oct(stat.S_IMODE(mount.stat().st_mode)))
    receipt.update(status='NOT RUN', filesystem=filesystem, size=size, cleanup='pending')
    attach_attempted = False
    try:
        _hdiutil(['create', '-size', size, '-fs', filesystem, '-type', 'UDIF',
                  '-layout', 'GPTSPUD' if filesystem == 'APFS' else 'NONE', '-volname', 'HRSAVEPROBE', str(image)], receipt)
        attach_attempted = True
        _hdiutil(['attach', '-nobrowse', '-noautoopen', '-readwrite', '-owners', 'off', '-mountpoint', str(mount), '-plist', str(image)], receipt)
        if not os.path.ismount(mount):
            raise RuntimeError('attachment image did not mount at its owned path')
        receipt['status'] = 'mounted'
        facts = receipt['mount_facts'] = _mount_facts(mount)
        if facts['statfs'].get('read_only') is not False or not facts['write_probe']['removed']:
            raise RuntimeError('attachment fixture is not writable; see mount_facts')
        expected = 'apfs' if filesystem == 'APFS' else 'msdos' if filesystem == 'FAT32' else 'hfs'
        if facts['statfs'].get('f_fstypename') != expected:
            raise RuntimeError('attachment fixture filesystem mismatch; see mount_facts')
        if filesystem == 'APFS':
            _prepare_full_volume(mount, receipt)
        yield mount
    finally:
        # Reconcile even a timed-out/failed attach by its exact image path.
        try:
            devices = _devices(image, receipt) if attach_attempted else []
            receipt['detach_attempts'] = []
            for device in devices:
                if device not in _devices(image, receipt):
                    continue
                receipt['detach_attempts'].append(device)
                _hdiutil(['detach', device], receipt)
            if attach_attempted and (_devices(image, receipt) or os.path.ismount(mount)):
                raise RuntimeError('attachment image remains attached')
            image.unlink(missing_ok=True)
            receipt['cleanup'] = 'detached and image deleted'
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            (root / 'attachment-cleanup-uncertain').touch()
            receipt['cleanup'] = 'uncertain; image and scratch preserved'
            raise
