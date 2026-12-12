"""Non-signalling, fail-closed Linux proof for shared retained-job settlement."""
from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from runtime.daemon.job_fence_observation import observe_job_fences
from runtime.daemon.job_guardian import read_process_record


def _record_absence(org_root: Path, job_id: str) -> tuple:
    """Only leaf ENOENT below the same real directories is absence evidence."""
    if org_root.resolve(strict=True) != org_root:
        raise ValueError('unsafe_job_parent')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with_parent = os.open(org_root, flags)
    try:
        parent = os.open('jobs', flags, dir_fd=with_parent)
        try:
            identities = []
            for fd, path in ((with_parent, org_root), (parent, org_root / 'jobs')):
                value = os.fstat(fd)
                fresh = path.lstat()
                if not stat.S_ISDIR(fresh.st_mode) or (value.st_dev, value.st_ino) != (fresh.st_dev, fresh.st_ino):
                    raise ValueError('job_parent_changed')
                identities.append((value.st_dev, value.st_ino, value.st_mode, value.st_uid))
            try:
                os.stat(f'{job_id}.err.process.json', dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return tuple(identities)
            raise ValueError('job_record_present')
        finally:
            os.close(parent)
    finally:
        os.close(with_parent)


def prove_prior_boot_job_dead(db: Any, org_root: Path, job_id: str,
                             start: tuple[int, str], *, deadline: float) -> dict | None:
    """Native audit ordering binds a missing-record execution to an older boot.

    Bound candidates before filtering, and bytes before decoding. This shares
    the retained proof's 2s/16MiB envelope, including the caller's start lookup.
    Local history and the kernel proc source have the recorded proof's trust
    boundary; copied or fabricated history is not authenticated host evidence.
    """
    if sys.platform != 'linux' or not job_id.startswith('JOB-') or not job_id[4:].isdecimal():
        return None
    remaining = 16 * 1024 * 1024

    def charge(size: int) -> None:
        nonlocal remaining
        remaining -= size
        if remaining < 0 or time.monotonic() >= deadline:
            raise ValueError('death_observation_exhausted')

    def boot_id() -> str:
        charge(0)
        with Path('/proc/sys/kernel/random/boot_id').open('rb') as stream:
            raw = stream.read(129)
        charge(len(raw))
        value = raw.decode('ascii').strip()
        if len(raw) > 128 or str(uuid.UUID(value)) != value:
            raise ValueError('boot_unavailable')
        return value

    try:
        charge(0)
        absence = _record_absence(org_root, job_id)
        boot = boot_id()
        # The existing action index orders its rowid tie-breaker. LIMIT applies
        # before JSON/UUID/different-boot filtering, including malformed rows.
        rows = db.fetch_all_readonly("""SELECT id,
            CASE WHEN length(CAST(payload AS BLOB)) <= 65536 THEN payload END AS payload,
            length(CAST(payload AS BLOB)) AS payload_bytes
            FROM audit_log INDEXED BY idx_audit_log_action
            WHERE action='task_scratch_report' AND id>? ORDER BY id LIMIT 64""", (start[0],))
        charge(0)  # Never accept a late SQLite result.
        # fetchall has returned the entire bounded batch. Charge and validate
        # every payload even when its first row already supplies a witness.
        for row in rows:
            size = row['payload_bytes']
            if size is None:  # A report without payload is an unusable candidate.
                continue
            if type(size) is not int or size > 65536:
                return None
            charge(size)
        witness = None
        for row in rows:
            try:
                payload = json.loads(row['payload'])
                value = payload.get('boot_id') if isinstance(payload, dict) else None
                if not isinstance(value, str) or str(uuid.UUID(value)) != value:
                    continue
            except (ValueError, TypeError, RecursionError):
                continue
            charge(0)
            if value != boot:
                witness = (row['id'], value)
                break
        if witness is None or boot_id() != boot or _record_absence(org_root, job_id) != absence:
            return None
        charge(0)
        return dict(source='audit_prior_boot', start=start, witness=witness,
                    boot_id=boot, absence=absence)
    except (OSError, ValueError, sqlite3.Error, TypeError, KeyError, RecursionError):
        return None


def prove_job_dead(home: Path, org_root: Path, job_id: str) -> dict | None:
    """A shared 2s deadline, 65536 proc entries and 16 MiB stat/boot bytes.

    Returns the exact identity to compare across admission and final recheck.
    No absence observation grants signalling, fence release or journal cleanup.
    """
    if sys.platform != 'linux' or not job_id.startswith('JOB-') or not job_id[4:].isdecimal():
        return None
    deadline = time.monotonic() + 2
    remaining = 16 * 1024 * 1024

    def read(path: Path, limit: int) -> str:
        nonlocal remaining
        if time.monotonic() >= deadline or remaining < limit + 1:
            raise ValueError('death_observation_exhausted')
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        remaining -= len(raw)
        if len(raw) > limit or time.monotonic() >= deadline:
            raise ValueError('death_observation_exhausted')
        return raw.decode('ascii')

    def fields(pid: str) -> list[str]:
        raw = read(Path('/proc') / pid / 'stat', 4096)
        head, separator, tail = raw.rpartition(')')
        parts = tail.split()
        if not separator or head.split(' (', 1)[0] != pid or len(parts) < 20:
            raise ValueError('process_stat_unavailable')
        # Validate all fields consumed below even for unrelated processes.
        for index in (2, 3, 19):
            if int(parts[index]) < 0:
                raise ValueError('process_stat_unavailable')
        return parts

    try:
        path = org_root / 'jobs' / f'{job_id}.err.process.json'
        identity = read_process_record(path, job_id)
        if 'scope' in identity:
            from runtime.daemon.job_scope import job_scope_empty
            if not job_scope_empty(identity, deadline=deadline):
                return None
        boot = read(Path('/proc/sys/kernel/random/boot_id'), 128).strip()
        if str(uuid.UUID(boot)) != boot:
            return None
        if identity['boot_id'] == boot:
            try:
                leader = fields(str(identity['pid']))
            except (FileNotFoundError, ProcessLookupError):
                leader = None
            if leader is not None and int(leader[19]) == identity['start_ticks']:
                return None
            # A dead/reused leader is insufficient: descendants may retain
            # either the original process group OR the original session.
            for count, entry in enumerate(Path('/proc').iterdir()):
                if count >= 65536 or time.monotonic() >= deadline:
                    return None
                if not entry.name.isdecimal():
                    continue
                try:
                    member = fields(entry.name)
                except (FileNotFoundError, ProcessLookupError):
                    continue
                if int(member[2]) == identity['pgid'] or int(member[3]) == identity['sid']:
                    return None  # Includes zombies: no guessed reaping/exit evidence.
        observation = observe_job_fences(home, org_root, [job_id], deadline=deadline)
        if observation.status != 'observed' or observation.holders:
            return None
        if (read(Path('/proc/sys/kernel/random/boot_id'), 128).strip() != boot
                or read_process_record(path, job_id) != identity
                or time.monotonic() >= deadline):
            return None
        return identity
    except (OSError, ValueError, IndexError, TypeError, KeyError, RecursionError):
        return None
