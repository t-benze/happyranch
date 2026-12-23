#!/usr/bin/env python3
"""Inspect or install authoring storage on a stopped classic or pending org."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.migrate_workflow_submission_schema import (  # noqa: E402
    _lifecycle_snapshot, resolve_org_database,
)
from scripts.setup_sequential_venue import _checkpoint_observation  # noqa: E402
from runtime.infrastructure.org_access_fence import org_access  # noqa: E402
from runtime.infrastructure.workflow_schema import (  # noqa: E402
    _coding_org_identity, _execute_ddl, inspect_sequential_install,
)
from runtime.infrastructure.workflow_sequential_schema import AUTHOR_DDL, AUTHOR_TABLES, sequential_tables  # noqa: E402
from runtime.runtime import daemon_home  # noqa: E402
from runtime.workflows.sequential_history import read_sequential_layout  # noqa: E402


def _offline(runtime_root: Path) -> tuple:
    snapshot = _lifecycle_snapshot(runtime_root)
    if (any(item[1] is not None for item in snapshot if item[0] in ('daemon.pid', 'daemon.port'))
            or not any(item[0] == 'runtimes.yaml' and item[1] is not None for item in snapshot)):
        raise ValueError('workflow_pending_daemon_stop_unproven')
    # Same no-follow, noncreating flock observation as daemon.sh stop. This
    # observation is not arbitrary-start exclusion: the operator maintains that.
    path = daemon_home() / 'daemon.lock'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        lock = None
    else:
        try:
            info, named = os.fstat(fd), path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino)):
                raise ValueError('workflow_pending_daemon_lock_invalid')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock = (info.st_dev, info.st_ino)
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return snapshot, lock


def _verify(conn: sqlite3.Connection, org: str) -> None:
    layout = read_sequential_layout(conn)
    if not layout.sequential or layout.schema_version != 2 or layout.ownership != 2:
        raise ValueError('workflow_pending_requires_sequential_schema2')
    _check(layout.pending or layout.coding, 'classic_coding_or_pending_required')
    if [tuple(row) for row in conn.execute('SELECT version FROM workflow_seq_schema_versions')] != [(2,)]:
        raise ValueError('workflow_pending_marker_invalid')
    # Preserve engine-1/retained compatibility; do not run the new engine's
    # lifetime logical replay as migration authority over historical rows.
    for table in ('workflow_seq_runs', 'workflow_task_ownership'):
        if conn.execute(f'SELECT 1 FROM {table} WHERE org_slug!=? LIMIT 1', (org,)).fetchone():
            raise ValueError('workflow_pending_org_conflict')
    if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
        raise ValueError('workflow_pending_foreign_key_conflict')
    if layout.pending:
        # Composite keys include the source: each direction is exact per source.
        # Equal counts could hide a missing key paired with an extra key.
        expected = ('SELECT initiator_task_id,notification_id FROM workflow_seq_inbox EXCEPT '
                    'SELECT initiator_task_id,notification_id FROM workflow_seq_consumed_notifications')
        actual = 'SELECT initiator_task_id,notification_id FROM workflow_seq_pending'
        for left, right in ((actual, expected), (expected, actual)):
            if conn.execute(f'SELECT * FROM ({left}) EXCEPT SELECT * FROM ({right}) LIMIT 1').fetchone():
                raise ValueError('workflow_pending_key_conflict')


def _check(condition, code):
    if not condition:
        raise ValueError('workflow_author_' + code)


def _hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _inspect(conn, path, org):
    identity = _coding_org_identity(conn, expected_org_slug=org, expected_path=str(path))
    _verify(conn, org)
    _check(conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity')
    _check(not conn.execute('SELECT 1 FROM workflow_seq_definitions WHERE rowid=-1').fetchone(), 'sentinel')
    # A negative maximum would eventually allocate the reserved -1 on append.
    maximum = conn.execute('SELECT max(rowid) FROM workflow_seq_definitions').fetchone()[0]
    _check(maximum is None or maximum >= 0, 'sentinel')
    layout = inspect_sequential_install(conn, expected_org_slug=org)
    _check(layout.authoring != 2, "target_unsupported")
    # Compare the complete typed sequence, including original rowids. Pending
    # is WITHOUT ROWID and ordered by its exact composite key.
    digest = hashlib.sha256()
    for table in (*sequential_tables(2, pending=layout.pending), 'workflow_task_ownership'):
        projection, order = ('*', '1,2') if table == 'workflow_seq_pending' else ('rowid,*', 'rowid')
        count = 0
        for row in conn.execute(f'SELECT {projection} FROM {table} ORDER BY {order}'):
            digest.update(repr(tuple(row)).encode() + b'\n')
            count += 1
        digest.update(f'{table}:{count}\n'.encode())
    return bool(layout.authoring), identity, digest.digest()


def migrate(runtime_root: Path, org: str, *, apply=False, confirm_cooperative_offline=False,
            backup: Path | None = None):
    _check(runtime_root.is_absolute() and runtime_root.resolve(strict=True) == runtime_root, 'runtime_alias')
    _check(not apply or confirm_cooperative_offline, 'exclusion_required')
    offline = _offline(runtime_root)
    path = resolve_org_database(runtime_root, org)
    observation = _checkpoint_observation(path)

    def stable():
        _check(_offline(runtime_root) == offline and resolve_org_database(runtime_root, org) == path,
               'source_changed')

    def inspect():
        before = _checkpoint_observation(path)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            result = _inspect(conn, path, org)
        stable()
        _check(_checkpoint_observation(path) == before, 'source_changed')
        return result

    installed, identity, digest = inspect()
    if installed or not apply:
        return dict(org=org, changed=False, action='verified' if installed else 'migration_required')
    _check(backup is not None and backup != path, 'backup_required')
    evidence = _checkpoint_observation(backup)
    _check(_hash(backup) == _hash(path), 'backup_mismatch')
    with org_access(path.parent, exclusive=True):
        stable()
        _check(_checkpoint_observation(path) == observation and _checkpoint_observation(backup) == evidence,
               'source_changed')
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=1)) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('BEGIN IMMEDIATE')
            try:
                _check(_inspect(conn, path, org) == (False, identity, digest), 'source_changed')
                _execute_ddl(conn, AUTHOR_DDL)
                _check(_inspect(conn, path, org) == (True, identity, digest), 'target_changed')
                for table in AUTHOR_TABLES:
                    _check(not conn.execute(f'SELECT 1 FROM {table}').fetchone(), 'target_not_empty')
                stable()
                _check(_checkpoint_observation(backup) == evidence, 'backup_changed')
            except BaseException:
                conn.rollback()
                raise
            try:
                conn.commit()
            except BaseException as exc:
                raise RuntimeError('workflow_author_commit_uncertain') from exc
        try:
            _check(inspect() == (True, identity, digest), 'target_changed')
        except BaseException as exc:
            raise RuntimeError('workflow_author_commit_uncertain') from exc
    return dict(org=org, changed=True, action='migrated')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, required=True)
    parser.add_argument('--org', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--confirm-cooperative-offline', action='store_true')
    try:
        print(json.dumps(migrate(**vars(parser.parse_args())), sort_keys=True))
    except (ValueError, RuntimeError, sqlite3.Error, OSError):
        print('Migration unverified. Keep stopped and inspect before any further action.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
