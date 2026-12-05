"""Suite-owned, unprivileged disk images; never mount or detach a user's disk."""
from __future__ import annotations

import os
import plistlib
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
    mount.mkdir()
    receipt.update(status='NOT RUN', filesystem=filesystem, size=size, cleanup='pending')
    attach_attempted = False
    try:
        _hdiutil(['create', '-size', size, '-fs', filesystem, '-type', 'UDIF',
                  '-layout', 'NONE', '-volname', 'HRSAVEPROBE', str(image)], receipt)
        attach_attempted = True
        _hdiutil(['attach', '-nobrowse', '-noautoopen', '-owners', 'on', '-mountpoint', str(mount), '-plist', str(image)], receipt)
        if not os.path.ismount(mount):
            raise RuntimeError('attachment image did not mount at its owned path')
        receipt['status'] = 'mounted'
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
