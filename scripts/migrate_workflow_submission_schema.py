#!/usr/bin/env python3
"""Shared org-path and stopped-lifecycle observations; migration is retired."""
from __future__ import annotations

import os
import re
import stat
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.migrate_workflow_draft_schema import resolve_org_database as _resolve_draft_database  # noqa: E402
from runtime.runtime import daemon_home  # noqa: E402


def resolve_org_database(runtime_root: Path, slug: str) -> Path:
    if runtime_root.is_symlink():
        raise ValueError('runtime_root_symlink_refused')
    return _resolve_draft_database(runtime_root, slug)


def _lifecycle_snapshot(runtime_root: Path) -> tuple:
    """Bounded existing lifecycle observation; no socket, stop, or new protocol.

    daemon.sh stop removes PID/port files. Any remaining port or live/unknown
    PID refuses. Missing lifecycle files describe current stopped controls only
    with the operator's complete maintained cooperative offline exclusion. They
    certify neither historical shutdown nor arbitrary-start exclusion. Readiness
    checks and validated G replay do not call this owner.
    """
    home = daemon_home()
    if not home.is_absolute() or home.is_symlink() or not home.is_dir():
        raise ValueError('daemon_offline_observation_unavailable; establish configured daemon home and stopped state')
    values = []
    for name in ('daemon.pid', 'daemon.port', 'runtimes.yaml'):
        path = home / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            values.append((name, None))
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536:
            raise ValueError(f'daemon_offline_observation_invalid: {name}')
        with path.open('rb') as file:
            opened = os.fstat(file.fileno())
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError('daemon_offline_observation_changed')
            raw = file.read(65537)
        after = path.stat()
        if len(raw) > 65536 or (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode) != (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode):
            raise ValueError('daemon_offline_observation_changed')
        values.append((name, info.st_dev, info.st_ino, info.st_mtime_ns, raw))
        if name == 'daemon.port':
            raise ValueError('daemon_offline_port_present; use documented stop/status before explicit migration')
        if name == 'daemon.pid':
            if re.fullmatch(rb'[1-9][0-9]{0,9}\n?', raw) is None:
                raise ValueError('daemon_offline_pid_malformed')
            try:
                os.kill(int(raw), 0)
            except ProcessLookupError:
                pass
            except OSError as exc:
                raise ValueError('daemon_offline_pid_unknown') from exc
            else:
                raise ValueError('daemon_offline_pid_live; stop the daemon before migration')
        if name == 'runtimes.yaml':
            registry = yaml.safe_load(raw)
            if (not isinstance(registry, dict) or set(registry) != {'active', 'registered'}
                    or not isinstance(registry['registered'], list)
                    or any(not isinstance(p, str) or not Path(p).is_absolute() for p in registry['registered'])
                    or (registry['active'] is not None and (not isinstance(registry['active'], str)
                        or registry['active'] not in registry['registered']))
                    or str(runtime_root.resolve()) not in registry['registered']):
                raise ValueError('daemon_offline_runtime_registration_invalid')
    return tuple(values)
