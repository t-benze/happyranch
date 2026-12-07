"""P5 atomic send checks in the retained disposable attachment venue.

Run: uv run --frozen python scripts/test_thread_message_operations.py -v
--http uses the existing isolated create_app/TCP venue; --qualify actually
writes and binds 1 GB. Long selections run as durable jobs. No live org/config.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if '--http' in sys.argv or '--qualify' in sys.argv:
    import test_thread_file_lifecycle  # isolate HOME/daemon-home before runtime imports
from test_thread_file_service import Fixture
from test_thread_file_recovery import cold_proof, open_service
from runtime.infrastructure.thread_message_operations import ThreadMessageOperations, SendFailure, install_send_schema
from runtime.infrastructure.thread_file_capacity import UploadError, UploadCode
from runtime.infrastructure.thread_file_operations import CHUNK_BYTES
from runtime.infrastructure.artifact_store import ArtifactStore
from runtime.infrastructure.shared_artifact_service import SharedArtifactService
from runtime.infrastructure.db.shared_artifacts import SharedThreadAttachment
from runtime.models import ThreadRecord, ThreadMessageKind, ThreadInvocationPurpose
from runtime.org_secrets.matching import Snapshot
from runtime.infrastructure import thread_message_operations as module

SEND = '00000000-0000-4000-8000-000000000201'


class SendFixture:
    def __init__(self, f: Fixture) -> None:
        self.f, self.service, self.db = f, f.a, f.a.db
        install_send_schema(self.db)
        self.owner = ThreadMessageOperations(self.db)
        self.service.reference_check = self.owner.referenced
        self.shared = SharedArtifactService(self.db, ArtifactStore(self.service.capacity.org_root / 'artifacts'))
        self.op = f.ready(b'synthetic file')
        self.body = 'synthetic message'
        self.selected = []

    def send(self, *, send: str = SEND, body: str | None = None, ids: list[str] | None = None,
             scan: Snapshot | None = None, select: Any = None, publish: Any = None) -> dict:
        body = self.body if body is None else body
        with patch.object(module, 'snapshot_for', lambda _: scan or Snapshot(1, 'available', ())):
            return self.owner.send(self.service, owner=self.f.owner, destination=self.f.destination,
                send_id=send, operation_ids=ids or [self.op], controls={'mode':'compose'}, authored={'body':body}, content=(body,),
                revalidate=lambda: True, validate=lambda: None,
                select_legacy=select or (lambda _: ([], [], self.shared, [])),
                allocate=lambda conn: self.db.next_thread_id(), publish=publish or self.publish)

    def publish(self, conn: Any, thread: str, attachments: list) -> tuple:
        self.db.insert_thread(ThreadRecord(id=thread, subject='Synthetic send'), uncommitted=True)
        conn.execute('INSERT INTO thread_participants(thread_id,agent_name,added_at,added_by) VALUES(?,?,?,?)',
            (thread, self.f.owner.actor_id, '2026-12-05', self.f.owner.actor_id))
        for attachment in attachments:
            if attachment.thread_attachment_id:
                conn.execute('INSERT INTO thread_scoped_attachments(attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?)',
                    (attachment.thread_attachment_id, thread, attachment.display_name, attachment.size_bytes,
                     attachment.content_type, self.f.owner.actor_id, '2026-12-05'))
        seq, _ = self.db.record_conversational_arrival_in(conn, thread_id=thread, speaker=self.f.owner.actor_id,
            kind=ThreadMessageKind.MESSAGE, body_markdown=self.body, attachments=attachments, recipients=[],
            _addresses=self.db.prepare_thread_message(self.body))
        return {'thread_id':thread, 'seq':seq}, seq


class SendChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.f = Fixture()
        self.addCleanup(self.f.close)
        self.s = SendFixture(self.f)
        self.addCleanup(self.s.owner.close)

    def test_atomic_bound_replay_conflict_and_lost_response_status(self) -> None:
        result = self.s.send()
        self.assertEqual(self.s.send(), result)
        with self.assertRaises(UploadError) as caught:
            self.s.send(body='changed after admission')
        self.assertEqual(caught.exception.code, UploadCode.CONFLICT)
        status = self.s.owner.status(self.f.owner, SEND)
        self.assertEqual((status['thread_id'], status['message_seq'], status['state']), (result['thread_id'], 1, 'committed'))
        self.assertEqual(self.s.db._conn.execute('SELECT COUNT(*) FROM thread_messages').fetchone()[0], 1)
        self.assertEqual(self.s.service._row(self.s.op)['state'], 'bound')
        self.assertEqual(list((self.s.service.capacity.org_root / 'artifacts').iterdir()), [])
        path = self.s.service.capacity.org_root / 'threads' / result['thread_id'] / 'attachments' / self.s.service._row(self.s.op)['attachment_id']
        self.assertEqual(path.read_bytes(), b'synthetic file')

    def test_secret_failure_is_content_free_and_replays_changed_text(self) -> None:
        secret = b'synthetic-refused-value'
        with self.assertRaises(SendFailure) as refused:
            self.s.send(body=secret.decode(), scan=Snapshot(1, 'available', (secret,)))
        self.assertEqual(refused.exception.status, 409)
        row = self.s.owner.row(self.f.owner.actor_id, SEND)
        self.assertIsNone(row['request_digest'])
        self.assertNotIn(secret.decode(), json.dumps(row))
        with self.assertRaises(SendFailure) as replay:
            self.s.send(body='different authored value', scan=Snapshot(2, 'available', ()))
        self.assertEqual((replay.exception.status, replay.exception.detail()), (refused.exception.status, refused.exception.detail()))
        op = self.s.service._row(self.s.op)
        self.assertEqual((op['state'], op['pinned_send_id']), ('ready', None))
        with self.assertRaises(UploadError) as changed:
            self.s.send(ids=[str(uuid4())])
        self.assertEqual(changed.exception.code, UploadCode.CONFLICT)

    def test_shared_secret_and_frozen_service_selection_preserve_ready(self) -> None:
        path = self.s.shared.store.path_for('synthetic.bin')
        path.write_bytes(b'prefix synthetic-shared-secret suffix')
        def select(_snapshot: Any) -> tuple:
            selected = self.s.shared.select_for_bind('synthetic.bin', None)
            self.assertIsNone(self.s.db.get_shared_artifact('synthetic.bin'))
            SharedArtifactService(self.s.db, self.s.shared.store)  # another request replaces the ordinary cache
            return [SharedThreadAttachment(artifact_name='synthetic.bin', display_name='synthetic.bin',
                size_bytes=selected.reader.size, uploaded_by=self.f.owner.actor_id, generation=1)], [selected], self.s.shared, []
        with self.assertRaises(SendFailure) as refused:
            self.s.send(scan=Snapshot(2, 'available', (b'synthetic-shared-secret',)), select=select)
        self.assertEqual(refused.exception.detail()['code'], 'org_secret_content_refused')
        self.assertIsNone(self.s.db.get_shared_artifact('synthetic.bin'))
        self.assertEqual(self.s.service._row(self.s.op)['state'], 'ready')
        # Exact selection survives unrelated service-cache replacement, then
        # binds the scanned generation through the shipping shared owner.
        path.write_bytes(b'clean shared bytes')
        result = self.s.send(send=str(uuid4()), select=select)
        link = self.s.db._conn.execute('SELECT generation FROM shared_artifact_thread_links WHERE thread_id=?', (result['thread_id'],)).fetchone()
        self.assertEqual(link[0], 1)

    def test_publication_rollback_returns_all_five_files(self) -> None:
        ids = [self.s.op] + [self.f.ready(bytes([65+i])) for i in range(4)]
        def fail(conn: Any, thread: str, attachments: list) -> tuple:
            self.s.publish(conn, thread, attachments)
            raise UploadError(UploadCode.SOURCE_CHANGED)
        with self.assertRaises(SendFailure):
            self.s.send(ids=ids, publish=fail)
        self.assertEqual(self.s.db._conn.execute('SELECT COUNT(*) FROM thread_messages').fetchone()[0], 0)
        self.assertEqual(self.s.db._conn.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 0)
        for op in ids:
            row = self.s.service._row(op)
            self.assertEqual((row['state'], row['pinned_send_id']), ('ready', None))
            self.assertTrue(self.f.path(op, 'ready').is_file())

    def test_live_payload_conflict_and_no_scan_writer_lock(self) -> None:
        entered, released = threading.Event(), threading.Event()
        original = ThreadMessageOperations._scan
        def scan(reader: Any, snapshot: Any, validate: Any) -> str:
            self.assertFalse(self.s.db._conn.in_transaction)
            self.assertFalse(self.s.db._lock._is_owned())
            entered.set()
            self.assertTrue(released.wait(5))
            return original(reader, snapshot, validate)
        import concurrent.futures
        with patch.object(ThreadMessageOperations, '_scan', staticmethod(scan)), concurrent.futures.ThreadPoolExecutor() as pool:
            first = pool.submit(self.s.send)
            self.assertTrue(entered.wait(5))
            try:
                self.assertEqual(self.s.owner.status(self.f.owner, SEND)['state'], 'checking')
                self.assertEqual(self.s.owner.pending(), 1)
                with self.assertRaises(UploadError) as conflict:
                    self.s.send(body='live different')
                self.assertEqual(conflict.exception.code, UploadCode.CONFLICT)
            finally:
                released.set()
            self.assertEqual(first.result(timeout=5)['message_seq'], 1)
            self.assertEqual(self.s.owner.pending(), 0)

    def test_wrong_owner_same_send_id_cannot_unpin(self) -> None:
        with self.s.owner.publication(self.s.service) as conn:
            self.s.service.pin_in(conn, self.s.op, self.f.owner, self.f.destination, SEND, lambda: True)
        other = self.f.owner.model_copy(update={'actor_id':'other-synthetic'})
        with patch.object(module, 'snapshot_for', lambda _: Snapshot(1, 'available', ())):
            with self.assertRaises(SendFailure):
                self.s.owner.send(self.s.service, owner=other, destination=self.f.destination, send_id=SEND,
                    operation_ids=[self.s.op], controls={}, authored={}, content=(), revalidate=lambda:True,
                    validate=lambda:None, select_legacy=lambda _:([],[],self.s.shared,[]),
                    allocate=lambda conn:'THR-1', publish=self.s.publish)
        self.assertEqual(self.s.service._row(self.s.op)['pinned_send_id'], SEND)

    def test_public_wrapper_and_joined_arrival_have_same_rows(self) -> None:
        for index in (1,2):
            self.s.db.insert_thread(ThreadRecord(id=f'THR-{index}', subject='Legacy'))
        kwargs = dict(speaker='founder', kind=ThreadMessageKind.MESSAGE, body_markdown='legacy', attachments=[], recipients=[])
        seq, arrivals = self.s.db.record_conversational_arrival(thread_id='THR-1', **kwargs)
        with self.s.owner.publication(self.s.service) as conn:
            joined_seq, joined_arrivals = self.s.db.record_conversational_arrival_in(conn, thread_id='THR-2',
                _addresses=self.s.db.prepare_thread_message('legacy'), **kwargs)
        self.assertEqual((seq, arrivals), (joined_seq, joined_arrivals))
        rows = self.s.db._conn.execute('SELECT seq,speaker,kind,body_markdown FROM thread_messages ORDER BY thread_id').fetchall()
        self.assertEqual(tuple(rows[0]), tuple(rows[1]))

    def test_public_wrapper_and_joined_reply_consume_same_receipts(self) -> None:
        for index in (1, 2):
            thread = f'THR-{index}'
            self.s.db.insert_thread(ThreadRecord(id=thread, subject='Legacy reply'))
            self.s.db.add_thread_participant(thread, 'synthetic-peer', added_by='founder')
            self.s.db._conn.execute("INSERT INTO thread_invocations(thread_id,agent_name,invocation_token,triggering_seq,purpose,status,enqueued_at) "
                "VALUES(?, 'synthetic-peer', ?, 0, 'bootstrap', 'pending', '2026-12-05')", (thread, f'synthetic-token-{index}'))
            self.s.db._conn.commit()
        kwargs = dict(speaker='synthetic-peer', body_markdown='legacy reply', attachments=[],
                      token_purpose=ThreadInvocationPurpose.BOOTSTRAP)
        original = self.s.db.reply_conversational(thread_id='THR-1', token='synthetic-token-1', **kwargs)
        with self.s.owner.publication(self.s.service) as conn:
            joined = self.s.db.reply_conversational_in(conn, thread_id='THR-2', token='synthetic-token-2',
                _addresses=self.s.db.prepare_thread_message('legacy reply'), **kwargs)
        self.assertEqual(original, joined)
        receipts = self.s.db._conn.execute('SELECT status,reply_message_seq FROM thread_invocations ORDER BY thread_id').fetchall()
        self.assertEqual([tuple(row) for row in receipts], [('consumed', 1), ('consumed', 1)])

    def test_unpin_cursor_bounds_reads_and_requires_complete_hash(self) -> None:
        op = self.f.ready(b'u' * 131_073)
        with self.s.owner.publication(self.s.service) as conn:
            fact = self.s.service.pin_in(conn, op, self.f.owner, self.f.destination, SEND, lambda:True)
        fact.source.chmod(0o644)
        fact.source.chmod(0o600)
        work = self.s.service.begin_unpin(op, SEND)
        self.addCleanup(work.close)
        reads = []
        original = os.pread
        def read(fd: int, count: int, offset: int) -> bytes:
            block = original(fd, count, offset)
            reads.append(len(block))
            return block
        with patch.object(os, 'pread', read):
            proof = self.s.service.step_unpin(work, max_seconds=1, max_bytes=65_536)
        self.assertIsNone(proof)
        self.assertLessEqual(sum(reads), 65_536)
        self.assertEqual(self.s.service._row(op)['pinned_send_id'], SEND)
        for _ in range(4):
            proof = self.s.service.step_unpin(work, max_seconds=0, max_bytes=65_536)
            if proof is not None:
                break
        self.assertIsNotNone(proof)
        with self.s.owner.publication(self.s.service) as conn:
            self.s.service.unpin_in(conn, op, SEND, proof=proof)
        self.assertIsNone(self.s.service._row(op)['pinned_send_id'])

    def test_terminal_receipts_survive_reader_close_error(self) -> None:
        from runtime.infrastructure.attachment_reader import AttachmentReader
        source_path = self.s.shared.store.path_for('close.bin')
        source_path.write_bytes(b'synthetic-close-secret')
        current_send = SEND
        original = AttachmentReader.close
        def close(reader: Any) -> None:
            original(reader)  # release the actual descriptor before EIO
            row = self.s.owner.row(self.f.owner.actor_id, current_send)
            if row and row['state'] in ('committed', 'failed'):
                raise OSError(5, 'synthetic released close')
        def select(_snapshot: Any) -> tuple:
            selected = self.s.shared.select_for_bind('close.bin', None)
            return [SharedThreadAttachment(artifact_name='close.bin', display_name='close.bin',
                size_bytes=selected.reader.size, uploaded_by=self.f.owner.actor_id, generation=1)], [selected], self.s.shared, []
        with patch.object(AttachmentReader, 'close', close):
            try:
                self.s.send(select=select, scan=Snapshot(1,'available',(b'synthetic-close-secret',)))
            except SendFailure as failure:
                self.assertEqual(failure.detail()['code'], 'org_secret_content_refused')
            except OSError:
                self.fail('reader retirement replaced the original terminal refusal')
            else:
                self.fail('secret source was published')
            current_send = str(uuid4())
            source_path.write_bytes(b'clean shared bytes')
            try:
                result = self.s.send(send=current_send, select=select)
            except OSError:
                self.fail('reader retirement replaced the committed result')
        self.assertEqual(self.s.owner.status(self.f.owner, current_send)['message_seq'], result['message_seq'])
        self.assertEqual(self.s.service._row(self.s.op)['state'], 'bound')


def child(root: Path, window: str) -> None:
    # Adopt the existing real fixture under a caller-provided disposable root.
    # The child is intentionally killed; its persistent DB/files are observed
    # by a new service under the original exclusive native LockProof.
    with ExitStack() as stack:
        service = open_service(root, stack, initialize=True)
        from test_thread_file_recovery import upload, OWNER, DEST, refresh
        refresh(service)
        op = upload(service, 17)
        second = upload(service, 19, operation_id=str(uuid4()))
        install_send_schema(service.db)
        owner = ThreadMessageOperations(service.db)
        shared = SharedArtifactService(service.db, ArtifactStore(service.capacity.org_root / 'artifacts'))
        def kill() -> None:
            os.kill(os.getpid(), signal.SIGKILL)
        real_move = owner._move
        moves = 0
        def move(*args: Any, **kwargs: Any) -> None:
            nonlocal moves
            if window == 'intent':
                kill()
            real_move(*args, **kwargs)
            moves += 1
            if window == 'partial' and moves == 1:
                kill()
        def publish(conn: Any, thread: str, attachments: list) -> tuple:
            service.db.insert_thread(ThreadRecord(id=thread, subject='Crash fixture'), uncommitted=True)
            for a in attachments:
                conn.execute('INSERT INTO thread_scoped_attachments(attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?)',
                    (a.thread_attachment_id,thread,a.display_name,a.size_bytes,a.content_type,OWNER.actor_id,'2026-12-05'))
            seq, _ = service.db.record_conversational_arrival_in(conn, thread_id=thread, speaker=OWNER.actor_id,
                kind=ThreadMessageKind.MESSAGE, body_markdown='crash fixture', attachments=attachments, recipients=[],
                _addresses=service.db.prepare_thread_message('crash fixture'))
            if window == 'before-message-commit':
                kill()
            return {'thread_id':thread,'seq':seq}, seq
        original_after = service.after_commit
        def after(ids: list[str]) -> Any:
            if window == 'after-message-commit':
                kill()
            return original_after(ids)
        with patch.object(owner, '_move', move), patch.object(service, 'after_commit', after), patch.object(module, 'snapshot_for', lambda _: Snapshot(0,'available',())):
            owner.send(service, owner=OWNER, destination=DEST, send_id=SEND, operation_ids=[op, second], controls={}, authored={}, content=(),
                revalidate=lambda:True, validate=lambda:None, select_legacy=lambda _:([],[],shared,[]),
                allocate=lambda conn:service.db.next_thread_id(), publish=publish)
        raise AssertionError('kill window not reached')


def crash_checks() -> None:
    from test_thread_file_recovery import OWNER
    for window in ('intent','partial','before-message-commit','after-message-commit'):
        with tempfile.TemporaryDirectory(prefix='send-crash-') as temporary, ExitStack() as stack:
            root = Path(temporary)
            from test_thread_file_recovery import child as recovery_child
            recovery_child('seed', root, '', 17)
            result = subprocess.run([sys.executable, __file__, '--child', str(root), window], timeout=30)
            assert result.returncode == -signal.SIGKILL, (window, result.returncode)
            lock = cold_proof(root)
            stack.callback(os.close, lock.fd)
            service = open_service(root, stack)
            stack.callback(service.close)
            install_send_schema(service.db)
            owner = ThreadMessageOperations(service.db)
            service.db._thread_message_operations = owner
            stack.callback(owner.close)
            service.reference_check = owner.referenced
            for _ in range(100):
                if owner.settle(service, lock.proof) == 0:
                    break
            else:
                raise AssertionError('send recovery did not settle')
            row = owner.row(OWNER.actor_id, SEND)
            messages = service.db._conn.execute('SELECT COUNT(*) FROM thread_messages').fetchone()[0]
            assert messages == (1 if window == 'after-message-commit' else 0), (window,row)
            assert row['state'] == ('committed' if messages else 'failed'), (window,row)
            file_rows = service.db._conn.execute('SELECT * FROM thread_file_operations_v1').fetchall()
            expected_paths = set()
            for file_row in file_rows:
                path = (root/'orgs'/'alpha'/'threads'/row['thread_id']/'attachments'/file_row['attachment_id']) if messages else (
                    root/'orgs'/'alpha'/'threads'/'.upload-staging'/file_row['operation_id']/'ready')
                assert path.is_file(), (window,path)
                assert file_row['state'] == ('bound' if messages else 'ready'), (window,dict(file_row))
                assert file_row['pinned_send_id'] is None, (window,dict(file_row))
                expected_paths.add(path)
            actual_paths = {path for path in (root/'orgs'/'alpha'/'threads').rglob('*') if path.is_file()}
            assert actual_paths == expected_paths, (window, actual_paths, expected_paths)
            for table in ('thread_scoped_attachments', 'thread_message_attachments'):
                assert service.db._conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == (2 if messages else 0), window
            print('crash', window, 'PASS', flush=True)


async def http_checks(*, large: bool) -> None:
    from test_thread_file_routes import HTTPVenue, begin, begin_body, chunk, action, headers, control, INVOCATION, FOUNDER, TASK
    with tempfile.TemporaryDirectory(prefix='send-http-') as temporary:
        venue = HTTPVenue(Path(temporary), configs=None)
        async def no_provider(*_: Any) -> None:
            # Test-side provider isolation. Real queue entries and durable SQL
            # remain observable; no external executor may run in this venue.
            await asyncio.Future()
        workers = patch('runtime.daemon.thread_queue.thread_worker_loop', no_provider)
        workers.start()
        await venue.start()
        (venue.org.root/'workspaces'/'keeper').mkdir(parents=True, exist_ok=True)
        try:
            size = 1_000_000_000 if large else 17
            op = await begin(venue, size)
            digest = hashlib.sha256()
            for offset in range(0,size,CHUNK_BYTES):
                data = b'x'*min(CHUNK_BYTES,size-offset)
                digest.update(data)
                response = await chunk(venue,op,data,offset//CHUNK_BYTES)
                assert response.status_code == 200, response.text
            response = await action(venue,op,'checked',byte_count=size,sha256=digest.hexdigest())
            assert response.status_code == 200,response.text
            for offset in range(0,size,CHUNK_BYTES):
                response = await chunk(venue,op,b'x'*min(CHUNK_BYTES,size-offset),offset//CHUNK_BYTES,phase='store')
                assert response.status_code == 200,response.text
            response = await action(venue,op,'finalize')
            assert response.status_code == 200,response.text
            send_id = str(uuid4())
            body = {'body_markdown':'Synthetic file message','file_commit':{'version':1,'send_id':send_id,'operation_ids':[op]}}
            refused_body = {**body, 'body_markdown':'synthetic-http-secret',
                'file_commit':{**body['file_commit'], 'send_id':str(uuid4())}}
            with patch.object(module, 'snapshot_for', lambda _: Snapshot(2,'available',(b'synthetic-http-secret',))):
                refused = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send', json=refused_body)
                assert refused.status_code==409 and refused.json()['detail']['code']=='org_secret_content_refused',refused.text
                replay_refusal = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',
                    json={**refused_body,'body_markdown':'corrected after terminal failure'})
                assert replay_refusal.status_code==refused.status_code and replay_refusal.json()==refused.json(),replay_refusal.text
            assert venue.org.thread_file_uploads._row(op)['state']=='ready'
            shared = SharedArtifactService(venue.org.db, ArtifactStore(venue.org.root/'artifacts'))
            shared.store.path_for('synthetic-legacy.bin').write_bytes(b'synthetic-http-shared-secret')
            shared_body = {**body,'attachments':[{'artifact_name':'synthetic-legacy.bin'}],
                'file_commit':{**body['file_commit'],'send_id':str(uuid4())}}
            with patch.object(module, 'snapshot_for', lambda _: Snapshot(3,'available',(b'synthetic-http-shared-secret',))):
                refused = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',json=shared_body)
                assert refused.status_code==409 and refused.json()['detail']['code']=='org_secret_content_refused',refused.text
            assert venue.org.thread_file_uploads._row(op)['state']=='ready'
            assert venue.org.db.get_shared_artifact('synthetic-legacy.bin') is None
            # Send a complete request, then discard the response body on the
            # actual TCP connection. Only status may supply its result identity.
            before_seq = venue.org.db._conn.execute("SELECT COALESCE(MAX(seq),0) FROM thread_messages WHERE thread_id='THR-1'").fetchone()[0]
            reader, writer = await asyncio.open_connection('127.0.0.1', venue.settings.daemon_port)
            encoded = json.dumps(body).encode()
            bearer = venue.client.headers['authorization']
            writer.write((f'POST /api/v1/orgs/alpha/threads/THR-1/send HTTP/1.1\r\nHost: localhost\r\nAuthorization: {bearer}\r\nContent-Type: application/json\r\nContent-Length: {len(encoded)}\r\nConnection: close\r\n\r\n').encode() + encoded)
            await writer.drain()
            async with asyncio.timeout(30):
                response_headers = await reader.readuntil(b'\r\n\r\n')
            assert response_headers.startswith(b'HTTP/1.1 200 '), response_headers.split(b'\r\n',1)[0]
            writer.close()
            await writer.wait_closed()
            status = await venue.client.post(f'/api/v1/orgs/alpha/thread-message-operations/{send_id}/status',json=control(),headers=headers())
            assert status.status_code==200 and status.json()['state']=='committed',status.text
            assert (status.json()['thread_id'],status.json()['message_seq'])==('THR-1',before_seq+1),status.text
            first = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',json=body)
            assert first.status_code == 200 and first.json()['message_seq']==status.json()['message_seq'],first.text
            replay = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',json=body)
            assert replay.json() == first.json(),(first.text,replay.text)
            changed = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',json={**body,'body_markdown':'Changed'})
            assert changed.status_code == 409 and changed.json()['detail']['code']=='operation_conflict',changed.text
            status = await venue.client.post(f'/api/v1/orgs/alpha/thread-message-operations/{send_id}/status',json=control(),headers=headers())
            assert status.status_code==200,status.text
            assert (status.json()['thread_id'],status.json()['message_seq'])==('THR-1',first.json()['message_seq'])
            scoped = venue.org.db.list_thread_scoped_attachments('THR-1')
            assert len(scoped)==1 and scoped[0].size_bytes==size,scoped
            target = venue.org.root/'threads'/'THR-1'/'attachments'/scoped[0].attachment_id
            actual = hashlib.sha256()
            with target.open('rb') as stream:
                for data in iter(lambda:stream.read(65_536),b''):
                    actual.update(data)
            assert actual.hexdigest()==digest.hexdigest()
            assert venue.org.db._conn.execute('SELECT COUNT(*) FROM shared_artifacts').fetchone()[0]==0
            assert venue.org.thread_file_uploads._row(op)['state']=='bound'
            print('HTTP send/status/secret refusal/private bytes',size,'PASS',flush=True)
            reply_op = await begin(venue, 1, INVOCATION)
            assert (await chunk(venue, reply_op, b'r', proof=INVOCATION)).status_code==200
            checked = await action(venue, reply_op, 'checked', INVOCATION, byte_count=1, sha256=hashlib.sha256(b'r').hexdigest())
            assert checked.status_code==200,checked.text
            assert (await chunk(venue, reply_op, b'r', phase='store', proof=INVOCATION)).status_code==200
            finalized = await action(venue, reply_op, 'finalize', INVOCATION)
            assert finalized.status_code==200,finalized.text
            reply_send = str(uuid4())
            reply_body = dict(thread_id='THR-1', invocation_token=INVOCATION['invocation_token'], speaker='other',
                body_markdown='Synthetic file reply', in_response_to_seq=1,
                file_commit=dict(version=1,send_id=reply_send,operation_ids=[reply_op]))
            reply = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/reply', json=reply_body)
            assert reply.status_code==200,reply.text
            reply_replay = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/reply', json=reply_body)
            assert reply_replay.status_code==200 and reply_replay.json()==reply.json(),reply_replay.text
            consumed = venue.org.db.get_invocation_any_status(INVOCATION['invocation_token'])
            assert consumed.status.value=='consumed' and consumed.reply_message_seq==reply.json()['message_seq']
            reply_status = await venue.client.post(f'/api/v1/orgs/alpha/thread-message-operations/{reply_send}/status',
                json=control(INVOCATION), headers=headers(INVOCATION))
            assert reply_status.status_code==200 and reply_status.json()['message_seq']==reply.json()['message_seq'],reply_status.text
            print('HTTP reply atomically consumed original invocation; receipt-only replay/status PASS',flush=True)
            # Legacy writers retain their original result shape and do not
            # acquire a retroactive send UUID, including a shared legacy ref.
            zero = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',json={'body_markdown':'Legacy text'})
            assert zero.status_code==200 and set(zero.json())=={'thread_id','seq','pending_replies'},zero.text
            shared.store.path_for('legacy-clean.txt').write_bytes(b'legacy clean bytes')
            legacy = await venue.client.post('/api/v1/orgs/alpha/threads/THR-1/send',
                json={'body_markdown':'Legacy reference','attachments':[{'artifact_name':'legacy-clean.txt'}]})
            assert legacy.status_code==200 and set(legacy.json())=={'thread_id','seq','pending_replies'},legacy.text
            print('HTTP zero-file and legacy-only result compatibility PASS',flush=True)
            (venue.org.root/'workspaces'/'other').mkdir(parents=True, exist_ok=True)
            for proof, mode in ((FOUNDER, 'compose'), (TASK, 'compose-as-agent')):
                metadata = begin_body(1, proof)
                metadata['destination'] = dict(kind='compose', draft_id=str(uuid4()), recipients=['other'])
                compose_op = await begin(venue, 1, proof, body=metadata)
                assert (await chunk(venue, compose_op, b'c', proof=proof)).status_code==200
                checked = await action(venue, compose_op, 'checked', proof, byte_count=1, sha256=hashlib.sha256(b'c').hexdigest())
                assert checked.status_code==200,checked.text
                assert (await chunk(venue, compose_op, b'c', phase='store', proof=proof)).status_code==200
                finalized = await action(venue, compose_op, 'finalize', proof)
                assert finalized.status_code==200,finalized.text
                compose_send = str(uuid4())
                compose_body = dict(subject='Synthetic private compose', recipients=['other'], body_markdown='Synthetic compose',
                    file_commit=dict(version=1,send_id=compose_send,operation_ids=[compose_op]))
                if proof is TASK:
                    compose_body.update(composer=TASK['agent_id'], task_id=TASK['task_id'], session_id=TASK['session_id'])
                compose_url = '/api/v1/orgs/alpha/threads' + ('/compose-as-agent' if proof is TASK else '')
                refused_send = str(uuid4())
                refused_body = {**compose_body, 'body_markdown':'synthetic-compose-refusal',
                    'file_commit':{**compose_body['file_commit'], 'send_id':refused_send}}
                with patch.object(module, 'snapshot_for', lambda _: Snapshot(4,'available',(b'synthetic-compose-refusal',))):
                    refused = await venue.client.post(compose_url, json=refused_body)
                assert refused.status_code==409 and refused.json()['detail']['code']=='org_secret_content_refused',refused.text
                actor = 'founder' if proof is FOUNDER else TASK['agent_id']
                saved = venue.org.db._thread_message_operations.row(actor, refused_send)
                assert saved['state']=='failed' and saved['request_digest'] is None
                assert 'synthetic-compose-refusal' not in json.dumps(saved)
                before_messages = venue.org.db._conn.execute('SELECT COUNT(*) FROM thread_messages').fetchone()[0]
                recipient_workspace = venue.org.root/'workspaces'/'other'
                recipient_workspace.rmdir()
                # Receipt controls, not current recipient availability or authored
                # mentions, decide a terminal pre-admission replay in both modes.
                for text in ('synthetic-compose-refusal', 'Changed authored text @unknown_recipient'):
                    replay_refusal = await venue.client.post(compose_url, json={**refused_body, 'body_markdown':text})
                    assert (replay_refusal.status_code,replay_refusal.json())==(refused.status_code,refused.json()), (mode,replay_refusal.text)
                for changed_controls in (
                    {'recipients':['@founder']},
                    {'recipients':['unknown_recipient']},
                    {'file_commit':{**refused_body['file_commit'], 'operation_ids':[str(uuid4())]}},
                    {'attachments':[{'artifact_name':'different-control.txt'}]},
                ):
                    conflict = await venue.client.post(compose_url, json={**refused_body, **changed_controls})
                    assert conflict.status_code==409 and conflict.json()['detail']['code']=='operation_conflict',(mode,conflict.text)
                current = venue.org.db._thread_message_operations.row(actor, refused_send)
                assert current==saved
                assert venue.org.thread_file_uploads._row(compose_op)['state']=='ready'
                assert venue.org.thread_file_uploads._row(compose_op)['pinned_send_id'] is None
                assert venue.org.db._conn.execute('SELECT COUNT(*) FROM thread_messages').fetchone()[0]==before_messages
                fresh = await venue.client.post(compose_url, json=compose_body)
                assert fresh.status_code==422 and fresh.json()['detail']['code']=='invalid_metadata',(mode,fresh.text)
                recipient_workspace.mkdir()
                print('HTTP',mode,'terminal refusal survives missing recipient; changed controls conflict; fresh send validates PASS',flush=True)
                composed = await venue.client.post(compose_url, json=compose_body)
                assert composed.status_code==200,composed.text
                composed_replay = await venue.client.post(compose_url, json=compose_body)
                assert composed_replay.status_code==200 and composed_replay.json()==composed.json(),composed_replay.text
                actual_thread = composed.json()['thread_id']
                assert venue.org.db.get_thread(actual_thread).subject == compose_body['subject']
                assert venue.org.db.get_thread(actual_thread).composed_by == ('founder' if proof is FOUNDER else TASK['agent_id'])
                assert len(venue.org.db.list_thread_scoped_attachments(actual_thread))==1
                assert venue.org.db._conn.execute('SELECT COUNT(*) FROM thread_messages WHERE thread_id=?',(actual_thread,)).fetchone()[0]==1
                if proof is TASK:
                    assert venue.org.sessions.clear_if_active_session(TASK['task_id'], TASK['agent_id'], TASK['session_id'])
                    receipt = await venue.client.post(f'/api/v1/orgs/alpha/thread-message-operations/{compose_send}/status',json=control(TASK),headers=headers(TASK))
                    assert receipt.status_code==200 and receipt.json()['thread_id']==actual_thread,receipt.text
                print('HTTP',mode,'private publication/replay PASS',flush=True)
        finally:
            await venue.close()
            workers.stop()


if __name__ == '__main__':
    if '--child' in sys.argv:
        child(Path(sys.argv[2]),sys.argv[3])
    elif '--crashes' in sys.argv:
        crash_checks()
    elif '--http' in sys.argv or '--qualify' in sys.argv:
        asyncio.run(http_checks(large='--qualify' in sys.argv))
    else:
        unittest.main()
