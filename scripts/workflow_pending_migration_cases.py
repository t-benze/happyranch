"""Private copies through the actual operator migration; existing schema venue."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from typing import Any, Iterator
from unittest.mock import patch

from scripts import migrate_workflow_pending_layout as owner
from scripts.workflow_pending_layout_cases import _classic_fixture, _equal
from scripts.workflow_run_baseline import _batch, _finish, _source
from runtime.workflows.sequential_history import read_sequential_history
from runtime.infrastructure.workflow_sequential_schema import SEQUENTIAL_PENDING_OBJECTS


@contextmanager
def _copy(conn: sqlite3.Connection) -> Iterator[tuple[Path, Path, Path]]:
    with tempfile.TemporaryDirectory(prefix='pending-migration-', dir=os.environ.get('TMPDIR')) as temporary:
        root = Path(temporary).resolve()
        home = root / 'daemon-home'
        home.mkdir()
        (root / 'happyranch.yaml').write_text('schema_version: 2\ntype: multi-org-runtime\n')
        org = root / 'orgs' / 'scratch' / 'org'
        org.mkdir(parents=True)
        (org / 'teams.yaml').write_text('teams: []\n')
        (home / 'runtimes.yaml').write_text(json.dumps(dict(active=str(root), registered=[str(root)])))
        path = org.parent / 'happyranch.db'
        with sqlite3.connect(path) as target:
            conn.backup(target)
            target.execute('PRAGMA journal_mode=DELETE')
        with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(home)):
            yield root, home, path


def _files(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def _snapshot(ns: dict[str, Any], path: Path) -> tuple:
    with sqlite3.connect(path) as conn:
        return ns['storage_snapshot'](conn)


def _apply(root: Path) -> dict:
    return owner.migrate(root, 'scratch', apply=True, confirm_cooperative_offline=True)


def _refuse(call: Any, code: str | None = None) -> None:
    try:
        call()
    except (ValueError, OSError, sqlite3.Error) as exc:
        if code is not None:
            assert str(exc) == code, (str(exc), code)
    else:
        raise AssertionError('migration accepted invalid input: ' + str(code))


def _preserved(ns: dict[str, Any], before: tuple, path: Path) -> None:
    after = _snapshot(ns, path)
    # Existing snapshot has independent schema and complete typed row values.
    # Compare original schema/rows directly; only the named literal suffix adds.
    assert set(before[0]) <= set(after[0]), 'changed original schema'
    assert {row[1] for row in set(after[0]) - set(before[0])} == SEQUENTIAL_PENDING_OBJECTS
    for name, value in before[1].items():
        assert after[1][name] == value, ('changed original storage', name)


def _case(ns: dict[str, Any], f: Any, name: str) -> None:
    with _copy(f.conn) as (root, home, path):
        before = _snapshot(ns, path)
        files = _files(root)
        command = [sys.executable, 'scripts/migrate_workflow_pending_layout.py', '--runtime-root', str(root), '--org', 'scratch']
        result = subprocess.run(command, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == dict(org='scratch', layout='classic', changed=False, action='migration_required')
        assert _files(root) == files, 'default check wrote files'
        _refuse(lambda: owner.migrate(root, 'scratch', apply=True),
                'workflow_pending_cooperative_offline_confirmation_required')
        assert _snapshot(ns, path) == before
        assert _apply(root) == dict(org='scratch', layout='pending', changed=True, action='migrated')
        _preserved(ns, before, path)
        with sqlite3.connect(path) as conn:
            _equal(conn)
            assert owner._verify(conn, 'scratch') is True
        files, migrated = _files(root), _snapshot(ns, path)
        assert _apply(root)['changed'] is False
        assert owner.migrate(root, 'scratch')['action'] == 'verified'
        assert _files(root) == files and _snapshot(ns, path) == migrated, 'rerun wrote storage'
        # The original reader from main is supplied by the final exact-head job.
        old_root = os.environ.get('PR2_OLD_READER_ROOT')
        if old_root:
            code = ('import sqlite3,sys; from runtime.workflows.sequential_history import read_sequential_layout; '
                    'read_sequential_layout(sqlite3.connect(sys.argv[1]))')
            old = subprocess.run([sys.executable, '-c', code, str(path)], cwd=old_root,
                                 text=True, capture_output=True, env=dict(os.environ, PYTHONPATH=old_root))
            assert old.returncode != 0 and 'workflow_seq_complete_layout_mismatch' in old.stderr, old.stderr
            print('PASS migration older reader refuses migrated layout', name, flush=True)
        print('PASS migration', name, 'default zero writes; exact keys; old rows unchanged; idempotent zero writes', flush=True)


def _rollback(ns: dict[str, Any], f: Any) -> None:
    original = owner._verify
    for mode in ('mismatch', 'interrupt'):
        with _copy(f.conn) as (root, _, path):
            before = _snapshot(ns, path)
            count = 0
            def checked(conn: sqlite3.Connection, org: str) -> bool:
                nonlocal count
                count += 1
                if count == 3:
                    if mode == 'interrupt':
                        raise KeyboardInterrupt('private precommit interruption')
                    missing = conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_pending LIMIT 1').fetchone()
                    extra = conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_consumed_notifications LIMIT 1').fetchone()
                    assert missing is not None and extra is not None
                    old_count = conn.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0]
                    conn.execute('DELETE FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?', missing)
                    conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', extra)
                    assert conn.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0] == old_count
                return original(conn, org)
            with patch.object(owner, '_verify', checked):
                if mode == 'interrupt':
                    try:
                        _apply(root)
                    except KeyboardInterrupt:
                        pass
                    else:
                        raise AssertionError('precommit interruption was swallowed')
                else:
                    _refuse(lambda: _apply(root), 'workflow_pending_key_conflict')
            assert count == 3 and _snapshot(ns, path) == before, 'failed migration escaped rollback'
            print('PASS migration rollback', mode, 'all rows and schema identical', flush=True)


def run_migration_cases(ns: dict[str, Any]) -> None:
    # Empty org; no product rows, unlike the richer source fixture below.
    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as temporary:
        db = _classic_fixture(Path(temporary) / 'empty.db', expected_org_slug='scratch')
        try:
            _case(ns, type('Fixture', (), dict(conn=db._conn))(), 'empty')
        finally:
            db.close()
    with patch.dict(ns, initialize_fresh_org_database=_classic_fixture):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            for index in range(3):
                _source(f, 'migration-source-' + str(index))
                for batch in range(2 if index == 2 else 1):
                    _batch(ns, f, 'migration-%d-%d' % (index, batch))
                    _finish(ns, f)
                    if index > 0 and batch == 0:
                        sid = 'migration-consume-' + str(index)
                        ns['s5newsession'](f, sid)
                        ns['s5page'](f, sid, write=True)
                        ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
            _case(ns, f, 'three-sources-consumed-unconsumed-mixed')
            _rollback(ns, f)
            # Retained operational rows remain SQL-valid and equally unsupported;
            # migration installs storage only, never reinterprets old business data.
            f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                ('migration-retained', 'scratch', 'release/happyranch/coding', 1, 'founder',
                 'migration-retained', 'a' * 64, b'{}', 'b' * 64, '2026-12-03T00:00:00+00:00'))
            f.conn.commit()
            code = 'workflow_coding_data_unsupported: workflow_coding_mappings'
            _refuse(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), code)
            _case(ns, f, 'retained-preservation')
            with _copy(f.conn) as (root, home, path):
                _apply(root)
                with sqlite3.connect(path) as conn:
                    conn.row_factory = sqlite3.Row
                    _refuse(lambda: read_sequential_history(conn, expected_org_slug='scratch'), code)
                for name, content, cause in (
                    ('daemon.port', '1', 'daemon_offline_port_present; use documented stop/status before explicit migration'),
                    ('daemon.pid', str(os.getpid()), 'daemon_offline_pid_live; stop the daemon before migration'),
                ):
                    (home / name).write_text(content)
                    _refuse(lambda: owner.migrate(root, 'scratch'), cause)
                    (home / name).unlink()
                    assert owner.migrate(root, 'scratch')['action'] == 'verified'
                lock = home / 'daemon.lock'
                with lock.open('wb') as stream:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    _refuse(lambda: owner.migrate(root, 'scratch'))
                alias = root / 'runtime-alias'
                alias.symlink_to(root, target_is_directory=True)
                _refuse(lambda: owner.migrate(alias, 'scratch'), 'workflow_pending_runtime_alias_refused')
                before = _snapshot(ns, path)
                with sqlite3.connect(path) as conn:
                    conn.execute('DROP INDEX workflow_seq_evidence_run')
                damaged = _snapshot(ns, path)
                _refuse(lambda: owner.migrate(root, 'scratch'), 'workflow_seq_complete_layout_mismatch')
                assert _snapshot(ns, path) == damaged and damaged != before
                print('PASS migration partial shape and lifecycle/path refusal', flush=True)
