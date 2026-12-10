"""Task census/deadline checks with isolated ASGI and synthetic child processes."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
import hashlib
import subprocess
import sys
import time
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from scripts.test_agent_retirement import PREFIX, fixture
from runtime.daemon.org_state import OrgState
from runtime.infrastructure.memory_collection import _census_budget
from cli.commands import tasks as cli_tasks
from runtime.orchestrator import executors
from runtime.orchestrator.orchestrator import Orchestrator

CLEANUP_SCRIPTS = Path(__file__).resolve().parents[1] / 'runtime/skills/bundled/workspace-cleanup/scripts'
with patch.object(sys, 'path', [str(CLEANUP_SCRIPTS), *sys.path]):
    import observe_cleanup_batch as cleanup_observer
    import run_cleanup_batch  # capture_command imports this packaged sibling lazily.
from runtime.models import BlockKind, JobInterpreter, JobRecord, JobStatus, TaskRecord, TaskStatus


STAMP = "2026-01-02T03:04:05+00:00"
EXPECTED = Path(__file__).with_name("fixtures") / "task_list_census.json"


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: timezone | None = None) -> datetime:
        return datetime.fromisoformat(STAMP)


def seed(org: OrgState, task_id: str, *, parent: str | None = None,
         status: TaskStatus = TaskStatus.COMPLETED, block: BlockKind | None = None,
         payload: str = "Synthetic brief — 保留") -> None:
    org.db.insert_task(TaskRecord(
        id=task_id, parent_task_id=parent, assigned_agent="worker", team="retiring",
        brief=payload, note="Synthetic note — 保留" if len(payload) < 100 else payload,
        status=status, block_kind=block, created_at=STAMP, updated_at=STAMP,
    ))


def representative_tree(org: OrgState) -> None:
    seed(org, "TASK-001", status=TaskStatus.IN_PROGRESS, block=BlockKind.DELEGATED)
    seed(org, "TASK-002", parent="TASK-001", status=TaskStatus.PENDING)
    seed(org, "TASK-003", parent="TASK-001")
    seed(org, "TASK-004", parent="TASK-003", status=TaskStatus.IN_PROGRESS)
    seed(org, "TASK-005", status=TaskStatus.CANCELLED)
    org.db.insert_job(JobRecord(
        id="JOB-001", task_id="TASK-003", agent_name="worker", title="Synthetic job",
        rationale="Read-only observation", script_text="pass", interpreter=JobInterpreter.PYTHON3,
        status=JobStatus.RUNNING, created_at=STAMP,
    ))
    org.db._task_pause_store.control("TASK-001", held=True, expected_generation=0,
                                     actor="founder", sessions=org.sessions)


async def invoke_cli(client: httpx.AsyncClient, command: str, *, damage: str | None = None,
                     **overrides: object) -> tuple[int, str, str, int]:
    """Existing sync CLI -> private ASGI app, without a daemon or network listener."""
    loop = asyncio.get_running_loop()
    calls = 0

    def request(method: str, path: str, **kwargs: object) -> httpx.Response:
        nonlocal calls
        response = asyncio.run_coroutine_threadsafe(client.request(method, path, **kwargs), loop).result()
        if path.endswith('/tasks'):
            calls += 1
            if damage and calls == 2:
                if damage == 'http':
                    return httpx.Response(503, json={"detail": "synthetic_census_error"})
                body = response.json()
                if damage == 'cursor':
                    body.pop('next_cursor')
                elif damage == 'duplicate':
                    body['tasks'][0]['task_id'] = 'TASK-040'
                return httpx.Response(200, json=body)
        return response

    def run() -> tuple[int, str, str, int]:
        out, err = StringIO(), StringIO()
        args = SimpleNamespace(org='alpha', agent='worker', task_id='TASK-001', session_id='sess-current',
                               limit=7, all_pages=True, json=True, roots=False, export=None,
                               pause_overview=False, cleanup_census=True)
        for key, value in overrides.items():
            setattr(args, key, value)
        code = 0
        adapter = SimpleNamespace(get=lambda path, **kw: request('GET', path, **kw),
                                  post=lambda path, **kw: request('POST', path, **kw))
        with redirect_stdout(out), redirect_stderr(err), patch.object(cli_tasks.OpcClient, 'from_env', return_value=adapter), \
                patch.object(cli_tasks._shared, '_fetch_available_orgs', return_value=['alpha']):
            try:
                getattr(cli_tasks, command)(args)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue(), calls
    return await asyncio.to_thread(run)


class TaskListCensusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org, self.client = await self.enterAsyncContext(fixture(Path(temp.name) / "org"))
        self.enterContext(patch("runtime.infrastructure.task_pause_controls.now", return_value=STAMP))
        self.enterContext(patch("runtime.orchestrator.task_wait_readers.datetime", FrozenDatetime))

    async def response(self, **params: str | int) -> httpx.Response:
        return await self.client.get(f"{PREFIX}/tasks",
                                     params={"assigned_agent": "worker", "limit": 1000, **params})

    async def test_large_sibling_page_keeps_payloads_and_fits_budget(self) -> None:
        payload = "synthetic-" * 6000
        seed(self.org, "TASK-000", payload=payload)
        for index in range(1, 41):
            seed(self.org, f"TASK-{index:03}", parent="TASK-000", payload=payload)
        with _census_budget() as budget:
            response = await self.response()
        self.assertEqual(response.status_code, 200, response.text[:200])
        tasks = response.json()["tasks"]
        self.assertEqual({row["task_id"] for row in tasks}, {f"TASK-{i:03}" for i in range(41)})
        self.assertTrue(all(row["brief"] == payload and row["note"] == payload for row in tasks))
        self.assertLess(budget.sql_bytes, 64 * 1024 * 1024)
        self.assertLess(budget.sql_rows, 100000)
        self.assertIsNone(response.json()["next_cursor"])
        full = await invoke_cli(self.client, 'cmd_tasks', cleanup_census=False)
        compact = await invoke_cli(self.client, 'cmd_tasks')
        self.assertEqual(full[0], 0, full[2])
        self.assertEqual(compact[0], 0, compact[2])
        full_rows, compact_rows = json.loads(full[1]), json.loads(compact[1])
        self.assertEqual(len(full_rows), 41)
        self.assertEqual({row['task_id'] for row in compact_rows}, {row['task_id'] for row in full_rows})
        for row in compact_rows:
            original = next(t for t in full_rows if t['task_id'] == row['task_id'])
            self.assertEqual(set(row), {'task_id', 'assigned_agent', 'status', 'completed_at', 'cleanup_marker'})
            self.assertEqual({key: value for key, value in row.items() if key != 'cleanup_marker'},
                             {key: original[key] for key in row if key != 'cleanup_marker'})
        self.assertGreater(len(full[1].encode()), 1 << 20)
        self.assertLess(len(compact[1].encode()), 1 << 20)
        self.assertEqual(compact[3], 6)
        # Relay exactly the real CLI bytes through the existing capture seam;
        # no full multi-megabyte fixture is retained in task output.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'cli.json'
            for label, content in (('full', full[1]), ('compact', compact[1])):
                path.write_text(content)
                receipt = cleanup_observer.capture_command(
                    [sys.executable, '-c', 'import pathlib,sys; sys.stdout.write(pathlib.Path(sys.argv[1]).read_text())', str(path)],
                    Path(directory),
                )
                if label == 'full':
                    self.assertIn('command_output_cap:stdout', receipt['error'])
                else:
                    self.assertEqual(receipt['exit_code'], 0, receipt['error'])
                    self.assertIsNone(receipt['error'])
                    self.assertEqual(len(json.loads(receipt['stdout'])), 41)
                print(json.dumps({'case': 'capture_cap', 'projection': label,
                                  'bytes': len(receipt['stdout'].encode()), 'exit': receipt['exit_code'],
                                  'error': receipt['error']}))
        print(json.dumps({'case': 'large_census', 'rows': 41, 'pages': compact[3],
                          'full_bytes': len(full[1].encode()), 'compact_bytes': len(compact[1].encode())}))
        for damage in ('http', 'cursor', 'duplicate'):
            failed = await invoke_cli(self.client, 'cmd_tasks', damage=damage)
            self.assertEqual(failed[0], 1, failed)
            self.assertFalse(failed[1].lstrip().startswith('['), failed)
            print(json.dumps({'case': 'census_fail_closed', 'damage': damage, 'exit': failed[0],
                              'stdout': failed[1], 'stderr': failed[2]}))

    async def test_cleanup_markers_and_missing_cursor(self) -> None:
        manual = 'HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)'
        daemon = 'HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)'
        briefs = [manual, daemon + '\n' + 'x' * 100000, manual + '\r\nrest',
                  daemon + '\u2028rest', daemon + 'longer', daemon + '\0junk', '', 'ordinary']
        for i, brief in enumerate(briefs):
            seed(self.org, f'TASK-{i:03}', payload=brief)
        response = await self.response(cleanup_census='true')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(all('cleanup_marker' in row for row in response.json()['tasks']))
        self.assertEqual({r['task_id']: r['cleanup_marker'] for r in response.json()['tasks']},
                         {f'TASK-{i:03}': b.splitlines()[0] if b and b.splitlines()[0] in (manual, daemon) else ''
                          for i, b in enumerate(briefs)})
        missing = await self.response(cleanup_census='true', before='TASK-missing')
        self.assertEqual(missing.status_code, 409)
        self.assertEqual(missing.json()['detail'], 'cleanup_census_cursor_missing_or_changed')
        invalid = await self.response(cleanup_census='true', limit=0)
        self.assertEqual(invalid.status_code, 409)

    async def test_public_tree_response_matches_pre_fix_bytes(self) -> None:
        representative_tree(self.org)
        response = await self.response()
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.assertEqual(response.content, EXPECTED.read_bytes())

    async def test_unknown_facts_refresh_between_requests(self) -> None:
        representative_tree(self.org)
        first = await self.response()
        self.assertEqual(first.status_code, 200)
        original = first.json()["tasks"]
        tree = [row["pause"] for row in original if row["task_id"] != "TASK-005"]
        self.assertTrue(all(value == tree[0] for value in tree))
        self.assertFalse(tree[0]["evidence_complete"])
        self.assertTrue(any(b["reason"] == "execution_evidence_unavailable" for b in tree[0]["blockers"]))
        self.org.db.update_task("TASK-004", status=TaskStatus.COMPLETED)
        second = await self.response()
        self.assertEqual(second.status_code, 200)
        changed = next(row["pause"] for row in second.json()["tasks"] if row["task_id"] == "TASK-001")
        self.assertTrue(changed["evidence_complete"])
        self.assertFalse(any(b["reason"] == "execution_evidence_unavailable" for b in changed["blockers"]))
        self.assertTrue(any(b["job_id"] == "JOB-001" for b in changed["blockers"]))

    async def test_cyclic_ancestry_retains_error(self) -> None:
        seed(self.org, "TASK-001")
        seed(self.org, "TASK-002", parent="TASK-001")
        self.org.db.execute("UPDATE tasks SET parent_task_id=? WHERE id=?", ("TASK-002", "TASK-001"))
        self.org.db._conn.commit()
        response = await self.response()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "pause_control_unavailable")


class SessionDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org, self.client = await self.enterAsyncContext(fixture(Path(temp.name) / 'org'))
        seed(self.org, 'TASK-001', status=TaskStatus.IN_PROGRESS)
        self.org.db.update_task('TASK-001', current_session_id='sess-current')
        self.org.sessions.set_active('TASK-001', 'worker', 'sess-current', org_slug='alpha')

    async def deadline(self, **params: str) -> httpx.Response:
        return await self.client.get(f'{PREFIX}/tasks/TASK-001/session-deadline', params={
            'agent': 'worker', 'session_id': 'sess-current', **params})

    async def test_all_executor_paths_write_before_communicate(self) -> None:
        workspace = self.org.root / 'workspaces' / 'worker'
        recorder = Orchestrator._session_deadline_recorder(SimpleNamespace(_db=self.org.db), 'TASK-001', 'worker')
        attempts = []
        for cls in (executors.ClaudeExecutor, executors.CodexExecutor, executors.OpencodeExecutor,
                    executors.PiExecutor, executors.CustomAdapterExecutor):
            with self.subTest(executor=cls.__name__):
                if cls is executors.CustomAdapterExecutor:
                    executor = cls(profile_name='synthetic', adapter_entry_id='synthetic',
                                   adapter_executable=sys.executable, adapter_hash=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
                                   adapter_version='1', adapter_contract_version=1, provider='synthetic',
                                   invocation_context={'agent': 'worker', 'org': 'alpha',
                                                       'invocation_kind': 'task', 'task_id': 'TASK-001'})
                else:
                    executor = object.__new__(cls)
                    executor._paths = SimpleNamespace()
                    executor._build_argv = lambda **kw: [sys.executable]
                # A real, owned child runs only a synthetic stdin/stdout program.
                child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read(); print("{}")'],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.org.sessions.set_pid('TASK-001', 'worker', 'sess-current', child.pid)
                timing = {}
                db = self.org.db

                class Process:
                    pid = child.pid
                    def __getattr__(self, name: str) -> object:
                        return getattr(child, name)
                    def communicate(self, *, input: str | None = None, timeout: float | None = None) -> tuple[str, str]:
                        timing['started'] = datetime.now(timezone.utc)
                        timing['timeout'] = timeout
                        row = db.execute("SELECT payload FROM audit_log WHERE action='session_communicate_deadline' ORDER BY id DESC LIMIT 1").fetchone()
                        if row is None:
                            raise AssertionError('producer row missing before communicate')
                        timing['payload'] = json.loads(row['payload'])
                        return child.communicate(input=input, timeout=timeout)
                def delayed_record(payload: dict) -> None:
                    recorder(payload)
                    time.sleep(.01)  # Persistence/observer delay must never extend advertised time.
                try:
                    with patch.object(executors, '_session_preamble', return_value=''), \
                            patch('runtime.orchestrator.workspace_adapters.allow_rules_for_agent', return_value=[]):
                        await asyncio.to_thread(executor.run, workspace=workspace, prompt='synthetic',
                                                session_id='sess-current', timeout_seconds=60,
                                                running=SimpleNamespace(process=Process()), on_deadline=delayed_record)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate(timeout=5)
                self.assertIn('payload', timing, 'producer row missing before communicate')
                payload = timing['payload']
                self.assertEqual(payload['timeout_seconds'], timing['timeout'])
                self.assertEqual(payload['timeout_seconds'], 60)
                self.assertLessEqual(datetime.fromisoformat(payload['deadline_at']).timestamp(), timing['started'].timestamp() + timing['timeout'])
                result = await self.deadline()
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()['attempt_id'], payload['attempt_id'])
                attempts.append(payload['attempt_id'])
                print(json.dumps({'case': cls.__name__, 'audit': result.json(), 'communicate_started_at': timing['started'].isoformat(), 'timeout': timing['timeout']}))
        self.assertEqual(len(set(attempts)), 5)
        cli = await invoke_cli(self.client, 'cmd_session_deadline')
        self.assertEqual(cli[0], 0, cli)
        self.assertEqual(json.loads(cli[1])['attempt_id'], attempts[-1])
        print(json.dumps({'case': 'reader_success', 'exit': cli[0], 'stdout': cli[1]}))
        # Exercise the actual task producer -> executor callback wiring as well
        # as the contained communicate boundaries above. No daemon/supervisor.
        launcher = object.__new__(Orchestrator)
        launcher._db, launcher._slug = self.org.db, 'alpha'
        launcher._host_supervisor = launcher._sessions = None
        executor = object.__new__(executors.CodexExecutor)
        executor._build_argv = lambda **kw: [sys.executable, '-c', 'import sys; sys.stdin.read(); print("{}")']
        with patch.object(executors, '_session_preamble', return_value=''):
            result = await asyncio.to_thread(
                launcher._launch_agent_with_scratch,
                task_id='TASK-001', agent_name='worker', workspace=workspace, provider='codex',
                model_name=None, reasoning_effort=None, executor=executor, session_id='sess-current',
                full_prompt='synthetic', timeout_seconds=37,
                on_started=lambda pid: self.org.sessions.set_pid('TASK-001', 'worker', 'sess-current', pid),
                on_throttle_event=None, pre_launch_integrity_validator=lambda: None,
                recovery_launch_validator=lambda: None,
            )
        self.assertTrue(result.provider_launched, result.error)
        wired = await self.deadline()
        self.assertEqual(wired.status_code, 200, wired.text)
        self.assertEqual(wired.json()['timeout_seconds'], 37)
        self.assertNotIn(wired.json()['attempt_id'], attempts)
        print(json.dumps({'case': 'ordinary_task_producer_wiring', 'audit': wired.json()}))

    async def test_reader_refuses_missing_ended_mismatched_and_preproducer(self) -> None:
        for label, overrides, expected in (
            ('missing', {'session_id': 'sess-missing'}, 'session_missing_or_not_running'),
            ('mismatched', {'agent': 'other'}, 'session_task_or_agent_mismatch'),
            ('wrong-task', {'task_id': 'TASK-other'}, 'session_task_or_agent_mismatch'),
            ('pre-producer', {}, 'session_deadline_evidence_missing'),
        ):
            result = await invoke_cli(self.client, 'cmd_session_deadline', **overrides)
            self.assertEqual(result[0], 1, result)
            self.assertIn(expected, result[1] + result[2])
            print(json.dumps({'case': label, 'exit': result[0], 'stdout': result[1], 'stderr': result[2]}))
        recorder = Orchestrator._session_deadline_recorder(SimpleNamespace(_db=self.org.db), 'TASK-001', 'worker')
        self.org.sessions.set_pid('TASK-001', 'worker', 'sess-current', 12345)
        executors._record_communicate_deadline(recorder, 'sess-wrong', 12345, 60)
        wrong = await self.deadline()
        self.assertEqual(wrong.status_code, 409)
        self.assertEqual(wrong.json()['detail']['code'], 'session_deadline_evidence_mismatch')
        print(json.dumps({'case': 'evidence_session_mismatch', 'status': wrong.status_code, 'body': wrong.json()}))
        executors._record_communicate_deadline(
            lambda payload: self.org.db.insert_audit_log('TASK-001', 'worker', 'session_communicate_deadline',
                                                        {**payload, 'task_id': 'TASK-other'}),
            'sess-current', 12345, 60,
        )
        wrong_task = await self.deadline()
        self.assertEqual(wrong_task.json()['detail']['code'], 'session_deadline_evidence_mismatch')
        print(json.dumps({'case': 'evidence_task_mismatch', 'status': wrong_task.status_code, 'body': wrong_task.json()}))
        executors._record_communicate_deadline(recorder, 'sess-current', 54321, 60)
        wrong = await self.deadline()
        self.assertEqual(wrong.json()['detail']['code'], 'session_deadline_attempt_mismatch')
        self.org.db.update_task('TASK-001', status=TaskStatus.COMPLETED)
        terminal = await self.deadline()
        self.assertEqual(terminal.json()['detail']['code'], 'task_missing_or_not_running')
        self.org.db.update_task('TASK-001', status=TaskStatus.IN_PROGRESS)
        executors._record_communicate_deadline(recorder, 'sess-current', 12345, -1)
        expired = await self.deadline()
        self.assertEqual(expired.json()['detail']['code'], 'session_deadline_evidence_malformed')
        self.org.sessions.clear('TASK-001', 'worker')
        self.org.db.update_task('TASK-001', status=TaskStatus.COMPLETED)
        ended = await invoke_cli(self.client, 'cmd_session_deadline')
        self.assertEqual(ended[0], 1)
        self.assertIn('session_missing_or_not_running', ended[1] + ended[2])
        print(json.dumps({'case': 'ended', 'exit': ended[0], 'stdout': ended[1], 'stderr': ended[2]}))


class DeadlineRendererTests(unittest.TestCase):
    def test_renderer_repeats_deadline_reader_and_refuses_mismatch_or_error(self) -> None:
        from datetime import timedelta
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            inventory = workspace / 'inventory.json'
            inventory.write_text('{}')
            env = {'WORKSPACE': str(workspace), 'PRIMARY': '', 'ORG': 'alpha', 'AGENT': 'worker',
                   'ACTING_TASK': 'TASK-001', 'SESSION_ID': 'sess-current',
                   'CLEANUP_MARKER': 'HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)',
                   'CLEANUP_SESSION_DEADLINE': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
            preparation = {'state': 'prepared_nonempty', 'manifest': [{}],
                           'manifest_path': str(workspace / 'manifest.json'), 'history_path': str(workspace / 'history.json')}
            native = {'task_id': 'TASK-001', 'session_id': 'sess-current', 'agent': 'worker',
                      'deadline_at': env['CLEANUP_SESSION_DEADLINE']}
            for case in ('success', 'mismatch', 'error'):
                body = {**native, **({'session_id': 'sess-other'} if case == 'mismatch' else {})}
                receipt = {'exit_code': 1 if case == 'error' else 0,
                           'error': 'command_output_cap:stdout' if case == 'error' else None,
                           'stdout': json.dumps(body)}
                evidence = workspace / 'output/TASK-001' / case
                with patch.dict(os.environ, env), \
                        patch.object(cleanup_observer, 'verified_preparation', return_value=preparation), \
                        patch.object(cleanup_observer, 'current_owner'), \
                        patch.object(cleanup_observer, 'capture_command', return_value=receipt) as capture:
                    if case == 'success':
                        request = cleanup_observer.render_job_request(workspace / 'preparation.json', evidence, 1200, 180, 2100)
                        self.assertIn(env['CLEANUP_SESSION_DEADLINE'], request['script'])
                    else:
                        with self.assertRaisesRegex(ValueError, 'session_deadline_reader_'):
                            cleanup_observer.render_job_request(workspace / 'preparation.json', evidence, 1200, 180, 2100)
                    capture.assert_called_once_with([
                        'happyranch', 'session-deadline', 'TASK-001', '--org', 'alpha',
                        '--agent', 'worker', '--session-id', 'sess-current', '--json'], workspace)
                self.assertEqual(json.loads((evidence / 'session-deadline.native.json').read_text()), receipt)
                print(json.dumps({'case': 'deadline_renderer', 'scenario': case, 'receipt_retained': True}))


if __name__ == "__main__":
    unittest.main()
