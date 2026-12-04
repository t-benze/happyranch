#!/usr/bin/env python3
"""Check or explicitly migrate a cooperatively stopped org's pending layout.

The complete target includes its partial native live-child index; generic
startup never installs it on an existing organization.

No daemon caller or startup upgrade. Exit 0 verified, 1 refused, 2 usage.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.migrate_workflow_submission_schema import (  # noqa: E402
    _lifecycle_snapshot, resolve_org_database,
)
from scripts.setup_sequential_venue import _checkpoint_observation  # noqa: E402
from runtime.infrastructure.workflow_schema import _coding_org_identity, _execute_ddl  # noqa: E402
from runtime.infrastructure.workflow_sequential_schema import CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL  # noqa: E402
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


def _verify(conn: sqlite3.Connection, org: str) -> bool:
    layout = read_sequential_layout(conn)
    if not layout.sequential or layout.schema_version != 2 or layout.ownership != 2:
        raise ValueError('workflow_pending_requires_sequential_schema2')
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
    return layout.pending


def migrate(runtime_root: Path, org: str, *, apply: bool = False,
            confirm_cooperative_offline: bool = False) -> dict:
    if apply and not confirm_cooperative_offline:
        raise ValueError('workflow_pending_cooperative_offline_confirmation_required')
    if not runtime_root.is_absolute() or runtime_root.resolve(strict=True) != runtime_root:
        raise ValueError('workflow_pending_runtime_alias_refused')
    offline = _offline(runtime_root)
    path = resolve_org_database(runtime_root, org)
    observation = _checkpoint_observation(path)
    # Immutable read-only admission creates no WAL/SHM/journal, checkpoint, lock
    # file or schema object. Nonempty recovery data is refused above.
    conn = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        identity = _coding_org_identity(conn, expected_org_slug=org, expected_path=str(path))
        pending = _verify(conn, org)
    finally:
        conn.close()

    def stable() -> None:
        if _offline(runtime_root) != offline or resolve_org_database(runtime_root, org) != path:
            raise ValueError('workflow_pending_source_changed')

    stable()
    if _checkpoint_observation(path) != observation:
        raise ValueError('workflow_pending_source_changed')
    if not apply or pending:
        return dict(org=org, layout='pending' if pending else 'classic', changed=False,
                    action='verified' if pending else 'migration_required')
    from runtime.infrastructure.org_access_fence import org_access
    with org_access(path.parent, exclusive=True):
        stable()
        if _checkpoint_observation(path) != observation:
            raise ValueError('workflow_pending_source_changed')
        conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=1.0)
        try:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('BEGIN IMMEDIATE')
            if _coding_org_identity(conn, expected_org_slug=org, expected_path=str(path)) != identity:
                raise ValueError('workflow_pending_source_changed')
            if _verify(conn, org):
                raise ValueError('workflow_pending_source_changed')
            _execute_ddl(conn, CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL)
            conn.execute('INSERT INTO workflow_seq_pending(initiator_task_id,notification_id) '
                         'SELECT initiator_task_id,notification_id FROM workflow_seq_inbox EXCEPT '
                         'SELECT initiator_task_id,notification_id FROM workflow_seq_consumed_notifications')
            if not _verify(conn, org):
                raise ValueError('workflow_pending_target_mismatch')
            stable()
            if _coding_org_identity(conn, expected_org_slug=org, expected_path=str(path)) != identity:
                raise ValueError('workflow_pending_source_changed')
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    return dict(org=org, layout='pending', changed=True, action='migrated')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, required=True)
    parser.add_argument('--org', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--confirm-cooperative-offline', action='store_true',
                        help='Operator maintains exclusion of every daemon/start/writer throughout apply.')
    args = parser.parse_args()
    try:
        result = migrate(args.runtime_root, args.org, apply=args.apply,
                         confirm_cooperative_offline=args.confirm_cooperative_offline)
    except (ValueError, OSError, sqlite3.Error):
        print('workflow_pending_migration_refused; inspect stopped-state, path, layout and key integrity', file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
