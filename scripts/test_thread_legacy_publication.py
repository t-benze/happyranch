"""P5-B real legacy/guest HTTP and SQLite checks in the retained private venue.

Run: uv run --frozen python scripts/test_thread_legacy_publication.py -v
No live configuration, retired suite, provider or production daemon is used.
"""
from __future__ import annotations

import asyncio
import fcntl
import json
import os
import signal
import subprocess
import sqlite3
from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import tempfile
import unittest
import httpx
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_thread_file_lifecycle  # isolate HOME before any runtime imports
from test_agent_retirement import fixture, PREFIX
from test_thread_file_service import configuration, Fixture
from runtime.infrastructure.thread_file_capacity import UploadConfiguration
from runtime.infrastructure.thread_file_operations import UploadOwner, UploadDestination
from runtime.infrastructure.thread_message_operations import ThreadMessageOperations, install_send_schema
from runtime.infrastructure.shared_artifact_service import SharedArtifactService
from runtime.infrastructure.artifact_store import ArtifactStore
from test_thread_file_recovery import cold_proof, open_service
from uuid import uuid4
from runtime.models import ThreadRecord, TaskRecord, TaskStatus


class LegacyChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix='p5-legacy-')
        self.addCleanup(self.tmp.cleanup)
        self.venue = fixture(Path(self.tmp.name) / 'venue')
        self.org, self.client = await self.venue.__aenter__()
        self.addAsyncCleanup(self.venue.__aexit__, None, None, None)
        self.mcp = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.client._transport.app, client=('127.0.0.1', 1234)),
            base_url=f'http://127.0.0.1:{self.org.settings.daemon_port}')
        self.addAsyncCleanup(self.mcp.aclose)
        self.db = self.org.db
        self.service = self.org.thread_file_uploads
        self.service.configuration = configuration(limit=1024)
        Fixture.refresh(self.service)
        self.db.insert_thread(ThreadRecord(id='THR-1', subject='Synthetic existing thread'))

    def usage(self) -> list[dict]:
        return [dict(row) for row in self.db.execute("SELECT * FROM thread_file_usage_v1 WHERE usage_id LIKE 'legacy:%'")]

    async def upload(self, data: bytes = b'abc') -> object:
        return await self.client.post(PREFIX + '/threads/THR-1/attachments?agent=founder',
                                      files={'file': ('ordinary.txt', data, 'text/plain')})

    async def compose(self, data: bytes = b'abc') -> object:
        return await self.client.post(PREFIX + '/threads',
            data={'body': json.dumps(dict(subject='Synthetic legacy', recipients=['founder'], body_markdown='hello'))},
            files=[('files', ('compose.txt', data, 'text/plain'))])

    async def mixed_compose(self) -> object:
        from runtime.daemon.routes.artifacts import artifact_service
        artifact_service(self.org).store.path_for('shared.txt').write_bytes(b'shared')
        return await self.client.post(PREFIX + '/threads',
            data={'body': json.dumps(dict(subject='Mixed legacy', recipients=['founder'], body_markdown='hello',
                                          attachments=[dict(artifact_name='shared.txt')]))},
            files=[('files', ('private.txt', b'abc', 'text/plain'))])

    async def agent_compose(self) -> object:
        if self.db.get_task('TASK-legacy') is None:
            self.db.insert_task(TaskRecord(id='TASK-legacy', assigned_agent='worker', team='retiring', brief='Synthetic',
                status=TaskStatus.IN_PROGRESS, current_session_id='synthetic-legacy-session'))
        self.org.sessions.set_active('TASK-legacy', 'worker', 'synthetic-legacy-session', org_slug='alpha')
        return await self.client.post(PREFIX + '/threads/compose-as-agent',
            data={'body': json.dumps(dict(subject='Agent legacy', recipients=['founder'], body_markdown='hello',
                composer='worker',task_id='TASK-legacy',session_id='synthetic-legacy-session'))},
            files=[('files', ('private.txt', b'abc', 'text/plain'))])

    async def guest(self) -> dict:
        invite = self.db.invite_thread_guest('THR-1', app_id='codex_desktop')
        return self.db.join_thread_guest(thread_id='THR-1', guest_id=invite['guest']['id'].removeprefix('guest:'),
                                        invite_code=invite['invite_code'], client_info={})

    async def rpc(self, name: str, **args: object) -> dict:
        result = await self.mcp.post(PREFIX + '/guests/mcp',
            json=dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args)))
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()['result']

    async def test_ended_guest_cleanup_releases_once(self) -> None:
        await self._ended_guest_cleanup('revoke')

    async def test_expired_guest_cleanup_releases_once(self) -> None:
        await self._ended_guest_cleanup('expiry')

    async def test_archived_guest_cleanup_releases_once(self) -> None:
        await self._ended_guest_cleanup('archive')

    async def _ended_guest_cleanup(self, ending: str) -> None:
        from datetime import datetime, timedelta, timezone
        from runtime.models import ThreadStatus
        self.service.configuration = configuration(limit=3)
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'cleanup.txt'
        source.write_bytes(b'abc')
        result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        self.assertFalse(result['isError'], result)
        if ending == 'revoke':
            self.db.revoke_thread_guest('THR-1', 'G-1')
        elif ending == 'expiry':
            self.db.execute('UPDATE thread_guests SET expires_at=? WHERE guest_id=?',
                ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), 'G-1'))
            self.db._conn.commit()
            self.db.sweep_thread_guests()
        else:
            self.db.set_thread_status('THR-1', status=ThreadStatus.ARCHIVED)
            self.db.set_thread_status('THR-1', status=ThreadStatus.OPEN)
        self.db.cleanup_ended_thread_guest_files('G-1')
        Fixture.refresh(self.service)
        usage = self.service.capacity.usage(self.service.configuration)
        self.assertEqual((usage.used_bytes, usage.reserved_bytes), (0, 0), 'ended guest deletion must release capacity')
        self.assertTrue(all(u['released'] for u in self.usage()))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        self.assertEqual((await self.upload()).status_code, 200)

    async def test_historical_unaccounted_cleanup_after_unrelated_allocation(self) -> None:
        from runtime.infrastructure.thread_file_capacity import ThreadFileCapacity
        from scripts.test_thread_file_capacity import historical_configuration
        self.service.configuration = historical_configuration()
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'historical.txt'
        for _ in range(2):
            source.write_bytes(b'abc')
            result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
            self.assertFalse(result['isError'], result)
        self.assertEqual(self.usage(), [])
        guest_rows = lambda: [row[0] for row in self.db.execute(
            "SELECT attachment_id FROM thread_scoped_attachments WHERE uploaded_by='guest:G-1'")]
        guest_ids = guest_rows()
        paths = [self.org.root / 'threads' / 'THR-1' / 'attachments' / aid for aid in guest_ids]
        self.assertEqual(len(paths), 2)
        original_unlink, attempts = os.unlink, []
        def unlink(name: object, *args: object, **kwargs: object) -> None:
            if name in guest_ids and kwargs.get('dir_fd') is not None:
                attempts.append(name)
                if len(attempts) == 2:
                    raise OSError('synthetic second unlink failure')
            original_unlink(name, *args, **kwargs)
        with patch.object(os, 'unlink', unlink):
            self.db.revoke_thread_guest('THR-1', 'G-1')
        self.assertIs(os.unlink, original_unlink)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(guest_rows(), guest_ids)
        self.assertEqual(sum(path.exists() for path in paths), 1)
        self.assertTrue(Path(joined['out_dir']).parent.exists())
        self.service.configuration = configuration(limit=1024)
        Fixture.refresh(self.service)
        self.assertEqual((await self.upload()).status_code, 200)
        unrelated_usage = self.usage()
        self.assertEqual(len(unrelated_usage), 1)
        self.assertEqual(unrelated_usage[0]['settlement'], 'complete')
        self.assertFalse(unrelated_usage[0]['released'])
        founder_id = self.db.execute(
            "SELECT attachment_id FROM thread_scoped_attachments WHERE uploaded_by='founder'").fetchone()[0]
        with patch.object(ThreadFileCapacity, 'fenced', side_effect=AssertionError('unaccounted cleanup entered capacity fence')):
            for _ in range(2):
                self.db.cleanup_ended_thread_guest_files('G-1')
        self.assertEqual(guest_rows(), [], 'historical ENOENT must not strand remaining ended-seat storage')
        self.assertFalse(any(path.exists() for path in paths))
        self.assertFalse(Path(joined['out_dir']).parent.exists())
        self.assertEqual(self.usage(), unrelated_usage)
        self.assertEqual((self.org.root / 'threads' / 'THR-1' / 'attachments' / founder_id).read_bytes(), b'abc')
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM shared_artifact_operations WHERE json_extract(metadata_json,'$.p5_guest_cleanup')=1").fetchone()[0], 0)

    async def test_guest_cleanup_sync_failure_retries_and_preserves_posted(self) -> None:
        import stat
        from runtime.infrastructure.thread_file_capacity import ThreadFileCapacity
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'cleanup.txt'
        source.write_bytes(b'abc')
        result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        posted_id = result['structuredContent']['attachment_id']
        posted = await self.rpc('post_message', guest_token=joined['guest_token'], body_markdown='hello', attachment_ids=[posted_id])
        self.assertFalse(posted['isError'])
        source.write_bytes(b'abc')
        result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        self.assertFalse(result['isError'])
        original_sync, original_release = os.fsync, ThreadFileCapacity.release_in
        attempts, releases = [], []
        def sync(fd: int) -> None:
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.assertFalse(self.db._lock._is_owned())
                self.assertFalse(self.db._conn.in_transaction)
                attempts.append(True)
                raise OSError('synthetic cleanup parent sync failure')
            original_sync(fd)
        def release(capacity: object, *args: object, **kwargs: object) -> None:
            releases.append(True)
            original_release(capacity, *args, **kwargs)
        with patch.object(ThreadFileCapacity, 'release_in', release):
            with patch.object(os, 'fsync', sync):
                self.db.revoke_thread_guest('THR-1', 'G-1')
                self.db.cleanup_ended_thread_guest_files('G-1')
                self.assertGreaterEqual(len(attempts), 2, 'absent cleanup retry must sync again')
                self.assertEqual(releases, [])
                self.assertTrue(all(not u['released'] for u in self.usage()))
                self.assertEqual(self.db.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE json_extract(metadata_json,'$.p5_guest_cleanup')=1").fetchone()[0], 1)
            self.db.cleanup_ended_thread_guest_files('G-1')
            self.db.cleanup_ended_thread_guest_files('G-1')
        self.assertEqual(len(releases), 1)
        self.assertEqual(sum(u['released'] for u in self.usage()), 1)
        self.assertEqual(self.db.execute('SELECT attachment_id FROM thread_scoped_attachments').fetchone()[0], posted_id)
        self.assertEqual((self.org.root / 'threads' / 'THR-1' / 'attachments' / posted_id).read_bytes(), b'abc')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE json_extract(metadata_json,'$.p5_guest_cleanup')=1").fetchone()[0], 0)

    async def test_configured_writers_probe_before_write_and_finalize(self) -> None:
        import stat
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'floor.txt'
        original_reserve = self.service.capacity.reserve
        original_vfs, original_sync = os.statvfs, os.fsync
        original_check = self.service.capacity.check_write
        for stage in ('write', 'finalize'):
            for name, action in (('standalone', self.upload), ('compose', self.compose),
                    ('mixed', self.mixed_compose), ('agent', self.agent_compose),
                    ('guest', lambda: self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name))):
                with self.subTest(stage=stage, writer=name):
                    source.write_bytes(b'abc')
                    low, checks = False, []
                    def reserve(*args: object, **kwargs: object) -> object:
                        nonlocal low
                        result = original_reserve(*args, **kwargs)
                        low = stage == 'write'
                        return result
                    def sync(fd: int) -> None:
                        nonlocal low
                        result = original_sync(fd)
                        if stat.S_ISREG(os.fstat(fd).st_mode) and os.fstat(fd).st_size == 3:
                            low = True
                        return result
                    def vfs(path: object) -> object:
                        result = original_vfs(path)
                        if low:
                            values = list(result); values[4] = 0
                            return os.statvfs_result(values)
                        return result
                    def check(*args: object, **kwargs: object) -> None:
                        self.assertFalse(self.db._lock._is_owned(), 'floor probe must run outside DB/publication locks')
                        checks.append(True)
                        original_check(*args, **kwargs)
                    with patch.object(self.service.capacity, 'reserve', reserve), patch.object(os, 'statvfs', vfs), \
                            patch.object(os, 'fsync', sync), patch.object(self.service.capacity, 'check_write', check):
                        result = await action()
                    if name == 'guest':
                        self.assertTrue(result['isError'], result)
                        self.assertTrue(source.exists())
                    else:
                        self.assertEqual(result.status_code, 503, result.text)
                        self.assertEqual(result.json()['detail']['code'], 'disk_capacity_unavailable')
                    self.assertEqual(len(checks), 1 if stage == 'write' else 2)
                    self.assertTrue(all(u['released'] for u in self.usage()))
                    self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        self.service.configuration = UploadConfiguration()
        source.write_bytes(b'abc')
        with patch.object(self.service.capacity, 'check_write', wraps=self.service.capacity.check_write) as checks:
            self.assertEqual((await self.upload()).status_code, 200)
            self.assertEqual((await self.compose()).status_code, 200)
            self.assertFalse((await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name))['isError'])
            self.assertEqual(checks.call_count, 6)

    async def test_absent_private_recovery_requires_parent_sync(self) -> None:
        import stat
        from runtime.daemon.lifetime_lock import acquire_daemon_lock
        home = Path(self.tmp.name) / 'proof-home'
        home.mkdir()
        dead = subprocess.Popen([sys.executable, '-c', 'pass'])
        dead.wait(timeout=10)
        (home / 'daemon.pid').write_text(str(dead.pid))
        lock = acquire_daemon_lock(home)
        self.addCleanup(os.close, lock.fd)
        self.assertTrue(lock.proof.proven)
        original_mat, original_unlink, original_sync = self.service.capacity.materialize, os.unlink, os.fsync
        removed, attempts = [], []
        def materialize(conn: object, *args: object, **kwargs: object) -> None:
            original_mat(conn, *args, **kwargs)
            if kwargs.get('complete'):
                raise OSError('synthetic publication rollback')
        def unlink(path: object, *args: object, **kwargs: object) -> None:
            result = original_unlink(path, *args, **kwargs)
            if isinstance(path, str) and path.startswith('att-'):
                removed.append(path)
            return result
        def sync(fd: int) -> None:
            if removed and stat.S_ISDIR(os.fstat(fd).st_mode):
                self.assertFalse(self.db._conn.in_transaction)
                attempts.append(True)
                raise OSError('synthetic parent sync failure')
            original_sync(fd)
        with patch.object(self.service.capacity, 'materialize', materialize), patch.object(os, 'unlink', unlink), patch.object(os, 'fsync', sync):
            with self.assertRaises(OSError):
                await self.compose()
            before = len(attempts)
            with self.assertRaisesRegex(OSError, 'synthetic parent sync failure'):
                self.db._thread_message_operations.settle(self.service, lock.proof)
            self.assertGreater(len(attempts), before, 'ENOENT recovery must retry surviving-parent fsync')
            self.assertFalse(self.usage()[0]['released'], 'failed sync must retain counted usage')
            self.assertEqual(self.db._thread_message_operations.pending(), 1)
        self.assertEqual(self.db._thread_message_operations.settle(self.service, lock.proof), 0)
        self.assertTrue(self.usage()[0]['released'])
        self.assertEqual(self.db._thread_message_operations.settle(self.service, lock.proof), 0)

    async def test_legacy_upload_and_compose_materialize_with_rows(self) -> None:
        observed = []
        original = self.service.capacity.materialize
        def materialize(conn: object, *args: object, **kwargs: object) -> None:
            if not kwargs.get('complete'):
                original(conn, *args, **kwargs)
                return
            with sqlite3.connect(self.db.db_path) as outside:
                visible = outside.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0]
            inside = conn.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0]
            self.assertEqual(inside, visible + 1, 'private publication must still be uncommitted when accounting joins')
            observed.append((inside, visible))
            original(conn, *args, **kwargs)
        with patch.object(self.service.capacity, 'materialize', materialize):
            for action in (self.upload, self.compose, self.mixed_compose, self.agent_compose):
                with self.subTest(action=action.__name__):
                    response = await action()
                    self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(observed, [(1,0), (2,1), (3,2), (4,3)])
        usage = self.usage()
        self.assertEqual(len(usage), 4, 'each legacy writer must reserve before storing')
        self.assertEqual([(u['reserved_bytes'], u['materialized_bytes'], u['settlement']) for u in usage],
                         [(0, 3, 'complete')] * 4)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 4)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_message_attachments').fetchone()[0], 4)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE operation='compose_private'").fetchone()[0], 0)

    async def test_guest_upload_post_and_source_consumption(self) -> None:
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'guest.txt'
        source.write_bytes(b'guest')
        result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        self.assertFalse(result['isError'], result)
        self.assertFalse(source.exists())
        self.assertEqual([(u['reserved_bytes'], u['materialized_bytes'], u['settlement']) for u in self.usage()], [(0, 5, 'complete')])
        attachment = result['structuredContent']
        self.assertEqual(set(attachment), {'attachment_id', 'size_bytes', 'sha256'})
        posted = await self.rpc('post_message', guest_token=joined['guest_token'], body_markdown='hello',
                                attachment_ids=[attachment['attachment_id']])
        self.assertFalse(posted['isError'], posted)
        self.assertEqual(set(posted['structuredContent']), {'seq'})
        self.assertEqual(len(self.usage()), 1, 'posting existing private refs must not reserve again')

    async def test_refusal_has_no_file_row_or_outstanding_reservation(self) -> None:
        self.service.configuration = configuration(limit=2)
        response = await self.upload()
        self.assertEqual(response.status_code, 413, response.text)
        self.assertEqual(response.json()['detail']['code'], 'attachment_quota_exceeded')
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'guest.txt'
        source.write_bytes(b'guest')
        result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        self.assertTrue(result['isError'])
        self.assertEqual(set(result), {'isError', 'content'})
        self.assertTrue(source.exists())
        self.assertEqual(self.usage(), [])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        self.assertEqual([p for p in (self.org.root / 'threads').rglob('*') if p.is_file()], [])

    async def test_failed_publication_releases_once_and_preserves_guest_source(self) -> None:
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'guest.txt'
        source.write_bytes(b'guest')
        original = self.service.capacity.materialize
        def fail(conn: object, *args: object, **kwargs: object) -> None:
            original(conn, *args, **kwargs)
            if kwargs.get('complete'):
                raise OSError('synthetic publication rollback')
        with patch.object(self.service.capacity, 'materialize', fail):
            with self.assertRaises(OSError):
                await self.compose()
            result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
            self.assertTrue(result['isError'])
        self.assertTrue(source.exists())
        self.assertEqual([(u['released'],u['reserved_bytes'],u['materialized_bytes'],u['settlement']) for u in self.usage()],
                         [(1,0,0,'released')] * 2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM thread_messages WHERE kind='message'").fetchone()[0], 0)
        self.assertEqual([p for p in (self.org.root / 'threads').rglob('*') if p.is_file()], [])

    async def test_failed_file_write_releases_legacy_and_guest(self) -> None:
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'guest.txt'
        source.write_bytes(b'guest')
        original = os.fsync
        failures = []
        def fsync(fd: int) -> None:
            info = os.fstat(fd)
            if info.st_size in (3, 5):
                failures.append(info.st_size)
                raise OSError('synthetic file fsync failure')
            original(fd)
        with patch.object(os, 'fsync', fsync):
            with self.assertRaises(OSError):
                await self.compose()
            result = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
            self.assertTrue(result['isError'])
        self.assertEqual(failures, [3, 5])
        self.assertTrue(source.exists())
        self.assertEqual([(u['released'],u['reserved_bytes'],u['materialized_bytes']) for u in self.usage()], [(1,0,0)] * 2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        self.assertEqual([p for p in (self.org.root / 'threads').rglob('*') if p.is_file()], [])

    async def test_builtin_enforced_custody_zero_file_and_legacy_shapes(self) -> None:
        self.service.configuration = UploadConfiguration.from_mapping({})
        original = self.db.private_thread_uploads
        observed = []
        @contextmanager
        def custody(*args: object, **kwargs: object) -> object:
            with original(*args, **kwargs) as batch:
                self.assertTrue(any(row["reserved_bytes"] > 0 for row in self.usage()))
                observed.append(True)
                yield batch
        self.enterContext(patch.object(self.db, 'private_thread_uploads', custody))
        result = await self.upload()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()), {'attachment_id','thread_id','display_name','size_bytes','content_type','uploaded_by'})
        self.assertTrue(all(row["settlement"] == "complete" for row in self.usage()))
        self.assertGreater(len(self.usage()), 0)

        response = await self.compose()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(set(response.json()), {'thread_id','started_at','pending_replies'})
        zero = await self.client.post(PREFIX + '/threads', json=dict(subject='zero',recipients=['founder'],body_markdown='hello'))
        self.assertEqual(zero.status_code, 200, zero.text)
        self.assertNotIn('send_id', zero.json())
        self.assertTrue(all(row["settlement"] == "complete" for row in self.usage()))
        self.assertGreater(len(self.usage()), 0)
        multipart_zero = await self.client.post(PREFIX + '/threads',
            data={'body': json.dumps(dict(subject='multipart zero',recipients=['founder'],body_markdown='hello'))},
            files={'unused': ('ignored.txt', b'ignored')})
        self.assertEqual(multipart_zero.status_code, 200, multipart_zero.text)
        self.assertEqual(set(multipart_zero.json()), {'thread_id','started_at','pending_replies'})
        audit = [row for row in self.db.get_audit_logs(multipart_zero.json()['thread_id']) if row['action']=='thread_message_sent']
        self.assertEqual(audit[0]['payload'], {'seq':1,'kind':'message'})
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'fallback.txt'
        source.write_bytes(b'guest')
        guest = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
        self.assertFalse(guest['isError'], guest)
        self.assertFalse(source.exists())
        self.assertTrue(all(row["settlement"] == "complete" for row in self.usage()))
        self.assertGreater(len(self.usage()), 0)
        self.assertEqual(observed, [True, True, True])
        fd = os.open(self.org.root / '.thread-file-writers.lock', os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)


    async def test_missing_invalid_policy_keeps_small_legacy_and_guest_paths(self) -> None:
        path = Path(self.tmp.name) / 'synthetic-upload-policy.yaml'
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'small-policy.txt'
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                if invalid:
                    path.write_text('private_thread_storage: {limit_bytes: invalid}\n')
                self.service.configuration = test_thread_file_lifecycle.read_configuration(path)
                result = await asyncio.to_thread(self.service.begin, str(uuid4()),
                    UploadOwner(actor_id='founder', kind='founder'),
                    UploadDestination(kind='thread', draft_id=str(uuid4()), thread_id='THR-1'), lambda: True,
                    display_name='large.txt', content_type=None, size_bytes=10_485_761)
                self.assertEqual(result['state'], 'checking')
                await asyncio.to_thread(self.service.cancel, result['operation_id'],
                    UploadOwner(actor_id='founder', kind='founder'), lambda: True)
                response = await self.upload(b'x' * 10_485_760)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['size_bytes'], 10_485_760)
                source.write_bytes(b'x' * 10_485_760)
                guest = await self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name)
                self.assertFalse(guest['isError'], guest)
                self.assertFalse(source.exists())
                self.assertGreater(len(self.usage()), 0)
                self.assertTrue(all(row["settlement"] == "complete" for row in self.usage()))

    async def test_mixed_legacy_guest_and_ready_send_at_bound(self) -> None:
        # Reuse the retained real two-pass upload fixture methods with this org.
        upload = object.__new__(Fixture)
        upload.a = self.service
        upload.owner = UploadOwner(actor_id='founder', kind='founder')
        upload.destination = UploadDestination(kind='thread', draft_id=str(uuid4()), thread_id='THR-1')
        joined = await self.guest()
        source = Path(joined['out_dir']) / 'race.txt'
        for round_number in range(3):
            with self.subTest(round=round_number):
                self.service.configuration = configuration(limit=(round_number + 1) * 6)
                op = await asyncio.to_thread(upload.ready, b'new')
                source.write_bytes(b'new')
                samples = []
                original_fsync = os.fsync
                def observed_fsync(fd: int) -> None:
                    # Observe actual bytes at native durability boundaries,
                    # deduplicating a Ready inode seen on both sides of rename.
                    sizes = {}
                    for path in (self.org.root / 'threads').rglob('*'):
                        try:
                            info = path.lstat()
                        except FileNotFoundError:
                            continue
                        if path.is_file():
                            sizes[info.st_dev, info.st_ino] = info.st_size
                    samples.append(sum(sizes.values()))
                    original_fsync(fd)
                with patch.object(os, 'fsync', observed_fsync):
                    legacy, guest, ready = await asyncio.gather(
                        self.compose(),
                        self.rpc('upload_attachment', guest_token=joined['guest_token'], file_name=source.name),
                        self.client.post(PREFIX + '/threads/THR-1/send', json=dict(body_markdown='Ready publication',
                            file_commit=dict(version=1,send_id=str(uuid4()),operation_ids=[op]))))
                self.assertTrue(samples)
                self.assertLessEqual(max(samples), (round_number + 1) * 6)
                self.assertEqual(ready.status_code, 200, ready.text)
                self.assertEqual(int(legacy.status_code == 200) + int(not guest['isError']), 1)
                if legacy.status_code != 200:
                    self.assertEqual((legacy.status_code,legacy.json()['detail']['code']), (413,'attachment_quota_exceeded'))
                else:
                    self.assertEqual(guest['content'][0]['text'], 'guest file operation refused')
                usage = self.service.capacity.usage(self.service.configuration)
                self.assertEqual((usage.used_bytes, usage.reserved_bytes), ((round_number + 1) * 6, 0))
                self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], (round_number + 1) * 2)
                self.assertEqual(self.db.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE operation='compose_private'").fetchone()[0], 0)
                self.assertEqual(len([p for p in (self.org.root / 'threads').rglob('*') if p.is_file()]), (round_number + 1) * 2)


class CrashChecks(unittest.TestCase):
    def test_kill_before_publication_and_after_commit(self) -> None:
        for writer in ('compose', 'guest'):
            for window in ('written', 'committed'):
                with self.subTest(writer=writer, window=window), tempfile.TemporaryDirectory(prefix='legacy-crash-') as temporary, ExitStack() as stack:
                    root = Path(temporary)
                    result = subprocess.run([sys.executable, __file__, '--child', str(root), writer, window],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr.decode())
                    lock = cold_proof(root)
                    stack.callback(os.close, lock.fd)
                    service = open_service(root, stack)
                    stack.callback(service.close)
                    owner = ThreadMessageOperations(service.db)
                    service.db._thread_message_operations = owner
                    stack.callback(owner.close)
                    self.assertEqual(owner.settle(service, lock.proof), 0)
                    self.assertEqual(owner.settle(service, lock.proof), 0, 'settlement must be replay-safe')
                    rows = service.db.execute('SELECT * FROM thread_scoped_attachments').fetchall()
                    self.assertEqual(len(rows), int(window == 'committed'))
                    files = [p for p in (root/'orgs'/'alpha'/'threads').rglob('*') if p.is_file()]
                    self.assertEqual(len(files), int(window == 'committed'))
                    usages = service.db.execute("SELECT * FROM thread_file_usage_v1 WHERE usage_id LIKE 'legacy:%'").fetchall()
                    self.assertEqual(len(usages), 1)
                    self.assertEqual((usages[0]['reserved_bytes'], usages[0]['materialized_bytes'], usages[0]['released']),
                                     (0,3,0) if window == 'committed' else (0,0,1))
                    if files:
                        self.assertEqual(files[0].read_bytes(), b'new')
                    if writer == 'guest':
                        self.assertEqual((root/'guest-source-path').read_text().strip(), str(next((root/'orgs'/'alpha'/'guests').rglob('crash.txt'))))


def crash_child(root: Path, writer: str, window: str) -> None:
    home = root / 'synthetic-home'
    home.mkdir()
    # Popen supplies a genuine exited PID for the existing native proof owner.
    dead = subprocess.Popen([sys.executable, '-c', 'pass'])
    dead.wait(timeout=10)
    (home / 'daemon.pid').write_text(str(dead.pid))
    from runtime.daemon.lifetime_lock import acquire_daemon_lock
    lock = acquire_daemon_lock(home)
    assert lock.proof.proven
    with ExitStack() as stack:
        service = open_service(root, stack, initialize=True)
        stack.callback(service.close)
        Fixture.refresh(service)
        db = service.db
        install_send_schema(db)
        db._thread_message_operations = ThreadMessageOperations(db)
        shared = SharedArtifactService(db, ArtifactStore(root/'orgs'/'alpha'/'artifacts'))
        if window == 'written':
            def kill(*args: object, **kwargs: object) -> None:
                os.kill(os.getpid(), signal.SIGKILL)
            db.publish_private_uploads_in = kill
        else:
            original = db.private_thread_uploads
            @contextmanager
            def committed(*args: object, **kwargs: object) -> object:
                with original(*args, **kwargs) as batch:
                    yield batch
                os.kill(os.getpid(), signal.SIGKILL)
            db.private_thread_uploads = committed
        if writer == 'guest':
            db.insert_thread(ThreadRecord(id='THR-1', subject='Guest crash'))
            invite = db.invite_thread_guest('THR-1', app_id='codex_desktop')
            joined = db.join_thread_guest(thread_id='THR-1', guest_id='G-1', invite_code=invite['invite_code'], client_info={})
            source = Path(joined['out_dir']) / 'crash.txt'
            source.write_bytes(b'new')
            (root/'guest-source-path').write_text(str(source))
            db.upload_thread_guest_attachment(joined['guest_token'], source.name, file_service=service)
        else:
            db.compose_shared_thread(thread=ThreadRecord(id='',subject='Crash'),speaker='founder',participants=[],
                recipients=[],initial_recipients=[],body_markdown='hello',attachments=[],service=shared,
                private_uploads=[('crash.txt',b'new',None)],file_service=service)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        crash_child(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    else:
        unittest.main()
