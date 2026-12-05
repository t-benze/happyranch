"""P5-B real legacy/guest HTTP and SQLite checks in the retained private venue.

Run: uv run --frozen python scripts/test_thread_legacy_publication.py -v
No live configuration, retired suite, provider or production daemon is used.
"""
from __future__ import annotations

import asyncio
import json
import os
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
from test_thread_message_operations import SendFixture
from runtime.infrastructure.thread_file_capacity import UploadConfiguration
from runtime.models import ThreadRecord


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
        self.service.configuration = configuration(enabled=False, limit=1024)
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

    async def guest(self) -> dict:
        invite = self.db.invite_thread_guest('THR-1', app_id='codex_desktop')
        return self.db.join_thread_guest(thread_id='THR-1', guest_id=invite['guest']['id'].removeprefix('guest:'),
                                        invite_code=invite['invite_code'], client_info={})

    async def rpc(self, name: str, **args: object) -> dict:
        result = await self.mcp.post(PREFIX + '/guests/mcp',
            json=dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args)))
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()['result']

    async def test_legacy_upload_and_compose_materialize_with_rows(self) -> None:
        for action in (self.upload, self.compose):
            with self.subTest(action=action.__name__):
                response = await action()
                self.assertEqual(response.status_code, 200, response.text)
        usage = self.usage()
        self.assertEqual(len(usage), 2, 'each legacy writer must reserve before storing')
        self.assertEqual([(u['reserved_bytes'], u['materialized_bytes'], u['settlement']) for u in usage],
                         [(0, 3, 'complete')] * 2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0], 2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thread_message_attachments').fetchone()[0], 1)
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
        self.service.configuration = configuration(enabled=False, limit=2)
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

    async def test_unconfigured_custody_zero_file_and_legacy_shapes(self) -> None:
        self.service.configuration = UploadConfiguration.from_mapping({})
        result = await self.upload()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()), {'attachment_id','thread_id','display_name','size_bytes','content_type','uploaded_by'})
        self.assertEqual(self.usage(), [])
        response = await self.compose()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(set(response.json()), {'thread_id','started_at','pending_replies'})
        zero = await self.client.post(PREFIX + '/threads', json=dict(subject='zero',recipients=['founder'],body_markdown='hello'))
        self.assertEqual(zero.status_code, 200, zero.text)
        self.assertNotIn('send_id', zero.json())
        self.assertEqual(self.usage(), [])


if __name__ == '__main__':
    unittest.main()
