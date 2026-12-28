"""Focused org-secrets boundaries; no retired-suite imports or live services.

Run: <private-runtime-python> scripts/test_org_secrets.py -v
OSKeyring is replaced test-side before any production org is constructed.
All values stay in memory; assertion diagnostics contain booleans/codes only.
"""
from __future__ import annotations

import asyncio
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, asynccontextmanager
import hashlib
import json
import os
import shlex
import sqlite3
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.names import SecretError, reserved, validate_name, validate_value
from runtime.org_secrets.store import OrgSecrets, _STORES, store_for


class MemoryKeyring:
    def __init__(self) -> None:
        self.keys: dict[str, bytes] = {}
        self.locked = False
        self.creates = 0

    def read(self, backend: OSKeyring) -> bytes | None:
        if self.locked:
            raise SecretError('key_locked', 423)
        return self.keys.get(backend.account)

    def create(self, backend: OSKeyring) -> bytes:
        if self.locked:
            raise SecretError('key_locked', 423)
        if backend.account not in self.keys:
            self.keys[backend.account] = os.urandom(32)
            self.creates += 1
        return self.keys[backend.account]


def operation() -> str:
    return str(uuid.uuid4())


def publication_state(org) -> tuple:
    """Compare logical rows via a second connection and file bytes without printing either."""
    from contextlib import closing
    paths = {}
    for name in ("kb","dreams","threads","workspaces"):
        root = org.root/name
        for p in (root,*root.rglob("*")):
            if p.exists() or p.is_symlink():
                info = p.lstat()
                paths[str(p.relative_to(org.root))] = (info.st_mode, info.st_size, info.st_mtime_ns,
                    os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
    with closing(sqlite3.connect(org.db.db_path)) as c:
        c.execute("BEGIN")
        tables = {}
        for name, ddl in c.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"):
            order = "1" if "WITHOUT ROWID" in ddl.upper() else "rowid"
            tables[name] = c.execute(f'SELECT * FROM "{name}" ORDER BY {order}').fetchall()
    return paths, tables, org.dream_queue.size


class SecretsCases(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix='org-secrets-')
        self.root = Path(self.tmp.name)
        self.backend = MemoryKeyring()
        self.stack = ExitStack()
        # Native children receive only test-safe inherited paths/locale.
        inherited = {key: os.environ[key] for key in ('PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'LANG', 'LC_CTYPE') if key in os.environ}
        self.stack.enter_context(patch.dict(os.environ, inherited, clear=True))
        self.stack.enter_context(patch.object(OSKeyring, 'read', lambda b: self.backend.read(b)))
        self.stack.enter_context(patch.object(OSKeyring, 'create', lambda b: self.backend.create(b)))
        self.sentinels = [uuid.uuid4().hex + '\n' + uuid.uuid4().hex]
        self.captures: list[bytes] = []

    def scan_plaintext(self) -> dict[str, int]:
        # Reuse the whole-scratch oracle before fixture close (including live
        # SQLite sidecars) and again at teardown. Never print a matching byte.
        needles = []
        for value in self.sentinels:
            needles.extend((value.encode(), json.dumps(value)[1:-1].encode()))
        matches = 0
        files, sidecars = 0, 0
        matches += sum(int(any(n in raw for n in needles)) for raw in self.captures)
        for path in self.root.rglob('*'):
            if path.is_file() and not path.is_symlink():
                files += 1
                sidecars += int(path.name.endswith(('-wal', '-shm', '-journal')))
                matches += int(any(n in path.read_bytes() for n in needles))
        self.assertEqual(matches, 0, 'whole-scratch plaintext oracle failed')
        return dict(files=files, sidecars=sidecars, captures=len(self.captures))

    def tearDown(self) -> None:
        try:
            self.scan_plaintext()
        finally:
            self.stack.close()
            self.tmp.cleanup()

    def store(self, name: str = 'alpha') -> OrgSecrets:
        root = self.root / name
        root.mkdir(exist_ok=True)
        return store_for(root)

    @asynccontextmanager
    async def fetch_fixture(self, path: Path, **kwargs):
        from scripts.test_agent_retirement import fixture
        async with fixture(path, **kwargs) as binding:
            try:
                yield binding
            finally:
                try:
                    self.assertGreater(self.scan_plaintext()['files'], 0)
                finally:
                    store = store_for(binding[0].root)
                    for name in store.names():
                        store.mutate('delete', name, None, operation())

    def fetch_session(self, org):
        from runtime.models import TaskRecord, TaskStatus
        sid = 'sess-' + uuid.uuid4().hex
        org.db.insert_task(TaskRecord(id='TASK-fetch', assigned_agent='worker', team='retiring',
            brief='Synthetic fetch', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
        org.sessions.set_active('TASK-fetch', 'worker', sid, org_slug=org.slug)
        return dict(session_id=sid, org=None, invocation_token=None, name='TEST_API_KEY')

    async def test_fetch_binding_freshness_audit_and_privacy(self) -> None:
        import sqlite3
        from scripts.test_agent_retirement import fixture
        from runtime.models import TaskStatus
        async with self.fetch_fixture(self.root / 'fetch') as (org, client):
            body = self.fetch_session(org)
            store = store_for(org.root)
            first, second = self.sentinels[0], uuid.uuid4().hex
            self.sentinels.append(second)
            store.mutate('create', body['name'], first, operation())
            route = '/api/v1/secrets/get'
            response = await client.post(route, json=body)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.content == first.encode(), 'exact fetched bytes')
            self.assertEqual(response.headers['cache-control'], 'no-store')
            with sqlite3.connect(org.db.db_path) as observer:
                row = observer.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='org_secret_fetch'").fetchone()
            self.assertEqual(row[:2], ('TASK-fetch', 'worker'))
            self.assertEqual(json.loads(row[2]), dict(name=body['name'], outcome='read_authorized',
                org_slug='alpha', agent_id='worker', session_id=body['session_id'], task_id='TASK-fetch',
                thread_id=None, invocation_id=None, binding_reason=None))
            before_auth = len(org.db.get_audit_logs_by_action('org_secret_fetch'))
            response = await client.post(route, json=body, headers={'Authorization': 'Bearer synthetic-wrong'})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(len(org.db.get_audit_logs_by_action('org_secret_fetch')), before_auth)
            with patch('runtime.daemon.secret_reads.Database', side_effect=OSError('synthetic audit failure')):
                response = await client.post(route, json={**body, 'session_id': None})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['detail']['code'], 'audit_unavailable')
            for case, update, status, code in (
                ('org-assertion', {'org': 'beta'}, 403, 'org_mismatch'),
                ('no-proof-job', {'session_id': None, 'org': 'alpha'}, 409, 'binding_refused'),
                ('stale-proof', {'session_id': 'sess-' + uuid.uuid4().hex}, 409, 'binding_refused'),
                ('missing-name', {'name': 'ABSENT'}, 404, 'unknown_name'),
                ('reserved', {'name': 'PATH'}, 422, 'reserved_name'),
                ('invalid-name', {'name': 'bad/name'}, 422, 'invalid_name'),
            ):
                with self.subTest(case=case):
                    response = await client.post(route, json={**body, **update})
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.json()['detail']['code'], code)
                    self.assertFalse(first.encode() in response.content, 'failure disclosure')
            store.mutate('replace', body['name'], second, operation())
            response = await client.post(route, json=body)
            self.assertTrue(response.content == second.encode(), 'fresh replacement')
            response = await client.post('/api/v1/orgs/alpha/tasks/TASK-fetch/completion', json=dict(
                agent='worker', session_id=body['session_id'], status='completed', confidence=80, output_summary=second))
            self.assertEqual(response.status_code, 409, 'fetch bypassed content refusal')
            from runtime.org_secrets.diagnostics import SessionEnvironment, activate_environment, session_diagnostics, session_masker
            @session_diagnostics(new_session=True)
            def launch_custody():
                activate_environment(SessionEnvironment({}, (first,), org_root=org.root))
                return session_masker()
            @session_diagnostics(new_session=True)
            def fetch_only_custody():
                activate_environment(SessionEnvironment({}, (), org_root=org.root))
                return session_masker()
            launched, fetched_only = launch_custody(), fetch_only_custody()
            self.assertFalse(second in fetched_only(second), 'current fetched value not masked')
            store.mutate('delete', body['name'], None, operation())
            self.assertFalse(first in launched(first), 'retained launch custody lost')
            self.assertTrue(second in fetched_only(second), 'removed-fetch-only limitation changed')
            response = await client.post(route, json=body)
            self.assertEqual(response.json()['detail']['code'], 'unknown_name')
            store.mutate('create', body['name'], second, operation())
            store._key = None
            self.backend.locked = True
            response = await client.post(route, json=body)
            self.assertEqual(response.status_code, 423)
            self.assertEqual(response.json()['detail']['code'], 'key_locked')
            self.backend.locked = False
            store.probe()
            for status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                org.db.update_task('TASK-fetch', status=status)
                response = await client.post(route, json=body)
                self.assertEqual(response.status_code, 409)
            org.sessions.clear('TASK-fetch', 'worker')
            store.mutate('delete', body['name'], None, operation())
            self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_fetch_cli_bytes_exits_emulated_dsh_and_logs(self) -> None:
        import logging
        import socket
        import uvicorn
        from scripts.test_agent_retirement import fixture
        async with self.fetch_fixture(self.root / 'fetch-cli') as (org, client):
            body = self.fetch_session(org)
            store = store_for(org.root)
            expected = {}
            for name in ('TEST_API_KEY', 'TEST_TOKEN', 'TEST_SECRET', 'TEST_PASSWORD', 'TEST_PLAIN'):
                value = uuid.uuid4().hex + '\né\n'
                self.sentinels.append(value)
                expected[name] = value
                store.mutate('create', name, value, operation())
            logs = []
            class Capture(logging.Handler):
                def emit(self, record):
                    logs.append(record.getMessage())
            handler = Capture()
            loggers = [logging.getLogger(n) for n in ('uvicorn', 'uvicorn.error', 'uvicorn.access', 'httpx')]
            levels = [logger.level for logger in loggers]
            for logger in loggers:
                logger.addHandler(handler)
                logger.setLevel(logging.INFO)
            listener = socket.socket()
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            from runtime.runtime import daemon_home
            (daemon_home() / 'daemon.port').write_text(str(port))
            env = {**os.environ, 'HAPPYRANCH_RUNTIME_SESSION_ID': body['session_id'],
                'HAPPYRANCH_ORG_SLUG': 'beta', **expected}
            env = {k: v for k, v in env.items() if not __import__('re').search('KEY|PASSWORD|SECRET|TOKEN', k, __import__('re').I)}
            self.assertTrue(all(k in env for k in ('HAPPYRANCH_RUNTIME_SESSION_ID', 'HAPPYRANCH_DAEMON_HOME', 'HAPPYRANCH_ORG_SLUG')))
            self.assertTrue(all(k not in env for k in expected if k != 'TEST_PLAIN'))
            env.pop('TEST_PLAIN')
            server = uvicorn.Server(uvicorn.Config(client._transport.app, log_config=None, access_log=True, lifespan='off'))
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            async def child(args, *, stdin=None, environment=None):
                process = await asyncio.create_subprocess_exec(sys.executable, *args, cwd=Path(__file__).resolve().parents[1],
                    env=env if environment is None else environment, stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                try:
                    out, err = await asyncio.wait_for(process.communicate(stdin), 15)
                except BaseException:
                    process.kill()
                    await process.wait()
                    raise
                self.captures.append(err)
                return process.returncode, out, err
            try:
                async def ready():
                    while not server.started:
                        if serving.done():
                            await serving
                            raise AssertionError('private server did not start')
                        await asyncio.sleep(.01)
                await asyncio.wait_for(ready(), 5)
                consumer = '''import json,subprocess,sys
expected=json.load(sys.stdin)
ok=all(subprocess.check_output([sys.executable,'-m','cli.main','secrets','get',name])==value.encode() for name,value in expected.items())
print('equal' if ok else 'different')
raise SystemExit(0 if ok else 1)
'''
                rc, out, err = await child(['-c', consumer], stdin=json.dumps(expected).encode())
                self.captures.append(out)
                self.assertEqual(rc, 0)
                self.assertEqual(out, b'equal\n')
                self.assertEqual(err, b'')
                for args, code, diagnostic in (
                    (['get', 'TEST_API_KEY', '--org', 'beta'], 2, b'Secret request refused: TEST_API_KEY\n'),
                    (['get', 'TEST_API_KEY', '--session-id', 'sess-' + uuid.uuid4().hex], 2, b'Secret request refused: TEST_API_KEY\n'),
                    (['get', 'ABSENT'], 3, b'Secret unavailable: ABSENT\n'),
                    (['get', 'bad/name'], 2, b'Secret request refused\n'),
                    (['get', 'TEST_API_KEY', '--hostile', uuid.uuid4().hex], 2, b'Secret request refused\n'),
                ):
                    with self.subTest(cli=args[:2]):
                        rc, out, err = await child(['-m', 'cli.main', 'secrets', *args])
                        self.captures.append(out)
                        self.assertEqual(rc, code)
                        self.assertEqual(out, b'')
                        self.assertEqual(err, diagnostic)
                rc, out, err = await child(['-m', 'cli.main', 'secrets', 'list'])
                self.captures.append(out)
                self.assertEqual(rc, 0)
                self.assertEqual(out, ''.join(n + '\n' for n in sorted(expected)).encode())
                self.assertEqual(err, b'')
                job_env = {k: v for k, v in env.items() if k != 'HAPPYRANCH_RUNTIME_SESSION_ID'}
                rc, out, err = await child(['-m', 'cli.main', 'secrets', 'get', 'TEST_API_KEY'], environment=job_env)
                self.captures.append(out)
                self.assertEqual(rc, 2)
                self.assertEqual(out, b'')
                for name in expected:
                    store.mutate('delete', name, None, operation())
                self.assertEqual(store.names(), [])
                rc, out, err = await child(['-m', 'cli.main', 'secrets', 'get', 'TEST_API_KEY'])
                self.captures.append(out)
                self.assertEqual(rc, 3)
                self.assertEqual(out, b'')
            finally:
                server.should_exit = True
                await asyncio.wait_for(serving, 5)
                listener.close()
                self.captures.append('\n'.join(logs).encode())
                for logger, level in zip(loggers, levels):
                    logger.removeHandler(handler)
                    logger.setLevel(level)
                org.sessions.clear('TASK-fetch', 'worker')
            self.assertTrue(any('POST /api/v1/secrets/get' in line for line in logs), 'access-log positive control')
            self.assertTrue(any('Started server process' in line for line in logs), 'daemon-log positive control')
            self.assertEqual(store.names(), [])
            # Inspect actual persisted records, not only the HTTP response.
            rows = [dict(r) for r in org.db._conn.execute('SELECT * FROM audit_log')]
            self.assertGreater(len(rows), 5)
            encoded = json.dumps(rows)
            self.assertFalse(any(value in encoded or json.dumps(value)[1:-1] in encoded for value in self.sentinels),
                             'audit plaintext')
            from runtime.runtime import daemon_home
            with sqlite3.connect(daemon_home() / 'runtime-audit.db') as observer:
                rows = observer.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='org_secret_fetch'").fetchall()
            self.assertGreater(len(rows), 1)
            for row in rows:
                self.assertEqual(row[:2], ('', 'unknown'))
                payload = json.loads(row[2])
                self.assertTrue(all(payload[k] is None for k in ('org_slug', 'agent_id', 'session_id',
                    'task_id', 'thread_id', 'invocation_id')), 'unverified identity promoted')
            inventory = self.scan_plaintext()
            self.assertGreater(inventory['files'], 0)
            self.assertGreater(inventory['captures'], 0)

    async def test_fetch_list_without_keyring_or_decryption(self) -> None:
        from scripts.test_agent_retirement import fixture
        async with self.fetch_fixture(self.root / 'fetch-list') as (org, client):
            body = self.fetch_session(org)
            del body['name']
            store = store_for(org.root)
            for name in ('ZZ_PLAIN', 'TEST_API_KEY'):
                store.mutate('create', name, self.sentinels[0], operation())
            before = org.db.get_audit_logs_by_action('org_secret_fetch')
            with patch.object(OSKeyring, 'read', side_effect=AssertionError('keyring called')), \
                    patch.object(OrgSecrets, '_values', side_effect=AssertionError('decryption called')):
                response = await client.post('/api/v1/secrets/list', json=body)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {'names': ['TEST_API_KEY', 'ZZ_PLAIN']})
            self.assertEqual(org.db.get_audit_logs_by_action('org_secret_fetch'), before)
            original = (store.directory / 'store.json').read_bytes()
            try:
                (store.directory / 'store.json').write_bytes(b'{')
                response = await client.post('/api/v1/secrets/list', json=body)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()['detail']['code'], 'store_unavailable')
            finally:
                (store.directory / 'store.json').write_bytes(original)
            for name in ('ZZ_PLAIN', 'TEST_API_KEY'):
                store.mutate('delete', name, None, operation())
            response = await client.post('/api/v1/secrets/list', json=body)
            self.assertEqual(response.json(), {'names': []})
            self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_fetch_cross_org_generation_and_attachment_refusals(self) -> None:
        from scripts.test_agent_retirement import fixture
        async with self.fetch_fixture(self.root / 'fetch-alpha') as (alpha, client):
            async with self.fetch_fixture(self.root / 'fetch-beta', slug='beta') as (beta, beta_client):
                state = client._transport.app.state.daemon
                state.orgs['beta'] = beta
                a, b = self.fetch_session(alpha), self.fetch_session(beta)
                value = uuid.uuid4().hex
                self.sentinels.append(value)
                stores = [store_for(org.root) for org in (alpha, beta)]
                stores[0].mutate('create', 'TEST_API_KEY', self.sentinels[0], operation())
                stores[1].mutate('create', 'TEST_API_KEY', value, operation())
                try:
                    for body, expected in ((a, self.sentinels[0]), (b, value)):
                        response = await client.post('/api/v1/secrets/get', json=body)
                        self.assertEqual(response.status_code, 200)
                        self.assertTrue(response.content == expected.encode(), 'server org binding')
                    response = await client.post('/api/v1/secrets/get', json={**a, 'org': 'beta'})
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(len(beta.db.get_audit_logs_by_action('org_secret_fetch')), 1)
                    stores[0].mutate('delete', 'TEST_API_KEY', None, operation())
                    response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 404, 'no other-org fallback')
                    stores[0].mutate('create', 'TEST_API_KEY', self.sentinels[0], operation())
                    old = a['session_id']
                    new = 'sess-' + uuid.uuid4().hex
                    alpha.sessions.set_active('TASK-fetch', 'worker', new, org_slug=alpha.slug)
                    alpha.db.update_task('TASK-fetch', current_session_id=new)
                    response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 409)
                    a['session_id'] = new
                    response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 200)
                    # Two independently valid loaded candidates must not choose first.
                    beta.sessions.set_active('TASK-fetch', 'worker', new, org_slug=beta.slug)
                    beta.db.update_task('TASK-fetch', current_session_id=new)
                    response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 409)
                    beta.sessions.clear('TASK-fetch', 'worker')
                    captured = state._capture_attachments
                    def changed():
                        result = captured()
                        state.orgs = dict(state.orgs)
                        return result
                    with patch.object(state, '_capture_attachments', changed):
                        response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 409)
                    original_paths = alpha.orchestrator._paths
                    from runtime.orchestrator._paths import OrgPaths
                    alpha.orchestrator._paths = OrgPaths(root=beta.root)
                    try:
                        response = await client.post('/api/v1/secrets/get', json=a)
                        self.assertEqual(response.status_code, 409)
                    finally:
                        alpha.orchestrator._paths = original_paths
                    response = await client.post('/api/v1/secrets/get', json=a)
                    self.assertEqual(response.status_code, 200)
                finally:
                    state.orgs.pop('beta')
                    for org, store in zip((alpha, beta), stores):
                        org.sessions.clear('TASK-fetch', 'worker')
                        store.mutate('delete', 'TEST_API_KEY', None, operation())
                    self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_fetch_cli_protocol_failures_have_closed_output(self) -> None:
        from contextlib import redirect_stdout, redirect_stderr
        from io import BytesIO, StringIO, TextIOWrapper
        import httpx
        from cli.commands import secrets as commands
        from argparse import Namespace
        args = Namespace(secret_command='get', name='TEST_API_KEY', session_id='', org=None, invocation_token=None)
        cases = [(status, code, expected) for status, code, expected in (
            (422, 'invalid_request', 2), (422, 'invalid_name', 2), (422, 'reserved_name', 2),
            (409, 'binding_refused', 2), (404, 'unknown_name', 3), (423, 'key_locked', 4),
            (503, 'store_unavailable', 4), (503, 'audit_unavailable', 4), (500, 'other', 5))]
        responses = [(httpx.Response(s, json={'detail': {'code': c}}), e) for s, c, e in cases]
        responses += [(httpx.Response(s, content=uuid.uuid4().hex), 2) for s in (401, 403)]
        responses += [(httpx.Response(200, content=data, headers=headers), 5) for data, headers in (
            (b'bad', {'Content-Type': 'application/octet-stream'}),
            (b'bad', {'Cache-Control': 'no-store', 'Content-Type': 'text/plain'}),
            (b'\xff', {'Cache-Control': 'no-store', 'Content-Type': 'application/octet-stream'}),
            (b'x' * 65537, {'Cache-Control': 'no-store', 'Content-Type': 'application/octet-stream'}))]
        for response, expected in responses:
            with self.subTest(status=response.status_code, expected=expected):
                out, err = BytesIO(), StringIO()
                writer = TextIOWrapper(out)
                fake = SimpleNamespace(post=lambda *a, **kw: response, _client=SimpleNamespace(close=lambda: None))
                with patch.object(commands.OpcClient, 'from_env', return_value=fake), \
                        redirect_stdout(writer), redirect_stderr(err), self.assertRaises(SystemExit) as exit:
                    commands.cmd_secrets(args)
                self.assertEqual(exit.exception.code, expected)
                writer.flush()
                self.assertEqual(out.getvalue(), b'')
                self.assertTrue(err.getvalue().endswith(': TEST_API_KEY\n'))
                self.captures.append(err.getvalue().encode())
        with patch.object(commands.OpcClient, 'from_env', side_effect=OSError(uuid.uuid4().hex)):
            err = StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit) as exit:
                commands.cmd_secrets(args)
            self.assertEqual(exit.exception.code, 5)
            self.assertEqual(err.getvalue(), 'Daemon unavailable: TEST_API_KEY\n')

    async def test_fetch_binding_lease_orders_revocation(self) -> None:
        import threading
        from scripts.test_agent_retirement import fixture
        from runtime.daemon.secret_reads import _audit, read_secret
        from runtime.org_secrets.session import session_values
        async with self.fetch_fixture(self.root / 'fetch-lease') as (org, client):
            body = self.fetch_session(org)
            state = client._transport.app.state.daemon
            store = store_for(org.root)
            # The shipping Pause leaf can hold the registry through COMMIT.
            # A read must refuse within its own budget, not hang behind it.
            with ThreadPoolExecutor(max_workers=1) as pool:
                with org.sessions._lock:
                    blocked = pool.submit(read_secret, state, body)
                    with self.assertRaises(SecretError) as refused:
                        try:
                            blocked.result(timeout=3)
                        except TimeoutError:
                            self.fail('secret read exceeded refusal budget')
                self.assertEqual(refused.exception.code, 'binding_refused')
            # A real cold probe owns the instance mutex across keyring I/O.
            # Also cover the cache mutex held by another cold initializer.
            from runtime.org_secrets.store import _STORES_LOCK
            async with self.fetch_fixture(self.root / 'fetch-lease-beta', slug='beta') as (beta, _):
                state.orgs['beta'] = beta
                self.fetch_session(beta)
                try:
                    for wait in ('cold_keyring', 'cache'):
                        with self.subTest(wait=wait):
                            entered, release, reading = threading.Event(), threading.Event(), threading.Event()
                            def keyring_read():
                                entered.set()
                                if not release.wait(10):
                                    raise AssertionError('bounded keyring barrier expired')
                                return None
                            def cache_wait():
                                with _STORES_LOCK:
                                    keyring_read()
                            def observed(*args, **kwargs):
                                reading.set()
                                return session_values(*args, **kwargs)
                            def databases_available():
                                available = []
                                for candidate in (org, beta):
                                    acquired = candidate.db._lock.acquire(timeout=0.2)
                                    available.append(acquired)
                                    if acquired:
                                        candidate.db._lock.release()
                                return available
                            # The empty store naturally has no retained key.
                            with ThreadPoolExecutor(max_workers=1) as pool, \
                                    patch.object(store.keyring, 'read', keyring_read), \
                                    patch('runtime.daemon.secret_reads.session_values', observed):
                                probing = pool.submit(store.probe if wait == 'cold_keyring' else cache_wait)
                                fetching = route = None
                                try:
                                    self.assertTrue(await asyncio.to_thread(entered.wait, 3), 'store wait entered')
                                    fetching = asyncio.create_task(client.post('/api/v1/secrets/get', json=body))
                                    self.assertTrue(await asyncio.to_thread(reading.wait, 3), 'fetch reached store')
                                    available = await asyncio.to_thread(databases_available)
                                    route = asyncio.create_task(client.get('/api/v1/orgs/beta/tasks/TASK-fetch'))
                                    try:
                                        unrelated = await asyncio.wait_for(asyncio.shield(route), 1)
                                    except TimeoutError:
                                        unrelated = None
                                    try:
                                        response = await asyncio.wait_for(asyncio.shield(fetching), 3)
                                    except TimeoutError:
                                        response = None
                                    self.assertIsNotNone(response, 'store wait exceeded bounded refusal budget')
                                    self.assertEqual(response.status_code, 503)
                                    self.assertEqual(response.json(), {'detail': {
                                        'code': 'store_unavailable', 'message': 'store_unavailable'}})
                                    self.assertEqual(available, [True, True], 'store wait retained org DB locks')
                                    self.assertIsNotNone(unrelated, 'unrelated org route stalled behind store')
                                    self.assertEqual(unrelated.status_code, 200)
                                    row = org.db.get_audit_logs_by_action('org_secret_fetch')[-1]
                                    self.assertEqual(row['payload']['outcome'], 'store_unavailable')
                                    self.assertEqual(row['payload']['session_id'], body['session_id'])
                                    self.assertFalse(release.is_set(), 'refusal required keyring release')
                                finally:
                                    release.set()
                                    await asyncio.to_thread(probing.result, 5)
                                    for pending in (fetching, route):
                                        if pending is not None:
                                            await asyncio.wait_for(pending, 5)
                finally:
                    beta.sessions.clear('TASK-fetch', 'worker')
                    state.orgs.pop('beta')
            store.mutate('create', body['name'], self.sentinels[0], operation())
            entered, release, revoke_attempt = threading.Event(), threading.Event(), threading.Event()
            def held(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise AssertionError('bounded barrier expired')
                return _audit(*args, **kwargs)
            lease = org.sessions.binding_lease('TASK-fetch', 'worker')
            class ObservedLease:
                def __enter__(self):
                    revoke_attempt.set()
                    if not lease.acquire(timeout=5):
                        raise AssertionError('revocation barrier expired')
                def __exit__(self, *args):
                    lease.release()
            with ThreadPoolExecutor(max_workers=2) as pool, \
                    patch('runtime.daemon.secret_reads._audit', held):
                fetching = pool.submit(read_secret, state, body)
                self.assertTrue(entered.wait(5), 'fetch reached final audit')
                try:
                    self.assertTrue(lease.locked(), 'session revocation lease absent during final audit')
                    with patch.object(org.sessions, '_get_binding_lease', return_value=ObservedLease()):
                        revoking = pool.submit(org.sessions.clear, 'TASK-fetch', 'worker')
                        self.assertTrue(revoke_attempt.wait(5), 'revocation attempted same binding')
                        self.assertFalse(revoking.done(), 'revocation crossed protected read interval')
                        release.set()
                        self.assertTrue(fetching.result(timeout=5) == self.sentinels[0].encode(), 'winning fetch equality')
                        revoking.result(timeout=5)
                finally:
                    release.set()
            response = await client.post('/api/v1/secrets/get', json=body)
            self.assertEqual(response.status_code, 409, 'completed revocation refuses old proof')
            # Revocation may finish while values are read outside DB/move
            # leases. Final live-binding validation must suppress those bytes.
            org.sessions.set_active('TASK-fetch', 'worker', body['session_id'], org_slug=org.slug)
            entered.clear()
            release.clear()
            def held_values(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise AssertionError('bounded store barrier expired')
                return session_values(*args, **kwargs)
            with ThreadPoolExecutor(max_workers=2) as pool, \
                    patch('runtime.daemon.secret_reads.session_values', held_values):
                fetching = pool.submit(read_secret, state, body)
                revoking = None
                try:
                    self.assertTrue(entered.wait(5), 'fetch reached fresh read')
                    revoking = pool.submit(org.sessions.clear, 'TASK-fetch', 'worker')
                    try:
                        revoking.result(timeout=1)
                    except TimeoutError:
                        self.fail('store read retained binding revocation lease')
                    release.set()
                    with self.assertRaises(SecretError) as refused:
                        fetching.result(timeout=5)
                    self.assertEqual(refused.exception.code, 'binding_refused')
                finally:
                    release.set()
                    if revoking is not None:
                        revoking.result(timeout=5)
            store.mutate('delete', body['name'], None, operation())
            self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_fetch_thread_live_owner_and_ended_refusal(self) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.models import ThreadRecord, ThreadMessageKind
        async with self.fetch_fixture(self.root / 'fetch-thread') as (org, client):
            db, store = org.db, store_for(org.root)
            store.mutate('create', 'TEST_API_KEY', self.sentinels[0], operation())
            db.insert_thread(ThreadRecord(id='THR-fetch', subject='Synthetic'))
            db.add_thread_participant('THR-fetch', 'worker', added_by='founder')
            db.record_conversational_arrival(thread_id='THR-fetch', speaker='founder',
                kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic', recipients=['worker'])
            token = db.get_reply_delivery_state('THR-fetch', 'worker').queued_invocation_token
            admission = db._team_move_coordinator.threads
            owner = admission.reserve(token)
            owner.claim = db.peek_conversational_reply(token)
            owner.retry_schedule('provider', ())
            self.assertTrue(owner.commit())  # Shipping claim publishes the runtime SID.
            body = dict(session_id=owner.session_id, invocation_token=token, org=None, name='TEST_API_KEY')
            response = await client.post('/api/v1/secrets/get', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.content == self.sentinels[0].encode(), 'thread value equality')
            row = db.get_audit_logs_by_action('org_secret_fetch')[-1]
            self.assertEqual(row['task_id'], 'THR-fetch')
            self.assertEqual(row['payload']['invocation_id'], owner.inv.id)
            owner.defer_selflaunch()  # This private case never calls Popen.
            owner.terminal(None)
            owner.finish(deferred=False, failed=False)
            self.assertNotIn(owner.inv.id, admission.live)
            response = await client.post('/api/v1/secrets/get', json=body)
            self.assertEqual(response.status_code, 409)
            store.mutate('delete', 'TEST_API_KEY', None, operation())
            self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_fetch_audit_failure_no_release_and_commit_order(self) -> None:
        import sqlite3
        from scripts.test_agent_retirement import fixture
        async with self.fetch_fixture(self.root / 'fetch-audit') as (org, client):
            body = self.fetch_session(org)
            store = store_for(org.root)
            store.mutate('create', body['name'], self.sentinels[0], operation())
            original = org.db._conn
            class BrokenWriter:
                def __init__(self, mode):
                    self.mode = mode
                def __getattr__(self, key):
                    return getattr(original, key)
                def execute(self, sql, *args):
                    if self.mode == 'insert' and sql.startswith('INSERT INTO audit_log'):
                        raise OSError('synthetic failure')
                    return original.execute(sql, *args)
                def commit(self):
                    if self.mode == 'commit-then-error':
                        original.commit()
                    raise OSError('synthetic failure')
            for mode in ('insert', 'commit-before-effect', 'commit-then-error'):
                with self.subTest(mode=mode), patch.object(org.db, '_conn', BrokenWriter(mode)):
                    response = await client.post('/api/v1/secrets/get', json=body)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()['detail']['code'], 'audit_unavailable')
                    self.assertFalse(self.sentinels[0].encode() in response.content)
                self.assertFalse(original.in_transaction, 'latent audit transaction')
            with sqlite3.connect(org.db.db_path) as observer:
                self.assertEqual(observer.execute("SELECT COUNT(*) FROM audit_log WHERE action='org_secret_fetch'").fetchone()[0], 1)
            # Observe the independent committed row BEFORE ASGI emits value bytes.
            app = client._transport.app
            counts = []
            async def observed(scope, receive, send):
                async def checked(message):
                    if message['type'] == 'http.response.body' and self.sentinels[0].encode() in message.get('body', b''):
                        with sqlite3.connect(org.db.db_path) as observer:
                            counts.append(observer.execute("SELECT COUNT(*) FROM audit_log WHERE action='org_secret_fetch'").fetchone()[0])
                    await send(message)
                await app(scope, receive, checked)
            import httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=observed), base_url='http://synthetic.test',
                                         headers=client.headers) as observer_client:
                response = await observer_client.post('/api/v1/secrets/get', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(counts, [2])
            org.sessions.clear('TASK-fetch', 'worker')
            store.mutate('delete', body['name'], None, operation())
            self.assertGreater(self.scan_plaintext()['files'], 0)

    async def test_saved_job_stream_before_disk_head_and_events(self) -> None:
        from runtime.daemon.jobs_runner import _pump_stream

        store = self.store()
        value = self.sentinels[0]
        store.mutate('create', 'SYNTH_NAME', value, operation())
        directory = store.root / 'jobs'
        directory.mkdir()
        for label in ('stdout', 'stderr'):
            with self.subTest(stream=label):
                source = asyncio.StreamReader()
                raw = b'clean prefix\n' + value.encode() + b'\nclean suffix'
                # The actual read splits inside the value, including its LF.
                raw = b'x' * (8192 - 20) + raw
                source.feed_data(raw)
                source.feed_eof()
                path = directory / ('JOB-1.' + label)
                head, capped, count, events = [], [False], [0], []
                await _pump_stream(source, label, str(path), events.append, head, capped, count)
                saved = path.read_bytes()
                self.assertFalse(value.encode() in saved, 'job file disclosure')
                self.assertFalse(value.encode() in b''.join(head), 'job head disclosure')
                self.assertFalse(value in json.dumps(events, ensure_ascii=False), 'job event disclosure')
                self.assertFalse(value in '\n'.join(event['line'] for event in events), 'multiline event disclosure')
                self.assertTrue(saved.endswith(b'\nclean suffix'), 'clean suffix lost')
                self.assertEqual(count[0], len(raw))
        with self.subTest(stream='cap'):
            source = asyncio.StreamReader()
            raw = value.encode() + b'x' * 8192
            source.feed_data(raw)
            source.feed_eof()
            head, capped, count, events = [], [False], [0], []
            cap = asyncio.Event()
            path = directory / 'JOB-cap.err'
            await _pump_stream(source, 'stderr', str(path), events.append, head, capped, count,
                               max_bytes=8192, cap_event=cap)
            self.assertTrue(cap.is_set())
            self.assertEqual(count[0], 8192)
            self.assertFalse(value.encode() in path.read_bytes(), 'cap flush disclosure')
        with self.subTest(stream='cancel'):
            ready = asyncio.Event()
            class PendingReader(asyncio.StreamReader):
                reads = 0
                async def read(self, count):
                    self.reads += 1
                    if self.reads == 2:
                        ready.set()
                    return await super().read(count)
            source = PendingReader()
            source.feed_data(value.encode())
            path = directory / 'JOB-cancel.err'
            count, events = [0], []
            pump = asyncio.create_task(_pump_stream(source, 'stderr', str(path), events.append,
                                                   [], [False], count))
            await asyncio.wait_for(ready.wait(), 5)
            pump.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pump
            self.assertEqual(count[0], len(value.encode()))
            self.assertFalse(value.encode() in path.read_bytes(), 'cancel flush disclosure')
        for shape, raw in (
            ('clean', b'clean-line\n' + b'x' * 100),
            ('masked', b'clean-line\n' + value.encode() + b' clean tail'),
            ('dense', b'clean-line\n' + value.encode() * 15000 + b' clean tail'),
        ):
            with self.subTest(stream='cancel-during-publication', shape=shape):
                from runtime.org_secrets.matching import MARKER
                ready = asyncio.Event()
                source = asyncio.StreamReader()
                source.feed_data(raw)
                source.feed_eof()
                path = directory / ('JOB-publication-' + shape + '.out')
                count, head, events = [0], [], []
                async def publish(event):
                    events.append(event)
                    if not ready.is_set():
                        ready.set()
                        await asyncio.Event().wait()
                pump = asyncio.create_task(_pump_stream(source, 'stdout', str(path), publish,
                                                       head, [False], count))
                await asyncio.wait_for(ready.wait(), 5)
                pump.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(pump, 5)
                # Cancellation owns only the source bytes already read, never
                # unread pipe data. The expected tail is independent of masker.
                expected = raw[:count[0]].replace(value.encode(), MARKER.encode())
                self.assertTrue(path.read_bytes() == expected, 'publication cancellation lost sanitized tail')
                self.assertTrue(b''.join(head) == expected[:65536], 'publication cancellation head lost tail')
        for shape, raw in (
            ('clean', b'clean-line\n' + b'x' * 100),
            ('masked', b'clean-line\n' + value.encode() + b' clean tail'),
            ('revised', value.encode() + b' revised-tail-value clean tail'),
            ('unavailable', value.encode() + b' clean tail'),
        ):
            with self.subTest(stream='cancel-during-snapshot-refresh', shape=shape):
                import threading
                from runtime.daemon.jobs_runner import current_snapshot
                from runtime.org_secrets.matching import MARKER, Snapshot
                ready, release = asyncio.Event(), threading.Event()
                loop = asyncio.get_running_loop()
                calls = 0
                def snapshot(root):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        loop.call_soon_threadsafe(ready.set)
                        if not release.wait(5):
                            raise RuntimeError('synthetic snapshot release timed out')
                        if shape == 'unavailable':
                            return Snapshot(0, 'store_unavailable', ())
                    return current_snapshot(root)
                class ObservedReader(asyncio.StreamReader):
                    read_bytes = b''
                    reads = 0
                    async def read(self, count):
                        self.reads += 1
                        chunk = await super().read(count)
                        self.read_bytes += chunk
                        return chunk
                source = ObservedReader()
                source.feed_data(raw)
                source.feed_eof()
                path = directory / ('JOB-snapshot-' + shape + '.out')
                count, head, events = [0], [], []
                with patch('runtime.daemon.jobs_runner.current_snapshot', side_effect=snapshot):
                    pump = asyncio.create_task(_pump_stream(source, 'stdout', str(path), events.append,
                                                           head, [False], count))
                    try:
                        await asyncio.wait_for(ready.wait(), 5)
                        if shape == 'revised':
                            store.mutate('replace', 'SYNTH_NAME', 'revised-tail-value', operation())
                        pump.cancel()
                        await asyncio.sleep(0)
                        pump.cancel()
                        await asyncio.sleep(0)
                    finally:
                        release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(pump, 5)
                self.assertEqual(source.reads, 1, 'read-ahead after cancellation')
                self.assertTrue(source.read_bytes == raw, 'snapshot case did not read entire input')
                self.assertEqual(count[0], len(source.read_bytes))
                self.assertEqual(calls, 2, 'cancelled refresh was discarded/repeated')
                expected = source.read_bytes.replace(value.encode(), MARKER.encode())
                if shape == 'revised':
                    expected = expected.replace(b'revised-tail-value', MARKER.encode())
                    store.mutate('replace', 'SYNTH_NAME', value, operation())
                elif shape == 'unavailable':
                    expected = b'org_secret_diagnostic_unavailable'
                for sink, saved in (('file', path.read_bytes()), ('head', b''.join(head))):
                    with self.subTest(sink=sink):
                        self.assertTrue(saved == expected, 'snapshot cancellation lost sanitized tail')
        # A long value keeps this whole read in carry; a short dense value
        # expands EOF into multiple feed yields. Cancellation at the first
        # EOF publication must not abandon the remaining iterator.
        with self.subTest(stream='cancel-during-eof-publication'):
            from runtime.org_secrets.matching import MARKER
            store.mutate('create', 'SYNTH_LONG', 'z' * 65536, operation())
            store.mutate('create', 'SYNTH_DENSE', '!', operation())
            raw = b'clean-line\n' + b'!' * 20000 + b' clean tail'
            source = asyncio.StreamReader()
            source.feed_data(raw)
            source.feed_eof()
            eof_ready = [asyncio.Event(), asyncio.Event()]
            path = directory / 'JOB-eof-cancel.out'
            count, head, events = [0], [], []
            async def publish_eof(event):
                events.append(event)
                if len(events) <= len(eof_ready):
                    eof_ready[len(events) - 1].set()
                    await asyncio.Event().wait()
            pump = asyncio.create_task(_pump_stream(source, 'stdout', str(path), publish_eof,
                                                   head, [False], count))
            await asyncio.wait_for(eof_ready[0].wait(), 5)
            pump.cancel()
            await asyncio.sleep(0)
            pump.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(pump, 5)
            self.assertEqual(count[0], len(raw))
            expected = raw.replace(b'!', MARKER.encode())
            for sink, saved in (('file', path.read_bytes()), ('head', b''.join(head))):
                with self.subTest(sink=sink):
                    self.assertTrue(saved == (expected if sink == 'file' else expected[:65536]),
                                    'EOF cancellation lost sanitized tail')
            store.mutate('delete', 'SYNTH_LONG', None, operation())
            store.mutate('delete', 'SYNTH_DENSE', None, operation())
        with self.subTest(stream='slow-sink'):
            import time
            import tracemalloc
            source = PendingReader()
            source.feed_data(b'clean\n' * 3000)
            source.feed_eof()
            calls = 0
            async def slow(event):
                nonlocal calls
                reads = source.reads
                await asyncio.sleep(0)
                self.assertEqual(source.reads, reads, 'read-ahead while sink pending')
                calls += 1
            began = time.perf_counter()
            ticks = [0]
            async def heartbeat():
                while True:
                    ticks[0] += 1
                    await asyncio.sleep(0)
            pulse = asyncio.create_task(heartbeat())
            tracemalloc.start()
            try:
                await _pump_stream(source, 'stdout', str(directory / 'JOB-slow.out'), slow, [], [False], [0])
            finally:
                _, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                pulse.cancel()
                await asyncio.gather(pulse, return_exceptions=True)
            self.assertEqual(calls, 3000)
            print(json.dumps(dict(case='C31/C42-slow-sink', events=calls,
                input_bytes=18000, output_bytes=(directory / 'JOB-slow.out').stat().st_size,
                peak_extra_bytes=peak, event_loop_ticks=ticks[0],
                elapsed_seconds=round(time.perf_counter() - began, 4))))
        with self.subTest(stream='large-utf8-line'):
            source = asyncio.StreamReader()
            raw = ('中' * 100000).encode()
            source.feed_data(raw)
            source.feed_eof()
            events, count = [], [0]
            path = directory / 'JOB-large.out'
            await _pump_stream(source, 'stdout', str(path), events.append, [], [False], count)
            self.assertTrue(path.read_bytes() == raw, 'clean UTF-8 saved bytes changed')
            self.assertTrue(''.join(event['line'] for event in events).encode() == raw, 'UTF-8 event fragments changed')
            self.assertLessEqual(max(len(event['line'].encode()) for event in events), 256 * 1024)
            self.assertEqual(count[0], len(raw))

    async def test_saved_stream_overlap_revision_and_bounded_carry(self) -> None:
        from runtime.org_secrets.matching import MARKER, Snapshot, StreamingMasker
        from runtime.daemon.jobs_runner import _pump_stream

        marker = MARKER.encode()
        cases = [((b'aba', b'bab'), b'!ababa?', b'!' + marker + b'?'),
                 ((b'z',), b'!zzz?', b'!' + marker * 3 + b'?'),
                 ((b'zz', b'zzz'), b'!' + b'z' * 30000 + b'?', b'!' + marker + b'?'),
                 ((b'z' * 65536,), b'!' + b'z' * 65536 + b'?', b'!' + marker + b'?'),
                 (('é\n中'.encode(),), 'oké\n中fin'.encode(), b'ok' + marker + b'fin')]
        for index, (values, raw, expected) in enumerate(cases):
            with self.subTest(shape=index):
                masker = StreamingMasker(Snapshot(1, 'available', values))
                output = bytearray()
                for start in range(0, len(raw), 97):
                    output.extend(b''.join(masker.feed(raw[start:start + 97])))
                    self.assertLessEqual(len(masker.pending), max(map(len, values)) - 1)
                output.extend(b''.join(masker.feed(b'', eof=True)))
                self.assertTrue(bytes(output) == expected, 'overlap or suffix contract')
                self.assertEqual(len(masker.pending), 0)
                # Observe the same byte contract at the shipping disk writer;
                # direct carry assertions additionally own the memory bound.
                store = self.store('stream-case-' + str(index))
                for ordinal, value in enumerate(values):
                    store.mutate('create', 'SYNTH_CASE_' + str(ordinal), value.decode(), operation())
                directory = store.root / 'jobs'
                directory.mkdir()
                source = asyncio.StreamReader()
                source.feed_data(raw)
                source.feed_eof()
                path = directory / 'JOB-1.out'
                await _pump_stream(source, 'stdout', str(path), lambda event: None, [], [False], [0])
                self.assertTrue(path.read_bytes() == expected, 'stream union persisted incorrectly')
        old = Snapshot(1, 'available', (b'private-old',))
        new = Snapshot(2, 'available', (b'private-new',))
        masker = StreamingMasker(old)
        self.assertEqual(b''.join(masker.feed(b'private-ol')), b'')
        first = b''.join(masker.feed(b'd!private-new!', new))
        rest = b''.join(masker.feed(b'clean', new, eof=True))
        self.assertTrue(first + rest == marker + b'!' + marker + b'!clean', 'revision pending union')
        self.assertEqual(masker.snapshot, new)
        closed = Snapshot(3, 'store_unavailable', ())
        suppressed = b''.join(masker.feed(b'private-new', closed))
        self.assertTrue(suppressed == b'org_secret_diagnostic_unavailable')
        self.assertTrue(b''.join(masker.feed(b'clean end', new, eof=True)) == b'clean end')
        store = self.store('revision-stream')
        store.mutate('create', 'SYNTH_NAME', old.values[0].decode(), operation())
        (store.root / 'jobs').mkdir()
        class RevisionReader(asyncio.StreamReader):
            reads = 0
            async def read(self, count):
                self.reads += 1
                if self.reads == 2:
                    store.mutate('replace', 'SYNTH_NAME', new.values[0].decode(), operation())
                return await super().read(min(count, 10))
        source = RevisionReader()
        source.feed_data(b'private-old!private-new!clean')
        source.feed_eof()
        path = store.root / 'jobs' / 'JOB-1.out'
        await _pump_stream(source, 'stdout', str(path), lambda event: None, [], [False], [0])
        self.assertTrue(path.read_bytes() == marker + b'!' + marker + b'!clean', 'store revision stream disclosure')

    async def test_daemon_startup_first_record_is_closed(self) -> None:
        import io
        import logging
        from runtime.daemon import __main__ as daemon
        from runtime.org_secrets import output

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        startup_logger = logging.Logger('startup', logging.INFO)
        startup_logger.addHandler(handler)
        value = self.sentinels[0]

        class StartupStopped(Exception):
            pass

        def parse_args(argv: list[str] | None) -> None:
            # Observe output at the first bootstrap operation after logging
            # configuration, before org discovery or key/snapshot publication.
            startup_logger.info('startup %s', value)
            raise StartupStopped()

        with patch.object(logging.Handler, 'format', logging.Handler.format), \
             patch.object(logging.root, 'handlers', [handler]), \
             patch.object(output, '_PUBLISHED', {}), \
             patch.object(output, '_ORG_ROOTS', None), \
             patch.object(daemon, '_build_parser', return_value=SimpleNamespace(parse_args=parse_args)):
            with self.assertRaises(StartupStopped):
                daemon.main([])
        self.assertTrue(stream.getvalue().strip() == 'org_secret_diagnostic_unavailable',
                        'first startup record was not closed before org/key work')
        self.assertFalse(value in stream.getvalue(), 'startup diagnostic disclosure')

    async def test_saved_formatter_closed_and_later_access_exception_handlers(self) -> None:
        import io
        import logging
        import sys
        from runtime.org_secrets import output
        from runtime.org_secrets.matching import Snapshot

        value = self.sentinels[0]
        stream = io.StringIO()
        existing = logging.StreamHandler(stream)
        existing.setFormatter(logging.Formatter('%(pathname)s %(message)s %(exc_text)s'))
        with patch.object(logging.Handler, 'format', logging.Handler.format), \
             patch.object(output, '_PUBLISHED', {}), patch.object(output, '_ORG_ROOTS', None):
            output.install_closed_secret_logging()
            record = logging.LogRecord('scratch', logging.ERROR, value, 1, '%s', (value,), None)
            existing.handle(record)
            self.assertTrue(stream.getvalue().strip() == 'org_secret_diagnostic_unavailable')
            output.publish_snapshot(self.root, Snapshot(1, 'available', (value.encode(),)))
            other_value = value[::-1]
            output.publish_snapshot(self.root / 'beta', Snapshot(1, 'available', (other_value.encode(),)))
            output.publish_snapshot(self.root / 'empty', Snapshot(0, 'available', ()))
            try:
                try:
                    raise ValueError(value)
                except ValueError as cause:
                    error = RuntimeError(value)
                    error.add_note(value)
                    raise error from cause
            except RuntimeError:
                record.exc_info = sys.exc_info()
            record.exc_text = value
            with patch('runtime.org_secrets.store.OrgSecrets._read', side_effect=AssertionError('formatter store I/O')):
                existing.handle(record)
                later = logging.StreamHandler(stream)
                later.handle(record)
                record.exc_text = None
                later.handle(record)  # actual cause/context/notes rendering
                record.exc_text = value
                token = output._SCOPE.set({'method': 'POST', 'route': SimpleNamespace(path='/items/{id}')})
                try:
                    from uvicorn.logging import AccessFormatter
                    access_handler = logging.StreamHandler(stream)
                    access_handler.setFormatter(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s'))
                    access = logging.LogRecord('uvicorn.access', logging.INFO, value, 1, '%s %s %s %s %s',
                        ('client', 'POST', '/items/' + value + '?q=' + value, '1.1', 422), None)
                    access_handler.handle(access)
                finally:
                    output._SCOPE.reset(token)
                malformed = logging.LogRecord('scratch', logging.INFO, value, 1, '%d', (value,), None)
                later.handle(malformed)
                representation = logging.LogRecord('scratch', logging.INFO, value, 1, '%r',
                                                   ({'diagnostic': value},), None)
                later.handle(representation)
                later.handle(logging.LogRecord('scratch', logging.INFO, 'synthetic.py', 1, '%s', (other_value,), None))
            self.assertFalse(any(needle in stream.getvalue() for needle in
                (value, repr(value), json.dumps(value)[1:-1])), 'formatted exception/access/repr disclosure')
            self.assertFalse(other_value in stream.getvalue(), 'mixed-org snapshot dropped a usable value')
            self.assertTrue('POST /items/{id} 422' in stream.getvalue(), 'route-template access log absent')
            self.assertTrue(record.args == (value,), 'native log record changed')
            self.assertTrue(record.exc_text == value, 'cached exception text changed')
            from runtime.org_secrets.matching import MARKER
            joined = 'synthetic-prefix' + MARKER + 'synthetic-suffix'
            output.publish_snapshot(self.root, Snapshot(3, 'available', (joined.encode(), b'field-leftfield-right')))
            for shape, message, args, fmt, extra in (
                ('literal-marker', 'synthetic-prefix%s', (MARKER + 'synthetic-suffix',), '%(message)s', {}),
                ('source-marker', joined, (), '%(message)s', {}),
                ('args-join', '%s%s', ('field-left', 'field-right'), '%(message)s', {}),
                ('fields-join', 'field-left', (), '%(message)s%(tail)s', {'tail': 'field-right'}),
                ('format-literal-marker', 'synthetic-prefix', (), '%(message)s' + MARKER + 'synthetic-suffix', {}),
            ):
                with self.subTest(formatting=shape):
                    joined_record = logging.LogRecord('scratch', logging.INFO, 'synthetic.py', 1, message, args, None)
                    joined_record.__dict__.update(extra)
                    later.setFormatter(logging.Formatter(fmt))
                    rendered = later.format(joined_record)
                    self.assertFalse(joined in rendered or 'field-leftfield-right' in rendered,
                                     'literal marker or cross-field formatter disclosure')
                    self.assertEqual(rendered, MARKER, 'formatter replacement lost provenance')
            later.setFormatter(logging.Formatter('%(message)s'))
            literal = 'clean prefix ' + MARKER + ' clean suffix'
            self.assertEqual(later.format(logging.LogRecord('scratch', logging.INFO, 'synthetic.py', 1,
                                                          literal, (), None)), literal)
            output.publish_snapshot(self.root, Snapshot(2, 'store_unavailable', ()))
            self.assertEqual(later.format(record), 'org_secret_diagnostic_unavailable')
        # Exercise the real middleware ordering, including BaseHTTPMiddleware's
        # task boundary; no lifespan/listener or synthetic authority bypass.
        from scripts.test_agent_retirement import fixture
        async with fixture(self.root / 'access-app') as (org, client):
            original_app = client._transport.app
            observed = []
            async def capture(scope, receive, send):
                async def capture_send(message):
                    if message['type'] == 'http.response.start':
                        current = output._SCOPE.get()
                        observed.append(current is scope and getattr(current.get('route'), 'path', None)
                                        == '/api/v1/orgs/{slug}/tasks/{task_id}')
                    await send(message)
                await original_app(scope, receive, capture_send)
            with patch.object(client._transport, 'app', capture):
                response = await client.get('/api/v1/orgs/alpha/tasks/TASK-absent')
            self.assertEqual(response.status_code, 404)
            self.assertEqual(observed, [True], 'response-start lost the route context')

    async def test_saved_usage_history_dashboard_projections_preserve_facts(self) -> None:
        from datetime import datetime, timezone
        from scripts.test_agent_retirement import fixture
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.models import TokenUsage, TaskStatus, DreamRecord, WorkHourRecord, ScheduleRecord
        from runtime.orchestrator.dashboard_projection import DashboardProjection, DashboardProjectionManager
        from runtime.org_secrets.diagnostics import SessionEnvironment, activate_environment, session_diagnostics, session_masker
        from runtime.orchestrator.executors import _parse_claude_usage

        async with fixture(self.root / 'runtime') as (org, client):
            value = self.sentinels[0]
            store_for(org.root).mutate('create', 'SYNTH_NAME', value, operation())
            for index, raw in enumerate((json.dumps({'text': value, 'counter': 123}), 'bad:' + value)):
                usage = TokenUsage(input_tokens=123, output_tokens=7, model='original-model', usage_raw_json=raw)
                org.db.insert_session_token_usage('TASK-1', 'worker', 'usage-' + str(index), 'synthetic', usage)
                AuditLogger(org.db).log_session_end('TASK-1', 'worker', 42, usage)
            rows = org.db.list_session_token_usage()
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertFalse(value in row['usage_raw_json'], 'usage row disclosure')
                if row['session_id'] == 'usage-0':
                    self.assertTrue(json.loads(row['usage_raw_json'])['text'] == '[REDACTED_ORG_SECRET]', 'usage JSON leaf disclosure')
                self.assertEqual((row['input_tokens'], row['output_tokens'], row['model']), (123, 7, 'original-model'))
            self.assertFalse(value in json.dumps(org.db.get_audit_logs('TASK-1')), 'session audit disclosure')
            @session_diagnostics(new_session=True)
            def parsed_usage():
                activate_environment(SessionEnvironment({}, (), org_root=org.root))
                return _parse_claude_usage(json.dumps({'usage': {
                    'input_tokens': 123, 'output_tokens': 7, 'diagnostic': value}}))
            parsed = parsed_usage()
            org.db.insert_session_token_usage('TASK-parse', 'worker', 'parsed-usage', 'synthetic', parsed)
            parsed_row = next(row for row in org.db.list_session_token_usage() if row['session_id'] == 'parsed-usage')
            self.assertEqual((parsed_row['input_tokens'], parsed_row['output_tokens']), (123, 7))
            self.assertFalse(value in parsed_row['usage_raw_json'], 'parsed usage leaf disclosure')
            self.assertTrue(json.loads(parsed_row['usage_raw_json'])['diagnostic'] == '[REDACTED_ORG_SECRET]', 'decoded parsed usage leaf disclosure')
            @session_diagnostics(new_session=True)
            def cleanup_masker():
                retained = session_masker()  # constructed before environment activation
                activate_environment(SessionEnvironment({}, (), org_root=org.root))
                return retained
            retained = cleanup_masker()
            self.assertFalse(value in await asyncio.to_thread(retained, value), 'cleanup lost the current-org context')
            now = datetime.now(timezone.utc)
            org.db.insert_dream(DreamRecord(id='DREAM-1', agent_name='worker', local_date='2026-11-29',
                scheduled_for=now, window_end=now, error=value))
            org.db.update_dream('DREAM-1', error=value)
            org.db.work_hours.insert(WorkHourRecord(id='WORKHOUR-1', agent_name='worker', local_date='2026-11-29',
                slot='synthetic', mode='windowed', scheduled_for=now, error=value))
            org.db.work_hours.update('WORKHOUR-1', error=value)
            org.db.schedules.insert(ScheduleRecord(id='SCHEDULE-1', agent_name='worker', kind='one_shot',
                fire_at=now, normalized_brief='clean', source_instruction='clean', error=value))
            org.db.schedules.update('SCHEDULE-1', error=value)
            for table in ('dreams', 'work_hours', 'schedules'):
                row = org.db.fetch_one_readonly('SELECT error FROM ' + table)
                self.assertFalse(value in row['error'], 'saved producer diagnostic disclosure')
            for name, scope in (('log_dream_failed', 'DREAM-1'), ('log_work_hour_failed', 'WORKHOUR-1')):
                getattr(AuditLogger(org.db), name)(scope, 'worker', reason=value)
                self.assertFalse(value in json.dumps(org.db.get_audit_logs(scope)), 'diagnostic audit disclosure')
            @session_diagnostics(new_session=True)
            def fallback():
                activate_environment(SessionEnvironment({}, (), org_root=org.root))
                return _parse_claude_usage('x' * (2000 - 5) + value)
            self.assertFalse(value[:5] in fallback().usage_raw_json, 'fallback truncated before masking')
            task = SimpleNamespace(id='TASK-1', assigned_agent='worker', brief='x' * 115 + value,
                note=value, final_output_dir='output/TASK-1', completed_at=None,
                updated_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc), status=TaskStatus.COMPLETED)
            workspace = org.root / 'workspaces' / 'worker'
            workspace.mkdir(exist_ok=True)
            with patch.object(org.db, 'get_task', return_value=task), \
                 patch.object(org.db, 'list_agent_tasks', return_value=[task]):
                org.orchestrator._update_task_history('TASK-1')
            history = (workspace / 'task_history.md').read_text()
            self.assertFalse(value[:5] in history, 'history truncated before masking')
            history_boundary = 'synthetic-history-tail\n  - Outcome: '
            store_for(org.root).mutate('create', 'SYNTH_HISTORY_BOUNDARY', history_boundary, operation())
            # The same spelling in a native ID must remain exact, whereas the
            # brief plus the next line's formatter bytes must be masked.
            store_for(org.root).mutate('create', 'SYNTH_HISTORY_ID', task.id, operation())
            task.brief, task.note = 'synthetic-history-tail', 'clean outcome'
            with patch.object(org.db, 'get_task', return_value=task), \
                 patch.object(org.db, 'list_agent_tasks', return_value=[task]):
                org.orchestrator._update_task_history('TASK-1')
            history = (workspace / 'task_history.md').read_text()
            self.assertFalse(history_boundary in history, 'history final formatting-boundary disclosure')
            self.assertTrue('- **TASK-1** (' in history, 'history canonical identity changed')
            self.assertTrue('clean outcome' in history, 'history clean suffix lost')
            payload = {'escalations': [{'task_id': value, 'question': value, 'flavor': 'over-budget',
                'escalation_reason': {'primary': value, 'secondary': value, 'refusal_code': 'native',
                                      'decision_requested': value, 'recommendation': value}}],
                'pending_review_jobs': [{'id': 'JOB-1', 'title': value}],
                'updates_this_week': [{'text': value, 'meta': value}]}
            projection = DashboardProjection(org_slug='alpha', generated_at=datetime.now(timezone.utc), payload=payload)
            manager = DashboardProjectionManager('alpha', org.root)
            manager.persist(projection)
            saved = json.loads(manager.projection_path.read_bytes())['payload']
            self.assertFalse(value in saved['escalations'][0]['question'], 'projection prose disclosure')
            self.assertTrue(saved['escalations'][0]['task_id'] == value, 'projection identity changed')
            self.assertEqual(saved['escalations'][0]['flavor'], 'over-budget')
            group = saved['escalations'][0]['escalation_reason']
            self.assertEqual(group['refusal_code'], 'native')
            for key in ('primary', 'secondary', 'decision_requested', 'recommendation'):
                self.assertNotIn(value, group[key])
            # The synthetic identity explicitly exercises the proof exclusion;
            # remove this diagnostic fixture before the whole-scratch oracle.
            manager.projection_path.unlink()

    async def test_saved_transcripts_mask_decoded_before_temp_write(self) -> None:
        from datetime import datetime, timezone
        from runtime.infrastructure.thread_store import ThreadStore
        from runtime.infrastructure.dream_store import DreamStore
        from runtime.daemon.routes.schedules import _write_schedule_transcript
        from runtime.daemon.routes.work_hours import _write_wake_transcript

        store = self.store()
        value = self.sentinels[0]
        store.mutate('create', 'SYNTH_NAME', value, operation())
        display_value = uuid.uuid4().hex + '`"\n' + uuid.uuid4().hex
        self.sentinels.append(display_value)
        store.mutate('create', 'SYNTH_DISPLAY', display_value, operation())
        now = datetime.now(timezone.utc)
        writes = []
        original = os.fdopen
        class Observe:
            def __init__(self, stream):
                self.stream = stream
            def __enter__(self):
                return self
            def __getattr__(self, name):
                return getattr(self.stream, name)
            def write(self, raw):
                writes.append(raw)
                return self.stream.write(raw)
            def __exit__(self, *args):
                return self.stream.__exit__(*args)
        with patch('os.fdopen', side_effect=lambda *a, **kw: Observe(original(*a, **kw))):
            ThreadStore(store.root / 'threads').write_transcript(thread_id='THR-1', subject=value,
                started_at=now, archived_at=now, participants=['worker'], turns_used=1,
                forwarded_from_id=None, summary=value + ' clean suffix', rendered_transcript=value)
            DreamStore(store.root / 'dreams').write_transcript(dream_id='DREAM-1', agent_name='worker',
                local_date='2026-11-29', window_start=None, window_end=now.isoformat(),
                summary=value + ' clean suffix', transcript_markdown=value, new_learnings_count=0,
                kb_candidate_count=0, founder_thread_id=None)
            _write_schedule_transcript(store.root, 'SCHEDULE-1', 'worker', value + ' clean suffix', ['TASK-1'])
            wh = SimpleNamespace(id='WORKHOUR-1', agent_name='worker', local_date='2026-11-29',
                                 slot='slot', mode=SimpleNamespace(value='routines'), routine_count=1)
            _write_wake_transcript(store.root, wh, summary=value + ' clean suffix', spawned_task_ids=['TASK-1'])
            message = SimpleNamespace(kind='message', seq=1, speaker='worker', created_at=now,
                body_markdown='clean suffix', attachments=[SimpleNamespace(display_name=display_value,
                    artifact_name='opaque-reference', size_bytes=None)])
            ThreadStore(store.root / 'threads').write_transcript(thread_id='THR-2', subject='clean subject',
                started_at=now, archived_at=now, participants=['worker'], turns_used=1,
                forwarded_from_id=None, summary='clean suffix', rendered_transcript='', messages=[message])
        self.assertEqual(len(writes), 5)
        self.assertFalse(any(needle.encode() in raw for raw in writes for needle in
            (value, display_value, display_value.replace('`', "'"))), 'initial decoded transcript write disclosure')
        for raw in writes:
            self.assertTrue(b'[REDACTED_ORG_SECRET]' in raw, 'missing transcript masking')
            self.assertTrue(b'clean suffix' in raw, 'clean transcript suffix lost')
        # Independent from field masking: rendering alone completes these values.
        boundary = 'synthetic-render-tail\n\n'
        store.mutate('create', 'SYNTH_BOUNDARY', boundary, operation())
        paths = []
        writes.clear()
        single_lf = 'synthetic-single-tail\n'
        store.mutate('create', 'SYNTH_SINGLE_BOUNDARY', single_lf, operation())
        with patch('os.fdopen', side_effect=lambda *a, **kw: Observe(original(*a, **kw))):
            paths.append(ThreadStore(store.root / 'threads').write_transcript(thread_id='THR-boundary',
                subject='clean', started_at=now, archived_at=now, participants=['worker'], turns_used=1,
                forwarded_from_id=None, summary=boundary[:-2], rendered_transcript='clean suffix'))
            paths.append(DreamStore(store.root / 'dreams').write_transcript(dream_id='DREAM-boundary',
                agent_name='worker', local_date='2026-11-29', window_start=None, window_end=now.isoformat(),
                summary=boundary[:-2], transcript_markdown='clean suffix', new_learnings_count=0,
                kb_candidate_count=0, founder_thread_id=None))
            paths.append(_write_schedule_transcript(store.root, 'SCHEDULE-boundary', 'worker', single_lf[:-1], ['TASK-1']))
            paths.append(_write_wake_transcript(store.root, wh, summary=single_lf[:-1], spawned_task_ids=['TASK-1']))
        self.assertEqual(len(writes), 4)
        for index, raw in enumerate(writes + [path.read_bytes() for path in paths]):
            with self.subTest(boundary_writer=index % 4, temporary=index < 4):
                self.assertFalse(boundary.encode() in raw or single_lf.encode() in raw,
                                 'final formatting-boundary transcript disclosure')
                self.assertTrue(b'[REDACTED_ORG_SECRET]' in raw, 'final boundary replacement absent')
        store.mutate('create', 'SYNTH_CANONICAL', 'THR-native', operation())
        message = SimpleNamespace(kind='message', seq=1, speaker='THR-native', created_at=now,
            body_markdown=boundary[:-2], attachments=[])
        reference = SimpleNamespace(kind='message', seq=2, speaker='THR-native', created_at=now,
            body_markdown='clean', attachments=[SimpleNamespace(display_name='clean',
                artifact_name='THR-native', size_bytes=42)])
        with patch('os.fdopen', side_effect=lambda *a, **kw: Observe(original(*a, **kw))):
            target = ThreadStore(store.root / 'threads').write_transcript(thread_id='THR-native',
                subject='clean subject', started_at=now, archived_at=now, participants=['THR-native'],
                turns_used=1, forwarded_from_id=None, summary='clean', rendered_transcript='', messages=[message, reference])
        raw = target.read_bytes()
        self.assertTrue(writes[-1] == raw, 'initial message transcript differs from final bytes')
        self.assertFalse(boundary.encode() in raw, 'message formatting-boundary disclosure')
        for exact in (b'thread_id: THR-native', '— THR-native'.encode(),
                      b'`artifact:THR-native`', b'(42 bytes)'):
            self.assertTrue(exact in raw, 'transcript canonical region changed')

    async def test_saved_cli_initial_action_diagnostic_and_effect_facts(self) -> None:
        from cli.commands.workflow_final_local import run_guarded_action
        from runtime.daemon import pr_ci_merge

        value = self.sentinels[0]
        for index, (message, code, succeeded) in enumerate((
            ('gh pr merge failed (exit 17)' + value, 17, False),
            ('gh pr merge succeeded but remote confirmation failed;' + value, 0, False),
            (value, None, False),
            ('', 0, True),
        )):
            with self.subTest(outcome=index):
                directory = self.root / ('final-' + str(index))
                directory.mkdir()
                evidence = dict(command=None, remote=None)
                def guard(**kwargs):
                    try:
                        kwargs['perform_merge']('merge')
                    except ValueError:
                        pass
                    return SimpleNamespace(verdict='merged' if succeeded else 'merge_failed',
                                           error_detail='' if succeeded else value)
                def perform(*args, **kwargs):
                    if succeeded:
                        return pr_ci_merge.MergeResult('b' * 40, '2026-11-28T00:00:00+00:00')
                    raise ValueError(message)
                def observe(*args):
                    if index == 0:
                        return pr_ci_merge.MergeResult('b' * 40, '2026-11-28T00:00:00+00:00')
                    raise ValueError(value)
                with patch.object(pr_ci_merge, 'guarded_merge', side_effect=guard), \
                     patch.object(pr_ci_merge, '_gh_perform_merge', side_effect=perform), \
                     patch.object(pr_ci_merge, '_gh_fetch_merge_result', side_effect=observe):
                    run_guarded_action(repo='synthetic/repo', number=1, head='a' * 40,
                        ci='ci_pass', directory=directory, evidence=evidence,
                        revalidate=lambda: None, fetch_pr_state=lambda: None,
                        fetch_review_verdict=lambda: 'APPROVE', fetch_qa_verdict=lambda: 'PASS')
                saved = json.loads((directory / 'action-finished.json').read_bytes())
                self.assertEqual(saved, evidence['command'])
                self.assertEqual(saved['exit_code'], code)
                self.assertEqual(saved['succeeded'], succeeded)
                self.assertTrue(bool(saved['finished_at']))
                self.assertFalse(value in saved['diagnostic'], 'initial Final receipt disclosure')
                self.assertFalse(value in evidence.get('observation_diagnostic', ''), 'Final observation disclosure')
                if index == 0:
                    self.assertEqual(evidence['remote']['state'], 'MERGED')
                    self.assertFalse(saved['succeeded'], 'later observation rewrote failed action')

    async def test_saved_cli_selected_final_receipts_digests_and_callback(self) -> None:
        from cli.commands import workflow_final_local as local, workflow_sequential_finalize as final
        from cli.commands import workflow_sequential_transport as transport
        from runtime.daemon import pr_ci_merge, pr_ci_waiter
        from runtime.org_secrets.matching import text_leaves
        from runtime.workflows.sequential_coding_final_records import (
            CodingFinalSelection, FinalLintObservation, read_final_intent, read_final_command,
            read_final_observation, record_digest,
        )

        value = self.sentinels[0]
        stamp = '2000-01-01T00:00:00+00:00'
        scenarios = ('failed', 'unknown', 'confirmation', 'success', 'lint', 'guard', 'observation')
        for index, scenario in enumerate(scenarios):
            with self.subTest(outcome=scenario):
                root = self.root.resolve() / ('selected-' + str(index))
                workspace = root / 'workspaces' / 'manager'
                workspace.mkdir(parents=True)
                change = dict(format='workflow-sequential-code-change@1', epoch=1, head='a' * 40,
                    subject=dict(repository_id='workflow-repository:' + '0' * 64, repo_key='synthetic',
                        origin_digest='0' * 64, object_format='sha1', base='b' * 40, scope=('README.md',)),
                    pr=dict(repository='synthetic/repo', number=1, url='https://github.com/synthetic/repo/pull/1'))
                pins = [dict(ref=dict(slot=slot, contract=contract, epoch=1, producer_visit='visit-' + who,
                    task_id='TASK-' + who, session_id='sid-' + who, result_id=i + 1, digest='0' * 64),
                    principal=who, carrier_digest='0' * 64, terminal_digest='0' * 64, outer_digest='0' * 64)
                    for i, (slot, contract, who) in enumerate((('change', 'code-change@1', 'dev'),
                        ('review', 'independent-code-review@1', 'reviewer'), ('qa', 'code-qa@1', 'qa')))]
                selected = CodingFinalSelection.model_validate(dict(format='workflow-sequential-coding-final-selection@1',
                    org_slug='alpha', run_id='run', visit_id='visit', task_id='TASK-final', principal='manager',
                    session_id='sid', definition_digest='0' * 64, start_digest='0' * 64, cas=1,
                    last_event_digest='0' * 64, input_selection_digest='0' * 64, authority_generation=1,
                    authority_digest='0' * 64, change=change, contributors=('dev',), results=tuple(pins),
                    native=dict(root_task_id='TASK-root', invocation_id='invocation', request_id='request',
                        handle_id='handle', backend='linux-systemd-cgroup-v2', pause_generation=0,
                        org_root=str(root), workspace_root=str(workspace))))
                selection = SimpleNamespace(current=lambda change: selected, select=lambda **kw: selected)
                checks = tuple(FinalLintObservation(name=name, repository='synthetic/repo', head='a' * 40,
                    check_id=i + 1, run_id=i + 1, status='completed', conclusion='success',
                    started_at=stamp, completed_at=stamp, observed_at=stamp) for i, name in enumerate(local.CHECKS))
                def action(*args, **kwargs):
                    if scenario == 'failed':
                        raise ValueError('gh pr merge failed (exit 17)' + 'x' * 5000 + value)
                    if scenario == 'unknown':
                        raise ValueError(value)
                    if scenario == 'confirmation':
                        raise ValueError('gh pr merge succeeded but remote confirmation failed;' + value)
                    return pr_ci_merge.MergeResult('c' * 40, stamp)
                def observe(*args):
                    if scenario == 'observation':
                        raise ValueError(value)
                    return pr_ci_merge.MergeResult('c' * 40, stamp)
                def mergeable(*args):
                    if scenario == 'guard':
                        raise ValueError(value)
                    return pr_ci_merge.MergeableState('CLEAN')
                with ExitStack() as stack:
                    stack.enter_context(patch.object(transport, 'RemoteSelection', return_value=selection))
                    stack.enter_context(patch.object(final, '_local_subject', return_value=('synthetic/repo', 1, 'synthetic-origin')))
                    stack.enter_context(patch.object(final, '_pr', return_value=pr_ci_waiter.PRState('a' * 40, True, False)))
                    stack.enter_context(patch.object(final, 'observe_lints', side_effect=ValueError(value))
                        if scenario == 'lint' else patch.object(final, 'observe_lints', return_value=checks))
                    performed = stack.enter_context(patch.object(pr_ci_merge, '_gh_perform_merge', side_effect=action))
                    stack.enter_context(patch.object(pr_ci_merge, '_gh_fetch_merge_result', side_effect=observe))
                    stack.enter_context(patch.object(pr_ci_merge, '_gh_fetch_mergeable', side_effect=mergeable))
                    # The CLI must not acquire an org key, even for diagnostics.
                    stack.enter_context(patch('runtime.org_secrets.store.store_for', side_effect=AssertionError('CLI key read')))
                    callback = transport.finalize(None, 'alpha', 'sid', transport.FinalizeCommand(
                        format='workflow-sequential-finalize-command@1', operation_key='operation',
                        repository_path=str(workspace), change=selected.change))
                directory = workspace / 'output' / 'TASK-final' / 'sequential-coding-finalize'
                self.assertTrue(directory.is_dir(), 'original reservation missing')
                for path in directory.iterdir():
                    document = json.loads(path.read_bytes())
                    self.assertFalse(any(value in leaf for leaf in text_leaves(document) if isinstance(leaf, str)),
                                     'initial Final record or callback disclosure')
                self.assertEqual(callback['outcome'], 'merged' if scenario == 'success' else 'BLOCK')
                if scenario != 'success':
                    expected = 'held' if scenario in ('lint', 'guard') else 'uncertain'
                    self.assertTrue(expected in callback['findings'][0], 'callback lost the original disposition')
                if scenario in ('lint', 'guard'):
                    self.assertEqual(performed.call_count, 0)
                    self.assertFalse((directory / 'action-started.json').exists())
                    self.assertFalse((directory / 'command-result.json').exists())
                    continue
                intent = read_final_intent((directory / 'intent.json').read_bytes())
                command = read_final_command((directory / 'command-result.json').read_bytes(), intent)
                original = json.loads((directory / 'action-finished.json').read_bytes())
                self.assertEqual((command.exit_code, command.succeeded),
                    (17 if scenario == 'failed' else None if scenario == 'unknown' else 0,
                     scenario in ('success', 'observation')))
                self.assertTrue(command.diagnostic == original['diagnostic'], 'command diverged from initial receipt')
                self.assertEqual(command.intent_digest, record_digest(intent))
                self.assertEqual(command.selection_digest, record_digest(selected))
                if (directory / 'remote-observation.json').exists():
                    remote = read_final_observation((directory / 'remote-observation.json').read_bytes(), selected, command)
                    self.assertEqual(remote.command_digest, record_digest(command))
                self.assertEqual(performed.call_count, 1, 'action was reissued')

    async def test_content_exact_snapshot_and_span_unions(self) -> None:
        from runtime.org_secrets.content import admit, command_scope
        from runtime.org_secrets.matching import BLOCK_BYTES, MARKER, Snapshot, replace_spans, utf8_chunks
        for length in (1, 2, 7, 8, 65536):
            with self.subTest(length=length):
                needle = b"z" * length
                snapshot = Snapshot(1, "available", (needle,))
                self.assertTrue(snapshot.contains((b"x" * (BLOCK_BYTES - 1), needle)))
                self.assertFalse(snapshot.contains((b"x" * BLOCK_BYTES,)))
        for value in ('"\\\n', ' 空白\r\n ', 'é'):
            snapshot = Snapshot(1, "available", (value.encode(),))
            self.assertTrue(snapshot.contains(utf8_chunks('prefix' + value + 'suffix')))
        snapshot = Snapshot(1, "available", (b"aba", b"bab"))
        self.assertEqual(replace_spans('!ababa?', snapshot), '!' + MARKER + '?')
        self.assertEqual(replace_spans('!abaaba?', snapshot), '!' + MARKER + MARKER + '?')
        store = self.store()
        value = self.sentinels[0]
        store.mutate('create', 'SYNTH_NAME', value, operation())
        with command_scope():
            with self.assertRaises(SecretError):
                admit(store.root, value)
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            with self.assertRaises(SecretError):
                admit(store.root, value)
        self.assertEqual(admit(store.root, value).values, ())
        store.mutate('create', 'SYNTH_NAME', value, operation())
        self.backend.locked = True
        self.assertEqual(store.content_snapshot().availability, 'available')
        restarted = OrgSecrets(store.root)
        self.assertEqual(restarted.content_snapshot().availability, 'key_locked')
        self.backend.locked = False
        restarted.probe()
        self.assertTrue(restarted.content_snapshot().contains((value.encode(),)))
        with patch.object(store, '_read', side_effect=SecretError('store_unavailable', 503)):
            with self.assertRaises(SecretError) as caught:
                store.content_snapshot()
        self.assertEqual((caught.exception.code, caught.exception.status), ('store_unavailable', 503))

    async def test_content_kb_route_atomic_refusal_and_clean_success(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE
        async with fixture(self.root / 'content-fixture') as (org, client):
            store_for(org.root).mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            body = dict(agent='worker', slug='content-case', title='Synthetic title',
                        type='reference', topic='synthetic', tags=[], body='Synthetic clean text.')
            before = (files(org.root / 'kb'), rows(org, 'audit_log'))
            for length in (1, 2, 7, 8, 65536):
                with self.subTest(length=length):
                    value = 'z' * length
                    store_for(org.root).mutate('replace', 'SYNTH_NAME', value, operation())
                    response = await client.post('/api/v1/orgs/alpha/kb', json={**body, 'title': value})
                    self.assertEqual(response.status_code, 409)
                    self.assertTrue(response.json() == {'detail': {'code': REFUSAL_CODE, 'message': REFUSAL_MESSAGE}})
                    self.assertTrue((files(org.root / 'kb'), rows(org, 'audit_log')) == before)
            store_for(org.root).mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
            for field in ('title', 'topic', 'body'):
                with self.subTest(field=field):
                    response = await client.post('/api/v1/orgs/alpha/kb', json={**body, field: self.sentinels[0]})
                    self.assertEqual(response.status_code, 409)
                    self.assertTrue(response.json() == {'detail': {'code': REFUSAL_CODE, 'message': REFUSAL_MESSAGE}})
                    self.assertEqual(response.headers.get('cache-control'), 'no-store')
                    self.assertTrue((files(org.root / 'kb'), rows(org, 'audit_log')) == before)
            response = await client.post('/api/v1/orgs/alpha/kb', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertTrue((org.root / 'kb/content-case.md').exists())
            secret_store = store_for(org.root)
            secret_store.mutate('replace', 'SYNTH_NAME', body['title'], operation())
            before = (files(org.root / 'kb'), rows(org, 'audit_log'))
            for candidate, expected in (({**body, 'title': 'Other clean title'}, 'slug_exists'),
                                        ({**body, 'slug': 'nearby-entry', 'title': 'Synthetic titlf'}, 'near_duplicate')):
                response = await client.post('/api/v1/orgs/alpha/kb', json=candidate)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()['detail']['code'], expected)
                self.assertFalse(body['title'] in response.text)
                self.assertTrue((files(org.root / 'kb'), rows(org, 'audit_log')) == before)

    async def test_content_thread_multipart_pre_spool_and_authority(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE
        async with fixture(self.root / 'content-thread') as (org, client):
            store_for(org.root).mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            base = dict(subject='Synthetic subject', recipients=['worker'], body_markdown='Synthetic clean message')
            def effects():
                return (files(org.root / 'threads'), rows(org, 'threads'), rows(org, 'thread_messages'),
                        rows(org, 'audit_log'), org.thread_queue.size)
            before = effects()
            for field in ('subject', 'body_markdown'):
                response = await client.post('/api/v1/orgs/alpha/threads', json={**base, field: self.sentinels[0]})
                self.assertEqual(response.status_code, 409)
                self.assertTrue(response.json() == {'detail': {'code': REFUSAL_CODE, 'message': REFUSAL_MESSAGE}})
                self.assertTrue(effects() == before)
            # A matching last opaque attachment refuses the entire compound.
            # Both files exceed Starlette's ordinary 1MiB rollover threshold.
            rolled = []
            def rollover(_):
                rolled.append(True)
                raise AssertionError('raw multipart disk spool attempted')
            with patch.object(tempfile.SpooledTemporaryFile, 'rollover', rollover):
                response = await client.post('/api/v1/orgs/alpha/threads', data={'body': json.dumps(base)},
                    files=[('files', ('first.bin', b'x' * (1100 * 1024), 'application/octet-stream')),
                           ('files', ('last.bin', b'y' * (1100 * 1024) + self.sentinels[0].encode(), 'application/octet-stream'))])
            self.assertEqual(response.status_code, 409)
            self.assertTrue(response.json() == {'detail': {'code': REFUSAL_CODE, 'message': REFUSAL_MESSAGE}})
            self.assertEqual(rolled, [])
            self.assertTrue(effects() == before)
            response = await client.post('/api/v1/orgs/alpha/threads', json=base)
            self.assertEqual(response.status_code, 200)
            thread_id = response.json()['thread_id']
            before = effects()
            for field in ('content_type', 'display_name'):
                bad = {'artifact_name': 'synthetic.bin', field: self.sentinels[0] + '/'}
                response = await client.post('/api/v1/orgs/alpha/threads', json={**base, 'attachments': [bad]})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()['detail']['code'], 'invalid_attachment_' + field)
                self.assertTrue(effects() == before)
            before = effects()
            response = await client.post(f'/api/v1/orgs/alpha/threads/{thread_id}/reply', json=dict(
                thread_id=thread_id, invocation_token='synthetic-invalid', speaker='worker',
                body_markdown=self.sentinels[0], in_response_to_seq=1))
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()['detail']['code'], 'invocation_token_invalid')
            self.assertTrue(effects() == before)
            response = await client.post(f'/api/v1/orgs/alpha/threads/{thread_id}/send', json=dict(
                body_markdown=self.sentinels[0]))
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
            self.assertTrue(effects() == before)

    async def test_content_memory_and_completion_atomic_nested_refusal(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.org_secrets.content import REFUSAL_CODE
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-memory') as (org, client):
            secret_store = store_for(org.root)
            secret_store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            memory = org.root / 'workspaces/worker/memory'
            before = (files(memory), rows(org, 'audit_log'))
            entry = dict(slug='synthetic-entry', title='Synthetic memory title', topic='synthetic',
                         body='Synthetic clean memory', tags=[])
            response = await client.post('/api/v1/orgs/alpha/agents/worker/memory/entries/',
                                         json={**entry, 'body': self.sentinels[0]})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
            self.assertTrue((files(memory), rows(org, 'audit_log')) == before)
            response = await client.post('/api/v1/orgs/alpha/agents/worker/memory/entries/', json=entry)
            self.assertEqual(response.status_code, 201)
            # This retained title becomes current only after its original save.
            secret_store.mutate('replace', 'SYNTH_NAME', entry['title'], operation())
            before = (files(memory), rows(org, 'audit_log'))
            response = await client.post('/api/v1/orgs/alpha/agents/worker/memory/entries/',
                json={**entry, 'slug': 'second-entry', 'title': 'A different clean title'})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
            self.assertTrue((files(memory), rows(org, 'audit_log')) == before)
            secret_store.mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
            sid = 'synthetic-completion-session'
            org.db.insert_task(TaskRecord(id='TASK-content', brief='Synthetic brief', assigned_agent='worker',
                team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            org.sessions.set_active('TASK-content', 'worker', sid, org_slug=org.slug)
            completion = dict(agent='worker', session_id=sid, status='completed', confidence=80,
                output_summary='Synthetic clean completion', decision=dict(action='delegate', agent='worker',
                prompt='Synthetic clean first prompt', then=[dict(agent='worker', prompt=self.sentinels[0])]))
            before = (rows(org, 'tasks'), rows(org, 'task_results'), rows(org, 'audit_log'))
            response = await client.post('/api/v1/orgs/alpha/tasks/TASK-content/completion', json=completion)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
            self.assertTrue((rows(org, 'tasks'), rows(org, 'task_results'), rows(org, 'audit_log')) == before)
            self.assertEqual(org.sessions.get_active('TASK-content', 'worker'), sid)
            completion['decision'] = dict(action='done', summary='Synthetic done')
            response = await client.post('/api/v1/orgs/alpha/tasks/TASK-content/completion', json=completion)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(rows(org, 'task_results')), len(before[1]) + 1)

    async def test_content_completion_declared_paths_and_extra_members(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-completion-paths') as (org, client):
            store = store_for(org.root)
            value = self.sentinels[0]
            store.mutate('create', 'SYNTH_NAME', value, operation())
            completion = dict(agent='manager', status='completed', confidence=80, output_summary='Clean summary')
            # Only spelling changes across cases; none is a declared reference at this path.
            extras = [{key: value} for key in ('customer_label', 'customer_id', 'customer_digest',
                'customer_sha256', 'customer_base64', 'proof', 'authority', 'local_ci', 'token')]
            extras += [{'attributes': {'task_id': value}}, {value: 'Clean leaf'},
                       {'kind': 'task-attachment', 'task_id': value},
                       {'format': 'workflow-sequential-start@1', 'operation_key': value},
                       {'then': [dict(agent='worker', prompt='Clean prompt', customer_id=value)]},
                       {'attachments': [dict(storage_key='upload-synthetic', customer_id=value)]}]
            for index, extra in enumerate(extras):
                with self.subTest(case=index):
                    sid, task_id = f'synthetic-path-{index}', f'TASK-content-paths-{index}'
                    org.db.insert_task(TaskRecord(id=task_id, assigned_agent='manager', team='retiring',
                        brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
                    org.sessions.set_active(task_id, 'manager', sid, org_slug=org.slug)
                    before = tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log'))
                    response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion',
                        json={**completion, 'session_id': sid, 'decision': dict(action='done', summary='Clean done', **extra)})
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                    self.assertTrue(tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log')) == before)
                    self.assertEqual(org.sessions.get_active(task_id, 'manager'), sid)
            # A separate session keeps the positive control independent of any refusal defect.
            sid, task_id = 'synthetic-path-control', 'TASK-content-path-control'
            org.db.insert_task(TaskRecord(id=task_id, assigned_agent='manager', team='retiring',
                brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            org.sessions.set_active(task_id, 'manager', sid, org_slug=org.slug)
            # A current value equal to a real routing member must not veto that member.
            store.mutate('replace', 'SYNTH_NAME', 'manager', operation())
            with patch('runtime.daemon.routes.tasks.enqueue_task'):
                response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion',
                    json={**completion, 'session_id': sid, 'decision': dict(action='delegate', agent='manager', prompt='Clean prompt')})
            self.assertEqual(response.status_code, 200)
            result = org.db.get_latest_task_result(task_id, 'manager', sid)
            self.assertEqual(json.loads(result['decision_json'])['agent'], 'manager')
            self.assertIsNone(org.sessions.get_active(task_id, 'manager'))

    async def test_content_completion_malformed_declared_containers(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-malformed-decision') as (org, client):
            value = self.sentinels[0]
            store_for(org.root).mutate('create', 'SYNTH_NAME', value, operation())
            leg = dict(agent='worker', prompt='Clean prompt')
            cases = [
                ('then-object', dict(action='delegate', **leg, then={'clean_key': dict(agent=value)})),
                ('children-object', dict(action='fanout', width_cap_ack=2, children={'clean_key': dict(agent=value)})),
                ('attachments-object', dict(action='delegate', **leg, attachments={'clean_key': dict(storage_key=value)})),
                ('nested-then-object', dict(action='fanout', children=[dict(**leg, then={'clean_key': dict(agent=value)})])),
                ('nested-attachments-object', dict(action='delegate', **leg, then=[dict(**leg,
                    attachments={'clean_key': dict(storage_key=value)})])),
                ('fanout-attachments-object', dict(action='parallel', children=[dict(**leg,
                    attachments={'clean_key': dict(storage_key=value)})])),
                ('array-leg-as-array', dict(action='delegate', **leg, then=[[dict(agent=value)]])),
                ('reference-as-object', dict(action='delegate', **{**leg, 'agent': {'agent': value}})),
                ('reference-as-array', dict(action='delegate', **leg, attachments=[dict(storage_key=[value])])),
                ('valid-then-extra', dict(action='delegate', **leg, then=[dict(**leg, customer_id=value)])),
                ('ordinary-extra-control', dict(action='done', customer_id=value)),
            ]
            with patch('runtime.daemon.routes.tasks.enqueue_task'):
                for index, (name, decision) in enumerate(cases):
                    with self.subTest(case=name):
                        task_id, sid = f'TASK-malformed-{index}', f'synthetic-malformed-{index}'
                        org.db.insert_task(TaskRecord(id=task_id, assigned_agent='manager', team='retiring',
                            brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
                        org.sessions.set_active(task_id, 'manager', sid, org_slug=org.slug)
                        before = tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log'))
                        response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion',
                            json=dict(agent='manager', session_id=sid, status='completed', confidence=80,
                                output_summary='Clean summary', decision=decision))
                        self.assertEqual(response.status_code, 409)
                        self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                        self.assertEqual(response.headers['cache-control'], 'no-store')
                        self.assertFalse(value in response.text)
                        self.assertTrue(tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log')) == before)
                        self.assertEqual(org.sessions.get_active(task_id, 'manager'), sid)

    async def test_content_completion_legacy_evaluation_proof_type(self) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.models import ManagerSelfEvaluation, TaskRecord, TaskStatus
        from runtime.orchestrator.active_authority_policy import SESSION_POLICY_BINDING_ACTION
        async with fixture(self.root / 'content-legacy-evaluation') as (org, client):
            task_id, sid = 'TASK-legacy-proof', 'synthetic-legacy-proof'
            org.db.insert_task(TaskRecord(id=task_id, assigned_agent='manager', team='retiring',
                brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            org.sessions.set_active(task_id, 'manager', sid, org_slug=org.slug)
            org.db.insert_audit_log(task_id, 'manager', SESSION_POLICY_BINDING_ACTION,
                dict(session_id=sid, mode='db_release'))
            value = 'SyntheticLegacyPolicyVersionProof'
            evaluation = ManagerSelfEvaluation(contract_id='synthetic-v1', contract_version='v1',
                contract_digest='a' * 64, root_task_id=task_id, manager_session_id=sid,
                release_id='synthetic-release', policy_version=value, policy_digest='b' * 64,
                activation_id='synthetic-activation', activation_epoch=1, provider_id='synthetic-provider',
                executor_kind='synthetic-executor', model_id='synthetic-model', disposition='continue_same_root',
                clause_id='synthetic-clause', action='continue_same_root', confidence=0.8).model_dump(mode='json')
            store_for(org.root).mutate('create', 'SYNTH_NAME', value, operation())
            with patch('runtime.daemon.routes.tasks.enqueue_task'):
                response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion', json=dict(
                    agent='manager', session_id=sid, status='completed', confidence=80,
                    output_summary='Clean summary', decision=dict(action='done', summary='Clean done'),
                    manager_self_evaluation=evaluation))
            self.assertEqual(response.status_code, 200)
            result = org.db.get_latest_task_result(task_id, 'manager', sid)
            self.assertTrue(json.loads(result['decision_json'])['_manager_self_evaluation'] == evaluation)
            self.assertIsNone(org.sessions.get_active(task_id, 'manager'))

    async def test_content_workflow_malformed_declared_shapes(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        from runtime.models import TaskRecord, TaskStatus
        from runtime.org_secrets.content import command_scope, workflow_content
        async with fixture(self.root / 'content-malformed-workflow') as (org, client):
            value = self.sentinels[0]
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', value, operation())
            cases = []
            # P17 retired publication; the shared content owner still handles
            # every protocol below, including historical proof shapes.
            arrays = [
                ('workflow-sequential-start@1', 'bindings', dict(principal=value)),
                ('workflow-sequential-start@2', 'role_overrides', dict(principal=value)),
                ('workflow-sequential-result@1', 'outputs', dict(digest=value)),
                ('workflow-sequential-result@2', 'outputs', dict(digest=value)),
                ('workflow-sequential-result@1', 'findings', dict(source_visit=value)),
                ('workflow-sequential-result@2', 'findings', dict(source_visit=value)),
                ('workflow-sequential-result@1', 'capability_receipts', dict(evidence_digest=value)),
            ]
            for version in (2, 3, 4):
                fmt = f'workflow-activation-request@{version}'
                arrays += [(fmt, 'inputs', dict(kind='task-attachment', task_id=value))]
                cases += [
                    (f'{fmt}-bindings-array', dict(format=fmt, bindings=[dict(principal=value)])),
                    (f'{fmt}-replacement-object', dict(format=fmt,
                        eligible_replacements={'reviewer': {'clean_key': dict(principal=value)}})),
                    (f'{fmt}-replacements-array', dict(format=fmt,
                        eligible_replacements=[dict(reviewer=[dict(principal=value)])])),
                    (f'{fmt}-recipients-object', dict(format=fmt,
                        inputs=[dict(kind='task-attachment', recipients={'clean_key': value})])),
                ]
            cases += [(f'{fmt}-{field}-object', dict(format=fmt, **{field: {'clean_key': item}}))
                      for fmt, field, item in arrays]
            # Object-as-array and proof-as-container controls already refused;
            # numeric proof strings must also lose their scalar exemption.
            objects = [
                ('workflow-sequential-start@1', 'definition', 'definition_digest'),
                ('workflow-sequential-start@2', 'settings', 'snapshot_digest'),
                ('workflow-coding-start@1', 'release', 'definition_digest'),
                ('workflow-coding-start@2', 'mapping', 'digest'),
                ('workflow-coding-start@2', 'work', 'base'),
                ('workflow-coding-start@2', 'implementer_override', 'principal'),
                ('workflow-activation-request@4', 'authority', 'snapshot_digest'),
                ('workflow-activation-request@4', 'template', 'definition_digest'),
            ]
            cases += [(f'{fmt}-{field}-array', dict(format=fmt, **{field: [{member: value}]}))
                      for fmt, field, member in objects]
            for fmt, field in (
                ('workflow-author-handoff-command@1', 'expected_revision'),
                ('workflow-author-handoff-command@2', 'expected_revision'),
                ('workflow-document-revision-command@1', 'expected_revision'),
                ('workflow-author-revision-command@1', 'expected_revision'),
                ('workflow-sequential-control@2', 'expected_cas'),
                ('workflow-activation-request@4', 'expected_activation_revision'),
            ):
                cases.append((f'{fmt}-{field}-string', dict(format=fmt, **{field: value})))
            cases += [
                ('numeric-definition-version', dict(format='workflow-sequential-start@1', definition=dict(version=value))),
                ('numeric-result-id', dict(format='workflow-sequential-result@2', outputs=[dict(result_id=value)])),
                ('valid-array-extra', dict(format='workflow-sequential-start@1', bindings=[dict(principal='worker', extra=value)])),
                ('proof-object', dict(format='workflow-sequential-start@1', operation_key=dict(operation_key=value))),
            ]
            tables = ('tasks', 'task_results', 'audit_log', 'workflow_template_versions')
            before = tuple(rows(org, table) for table in tables)
            for name, definition in cases:
                with self.subTest(case=name):
                    with command_scope(), self.assertRaises(SecretError) as refused:
                        workflow_content(org.root, definition)
                    self.assertEqual(refused.exception.code, 'org_secret_content_refused')
                    self.assertFalse(value in str(refused.exception))
                    self.assertTrue(tuple(rows(org, table) for table in tables) == before)
            # Correctly shaped proofs remain exempt. The retired publication
            # compiler's 422 is no longer part of this content-owner contract.
            for definition in (
                dict(format='workflow-sequential-start@1', bindings=[dict(principal=value)]),
                dict(format='workflow-activation-request@4', bindings={'reviewer': dict(principal=value)},
                     eligible_replacements={'reviewer': [dict(principal=value)]},
                     inputs=[dict(kind='task-attachment', task_id=value, recipients=[value])]),
                dict(format='workflow-sequential-result@2', outputs=[dict(digest=value)]),
            ):
                with command_scope():
                    workflow_content(org.root, definition)
                self.assertTrue(tuple(rows(org, table) for table in tables) == before)

            # Surviving completion formats have strict parsers before content
            # admission: these malformed commands get 422, not a guard 409.
            # Ordinary-decision 409/no-store remains covered by the neighboring
            # test_content_completion_malformed_declared_containers.
            for index, (name, definition) in enumerate(cases):
                fmt = definition['format']
                if fmt == 'workflow-sequential-start@1':
                    decision = dict(action='workflow_start', workflow=definition)
                    code = 'sequential_start_invalid_decision'
                elif fmt == 'workflow-sequential-start@2':
                    decision = dict(action='workflow_start', workflows=[definition])
                    code = 'workflow_invalid_decision'
                elif fmt == 'workflow-sequential-control@2':
                    decision = dict(action='workflow_control', workflow=definition)
                    code = 'workflow_invalid_decision'
                else:
                    continue
                with self.subTest(http_case=name):
                    task_id, sid = f'TASK-workflow-shape-{index}', f'synthetic-workflow-shape-{index}'
                    org.db.insert_task(TaskRecord(id=task_id, assigned_agent='manager', team='retiring',
                        brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
                    org.sessions.set_active(task_id, 'manager', sid, org_slug=org.slug)
                    before = tuple(rows(org, table) for table in tables)
                    response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion',
                        headers={'X-HappyRanch-Surface': 'cli'}, json=dict(agent='manager', session_id=sid,
                            status='completed', confidence=80, output_summary='Clean summary', decision=decision))
                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(response.json()['detail']['code'], code)
                    self.assertFalse(value in response.text)
                    self.assertTrue(tuple(rows(org, table) for table in tables) == before)
                    self.assertEqual(org.sessions.get_active(task_id, 'manager'), sid)

    async def test_content_adapter_dependency_proof_path_and_extra_members(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        async with fixture(self.root / 'content-adapter-paths') as (org, client):
            store = store_for(org.root)
            value = self.sentinels[0]
            store.mutate('create', 'SYNTH_NAME', value, operation())
            body = dict(executable='/synthetic/adapter', version='1.0.0', dependency_manifest_version=1,
                        dependencies=[dict(executable='/synthetic/child', sha256='a' * 64)])
            before = rows(org, 'audit_log')
            # Stop at the external registration/probe boundary, after real HTTP admission.
            with patch('runtime.daemon.routes.adapters.register_custom_adapter',
                       side_effect=ValueError('synthetic_probe_boundary')) as probe:
                for key in ('customer_id', 'customer_digest', 'customer_sha256', 'fingerprint'):
                    with self.subTest(member=key):
                        response = await client.post('/api/v1/runtime/adapters/register', json={**body,
                            'dependencies': [{**body['dependencies'][0], key: value}]})
                        self.assertEqual(response.status_code, 409)
                        self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                        self.assertEqual(rows(org, 'audit_log'), before)
                        probe.assert_not_called()
                store.mutate('replace', 'SYNTH_NAME', 'a' * 64, operation())
                response = await client.post('/api/v1/runtime/adapters/register', json=body)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()['detail'], 'synthetic_probe_boundary')
                probe.assert_called_once()
                self.assertEqual(probe.call_args.kwargs['dependencies'], body['dependencies'])
                self.assertEqual(rows(org, 'audit_log'), before)

    async def test_content_accepted_completion_survives_current_value_recovery(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        from runtime.daemon.__main__ import _sweep_on_startup
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-result-recovery') as (org, client):
            store = store_for(org.root)
            for index, add_value in enumerate((False, True)):
                with self.subTest(current_value_added=add_value):
                    sid, task_id = f'synthetic-recovery-{index}', f'TASK-content-recovery-{index}'
                    summary = 'SyntheticAlreadyAdmittedRecoverySummary'
                    org.db.insert_task(TaskRecord(id=task_id, assigned_agent='worker', team='retiring',
                        brief='Clean task', status=TaskStatus.IN_PROGRESS, current_session_id=sid, task_type='subtask'))
                    org.sessions.set_active(task_id, 'worker', sid, org_slug=org.slug)
                    with patch('runtime.daemon.routes.tasks.enqueue_task'):
                        response = await client.post(f'/api/v1/orgs/alpha/tasks/{task_id}/completion',
                            json=dict(agent='worker', session_id=sid, status='completed', confidence=80, output_summary=summary))
                    self.assertEqual(response.status_code, 200)
                    result = org.db.get_latest_task_result(task_id, 'worker', sid)
                    self.assertIsNotNone(result)
                    if add_value:
                        store.mutate('create', 'SYNTH_NAME', summary, operation())
                    _sweep_on_startup(org.db, client._transport.app.state.daemon.queue, org.slug, org.orchestrator)
                    self.assertEqual(org.db.get_task(task_id).status, TaskStatus.COMPLETED)
                    self.assertEqual(org.db.get_latest_task_result(task_id, 'worker', sid), result)
                    before = tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log'))
                    _sweep_on_startup(org.db, client._transport.app.state.daemon.queue, org.slug, org.orchestrator)
                    self.assertTrue(tuple(rows(org, table) for table in ('tasks', 'task_results', 'audit_log')) == before)

    async def publication_fixture(self, name: str, legacy: bool = False) -> tuple:
        from scripts.test_agent_retirement import fixture
        from runtime.models import DreamRecord, DreamStatus, TaskRecord, TaskStatus
        from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
        from datetime import datetime, timezone, timedelta
        self.beta, _ = await self.enterAsyncContext(fixture(self.root/(name+"-beta"), slug="beta"))
        self.beta_state = publication_state(self.beta)
        org, client = await self.enterAsyncContext(fixture(self.root/name))
        org.db.insert_audit_log("kb:past", "worker", "historical", {"stamp": "unchanged"})
        now = datetime.now(timezone.utc)
        org.db.insert_dream(DreamRecord(id="DREAM-101",agent_name="worker",local_date=now.date().isoformat(),
            scheduled_for=now, window_end=now,status=DreamStatus.RUNNING))
        org.db.insert_task(TaskRecord(id="TASK-1",assigned_agent="worker",brief="Check",status=TaskStatus.COMPLETED,
                                     completed_at=now-timedelta(minutes=1)))
        ws = org.root/"workspaces/worker"
        store = MemoryStore(ws/"memory")
        note = MemoryItem("MEM-001","first","First","ops","Fact\n")
        path = store.path_for(note.id,note.slug)
        path.write_text(store._serialize(note))
        proposal = dict(kind="correct",target_id=note.id,body="Correction",evidence=["TASK-1"],
                        revision=hashlib.sha256(path.read_bytes()).hexdigest())
        if legacy:
            (ws/"memory").rename(ws/"learnings")
        return org, client, dict(summary="Quiet",memory_proposals=[proposal],
            learnings=[dict(slug=k,title=k.title(),topic="notes",body=k+" facts") for k in ("alpha","bravo")],
            founder_thread=dict(needed=True,subject="Review",body_markdown="Check"),
            kb_candidates=[dict(slug=k,title=k.title()+" guide",topic="ops",rationale="Why"+k,
                                body_markdown=k.title()+"Body\n") for k in ("oak","pine")])

    async def refused_publication(self, org, client, body: dict, value: str, endpoint: str = "/dreams/DREAM-101/complete",
                                  status: int = 409) -> None:
        import logging
        from runtime.daemon.routes import dreams
        before = publication_state(org)
        store = store_for(org.root)
        class CheckLog(logging.Handler):
            matched = False

            def emit(self, record):
                self.matched |= value in self.format(record)

        with ExitStack() as stack:
            handler = CheckLog()
            logging.getLogger().addHandler(handler)
            stack.callback(logging.getLogger().removeHandler, handler)
            # Detect transient effects even if a later compensating write would undo them.
            observed = [(dreams.dream_proposals, "save"), (dreams, "_create_agent_thread_locked"),
                        (dreams, "_publish_thread_event"), (dreams, "migrate_workspace"),
                        (os, "replace"), (os, "link")]
            calls = [stack.enter_context(patch.object(obj, name, wraps=getattr(obj, name))) for obj, name in observed]
            read = stack.enter_context(patch.object(store, "content_snapshot", wraps=store.content_snapshot))
            response = await client.post("/api/v1/orgs/alpha"+endpoint,json=body)
            self.assertEqual(response.status_code,status)
            if status == 409:
                self.assertTrue(response.json()["detail"]["code"] == "org_secret_content_refused")
            self.assertTrue(value not in response.text)
            self.assertFalse(handler.matched)
            self.assertEqual(read.call_count,1)
            self.assertFalse(any(call.called for call in calls))
        self.assertTrue(before == publication_state(org))
        self.assertTrue(self.beta_state == publication_state(self.beta))

    async def test_dream_all_authored_fields_refuse(self) -> None:
        for legacy in (False, True):
            org,client,body = await self.publication_fixture("authored"+str(legacy), legacy)
            store = store_for(org.root)
            value = "synth"+uuid.uuid4().hex
            store.mutate("create","SYNTH_NAME",value,operation())
            fields = [(body,"summary"),(body["memory_proposals"][0],"body")]
            fields.extend((body["founder_thread"],k) for k in ("subject","body_markdown"))
            fields.extend((item,k) for group in ("learnings","kb_candidates") for item in body[group] for k in item)
            for i,(item,key) in enumerate(fields):
                with self.subTest(legacy=legacy,field=i), patch.dict(item,{key:value}):
                    await self.refused_publication(org,client,body,value)
            store.mutate("replace","SYNTH_NAME",self.sentinels[0],operation())
            response = await client.post("/api/v1/orgs/alpha/dreams/DREAM-101/complete",json=body)
            self.assertEqual(response.status_code,200)
            self.assertEqual(org.db.get_dream("DREAM-101").new_learnings_count,2)
            self.assertEqual(len(org.db.list_dream_kb_candidates()),2)
            self.assertEqual(len(org.db.get_audit_logs_by_action("thread_started")), 1)
            self.assertEqual(len(org.db.get_audit_logs_by_action("kb_published")), 2)
            self.assertTrue(self.beta_state == publication_state(self.beta))

    async def test_admit_allocated_serialized_and_projected_kb(self) -> None:
        org,client,body = await self.publication_fixture("derived")
        store = store_for(org.root)
        base = "/api/v1/orgs/alpha"
        data = dict(agent="worker",slug="oak",topic="ops",title="Original",body="Seed",type="reference")
        for entry in (data,dict(data,slug="yew",title="Retained guide")):
            self.assertEqual((await client.post(base+"/kb",json=entry)).status_code,200)
        header = "authored_by: worker\nauthored_at:"
        retained = "Retained guide"
        for i,value in enumerate(("oak-2",header,retained,"- `oak-2` — Oak guide",
              "Oak guide\n- `yew`", "Pine guide\n- `yew`")):
            self.assertFalse(value in json.dumps(body,ensure_ascii=False))
            store.mutate("create" if not i else "replace","SYNTH_NAME",value,operation())
            await self.refused_publication(org,client,body,value)
            if value in (header,retained):
                await self.refused_publication(org,client,dict(data,slug="elm",title="XYZ"),value,"/kb")
                await self.refused_publication(org,client,data,value,"/kb/oak")
            if value==retained:
                await self.refused_publication(org,client,{},value,"/kb/reindex")
        self.backend.locked = True
        await self.refused_publication(org,client,body,value)
        self.backend.locked = False
        with patch.object(store,"_read",side_effect=SecretError("store_unavailable",503)):
            await self.refused_publication(org,client,body,value,status=503)
        store.mutate("replace","SYNTH_NAME",self.sentinels[0],operation())
        self.assertEqual((await client.post(base+"/dreams/DREAM-101/complete",json=body)).status_code,200)
        self.assertEqual(len(org.db.get_audit_logs_by_action("thread_started")),1)
        self.assertEqual([r["payload"]["source"] for r in org.db.get_audit_logs_by_action("kb_published")],
                         ["agent", "agent", "dream", "dream"])
        store.mutate("replace","SYNTH_NAME",retained,operation())
        store._key = None
        self.backend.locked = True
        self.assertEqual((await client.post(base+"/kb/reindex")).status_code,200)

    async def test_content_dream_intermediate_index_atomic(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.models import DreamRecord, DreamStatus
        from datetime import datetime, timezone, timedelta
        async with fixture(self.root / 'content-dream-intermediate') as (org, client):
            store = store_for(org.root)
            now = datetime.now(timezone.utc)
            org.db.insert_dream(DreamRecord(id='DRM-intermediate', agent_name='worker', local_date=now.date().isoformat(),
                scheduled_for=now, window_end=now + timedelta(hours=1), status=DreamStatus.RUNNING))
            body = dict(summary='Clean summary', learnings=[
                dict(slug='first', title='First clean reflection', topic='synthetic', body='Clean first body'),
                dict(slug='second', title='Second clean reflection', topic='synthetic', body='Clean second body')],
                founder_thread=dict(needed=True, subject='  Clean review subject  ', body_markdown='Clean founder message'))
            def effects():
                return (files(org.root / 'workspaces/worker'), files(org.root / 'threads'),
                        tuple(rows(org, table) for table in ('threads', 'thread_messages', 'audit_log', 'dreams', 'dream_kb_candidates')))
            before = effects()
            for index, value in enumerate(('## synthetic (1)', '## synthetic (2)', ' — First clean reflection')):
                with self.subTest(form=index):
                    store.mutate('create' if index == 0 else 'replace', 'SYNTH_NAME', value, operation())
                    response = await client.post('/api/v1/orgs/alpha/dreams/DRM-intermediate/complete', json=body)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                    self.assertTrue(effects() == before)
                    self.assertEqual(org.db.get_dream('DRM-intermediate').status, DreamStatus.RUNNING)
            store.mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-intermediate/complete', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(org.db.get_dream('DRM-intermediate').status, DreamStatus.COMPLETED)
            self.assertEqual(len(rows(org, 'threads')), len(before[2][0]) + 1)
            self.assertEqual(len(rows(org, 'thread_messages')), len(before[2][1]) + 1)
            self.assertEqual(len(list((org.root / 'workspaces/worker/memory').glob('MEM-*.md'))), 2)
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-intermediate/complete', json=body)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(len(rows(org, 'threads')), len(before[2][0]) + 1)

    async def test_content_dream_compaction_index_before_thread(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
        from runtime.models import DreamRecord, DreamStatus
        from datetime import datetime, timezone, timedelta
        async with fixture(self.root / 'content-dream-compaction') as (org, client):
            memory = MemoryStore(org.root / 'workspaces/worker/memory')
            for index in range(3):
                item = memory.write_entry(MemoryItem(id=f'MEM-{index + 1:03d}', slug=f'old-{index}',
                    title='Clean old reflection', topic='synthetic', body='Clean old body', salience=0), agent='worker')
                # Seed genuinely historical data; production writes stamp the current time.
                item.authored_at = '2020-01-01T00:00:00Z'
                item.updated_at = item.authored_at
                memory.path_for(item.id, item.slug).write_text(memory._serialize(item))
            (org.root / 'org/config.yaml').write_text('memory_compaction:\n  enabled: true\n  auto_trigger_entry_count: 1\n')
            now = datetime.now(timezone.utc)
            org.db.insert_dream(DreamRecord(id='DRM-compaction', agent_name='worker', local_date=now.date().isoformat(),
                scheduled_for=now, window_end=now + timedelta(hours=1), status=DreamStatus.RUNNING))
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', '## synthetic (2)', operation())
            body = dict(summary='Clean summary', learnings=[
                dict(slug='first', title='First clean reflection', topic='synthetic', body='Clean first body'),
                dict(slug='second', title='Second clean reflection', topic='synthetic', body='Clean second body')],
                founder_thread=dict(needed=True, subject='Clean subject', body_markdown='Clean message'))
            def effects():
                return (files(memory._root), files(org.root / 'threads'),
                        tuple(rows(org, table) for table in ('threads', 'thread_messages', 'audit_log', 'dreams')))
            before = effects()
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-compaction/complete', json=body)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
            self.assertTrue(effects() == before)
            store.mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-compaction/complete', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(org.db.get_dream('DRM-compaction').status, DreamStatus.COMPLETED)
            self.assertEqual(len(rows(org, 'threads')), len(before[2][0]) + 1)
            self.assertEqual(sum(item.lifecycle == 'evicted' for item in memory.list_entries()), 3)

    async def test_content_retained_native_writer_refusal_zero_effect(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.org_secrets.content import REFUSAL_CODE
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-native-writer') as (org, client):
            secret_store = store_for(org.root)
            # Each owner supplies its own native refusal in this same fixture.
            # M2 permits precisely the existing reservation/settlement actions.
            prefix = '/api/v1/orgs/alpha/agents'
            sid = 'synthetic-manager-session'
            org.db.insert_task(TaskRecord(id='TASK-manager', assigned_agent='manager', team='retiring',
                brief='Synthetic management', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            org.sessions.set_active('TASK-manager', 'manager', sid, org_slug=org.slug)
            revision = hashlib.sha256((org.root / 'org/agents/worker.md').read_bytes()).hexdigest()
            management = dict(action='update', name='worker', task_id='TASK-manager', session_id=sid,
                              expected_revision=revision, description='Synthetic updated description')
            # Missing canonical definition with an existing workspace reaches
            # manage_repo's in-interval 404, rather than its outer workspace gate.
            (org.root / 'workspaces/missing').mkdir()
            cases = [
                ('R008', 'POST', prefix + '/missing/repos', dict(action='add', repo_name='synthetic', url='https://example.invalid/repo'),
                 prefix + '/worker/repos', dict(action='add', repo_name='synthetic', url='https://example.invalid/repo'), 'Synthetic role.', 404),
                ('R009', 'POST', prefix + '/manage', {**management, 'expected_revision': '0' * 64},
                 prefix + '/manage', management, 'Synthetic role.', 409),
                ('R012', 'PUT', prefix + '/worker/system-prompt', dict(system_prompt='Synthetic replacement', expected_revision='0' * 64),
                 prefix + '/worker/system-prompt', dict(system_prompt='Synthetic replacement', expected_revision=revision), 'Synthetic role.', 409),
                ('R013', 'PUT', prefix + '/missing/executor', dict(executor='claude'),
                 prefix + '/worker/executor', dict(executor='claude'), 'Synthetic role.', 404),
                ('R014', 'PUT', prefix + '/worker/model', dict(model=None, expected_executor='codex'),
                 prefix + '/worker/model', dict(model=None), 'Synthetic role.', 409),
                ('R015', 'POST', prefix + '/worker/approve', {},
                 prefix + '/worker/approve', {}, 'Synthetic role.', 409),
            ]
            # Approval needs the real pending source for its retained refusal.
            pending = org.root / 'org/agents/_pending'
            pending.mkdir(exist_ok=True)
            for case, method, baseline_url, baseline_body, url, body, value, baseline_status in cases:
                with self.subTest(owner=case):
                    secret_store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
                    count = len(rows(org, 'audit_log'))
                    baseline = await client.request(method, baseline_url, json=baseline_body)
                    self.assertEqual(baseline.status_code, baseline_status)
                    baseline_code = {'R009': 'stale_agent_revision', 'R012': 'stale_agent_revision',
                                     'R013': 'agent_not_found', 'R014': 'reasoning_executor_changed'}.get(case)
                    if baseline_code is not None:
                        self.assertEqual(baseline.json()['detail']['code'], baseline_code)
                    baseline_delta = org.db.execute('SELECT action, payload FROM audit_log ORDER BY id').fetchall()[count:]
                    baseline_actions = [r['action'] for r in baseline_delta]
                    baseline_states = [json.loads(r['payload']).get('state') for r in baseline_delta]
                    self.assertEqual(baseline_states, ['active', 'settled'])
                    if case == 'R015':
                        (org.root / 'org/agents/worker.md').rename(pending / 'worker.md')
                    if case == 'R012':
                        # The new body replaces the old prompt; retain a different
                        # authored field that the complete definition republishes.
                        value = 'Synthetic description retained'
                        target = org.root / 'org/agents/worker.md'
                        target.write_text(target.read_text().replace('executor: claude', 'executor: claude\ndescription: ' + value))
                        body = {**body, 'expected_revision': hashlib.sha256(target.read_bytes()).hexdigest()}
                    secret_store.mutate('replace', 'SYNTH_NAME', value, operation())
                    before = (files(org.root / 'org'), files(org.root / 'workspaces'),
                              rows(org, 'tasks'), rows(org, 'task_results'))
                    count = len(rows(org, 'audit_log'))
                    response = await client.request(method, url, json=body)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
                    after = (files(org.root / 'org'), files(org.root / 'workspaces'),
                             rows(org, 'tasks'), rows(org, 'task_results'))
                    self.assertTrue(after == before, 'retained refusal changed business state')
                    delta = org.db.execute('SELECT action, payload FROM audit_log ORDER BY id').fetchall()[count:]
                    self.assertEqual([r['action'] for r in delta], baseline_actions, 'native refusal audit delta differs')
                    self.assertFalse(any(value in r['payload'] for r in delta))
                    self.assertEqual([json.loads(r['payload']).get('state') for r in delta], baseline_states)
                    print(json.dumps(dict(case=case, baseline_actions=baseline_actions, content_actions=[r['action'] for r in delta], business_unchanged=True)))
                    secret_store.mutate('delete', 'SYNTH_NAME', None, operation())
                    if case == 'R012':
                        target.write_text(target.read_text().replace('\ndescription: ' + value, ''))
                    if case == 'R015':
                        (pending / 'worker.md').rename(org.root / 'org/agents/worker.md')

            # Authored-only refusals happen before any native reservation.
            secret_store.mutate('create', 'SYNTH_NAME', 'Synthetic authored value', operation())
            for suffix, body in [('model', {'model': 'Synthetic authored value'}),
                                 ('system-prompt', {'system_prompt': 'Synthetic authored value', 'expected_revision': revision})]:
                before = rows(org, 'audit_log')
                response = await client.put(prefix + '/worker/' + suffix, json=body)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
                self.assertTrue(rows(org, 'audit_log') == before)

    async def test_content_init_fresh_retained_refusal_before_business_write(self) -> None:
        from contextlib import asynccontextmanager
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.daemon.routes import agents
        from runtime.org_secrets.content import REFUSAL_CODE

        deltas = {}
        for case in ('admission', 'admission-bulk', 'fresh-baseline', 'fresh-content', 'fresh-replaced', 'clone-baseline', 'clone-content'):
            with self.subTest(case=case):
                async with fixture(self.root / case) as (org, client):
                    value = 'Synthetic fresh retained initialization role'
                    store_for(org.root).mutate('create', 'SYNTH_NAME', value, operation())
                    definition = org.root / 'org/agents/worker.md'
                    original = definition.read_text()
                    if case.startswith('clone'):
                        original = original.replace('executor: claude',
                            'executor: claude\nrepos:\n  sample: https://synthetic.invalid/repo')
                        definition.write_text(original)
                    workspace = org.root / 'workspaces/worker'
                    workspace.rename(org.root / 'workspaces/retained-worker')
                    before = (files(workspace), rows(org, 'audit_log'))
                    interval = agents._consumer_writer_interval
                    load_agent = agents.prompt_loader.load_agent
                    fresh_read = [False]
                    reached = []

                    def load(*args, **kwargs):
                        if case == 'fresh-baseline' and fresh_read[0]:
                            return None
                        return load_agent(*args, **kwargs)

                    def change_source():
                        if case.endswith('baseline'):
                            definition.unlink()
                        else:
                            definition.write_text(original.replace('Synthetic role.', value))

                    @asynccontextmanager
                    async def change_before_interval(*args, **kwargs):
                        if case in {'fresh-content', 'fresh-replaced'}:
                            change_source()
                            if case == 'fresh-replaced':
                                store_for(org.root).mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
                        async with interval(*args, **kwargs) as owner:
                            fresh_read[0] = True
                            yield owner

                    def clone(*args, **kwargs):
                        reached.append('clone')
                        change_source()
                        return True

                    def bootstrap(*args, **kwargs):
                        reached.append('bootstrap')
                        raise RuntimeError('synthetic bootstrap tripwire')

                    if case.startswith('admission'):
                        change_source()
                    with patch.object(agents, '_consumer_writer_interval', change_before_interval), \
                            patch.object(agents.prompt_loader, 'load_agent', load), \
                            patch.object(agents.ContextBuilder, 'clone_repo', clone), \
                            patch.object(agents.ContextBuilder, 'ensure_workspace_ready', bootstrap):
                        response = await client.post('/api/v1/orgs/alpha/agents/init',
                            json={} if case == 'admission-bulk' else {'agent': 'worker'})
                    definition.write_text(original)
                    delta = rows(org, 'audit_log')[len(before[1]):]
                    audit = org.db.execute('SELECT action, payload FROM audit_log ORDER BY id').fetchall()[len(before[1]):]
                    deltas[case] = [(row['action'], json.loads(row['payload']).get('state')) for row in audit]
                    self.assertFalse(any(value in row['payload'] for row in audit))
                    self.assertFalse(value in response.text)
                    self.assertFalse('bootstrap' in reached)
                    self.assertTrue(files(workspace) == before[0])
                    if case.startswith('admission'):
                        self.assertEqual(response.status_code, 409)
                        self.assertEqual(response.json()['detail']['code'], REFUSAL_CODE)
                        self.assertEqual(delta, [])
                        self.assertFalse(workspace.exists())
                    else:
                        self.assertEqual(response.status_code, 200)
                        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                        self.assertEqual(events[-1]['phase'], 'error')
                        self.assertFalse(any(event['phase'] in {'done', 'all_done'} for event in events))
                        if case.endswith('content') or case == 'fresh-replaced':
                            self.assertEqual(events[-1]['detail'], REFUSAL_CODE)
                        self.assertEqual(workspace.exists(), case.startswith('clone'))
                        self.assertEqual([state for _, state in deltas[case]],
                                         ['active', 'unknown' if case.startswith('clone') else 'settled'])
        self.assertEqual(deltas['fresh-content'], deltas['fresh-baseline'])
        self.assertEqual(deltas['fresh-replaced'], deltas['fresh-baseline'])
        self.assertEqual(deltas['clone-content'], deltas['clone-baseline'])

    async def test_content_dream_compound_retained_memory_before_thread(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
        from runtime.models import DreamRecord, DreamStatus
        from datetime import datetime, timezone, timedelta
        async with fixture(self.root / 'content-dream-compound') as (org, client):
            memory = org.root / 'workspaces/worker/memory'
            entry = MemoryItem(id='MEM-001', slug='retained', title='Synthetic retained index title',
                               topic='synthetic', body='Clean retained body')
            MemoryStore(memory).write_entry(entry, agent='worker')
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', entry.title, operation())
            now = datetime.now(timezone.utc)
            org.db.insert_dream(DreamRecord(id='DRM-content', agent_name='worker', local_date=now.date().isoformat(),
                scheduled_for=now, window_end=now + timedelta(hours=1), status=DreamStatus.RUNNING))
            body = dict(summary='Synthetic clean dream summary', learnings=[dict(slug='next-entry',
                title='Clean new reflection', topic='synthetic', body='Clean new reflection body')],
                founder_thread=dict(needed=True, subject='Synthetic founder subject', body_markdown='Clean founder message'))
            before = (files(memory), files(org.root / 'threads'), rows(org, 'threads'),
                      rows(org, 'dreams'), rows(org, 'audit_log'))
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-content/complete', json=body)
            self.assertEqual(response.status_code, 409)
            self.assertTrue((files(memory), files(org.root / 'threads'), rows(org, 'threads'),
                             rows(org, 'dreams'), rows(org, 'audit_log')) == before)
            # A derived index can join constant formatting with clean fields.
            store.mutate('replace', 'SYNTH_NAME', ' — Clean new reflection', operation())
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-content/complete', json=body)
            self.assertEqual(response.status_code, 409)
            self.assertTrue((files(memory), files(org.root / 'threads'), rows(org, 'threads'),
                             rows(org, 'dreams'), rows(org, 'audit_log')) == before)
            store.mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
            response = await client.post('/api/v1/orgs/alpha/dreams/DRM-content/complete', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(org.db.get_dream('DRM-content').status, DreamStatus.COMPLETED)
            self.assertEqual(len(rows(org, 'threads')), len(before[2]) + 1)

    async def test_content_migration_preflight_before_destination(self) -> None:
        from scripts.test_agent_retirement import files
        from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
        from runtime.infrastructure.memory_migration import migrate_workspace
        root = self.root / 'content-migration'
        workspace = root / 'workspaces/worker'
        legacy = workspace / 'learnings'
        legacy.mkdir(parents=True)
        entry = MemoryItem(id='LRN-001', slug='retained', title='Synthetic migration retained title',
                           topic='synthetic', body='Clean historical memory body')
        (legacy / 'LRN-001-retained.md').write_text(MemoryStore(legacy)._serialize(entry))
        store = store_for(root)
        store.mutate('create', 'SYNTH_NAME', entry.title, operation())
        before = files(workspace)
        for value in (entry.title, ' — ' + entry.title):
            store.mutate('replace', 'SYNTH_NAME', value, operation())
            with self.subTest(source='entry' if value == entry.title else 'derived-index'):
                with self.assertRaises(SecretError) as caught:
                    migrate_workspace(workspace)
                self.assertEqual(caught.exception.code, 'org_secret_content_refused')
                self.assertTrue(files(workspace) == before)
                self.assertFalse((workspace / 'memory').exists())
        store.mutate('delete', 'SYNTH_NAME', None, operation())
        result = migrate_workspace(workspace)
        self.assertTrue(result['migrated'])
        self.assertEqual(result['count'], 1)
        self.assertFalse(legacy.exists())
        self.assertEqual(MemoryStore(workspace / 'memory').read_entry('MEM-001').title, entry.title)

    async def test_content_instill_batch_before_operation(self) -> None:
        from scripts.verify_knowledge_instill import fixture, confirmation, snapshot
        with fixture() as f:
            store = store_for(f.org.root)
            selected = f.archive['items'][1]['content']
            store.mutate('create', 'SYNTH_NAME', selected, operation())
            body = confirmation(f)
            def effects():
                counts = tuple(f.db._conn.execute('SELECT (SELECT COUNT(*) FROM knowledge_import_operations),'
                    '(SELECT COUNT(*) FROM knowledge_import_items),(SELECT COUNT(*) FROM audit_log)').fetchone())
                return snapshot(f), counts
            before = effects()
            # The second selected item refuses the entire batch, including the
            # operation reservation and the otherwise-clean first memory item.
            with self.assertRaises(SecretError) as caught:
                await f.owner.submit('recipient', body)
            self.assertEqual(caught.exception.code, 'org_secret_content_refused')
            self.assertTrue(effects() == before)
            # Native formatting joins clean title/body into the future index.
            store.mutate('replace', 'SYNTH_NAME', ' — Synthetic lesson 1', operation())
            with self.assertRaises(SecretError) as caught:
                await f.owner.submit('recipient', body)
            self.assertEqual(caught.exception.code, 'org_secret_content_refused')
            self.assertTrue(effects() == before)
            store.mutate('replace', 'SYNTH_NAME', '## inherited (1)', operation())
            with self.assertRaises(SecretError) as caught:
                await f.owner.submit('recipient', body)
            self.assertEqual(caught.exception.code, 'org_secret_content_refused')
            self.assertTrue(effects() == before)
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            result = await f.owner.submit('recipient', body)
            self.assertEqual((result.state, result.imported, result.failed, result.pending), ('Succeeded', 2, 0, 0))
            self.assertEqual(len(f.memory.list_entries()), 2)
            repeated = await f.owner.submit('recipient', body)
            self.assertEqual(repeated.operation_id, result.operation_id)
            self.assertEqual(effects()[1][0], before[1][0] + 1)

    async def test_content_authored_skill_and_settings_before_native_reservation(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        async with fixture(self.root / 'content-native-authored') as (org, client):
            value = self.sentinels[0]
            store_for(org.root).mutate('create', 'SYNTH_NAME', value, operation())
            cases = [
                ('POST', '/custom-skills', dict(slug='synthetic-skill', name='Synthetic', skill_md=value)),
                ('PATCH', '/custom-skills/99999', dict(name=value)),
                ('POST', '/custom-skills/99999/versions', dict(skill_md=value)),
                ('POST', '/custom-skills/99999/retire', dict(reason=value)),
                ('PUT', '/custom-skills/99999/eligibility', [dict(scope_type='org', scope_target=value)]),
                ('PUT', '/settings/org', dict(dreaming=dict(schedule=dict(timezone='UTC')))),
            ]
            for method, path, body in cases:
                with self.subTest(path=path):
                    if path == '/settings/org':
                        store_for(org.root).mutate('replace', 'SYNTH_NAME', 'UTC', operation())
                    before = (rows(org, 'audit_log'), files(org.root / 'org'), rows(org, 'custom_skills'))
                    response = await client.request(method, '/api/v1/orgs/alpha' + path, json=body)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                    self.assertTrue((rows(org, 'audit_log'), files(org.root / 'org'), rows(org, 'custom_skills')) == before)

    async def test_content_saved_todo_current_snapshot_before_task_creation(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.models import ScheduleRecord, ScheduleKind, ScheduleStatus
        from datetime import datetime, timezone
        async with fixture(self.root / 'content-todo-retained') as (org, client):
            value = 'Synthetic saved future brief'
            now = datetime.now(timezone.utc)
            org.db.schedules.insert(ScheduleRecord(id='SCH-content', agent_name='worker', team='retiring',
                kind=ScheduleKind.ONE_SHOT, fire_at=now, normalized_brief=value,
                source_instruction='Synthetic operator instruction', status=ScheduleStatus.FIRING))
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', value, operation())
            before = (rows(org, 'tasks'), rows(org, 'schedules'), rows(org, 'audit_log'), files(org.root / 'schedules'))
            response = await client.post('/api/v1/orgs/alpha/schedules/SCH-content/spawn', json=dict(summary='Clean spawn summary'))
            self.assertEqual(response.status_code, 409)
            self.assertTrue((rows(org, 'tasks'), rows(org, 'schedules'), rows(org, 'audit_log'), files(org.root / 'schedules')) == before)
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            with patch('runtime.daemon.routes.schedules.enqueue_task'):
                response = await client.post('/api/v1/orgs/alpha/schedules/SCH-content/spawn', json=dict(summary='Clean spawn summary'))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(rows(org, 'tasks')), len(before[0]) + 1)

    async def test_content_handwritten_and_validation_errors_are_input_free(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        async with fixture(self.root / 'content-closed-errors') as (org, client):
            value = 'SyntheticClosedErrorSentinel'
            state = client._transport.app.state.daemon
            tokens = state.registration_token_store
            for scope in ('org', 'runtime'):
                if scope == 'org':
                    token, _ = tokens.mint('alpha', 'synthetic-profile')
                    path = '/api/v1/orgs/alpha/executors/conformance-checkin'
                    pending = lambda: tokens.get_pending_steps(token, 'alpha')
                else:
                    token, _ = tokens.mint_runtime('synthetic-profile', 'binary')
                    path = '/api/v1/executors/runtime/conformance-checkin'
                    pending = lambda: tokens.get_pending_steps_runtime(token)
                cases = [
                    (dict(step_id=value), 'unknown_step'),
                    (dict(step_id='emit_envelope', envelope=dict(envelope_version=value)), 'invalid_envelope_version'),
                    (dict(step_id='emit_envelope', envelope=dict(envelope_version=1, token_usage={value: 1})), 'invalid_token_usage'),
                ]
                for body, code in cases:
                    with self.subTest(scope=scope, code=code):
                        before = pending()
                        response = await client.post(path, json=body, headers={'Authorization': 'Bearer ' + token})
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json()['detail']['code'], code)
                        self.assertFalse(value in response.text)
                        self.assertEqual(pending(), before)
                response = await client.post(path, json=dict(step_id='emit_envelope',
                    envelope=dict(envelope_version=1, token_usage=dict(input_tokens=1))),
                    headers={'Authorization': 'Bearer ' + token})
                self.assertEqual(response.status_code, 200)
            # This valid DTO reaches the domain constraint validator. Dynamic
            # keys must not be reflected as error paths by the private wrapper.
            before = rows(org, 'audit_log')
            response = await client.post('/api/v1/orgs/alpha/task-attributes/definitions', json=dict(
                expected_version=0, type='string', name='Synthetic attribute', constraints={value: True}))
            self.assertEqual(response.status_code, 422)
            self.assertFalse(value in response.text)
            self.assertEqual(rows(org, 'audit_log'), before)
            from runtime.infrastructure.kb_store import KBStore
            with patch.object(KBStore, 'search', side_effect=ValueError(value)):
                response = await client.post('/api/v1/orgs/alpha/agents/worker/memory/entries/search',
                    json=dict(query='Synthetic query', include_kb=True))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['warnings'], ['kb_search_unavailable'])
            self.assertFalse(value in response.text)
            from runtime.orchestrator.teams import TeamsRegistry
            with patch.object(TeamsRegistry, 'needs_empty_default', side_effect=ValueError(value)):
                response = await client.post('/api/v1/orgs/alpha/teams/ensure-default')
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['committed'], False)
            self.assertFalse(value in response.text)
            with patch.object(org.workflow_authority, 'verify_admission_ready', side_effect=ValueError(value)):
                response = await client.post('/api/v1/orgs/alpha/teams/ensure-default')
            self.assertEqual(response.status_code, 202)
            self.assertFalse(response.json()['authority']['ready'])
            self.assertFalse(value in response.text)

    async def test_content_saved_chain_rechecks_before_child_and_settles_failure(self) -> None:
        from scripts.test_agent_retirement import fixture, rows
        from runtime.models import BlockKind, ChainLeg, CompletionReport, TaskRecord, TaskStatus
        from runtime.orchestrator.chain import ChainState
        from runtime.orchestrator import run_step
        async with fixture(self.root / 'content-chain-retained') as (org, client):
            value = 'Synthetic saved chain prompt'
            chain = ChainState(0, None, [ChainLeg(agent='worker', prompt=value)], 1).serialize()
            org.db.insert_task(TaskRecord(id='TASK-content-parent', assigned_agent='manager', team='retiring',
                brief='Synthetic parent brief', status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED,
                active_chain=chain))
            org.db.update_task_active_chain('TASK-content-parent', chain)
            org.db.insert_task(TaskRecord(id='TASK-content-child', parent_task_id='TASK-content-parent',
                assigned_agent='worker', team='retiring', brief='Synthetic earlier brief', status=TaskStatus.COMPLETED,
                task_type='subtask'))
            report = CompletionReport(task_id='TASK-content-child', agent='worker', status='completed', confidence=80,
                output_summary='Synthetic prior completion')
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', value, operation())
            before_count = len(rows(org, 'tasks'))
            outcome = run_step._advance_chain_for_completed_child(orch=org.orchestrator, parent_task_id='TASK-content-parent',
                child_task_id='TASK-content-child', expected_active_chain_json=chain, report=report)
            self.assertEqual(outcome, 'admission_failed')
            self.assertEqual(len(rows(org, 'tasks')), before_count)
            self.assertIsNone(org.db.get_task('TASK-content-parent').active_chain)
            self.assertFalse(value in json.dumps(rows(org, 'audit_log')))
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            org.db.update_task_active_chain('TASK-content-parent', chain)
            with patch.object(run_step, '_enqueue_task_generation_aware'):
                outcome = run_step._advance_chain_for_completed_child(orch=org.orchestrator, parent_task_id='TASK-content-parent',
                    child_task_id='TASK-content-child', expected_active_chain_json=chain, report=report)
            self.assertEqual(outcome, 'advance')
            self.assertEqual(len(rows(org, 'tasks')), before_count + 1)

    async def test_content_task_attachment_reread_and_completion(self) -> None:
        from scripts.test_agent_retirement import fixture, files, rows
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'content-task-attachment') as (org, client):
            value = 'Synthetic retained attachment body'
            response = await client.post('/api/v1/orgs/alpha/tasks/attachments',
                files={'file': ('synthetic.txt', value.encode(), 'text/plain')})
            self.assertEqual(response.status_code, 200)
            ref = dict(storage_key=response.json()['storage_key'], display_name='synthetic.txt')
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', value, operation())
            before = (rows(org, 'tasks'), rows(org, 'task_attachments'), rows(org, 'audit_log'),
                      files(org.root / 'task-attachments'))
            response = await client.post('/api/v1/orgs/alpha/tasks',
                json=dict(owner='worker', brief='Synthetic clean task', attachments=[ref]))
            self.assertEqual(response.status_code, 409)
            self.assertTrue((rows(org, 'tasks'), rows(org, 'task_attachments'), rows(org, 'audit_log'),
                             files(org.root / 'task-attachments')) == before)
            sid = 'synthetic-attachment-completion'
            org.db.insert_task(TaskRecord(id='TASK-attachment', assigned_agent='manager', team='retiring',
                brief='Synthetic manager task', status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            org.sessions.set_active('TASK-attachment', 'manager', sid, org_slug=org.slug)
            before = (rows(org, 'tasks'), rows(org, 'task_results'), rows(org, 'task_attachments'), rows(org, 'audit_log'))
            response = await client.post('/api/v1/orgs/alpha/tasks/TASK-attachment/completion', json=dict(
                agent='manager', session_id=sid, status='completed', confidence=80, output_summary='Clean summary',
                decision=dict(action='delegate', agent='worker', prompt='Clean delegated work', attachments=[ref])))
            self.assertEqual(response.status_code, 409)
            self.assertTrue((rows(org, 'tasks'), rows(org, 'task_results'), rows(org, 'task_attachments'), rows(org, 'audit_log')) == before)
            self.assertEqual(org.sessions.get_active('TASK-attachment', 'manager'), sid)
            for details in (dict(escalation={'trigger': value}), dict(attachments=[ref])):
                response = await client.post('/api/v1/orgs/alpha/tasks/TASK-attachment/completion', json=dict(
                    agent='manager', session_id=sid, status='completed', confidence=80, output_summary='Clean summary',
                    decision=dict(action='escalate', **details)))
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()['detail']['code'], 'org_secret_content_refused')
                self.assertEqual(org.sessions.get_active('TASK-attachment', 'manager'), sid)
                self.assertTrue(tuple(rows(org, table) for table in
                    ('tasks', 'task_results', 'task_attachments', 'audit_log')) == before)
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            with patch('runtime.daemon.routes.tasks.enqueue_task'):
                response = await client.post('/api/v1/orgs/alpha/tasks',
                    json=dict(owner='worker', brief='Synthetic clean task', attachments=[ref]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(rows(org, 'task_attachments')), len(before[2]) + 1)

    async def test_content_document_decode_and_many_value_budget(self) -> None:
        import base64
        import time
        import tracemalloc
        from runtime.org_secrets.content import workflow_content, command_scope
        from runtime.org_secrets.matching import Snapshot, utf8_chunks, BLOCK_BYTES
        store = self.store()
        store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
        raw = json.dumps({'document': self.sentinels[0]}).encode()
        with command_scope(), self.assertRaises(SecretError):
            workflow_content(store.root, dict(format='workflow-author-handoff@1',
                submission_bytes_base64=base64.b64encode(raw).decode()))
        nested = self.sentinels[0]
        for _ in range(600):
            nested = {'content': [nested]}
        with command_scope(), self.assertRaises(SecretError):
            workflow_content(store.root, nested)
        # Proof/reference text is never treated as authored command prose.
        workflow_content(store.root, dict(format='workflow-sequential-start@1', operation_key=self.sentinels[0],
                                         request='Synthetic clean brief'))
        # The same spelling outside a declared shape is authored content.
        with self.assertRaises(SecretError):
            workflow_content(store.root, dict(task_id=self.sentinels[0], authority={'proof': self.sentinels[0]},
                                             brief='Synthetic clean brief'))
        values = tuple(('synthetic-pattern-%03d' % i).encode() for i in range(127)) + (b'z' * 65536,)
        self.assertTrue(sum(map(len, values)) <= 131072)
        snapshot = Snapshot(1, 'available', values)
        text = 'x' * (16 * 1024 * 1024)
        tracemalloc.start()
        started = time.perf_counter()
        self.assertFalse(snapshot.contains(utf8_chunks(text)))
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertTrue(snapshot.contains((b'x' * (BLOCK_BYTES - 9) + values[-1][:9], values[-1][9:])))
        print(json.dumps(dict(case='C20-D1', authored_bytes=len(text), values=len(values),
                             elapsed_seconds=round(elapsed, 4), peak_extra_bytes=peak)))
        # D2 extends this keeper's existing benchmark, without a new harness,
        # dependency, check or latency threshold. Output is fixed labels/numbers.
        from runtime.org_secrets.matching import MARKER, StreamingMasker
        marker_bytes = len(MARKER.encode())
        bench_cases = [
            ('clean16MiB', snapshot, text.encode(), len(text)),
            ('dense1byte', Snapshot(1, 'available', (b'z',)), b'z' * 65536, 65536 * marker_bytes),
            ('overlap', Snapshot(1, 'available', (b'aba', b'bab')), b'!' + b'ab' * 32768 + b'?', marker_bytes + 2),
            ('max65536', snapshot, b'x' * (BLOCK_BYTES - 9) + values[-1] + b'!', BLOCK_BYTES - 9 + marker_bytes + 1),
            ('mixed-orgs', Snapshot(1, 'available', tuple(('org-%d-pattern-%03d' % (o, i)).encode()
                for o in range(4) for i in range(128))), b'x' * (1024 * 1024), 1024 * 1024),
        ]
        for label, selected, raw, expected_output in bench_cases:
            ticks = [0]
            async def heartbeat():
                while True:
                    ticks[0] += 1
                    await asyncio.sleep(0.001)
            def measure():
                tracemalloc.start()
                began = time.perf_counter()
                matched = selected.contains(raw[i:i + BLOCK_BYTES] for i in range(0, len(raw), BLOCK_BYTES))
                matcher_elapsed = time.perf_counter() - began
                _, matcher_peak = tracemalloc.get_traced_memory()
                tracemalloc.reset_peak()
                masker = StreamingMasker(selected)
                began = time.perf_counter()
                output_bytes = pending_bytes = 0
                for start in range(0, len(raw), 8192):
                    for part in masker.feed(raw[start:start + 8192]):
                        output_bytes += len(part)
                    pending_bytes = max(pending_bytes, len(masker.pending))
                output_bytes += sum(map(len, masker.feed(b'', eof=True)))
                masker_elapsed = time.perf_counter() - began
                _, masker_peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                return dict(case='C20/C31/C32/C42-D2', shape=label, input_bytes=len(raw),
                    values=len(selected.values), value_bytes=sum(map(len, selected.values)), matched=matched,
                    matcher_seconds=round(matcher_elapsed, 4), masker_seconds=round(masker_elapsed, 4),
                    matcher_peak_bytes=matcher_peak, masker_peak_bytes=masker_peak,
                    output_bytes=output_bytes, pending_bytes=pending_bytes)
            pulse = asyncio.create_task(heartbeat())
            try:
                measurements = await asyncio.to_thread(measure)
            finally:
                pulse.cancel()
                await asyncio.gather(pulse, return_exceptions=True)
            self.assertEqual(measurements['output_bytes'], expected_output)
            self.assertLessEqual(measurements['pending_bytes'], max(map(len, selected.values)) - 1)
            measurements['event_loop_ticks'] = ticks[0]
            print(json.dumps(measurements))
        import logging
        from runtime.org_secrets import output
        log_values = bench_cases[-1][1].values
        with patch.object(logging.Handler, 'format', logging.Handler.format), \
             patch.object(output, '_PUBLISHED', {self.root / str(o): Snapshot(1, 'available',
                 log_values[o * 128:(o + 1) * 128]) for o in range(4)}), \
             patch.object(output, '_ORG_ROOTS', None):
            output.install_closed_secret_logging()
            handler = logging.StreamHandler()
            record = logging.LogRecord('synthetic', logging.INFO, 'synthetic.py', 1, '%s',
                ('x' * (1024 * 1024),), None)
            tracemalloc.start()
            started = time.perf_counter()
            rendered = handler.format(record)
            elapsed = time.perf_counter() - started
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            self.assertEqual(len(rendered), 1024 * 1024)
            print(json.dumps(dict(case='C32/C42-formatter', orgs=4, values=len(log_values),
                input_bytes=1024 * 1024, output_bytes=len(rendered.encode()),
                elapsed_seconds=round(elapsed, 4), peak_extra_bytes=peak)))

    async def test_content_direct_probe_owner_terminal_and_retained_zero_effect(self) -> None:
        from runtime.daemon.direct_connect_store import DirectConnectAuthorityStore
        from runtime.daemon.direct_connect_projection import project
        from runtime.daemon.direct_connect_retry import retry_validate
        from runtime.daemon.direct_connect_projection_sweep import _sweep_once
        from runtime.orchestrator.adapter_contract import AdapterMetadata, AdapterOutput, ResultText
        from runtime.org_secrets.content import probe_content
        from runtime.org_secrets.matching import MARKER
        value = self.sentinels[0]
        secrets = self.store()
        secrets.mutate('create', 'SYNTH_NAME', value, operation())
        snapshot = secrets.content_snapshot()
        wrapper = self.root / 'wrapper'
        child = self.root / 'child'
        for path in (wrapper, child):
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o700)
        digest = hashlib.sha256(wrapper.read_bytes()).hexdigest()
        authority = DirectConnectAuthorityStore(self.root / 'direct.db', runtime_root=self.root)
        try:
            authority.mint_authority(token_plaintext='synthetic-registration', name='synthetic',
                intended_profile_name='synthetic-profile', workspace_adapter_id='pi', issued_at=1, expires_at=1000)
            op = authority.reserve('synthetic-registration', identity_hash='a' * 64, identity_blob='{}', now=2)
            self.assertIsNotNone(op)
            authority.receive('synthetic-registration', op, wrapper_sha256=digest, wrapper_facts={},
                wrapper_path=wrapper, children=[dict(slot='provider', path=str(child), sha256=digest, facts={})],
                workspace_adapter_id='pi', identity_hash='a' * 64, identity_blob='{}', now=3)
            calls = []
            version = [value]
            def probe(executable, adapter_id, **kwargs):
                calls.append(True)
                return AdapterOutput(success=True, duration_seconds=0, session_id='synthetic-invocation',
                    stdout_tail=value, stderr_tail=value, result=ResultText(text=value),
                    adapter_metadata=AdapterMetadata(adapter=adapter_id, adapter_version=version[0], contract_version=1))
            def rows_before():
                return tuple(tuple(row) for row in authority._conn.execute(
                    'SELECT operation_id,state,reason FROM direct_connect_projections ORDER BY operation_id'))
            with patch('runtime.orchestrator.custom_adapter_registry.generate_adapter_id', return_value='synthetic-adapter'), \
                 patch('runtime.orchestrator.custom_adapter_registry.run_conformance_probe', side_effect=probe), \
                 patch('runtime.daemon.direct_connect_projection.bind_direct_connect_adapter', return_value={'profile_name': 'synthetic-profile'}) as bind, \
                 patch('runtime.daemon.direct_connect_retry.bind_direct_connect_adapter', return_value={'profile_name': 'synthetic-profile'}) as retry_bind:
                # Retained authored refusal precedes even the durable plan.
                retained = secrets.content_snapshot()
                from runtime.org_secrets.matching import Snapshot
                retained = Snapshot(retained.revision, 'available', (str(wrapper).encode(),))
                before = (authority.counts(), rows_before())
                with self.assertRaises(SecretError):
                    project(authority, op, now=4, content_snapshot=retained)
                self.assertTrue((authority.counts(), rows_before()) == before)
                self.assertEqual(len(calls), 0)
                outcome = project(authority, op, now=5, content_snapshot=snapshot)
                self.assertEqual(outcome.state, 'failed')
                self.assertEqual(outcome.reason, 'org_secret_content_refused')
                self.assertEqual(len(calls), 1)
                bind.assert_not_called()
                # Failed projection is terminal for both route and shared sweep.
                self.assertEqual(project(authority, op, now=6, content_snapshot=snapshot).state, 'failed')
                _sweep_once(authority, content_snapshot=lambda: snapshot)
                self.assertEqual(len(calls), 1)
                # A genuinely pending receipt uses the same post-probe failure
                # through the shared sweep; it never reaches adapter binding.
                authority.mint_authority(token_plaintext='synthetic-sweep-registration', name='synthetic',
                    intended_profile_name='sweep-profile', workspace_adapter_id='pi', issued_at=1, expires_at=1000)
                sweep_op = authority.reserve('synthetic-sweep-registration', identity_hash='b' * 64, identity_blob='{}', now=2)
                authority.receive('synthetic-sweep-registration', sweep_op, wrapper_sha256=digest, wrapper_facts={},
                    wrapper_path=wrapper, children=[dict(slot='provider', path=str(child), sha256=digest, facts={})],
                    workspace_adapter_id='pi', identity_hash='b' * 64, identity_blob='{}', now=3)
                _sweep_once(authority, content_snapshot=lambda: snapshot)
                self.assertEqual(authority.get_projection(sweep_op).state, 'failed')
                self.assertEqual(len(calls), 2)
                bind.assert_not_called()
                before = (authority.counts(), rows_before())
                with self.assertRaises(SecretError):
                    retry_validate(authority, op, now=7, content_snapshot=retained)
                self.assertTrue((authority.counts(), rows_before()) == before)
                self.assertEqual(authority._conn.execute('SELECT COUNT(*) FROM direct_connect_retry_attempts').fetchone()[0], 0)
                outcome = retry_validate(authority, op, now=8, content_snapshot=snapshot)
                self.assertEqual((outcome.state, outcome.reason), ('failed', 'org_secret_content_refused'))
                self.assertEqual(authority._conn.execute("SELECT COUNT(*) FROM direct_connect_retry_attempts WHERE state='running'").fetchone()[0], 0)
                retry_bind.assert_not_called()
                version[0] = '2.0.0'
                clean = probe(str(wrapper), 'synthetic-adapter')
                masked = probe_content(snapshot, clean)
                self.assertEqual(masked.adapter_metadata.adapter_version, '2.0.0')
                self.assertTrue(masked.stdout_tail == MARKER and masked.stderr_tail == MARKER and masked.result.text == MARKER)
                outcome = retry_validate(authority, op, now=9, content_snapshot=snapshot)
                self.assertEqual(outcome.state, 'committed')
                retry_bind.assert_called_once()
                self.assertEqual(retry_bind.call_args.args[0].version, '2.0.0')
        finally:
            authority.close()

    async def test_s01_s02_k01_k02_k03_storage_and_key_lifecycle(self) -> None:
        store = self.store()
        self.assertFalse(store.directory.exists())
        self.assertEqual(store.probe(), 'available')
        self.assertEqual(self.backend.creates, 0)
        replace = os.replace
        publication_modes = []
        def observe_publication(source, destination, **kwargs):
            publication_modes.append(stat.S_IMODE(Path(source).stat().st_mode))
            return replace(source, destination, **kwargs)
        with patch('runtime.org_secrets.store.os.replace', side_effect=observe_publication):
            store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
        self.assertEqual(publication_modes, [0o600])
        self.assertTrue(OrgSecrets(store.root).current_values()['SYNTH_NAME'] == self.sentinels[0])
        self.assertEqual(stat.S_IMODE(store.directory.stat().st_mode), 0o700)
        for path in store.directory.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.backend.locked = True
        self.assertTrue(store.current_values()['SYNTH_NAME'] == self.sentinels[0])
        restarted = OrgSecrets(store.root)
        self.assertEqual(restarted.metadata()['key_state'], 'locked')
        self.assertEqual(restarted.metadata()['secrets'][0]['name'], 'SYNTH_NAME')
        with self.assertRaises(SecretError) as caught:
            restarted.mutate('replace', 'SYNTH_NAME', self.sentinels[0], operation())
        self.assertEqual(caught.exception.code, 'key_locked')
        self.backend.locked = False
        self.assertEqual(restarted.probe(), 'available')
        original = (store.directory / 'store.json').read_bytes()
        for field in ('ciphertext', 'nonce', 'updated_at'):
            doc = json.loads(original)
            doc['records']['SYNTH_NAME'][field] = 'corrupted'
            (store.directory / 'store.json').write_text(json.dumps(doc))
            damaged = OrgSecrets(store.root)
            self.assertFalse(damaged.ready())
            self.assertEqual(self.backend.creates, 1)
        (store.directory / 'store.json').write_bytes(original)
        # Missing key over an encrypted store never permits creation/replacement.
        self.backend.keys.clear()
        missing = OrgSecrets(store.root)
        with self.assertRaises(SecretError):
            missing.mutate('create', 'SECOND', self.sentinels[0], operation())
        self.assertEqual(self.backend.creates, 1)
        missing.mutate('delete', 'SYNTH_NAME', None, operation())
        self.assertTrue(missing.ready())

    async def test_s03_concurrent_pristine_writers_and_write_failure(self) -> None:
        for same_name in (True, False):
            store = self.store('same' if same_name else 'distinct')
            def write(index: int) -> str:
                independent = OrgSecrets(store.root)
                try:
                    independent.mutate('create', 'ONE' if same_name else ('ONE' if index == 0 else 'TWO'), self.sentinels[0], operation())
                    return 'created'
                except SecretError as exc:
                    return exc.code
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(write, (0, 1)))
            self.assertEqual(sorted(results), ['created', 'secret_exists'] if same_name else ['created', 'created'])
            fresh = OrgSecrets(store.root)
            self.assertEqual(len(fresh.current_values()), 1 if same_name else 2)
        failed = self.store('failed-first')
        with patch.object(failed, '_write', side_effect=OSError('synthetic publication failure')):
            with self.assertRaises(SecretError):
                failed.mutate('create', 'ONE', self.sentinels[0], operation())
        count = self.backend.creates
        reopened = OrgSecrets(failed.root)
        reopened.mutate('create', 'ONE', self.sentinels[0], operation())
        self.assertEqual(self.backend.creates, count)
        before = (reopened.directory / 'store.json').read_bytes()
        with patch('runtime.org_secrets.store.os.replace', side_effect=OSError('synthetic atomic failure')):
            with self.assertRaises(SecretError):
                reopened.mutate('replace', 'ONE', 'synthetic replacement', operation())
        self.assertTrue((reopened.directory / 'store.json').read_bytes() == before)
        self.assertFalse(any(p.name.startswith('.store-') for p in reopened.directory.iterdir()))

    async def test_a02_a03_boundaries_and_independent_reserved_inventory(self) -> None:
        for name in ('', 'A' * 129, 'lower', 'NAME\n', 'NAME\r', 'NA\nME', 'A=B', 'A\0B'):
            with self.subTest(name_kind=len(name)), self.assertRaises(SecretError):
                validate_name(name)
        for name in ('A', 'A' * 128):
            self.assertEqual(validate_name(name), name)
        for value in ('', 'a' * 65537, 'é' * 32769, 'a\0b'):
            with self.subTest(size=len(value)), self.assertRaises(SecretError):
                validate_value(value)
        for value in ('a', 'a' * 65536, 'é' * 32768, ' \n '):
            self.assertTrue(validate_value(value) == value)
        from runtime.orchestrator.executors import _WORKSPACE_CACHE_ENV_DIRS, _ENV_VARS_TO_STRIP
        # Independent consumer inventory, not generated by reserved().
        names = set(_WORKSPACE_CACHE_ENV_DIRS) | set(_ENV_VARS_TO_STRIP) | {
            'PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'PYTHONDONTWRITEBYTECODE',
            'HAPPYRANCH_TASK_TMP_ROOT', 'HAPPYRANCH_TASK_SCRATCH_MANIFEST',
            'HAPPYRANCH_ORG_SLUG', 'HAPPYRANCH_RUNTIME_SESSION_ID',
            'ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME',
            'OPENCODE_CONFIG_CONTENT', 'PI_CODING_AGENT_DIR', 'npm_config_cache',
            'LC_ALL', 'LC_CTYPE', 'LANG', 'LANGUAGE', 'PYTHONWARNINGS',
            'PYTHONSTARTUP', 'PYTHONPATH', 'PYTHON_FUTURE_CONTROL', 'PYTHONHOME',
            'NODE_OPTIONS', 'NODE_EXTRA_CA_CERTS', 'NODE_FUTURE_CONTROL',
            'BASH_ENV', 'ENV', 'SHELLOPTS', 'BASHOPTS', 'PS4', 'IFS',
            'LD_DEBUG', 'LD_AUDIT', 'DYLD_PRINT_LIBRARIES', 'TZ', 'TMPDIR',
            'GIT_TRACE', 'GIT_FUTURE_CONTROL', 'NPM_CONFIG_FUTURE_CONTROL',
            'CURL_TRACE', 'OPENSSL_CONF', 'GCONV_PATH', 'GLIBC_TUNABLES',
            'MALLOC_TRACE', 'NSS_WRAPPER_DEBUGLEVEL', 'PS1', 'PS2', 'PROMPT', 'RPROMPT',
            'RUST_LOG', 'CARGO_FUTURE_CONTROL', 'BUN_OPTIONS', 'V8_OPTIONS',
            'GH_DEBUG', 'GITHUB_TOKEN', 'GOTOOLCHAIN', 'GODEBUG', 'SSH_ASKPASS',
            'GNUPGHOME', 'GNUTLS_DEBUG_LEVEL', 'LESSOPEN', 'PAGER', 'SSLKEYLOGFILE', 'DEBUG',
            'GO_FUTURE_CONTROL', 'GITPERLLIB', 'PERL5OPT'}
        for name in sorted(names):
            with self.subTest(reserved=name):
                self.assertTrue(reserved(name), 'launcher control must be reserved')
                with self.assertRaises(SecretError) as caught:
                    validate_name(name.upper())
                self.assertEqual(caught.exception.code, 'reserved_name')
        self.assertTrue(all(reserved(name) for name in names))
        # Environment names are an externally consumed shape contract. Detect
        # future literal runtime assignments independently of the reserve owner.
        repo = Path(__file__).resolve().parents[1]
        for source in ('runtime/orchestrator/executors.py', 'runtime/orchestrator/task_scratch.py',
                       'runtime/platform/linux_systemd.py', 'runtime/platform/macos_process_group.py',
                       'runtime/platform/isolation.py', 'packaging/linux/desktop/happyranch_window.py',
                       'runtime/adapters/claude.py', 'runtime/adapters/codex.py',
                       'runtime/adapters/opencode.py', 'runtime/adapters/pi.py'):
            tree = ast.parse((repo / source).read_text())
            if source.endswith('happyranch_window.py'):
                tree = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'child_environment')
            for node in ast.walk(tree):
                if (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                        and isinstance(node.value, ast.Name) and node.value.id in ('env', 'result', 'base_env')
                        and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
                    self.assertTrue(reserved(node.slice.value), 'runtime environment assignment missing reservation')
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'update'
                        and isinstance(node.func.value, ast.Name) and node.func.value.id in ('env', 'result', 'base_env')):
                    for keyword in node.keywords:
                        if keyword.arg is not None:
                            self.assertTrue(reserved(keyword.arg), 'launcher environment keyword missing reservation')
                    for arg in node.args:
                        if isinstance(arg, ast.Dict):
                            self.assertTrue(all(reserved(k.value) for k in arg.keys
                                if isinstance(k, ast.Constant) and isinstance(k.value, str)))

    async def test_a01_a02_a05_crud_auth_and_lost_response_receipts(self) -> None:
        import httpx
        from scripts.test_agent_retirement import fixture
        async with fixture(self.root / 'fixture') as (org, client):
            path = '/api/v1/orgs/alpha/secrets'
            for method, suffix, body in [('GET', '', None), ('POST', '/key-status', None),
                    ('GET', '/operations/' + operation(), None), ('POST', '', {'name': 'SYNTH_NAME', 'value': self.sentinels[0]}),
                    ('PUT', '/SYNTH_NAME', {'value': self.sentinels[0]}), ('DELETE', '/SYNTH_NAME', None)]:
                for authority in ('', 'wrong'):
                    response = await client.request(method, path + suffix, json=body,
                        headers={'Authorization': 'Bearer ' + authority, 'X-Secret-Operation': operation()})
                    self.assertEqual(response.status_code, 401)
                    self.assertFalse((org.root / 'secrets/store.json').exists())
            for body in ({'name': 'SYNTH_NAME', 'value': self.sentinels[0], 'extra': True},
                         {'name': self.sentinels[0], 'value': {}}, {'name': 'NAME\n', 'value': self.sentinels[0]}):
                response = await client.post(path, json=body, headers={'X-Secret-Operation': operation()})
                self.assertEqual(response.status_code, 422)
                self.assertFalse(self.sentinels[0] in response.text)
                self.assertEqual(response.headers['cache-control'], 'no-store')
            for control in ('LC_ALL', 'PYTHONWARNINGS', 'NODE_EXTRA_CA_CERTS', 'GIT_TRACE', 'NPM_CONFIG_LOGLEVEL'):
                response = await client.post(path, json={'name': control, 'value': self.sentinels[0]},
                    headers={'X-Secret-Operation': operation()})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()['detail']['code'], 'reserved_name')
                self.assertIn('launcher', response.json()['detail']['message'])
                self.assertFalse(self.sentinels[0] in response.text)
            for raw in (b'{', b'[]', b'null', b'{"name":"ONE","name":"TWO","value":"synthetic"}',
                        b'{"name":"ONE","value":NaN}'):
                response = await client.post(path, content=raw, headers={'X-Secret-Operation': operation()})
                self.assertEqual((response.status_code, response.json()['detail']['code']), (422, 'invalid_request'))
            for headers in ({}, {'X-Secret-Operation': 'not-a-uuid'},
                            [('X-Secret-Operation', operation()), ('X-Secret-Operation', operation())]):
                response = await client.post(path, json={'name': 'SYNTH_NAME', 'value': self.sentinels[0]}, headers=headers)
                self.assertEqual((response.status_code, response.json()['detail']['code']), (422, 'invalid_operation_id'))
            self.assertEqual(store_for(org.root).metadata()['secrets'], [])
            # A request lost before the ASGI app has no receipt and changes no state.
            before_commit = operation()
            class LostBeforeSend(httpx.AsyncBaseTransport):
                async def handle_async_request(inner, request):
                    raise httpx.ConnectError('synthetic loss before send')
            async with httpx.AsyncClient(transport=LostBeforeSend(), base_url='http://synthetic.test') as lost:
                with self.assertRaises(httpx.ConnectError):
                    await lost.post(path, json={'name': 'SYNTH_NAME', 'value': self.sentinels[0]},
                                    headers={'X-Secret-Operation': before_commit})
            self.assertEqual((await client.get(path + '/operations/' + before_commit)).json()['outcome'], 'unknown')
            self.assertEqual(store_for(org.root).metadata()['secrets'], [])
            # Same-owner authoritative operation read survives an intervening edit.
            for action, method, suffix, body in [('create', 'POST', '', {'name': 'SYNTH_NAME', 'value': self.sentinels[0]}),
                    ('replace', 'PUT', '/SYNTH_NAME', {'value': self.sentinels[0]}),
                    ('delete', 'DELETE', '/SYNTH_NAME', None)]:
                op = operation()
                class LostResponse(httpx.AsyncBaseTransport):
                    async def handle_async_request(inner, request):
                        await httpx.ASGITransport(app=client._transport.app).handle_async_request(request)
                        raise httpx.ReadError('synthetic response loss')
                async with httpx.AsyncClient(transport=LostResponse(), base_url='http://synthetic.test',
                        headers={'Authorization': 'Bearer synthetic-founder-token'}) as lost:
                    with self.assertRaises(httpx.ReadError):
                        await lost.request(method, path + suffix, json=body, headers={'X-Secret-Operation': op})
                await client.post(path, json={'name': 'INTERVENING_' + action.upper(), 'value': 'synthetic'},
                    headers={'X-Secret-Operation': operation()})
                observed = (await client.get(path + '/operations/' + op)).json()
                self.assertEqual((observed.get('outcome'), observed.get('action')), ('committed', action))
                self.assertFalse('value' in observed)
                reused = await client.request(method, path + suffix, json=body, headers={'X-Secret-Operation': op})
                self.assertEqual((reused.status_code, reused.json()['detail']['code']), (409, 'operation_reused'))
                unknown = (await client.get(path + '/operations/' + operation())).json()
                self.assertEqual(unknown['outcome'], 'unknown')
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            duplicate = await client.post(path, json={'name': 'SYNTH_NAME', 'value': self.sentinels[0]}, headers={'X-Secret-Operation': operation()})
            self.assertEqual((duplicate.status_code, duplicate.json()['detail']['code']), (409, 'secret_exists'))
            self.backend.locked = True
            _STORES[org.root.resolve()] = OrgSecrets(org.root)
            self.assertEqual((await client.get(path)).json()['key_state'], 'locked')
            response = await client.put(path + '/SYNTH_NAME', json={'value': self.sentinels[0]}, headers={'X-Secret-Operation': operation()})
            self.assertEqual((response.status_code, response.json()['detail']['code']), (423, 'key_locked'))
            self.assertEqual((await client.delete(path + '/SYNTH_NAME', headers={'X-Secret-Operation': operation()})).status_code, 200)
            self.backend.locked = False
            self.assertEqual((await client.post(path + '/key-status')).json()['key_state'], 'available')

    async def test_d01_d03_d05_d06_current_child_env_and_budget(self) -> None:
        from runtime.orchestrator.executors import _callee_env
        from runtime.org_secrets.session import names_note
        store = self.store()
        workspace = store.root / 'workspaces/worker'
        workspace.mkdir(parents=True)
        with patch.dict(os.environ, {}, clear=True):
            self.assertNotIn('SYNTH_NAME', _callee_env(org_slug='alpha', workspace=workspace))
            for size in (1, 65536):
                value = 'a' if size == 1 else 's' * size
                action = 'replace' if size != 1 else 'create'
                store.mutate(action, 'SYNTH_NAME', value, operation())
                env = _callee_env(org_slug='alpha', workspace=workspace, session_id='synthetic-sid')
                self.assertTrue(env.get('SYNTH_NAME') == value)
                result = subprocess.run(['/bin/sh', '-c', '[ -n "$SYNTH_NAME" ] && echo set'], env=env,
                    cwd=workspace, text=True, capture_output=True, timeout=5)
                self.assertEqual((result.returncode, result.stdout), (0, 'set\n'))
            old = env.copy()
            store.mutate('delete', 'SYNTH_NAME', None, operation())
            self.assertNotIn('SYNTH_NAME', _callee_env(org_slug='alpha', workspace=workspace))
            self.assertIn('SYNTH_NAME', old)
            self.assertEqual(names_note('alpha', workspace), '')
            store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            note = names_note('alpha', workspace)
            self.assertIn('SYNTH_NAME', note)
            self.assertFalse(self.sentinels[0] in note)
            with patch.dict(os.environ, {'SYNTH_AMBIENT': 'x' * 2000000}):
                with self.assertRaises(SecretError) as caught:
                    _callee_env(org_slug='alpha', workspace=workspace)
                self.assertEqual(caught.exception.code, 'environment_budget_exceeded')

    async def test_h01_h03_task_hold_retains_pending_without_preparation(self) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.models import TaskRecord, TaskStatus
        async with fixture(self.root / 'hold') as (org, _client):
            store = store_for(org.root)
            store.mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            self.backend.locked = True
            locked = OrgSecrets(org.root)
            _STORES[org.root.resolve()] = locked
            org.orchestrator._org_secrets = locked
            org.db.insert_task(TaskRecord(id='TASK-SECRETS', assigned_agent='worker', team='retiring', brief='Synthetic hold'))
            with patch('runtime.orchestrator.run_step.run_step_impl') as run:
                org.orchestrator.run_step('TASK-SECRETS')
                run.assert_not_called()
                self.assertEqual(org.db.get_task('TASK-SECRETS').status, TaskStatus.PENDING)
                self.assertIsNone(org.db.get_task('TASK-SECRETS').current_session_id)
                self.backend.locked = False
                self.assertEqual(locked.probe(), 'available')
                org.orchestrator.run_step('TASK-SECRETS')
                run.assert_called_once()
            self.backend.locked = True
            fresh = OrgSecrets(org.root)
            fresh.mutate('delete', 'SYNTH_NAME', None, operation())
            self.assertTrue(fresh.ready())

    async def test_d01_builtin_and_custom_contained_and_direct_children(self) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.config import Settings
        from runtime.orchestrator import executors as ex
        from runtime.orchestrator._paths import OrgPaths
        async with fixture(self.root / 'executors') as (org, _client):
            workspace = org.root / 'workspaces/worker'
            store_for(org.root).mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            builtin = self.root / 'synthetic-provider'
            builtin.write_text('#!/bin/sh\ncat >/dev/null\n[ -n "$SYNTH_NAME" ] && echo set\n')
            builtin.chmod(0o700)
            custom = self.root / 'synthetic-adapter'
            custom.write_text('#!' + sys.executable + '\n' + '''import os,sys,json
payload=json.load(sys.stdin)
assert os.environ.get('SYNTH_NAME')
assert os.environ['SYNTH_NAME'] not in json.dumps(payload)
print(json.dumps({'success':True,'returncode':0,'duration_seconds':0,'session_id':payload['invocation']['invocation_id'],
 'stdout_tail':'set','stderr_tail':'','adapter_metadata':{'adapter':'synthetic-adapter','adapter_version':'1','contract_version':1}}))
''')
            custom.chmod(0o700)
            settings = Settings()
            choices = [('claude', ex.ClaudeExecutor(str(builtin), 'default', settings, OrgPaths(org.root))),
                       ('codex', ex.CodexExecutor(str(builtin), 'workspace-write')),
                       ('opencode', ex.OpencodeExecutor(str(builtin))), ('pi', ex.PiExecutor(str(builtin))),
                       ('custom', ex.CustomAdapterExecutor(profile_name='synthetic', adapter_entry_id='synthetic-adapter',
                         adapter_executable=str(custom), adapter_hash=hashlib.sha256(custom.read_bytes()).hexdigest(),
                         adapter_version='1', adapter_contract_version=1, provider='synthetic',
                         invocation_context={'agent':'worker','org':'alpha','invocation_kind':'task'}))]
            with patch('runtime.orchestrator.executors._resolve_binary', return_value=str(builtin)):
                for name, executor in choices:
                    for contained in (False, True):
                        with self.subTest(executor=name, contained=contained):
                            kwargs = dict(workspace=workspace, prompt='Synthetic command acceptance',
                                          session_id='synthetic-sid', org_slug='alpha', timeout_seconds=5)
                            if contained:
                                spec = executor.build_launch_spec(**kwargs)
                                self.assertTrue(spec.env.get('SYNTH_NAME') == self.sentinels[0])
                                process = subprocess.Popen(spec.argv, cwd=spec.cwd, env=spec.env,
                                    stdin=spec.stdin, stdout=spec.stdout, stderr=spec.stderr, text=True)
                                kwargs['running'] = SimpleNamespace(process=process)
                            result = executor.run(**kwargs)
                            self.assertTrue(result.success, 'synthetic child did not complete')
                            self.assertTrue('set' in result.stdout_tail)

    async def test_d01_reserved_controls_never_reach_automatic_diagnostics(self) -> None:
        from runtime.orchestrator import executors as ex
        from runtime.orchestrator.run_step import _session_failed_note
        value = "synthetic-" + uuid.uuid4().hex[:12]
        self.sentinels.append(value)
        store = self.store()
        workspace = store.root / 'workspaces/worker'
        workspace.mkdir(parents=True)
        adapter = self.root / 'diagnostic-adapter'
        child = self.root / 'diagnostic-child.py'
        child.write_text('import json\nprint(json.dumps(' + repr({
            'success': True, 'returncode': 0, 'duration_seconds': 0, 'session_id': 'synthetic',
            'stdout_tail': '', 'stderr_tail': '', 'adapter_metadata': {
                'adapter': 'diagnostic-adapter', 'adapter_version': '1', 'contract_version': 1}}) + '))\n')
        subprocess.run(['/usr/bin/git', 'init', '-q', str(workspace)], check=True, capture_output=True)
        adapter.write_text('#!/bin/bash\n/usr/bin/git status --porcelain >/dev/null\nexec ' + shlex.quote(sys.executable) + ' ' + shlex.quote(str(child)) + '\n')
        adapter.chmod(0o700)
        executor = ex.CustomAdapterExecutor(profile_name='synthetic', adapter_entry_id='diagnostic-adapter',
            adapter_executable=str(adapter), adapter_hash=hashlib.sha256(adapter.read_bytes()).hexdigest(),
            adapter_version='1', adapter_contract_version=1, provider='synthetic',
            invocation_context={'agent':'worker', 'org':'alpha', 'invocation_kind':'task'})
        for name in ('LC_ALL', 'PYTHONWARNINGS', 'GIT_TRACE'):
            with self.subTest(control=name):
                # Emulate an encrypted record accepted by the predecessor policy.
                with patch('runtime.org_secrets.store.validate_name', side_effect=lambda name: name):
                    store.mutate('create', name, value, operation())
                for reader in (lambda: executor.run(workspace=workspace, prompt='Synthetic',
                                   session_id='synthetic', org_slug='alpha', timeout_seconds=5),
                               lambda: ex._callee_env(org_slug='alpha', workspace=workspace)):
                    try:
                        result = reader()
                    except SecretError as exc:
                        self.assertIn(exc.code, ('reserved_name', 'store_unavailable'))
                        self.assertFalse(value in str(exc))
                    else:
                        if isinstance(result, dict):
                            self.assertFalse(name in result, 'reserved control injected')
                        else:
                            self.assertEqual([value in result.stderr_tail,
                                              value in _session_failed_note(result, None)],
                                             [False, False], 'automatic diagnostics or failure note disclosed value')
                            self.fail('stored reserved control did not close launch')
                # Bypass only disk-name parsing to test the independent injection guard.
                with patch('runtime.org_secrets.store.validate_name', side_effect=lambda name: name):
                    with self.assertRaises(SecretError) as caught:
                        ex._callee_env(org_slug='alpha', workspace=workspace)
                    self.assertEqual(caught.exception.code, 'reserved_name')
                    store.mutate('delete', name, None, operation())

        # Unanticipated application name: actual stderr and JSON error fields
        # cross the real executor and persisted no-callback failure-note boundary.
        store.mutate('create', 'SYNTH_UNRESERVED', value, operation())
        child.write_text('import os,sys,json\nv=os.environ["SYNTH_UNRESERVED"]\n'
            'sys.stderr.write(v)\nprint(json.dumps({'
            '"success":False,"returncode":1,"duration_seconds":0,"session_id":"synthetic",'
            '"stdout_tail":v,"stderr_tail":v,"error":v,"adapter_metadata":{'
            '"adapter":"diagnostic-adapter","adapter_version":"1","contract_version":1}}))\n')
        with self.subTest(path='custom-diagnostic'):
            result = executor.run(workspace=workspace, prompt='Synthetic', session_id='synthetic',
                org_slug='alpha', timeout_seconds=5)
            self.assertFalse(result.success)
            observations = [value in text for text in (result.stdout_tail, result.stderr_tail,
                result.error or '', _session_failed_note(result, None))]
            self.assertEqual(observations, [False] * 4, 'session diagnostic disclosure')
            self.assertTrue('[REDACTED]' in result.stderr_tail, 'stderr was not exercised')
            note = self.root / 'saved-failure-note.txt'
            note.write_text(_session_failed_note(result, None))
        # The built-in command path has a different parser/error envelope.
        with self.subTest(path='builtin-diagnostic'):
            builtin = ex._run_command([sys.executable, '-c',
                'import os,sys; sys.stderr.write(os.environ["SYNTH_UNRESERVED"]); sys.exit(1)'],
                workspace, 'synthetic', 5, provider='synthetic', org_slug='alpha', throttle_backoff_seconds=())
            self.assertFalse(builtin.success)
            self.assertEqual([value in builtin.stderr_tail, value in (builtin.error or ''),
                value in _session_failed_note(builtin, None)], [False] * 3, 'built-in diagnostic disclosure')

        # Host-launched processes get the precise final spec's values, even
        # when the store changes before communicate/error persistence.
        from dataclasses import replace
        from runtime.orchestrator.host_supervisor import AdmissionRequest, HostSessionSupervisor, LaunchResult, canary_policy
        from runtime.platform.passthrough_backend import PassthroughBackend
        class SyntheticBackend(PassthroughBackend):
            def launch(self, pending, spec):
                process = subprocess.Popen(spec.argv, cwd=spec.cwd, env=spec.env,
                    stdin=spec.stdin, stdout=spec.stdout, stderr=spec.stderr, text=spec.text)
                return replace(super().launch(pending, spec), backend='synthetic-contained',
                    process=process, root_pid=process.pid)
        from scripts.test_agent_retirement import fixture
        with self.subTest(path='contained-diagnostic'):
            async with fixture(self.root / 'contained-diagnostic') as (org, _client):
                store = store_for(org.root)
                workspace = org.root / 'workspaces/worker'
                store.mutate('create', 'SYNTH_UNRESERVED', value, operation())
                spec = ex.build_command_launch_spec(cmd=[sys.executable, '-c',
                    'import os,sys; sys.stderr.write(os.environ["SYNTH_UNRESERVED"]); sys.exit(1)'],
                    workspace=workspace, input_text='', org_slug='alpha', session_id='synthetic')
                def communicate(running):
                    store.mutate('replace', 'SYNTH_UNRESERVED', 'synthetic-replacement', operation())
                    result = ex._run_command(list(spec.argv), workspace, 'synthetic', 5,
                        org_slug='alpha', provider='synthetic', running=running)
                    return LaunchResult(success=result.success, duration_seconds=0, error=value, payload=result)
                def publish(receipt):
                    raise RuntimeError(value)  # Real contained publisher diagnostic.
                with self.assertLogs('runtime.orchestrator.host_supervisor', level='WARNING') as logs:
                    outcome = HostSessionSupervisor(backend=SyntheticBackend(),
                        policy=canary_policy(sample_interval_seconds=0), publisher=publish).run(
                            AdmissionRequest(org='alpha', invocation_kind='task', logical_id='synthetic', executor_profile='synthetic'),
                            launch_spec=spec, launch_body=communicate)
                self.assertEqual([value in (outcome.error or ''), value in outcome.payload.payload.stderr_tail,
                    value in _session_failed_note(outcome.payload.payload, None), value in (outcome.payload.error or ''),
                    value in '\n'.join(logs.output)], [False] * 5, 'contained diagnostic disclosure')
        # A subsequent invocation may display an old value it was never given:
        # custody is per invocation, not a machine/org-wide masking registry.
        unrelated = ex._run_command([sys.executable, '-c', 'import sys; sys.stderr.write(sys.argv[1]); sys.exit(1)', value],
            workspace, 'unrelated', 5, provider='synthetic', org_slug=None, throttle_backoff_seconds=())
        self.assertTrue(value in unrelated.stderr_tail)

    async def test_d03_supervisor_refusal_settles_and_recovers_later_reply(self) -> None:
        import time
        from dataclasses import replace
        from scripts.test_agent_retirement import fixture
        from runtime.models import ThreadRecord, ThreadMessageKind, ThreadInvocationStatus
        from runtime.orchestrator import executors as ex
        from runtime.orchestrator.thread_move import bind_thread_preparation
        from runtime.orchestrator.host_supervisor import AdmissionController, AdmissionRequest, HostSessionSupervisor, canary_policy
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.daemon.thread_runner import _bound_thread_prompt, THREAD_PROMPT_MAX_BYTES, _settle_or_fail_reply

        for case in ('capacity_prompt', 'capacity_budget', 'passthrough_prompt', 'old_unknown', 'abandon_failed'):
            with self.subTest(case=case):
                async with fixture(self.root / case) as (org, _client):
                    workspace = org.root / 'workspaces/worker'
                    store, db = store_for(org.root), org.db
                    db.insert_thread(ThreadRecord(id='THR-refused', subject='Synthetic'))
                    db.add_thread_participant('THR-refused', 'worker', added_by='founder')
                    db.record_conversational_arrival(thread_id='THR-refused', speaker='founder',
                        kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic', recipients=['worker'])
                    token = db.get_reply_delivery_state('THR-refused', 'worker').queued_invocation_token
                    owner = db._team_move_coordinator.threads.reserve(token)
                    owner.claim = db.peek_conversational_reply(token)
                    body = 'p' * (THREAD_PROMPT_MAX_BYTES - len(ex._SESSION_LIFETIME_PREAMBLE.encode()))
                    def prompt_reader():
                        bounded = _bound_thread_prompt(body, messages=[], mandatory_from_seq=1,
                            rebuild=None, preamble=ex._session_preamble(org.slug, workspace))
                        if bounded is None:
                            raise ex.PromptTransportTooLargeError('prompt_too_large')
                        return bounded[0]
                    owner.prompt_reader = prompt_reader
                    self.assertTrue(prompt_reader() == body)
                    owner.last_spec = ex.build_command_launch_spec(cmd=['/bin/true'], workspace=workspace,
                        input_text=body, org_slug=org.slug, session_id=owner.session_id)
                    controller, backend = AdmissionController(cap=1), PassthroughBackend()
                    # A contained preparation must be abandoned before its launch.
                    prepare = backend.prepare
                    if case != 'passthrough_prompt':
                        backend.prepare = lambda request, policy: replace(prepare(request, policy), backend='synthetic-contained')
                    supervisor = HostSessionSupervisor(backend=backend, policy=canary_policy(sample_interval_seconds=0),
                        publisher=lambda receipt: None, admission=controller)
                    held = controller.acquire(AdmissionRequest(org='alpha', invocation_kind='thread',
                        logical_id='holder', executor_profile='synthetic'), timeout=3)
                    def launch_body(running):
                        self.assertEqual(case, 'passthrough_prompt')
                        # Host committed; the actual direct executor still has not
                        # called isolation.launch_executor/Popen. Change at that seam.
                        store.mutate('create', 'SYNTH_NAME', 'synthetic-value', operation())
                        return ex._run_command(['/bin/true'], workspace, owner.session_id, 5,
                            input_text=body, session_prompt=body, org_slug=org.slug, provider='synthetic',
                            throttle_backoff_seconds=())
                    def launch():
                        with bind_thread_preparation(owner):
                            return supervisor.run(AdmissionRequest(org='alpha', invocation_kind='thread',
                                logical_id='THR-refused', executor_profile='synthetic', agent_id=owner.identity.agent_id,
                                move_reservation=owner), launch_spec=owner.last_spec,
                                final_prelaunch_validator=owner, launch_body=launch_body)
                    with patch.object(backend, 'launch', wraps=backend.launch) as launched, \
                         patch('runtime.platform.isolation._PosixSameOwnerIsolation.launch_executor') as popen, \
                         patch.object(backend, 'abandon', side_effect=RuntimeError('synthetic abandon failure') if case == 'abandon_failed' else None), \
                         patch('runtime.org_secrets.session.os.sysconf', wraps=os.sysconf) as argmax:
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            future = pool.submit(launch)
                            try:
                                deadline = time.monotonic() + 2
                                while controller.queue_depth() == 0 and time.monotonic() < deadline:
                                    time.sleep(.005)
                                self.assertEqual(controller.queue_depth(), 1, 'no real capacity wait')
                                self.assertFalse(future.done())
                                if case == 'capacity_budget':
                                    argmax.side_effect = lambda name: 1024
                                elif case != 'passthrough_prompt':
                                    store.mutate('create', 'SYNTH_NAME', 'synthetic-value', operation())
                                if case == 'old_unknown':
                                    owner.failed_cleanup()  # Existing history must remain sticky.
                            finally:
                                held.release()
                            try:
                                outcome = future.result(timeout=8)
                            except Exception as exc:
                                if case == 'old_unknown':
                                    from runtime.orchestrator.team_move import DeferredTeamMove
                                    self.assertIsInstance(exc, DeferredTeamMove)
                                    outcome = None
                                else:
                                    # Preserve the RED assertion at the actual bad state.
                                    self.assertFalse(owner.state.failed_cleanup, 'refusal invented failed cleanup')
                                    raise
                        self.assertEqual(launched.call_count, int(case == 'passthrough_prompt'))
                        self.assertEqual(popen.call_count, 0)
                    if case == 'old_unknown':
                        self.assertTrue(owner.state.failed_cleanup)
                    else:
                        self.assertEqual(outcome.error, 'environment_budget_exceeded' if case == 'capacity_budget' else 'prompt_too_large')
                    settled = _settle_or_fail_reply(org, invocation_token=token, claim=owner.claim,
                        status=ThreadInvocationStatus.FAILED, decline_reason='prelaunch_refused')
                    self.assertTrue(settled)
                    owner.finish(deferred=False, failed=False)
                    uncertain = case in ('old_unknown', 'abandon_failed')
                    self.assertEqual(owner.state.failed_cleanup, uncertain)
                    self.assertEqual(owner.state.unknown, uncertain)
                    self.assertFalse(owner.attempt_open)
                    self.assertEqual(len(owner.state.attempts), int(case == 'passthrough_prompt'))
                    if owner.state.attempts:
                        self.assertTrue(all(a.settled and a.quiescent and not a.launched for a in owner.state.attempts))
                    self.assertTrue(owner.state.producer_settled)
                    self.assertEqual(owner.admission.live.get(owner.inv.id) is owner, uncertain)
                    db.record_conversational_arrival(thread_id='THR-refused', speaker='founder',
                        kind=ThreadMessageKind.MESSAGE, body_markdown='Later founder reply', recipients=['worker'])
                    next_token = db.get_reply_delivery_state('THR-refused', 'worker').queued_invocation_token
                    self.assertIsNotNone(next_token)
                    recovered = db.recover_reply_delivery_state()
                    self.assertEqual(len(recovered), 0 if uncertain else 1, 'later queued reply stranded')
                    self.assertEqual(owner.admission.preserve_pair_uncommitted('THR-refused', 'worker'), uncertain)

    async def test_d03_capacity_wait_refreshes_native_snapshots(self) -> None:
        from datetime import datetime, timezone
        import time
        from scripts.test_agent_retirement import fixture
        from runtime.models import DreamRecord, WorkHourRecord, WorkHourMode, ScheduleRecord, ScheduleKind, ScheduleStatus
        from runtime.infrastructure.work_hours_store import WorkHoursStore
        from runtime.infrastructure.schedule_store import ScheduleStore
        from runtime.orchestrator.host_supervisor import AdmissionController, AdmissionRequest
        from runtime.orchestrator.team_move import DeferredTeamMove
        from runtime.orchestrator.thread_move import bind_thread_preparation
        from runtime.orchestrator import executors as ex
        for kind in ('thread', 'wake', 'schedule', 'dream'):
            changes = ('create', 'replace', 'delete', 'locked', 'cancelled', 'passthrough_locked')
            for change in changes + (('prompt_growth', 'trim_growth') if kind == 'thread' else ()):
                self.backend.locked = False
                with self.subTest(kind=kind, change=change):
                    async with fixture(self.root / (kind + '-' + change)) as (org, _client):
                        workspace = org.root / 'workspaces/worker'
                        store = store_for(org.root)
                        if change not in ('create', 'prompt_growth', 'trim_growth'):
                            store.mutate('create', 'SYNTH_NAME', 'before', operation())
                        move = org.db._team_move_coordinator
                        now = datetime.now(timezone.utc)
                        if kind == 'thread':
                            from runtime.models import ThreadRecord, ThreadMessageKind
                            org.db.insert_thread(ThreadRecord(id='THR-wait', subject='Synthetic'))
                            org.db.add_thread_participant('THR-wait', 'worker', added_by='founder')
                            org.db.record_conversational_arrival(thread_id='THR-wait', speaker='founder',
                                kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic', recipients=['worker'])
                            token = org.db.get_reply_delivery_state('THR-wait', 'worker').queued_invocation_token
                            owner = move.threads.reserve(token)
                            owner.claim = org.db.peek_conversational_reply(token)
                            commit = owner._thread_move_commit
                        else:
                            if kind == 'dream':
                                org.db.insert_dream(DreamRecord(id='DREAM-001', agent_name='worker', local_date='2026-11-28', scheduled_for=now, window_end=now))
                                source = 'DREAM-001'
                            elif kind == 'wake':
                                WorkHoursStore(org.db._conn, org.db._lock, db=org.db).insert(WorkHourRecord(id='WORK-001', agent_name='worker', local_date='2026-11-28', slot='synthetic', mode=WorkHourMode.WINDOWED, scheduled_for=now))
                                source = 'WORK-001'
                            else:
                                ScheduleStore(org.db._conn, org.db._lock, db=org.db).insert(ScheduleRecord(id='SCHED-001', agent_name='worker', kind=ScheduleKind.ONE_SHOT, fire_at=now, status=ScheduleStatus.FIRING, normalized_brief='Synthetic', source_instruction='Synthetic'))
                                source = 'SCHED-001'
                            owner = move.producers.reserve(kind, source)
                            commit = owner._producer_move_commit
                        self.assertIsNotNone(owner)
                        owner.retry_schedule('provider', ())
                        if change in ('prompt_growth', 'trim_growth'):
                            from runtime.daemon.thread_runner import _bound_thread_prompt, THREAD_PROMPT_MAX_BYTES
                            from runtime.models import ThreadMessage
                            available = THREAD_PROMPT_MAX_BYTES - len(ex._SESSION_LIFETIME_PREAMBLE.encode())
                            history = [ThreadMessage(thread_id='THR-wait', seq=1, speaker='founder',
                                kind=ThreadMessageKind.MESSAGE, body_markdown='h' * 500),
                                ThreadMessage(thread_id='THR-wait', seq=2, speaker='founder',
                                kind=ThreadMessageKind.MESSAGE, body_markdown='m' * (available - 500))]
                            def bounded_prompt():
                                result = _bound_thread_prompt(''.join(m.body_markdown for m in history),
                                    messages=history, mandatory_from_seq=1 if change == 'prompt_growth' else 2,
                                    rebuild=lambda kept: ''.join(m.body_markdown for m in kept),
                                    preamble=ex._session_preamble('alpha', workspace))
                                if result is None:
                                    raise ex.PromptTransportTooLargeError('prompt_too_large')
                                if change == 'trim_growth' and owner.secret_snapshot is not None:
                                    self.assertEqual(result[1], [2])
                                return result[0]
                            owner.prompt_reader = bounded_prompt
                        owner.last_spec = ex.build_command_launch_spec(cmd=[sys.executable, '-c',
                            'import os,sys,json; p=sys.stdin.read(); v=os.environ.get("SYNTH_NAME"); print(json.dumps([v=="after",v is None,("SYNTH_NAME" in p)]))'],
                            workspace=workspace, input_text='Synthetic', org_slug='alpha', session_id=owner.session_id)
                        controller = AdmissionController(cap=1)
                        def request(label):
                            return AdmissionRequest(org='alpha', invocation_kind=kind, logical_id=label, executor_profile='synthetic')
                        held = controller.acquire(request('holder'), timeout=3)
                        def launch():
                            with controller.acquire(request('queued'), timeout=3) as lease:
                                def admitted():
                                    spec = commit(lease.ctx)
                                    if spec is None:
                                        return 'refused'
                                    if change == 'passthrough_locked':
                                        from runtime.org_secrets.session import admit_session_values
                                        self.backend.locked = True
                                        _STORES[org.root.resolve()] = OrgSecrets(org.root)
                                        admit_session_values('alpha', workspace, selflaunch=True)
                                    # Mutate once more AFTER admission: the preamble must
                                    # still describe the delivered snapshot, not this read.
                                    if change == 'create':
                                        store.mutate('delete', 'SYNTH_NAME', None, operation())
                                    note = ex._session_preamble('alpha', workspace)
                                    body = owner.prompt_reader() if kind == 'thread' and owner.prompt_reader else 'Synthetic'
                                    self.assertLessEqual(len((note + body).encode()), 512 * 1024)
                                    child = subprocess.run(spec.argv, cwd=spec.cwd, env=spec.env,
                                        input=note + body, capture_output=True, text=True, timeout=5)
                                    self.assertEqual(child.returncode, 0)
                                    return json.loads(child.stdout)
                                if kind == 'thread':
                                    with bind_thread_preparation(owner):
                                        return admitted()
                                return owner.invoke(admitted)
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            future = pool.submit(launch)
                            try:
                                deadline = time.monotonic() + 2
                                while controller.queue_depth() == 0 and time.monotonic() < deadline:
                                    time.sleep(0.005)
                                self.assertEqual(controller.queue_depth(), 1, 'child never entered real capacity wait')
                                self.assertFalse(future.done())
                                if change == 'locked':
                                    self.backend.locked = True
                                    _STORES[org.root.resolve()] = OrgSecrets(org.root)
                                elif change == 'cancelled':
                                    owner.owner_live = False
                                elif change == 'passthrough_locked':
                                    pass  # Lock lands only after the host's commitment.
                                elif change in ('prompt_growth', 'trim_growth'):
                                    store.mutate('create', 'SYNTH_NAME', 'after', operation())
                                else:
                                    store.mutate(change, 'SYNTH_NAME', None if change == 'delete' else 'after', operation())
                            finally:
                                held.release()
                            if change in ('locked', 'cancelled', 'prompt_growth', 'passthrough_locked'):
                                expected_error = ex.PromptTransportTooLargeError if change == 'prompt_growth' else DeferredTeamMove
                                with self.assertRaises(expected_error):
                                    future.result(timeout=5)
                                if change == 'passthrough_locked':
                                    owner.direct_terminal()
                                    self.assertTrue(owner.state.attempts[-1].no_launch_deferred)
                                    self.assertTrue(owner.state.attempts[-1].quiescent)
                                self.assertFalse(owner.attempt_open)
                                owner.owner_live = True
                                owner.finish(deferred=True, failed=False)
                            else:
                                self.assertEqual(future.result(timeout=5),
                                    [change != 'delete', change == 'delete', change != 'delete'])
                                owner.direct_terminal()
                                owner.finish(deferred=False, failed=False)
                        self.backend.locked = False

    async def test_p01_unsafe_roots_and_named_export_exclusion(self) -> None:
        from runtime.portability.roots import classify_root_entries, RootClassification, EXCLUDE_ORG_SECRETS
        root = self.root / 'portable'
        root.mkdir()
        (root / 'secrets').mkdir()
        entry = classify_root_entries(root).entries[0]
        self.assertEqual((entry.classification, entry.reason), (RootClassification.EXCLUDE, EXCLUDE_ORG_SECRETS))
        (root / 'secrets').rmdir()
        (root / 'secrets').symlink_to(self.root, target_is_directory=True)
        self.assertTrue(classify_root_entries(root).has_rejections)
        (root / 'secrets').unlink()
        (root / 'unknown').mkdir()
        self.assertTrue(classify_root_entries(root).has_rejections)
        from scripts.test_agent_retirement import fixture
        async with fixture(self.root / 'preflight') as (org, client):
            store_for(org.root).mutate('create', 'SYNTH_NAME', self.sentinels[0], operation())
            response = await client.get('/api/v1/orgs/alpha/portability-preflight')
            self.assertEqual(response.status_code, 200)
            entries = response.json()['classification']['entries']
            self.assertIn({'path': 'secrets', 'classification': 'exclude', 'reason': EXCLUDE_ORG_SECRETS}, entries)


if __name__ == '__main__':
    unittest.main()
