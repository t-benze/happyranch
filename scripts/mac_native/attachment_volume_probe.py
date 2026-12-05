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


def _hdiutil(arguments: list[str]) -> bytes:
    result = subprocess.run(['/usr/bin/hdiutil', *arguments], capture_output=True, timeout=30, check=False)
    if result.returncode or len(result.stdout) > 1024 * 1024:
        raise RuntimeError('hdiutil ' + arguments[0] + ' failed')
    return result.stdout


def _devices(image: Path) -> list[str]:
    info = plistlib.loads(_hdiutil(['info', '-plist']))
    devices = []
    for row in info.get('images', []):
        if row.get('image-path') == str(image):
            devices += [entity['dev-entry'] for entity in row.get('system-entities', []) if 'dev-entry' in entity]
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
        _hdiutil(['create', '-size', size, '-fs', filesystem, '-type', 'UDRW', '-volname', 'HRSaveProbe', str(image)])
        attach_attempted = True
        _hdiutil(['attach', '-nobrowse', '-noautoopen', '-owners', 'on', '-mountpoint', str(mount), '-plist', str(image)])
        if not os.path.ismount(mount):
            raise RuntimeError('attachment image did not mount at its owned path')
        receipt['status'] = 'mounted'
        yield mount
    finally:
        # Reconcile even a timed-out/failed attach by its exact image path.
        try:
            devices = _devices(image) if attach_attempted else []
            receipt['detach_attempts'] = []
            for device in devices:
                if device not in _devices(image):
                    continue
                receipt['detach_attempts'].append(device)
                _hdiutil(['detach', device])
            if attach_attempted and (_devices(image) or os.path.ismount(mount)):
                raise RuntimeError('attachment image remains attached')
            image.unlink(missing_ok=True)
            receipt['cleanup'] = 'detached and image deleted'
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            (root / 'attachment-cleanup-uncertain').touch()
            receipt['cleanup'] = 'uncertain; image and scratch preserved'
            raise
