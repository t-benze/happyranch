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
from datetime import datetime, timedelta, timezone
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


class CleanupOwnerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org, self.client = await self.enterAsyncContext(fixture(Path(temp.name) / 'org'))
        seed(self.org, 'TASK-001', status=TaskStatus.IN_PROGRESS)
        self.bind_caller()

    def bind_caller(self) -> None:
        self.org.db.update_task('TASK-001', current_session_id='sess-current')
        self.org.sessions.set_active('TASK-001', 'worker', 'sess-current', org_slug='alpha')
        self.org.sessions.set_pid('TASK-001', 'worker', 'sess-current', 12345)
        recorder = Orchestrator._session_deadline_recorder(SimpleNamespace(_db=self.org.db), 'TASK-001', 'worker')
        executors._record_communicate_deadline(recorder, 'sess-current', 12345, 120)

    async def read(self, **params: str) -> httpx.Response:
        return await self.client.get(f'{PREFIX}/tasks/TASK-001/jobs/owner-idle/receipt', params={
            'agent': 'worker', 'session_id': 'sess-current', **params})

    async def receipt(self, *reasons: str) -> dict:
        response = await self.read()
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIs(body['idle'], not reasons)
        self.assertEqual(body['reasons'], list(reasons))
        return body

    def job(self, number: int, status: JobStatus, task: str = 'TASK-002', agent: str = 'worker') -> None:
        self.org.db.insert_job(JobRecord(
            id=f'JOB-{number:03d}', task_id=task, agent_name=agent, title='Synthetic job',
            rationale='Observe owner', script_text='true', interpreter=JobInterpreter.BASH,
            status=status, created_at=STAMP))

    async def test_idle_excludes_only_self_and_ignores_other_agents(self) -> None:
        self.org.db.insert_task(TaskRecord(id='TASK-003', assigned_agent='manager',
            team='retiring', brief='Independent work', status=TaskStatus.IN_PROGRESS))
        self.org.sessions.set_active('TASK-003', 'manager', 'sess-other', org_slug='alpha')
        self.job(1, JobStatus.RUNNING, 'TASK-001')
        self.job(2, JobStatus.PENDING, 'TASK-001')
        self.job(3, JobStatus.RUNNING, 'TASK-003', 'manager')
        moves = self.org.orchestrator._team_moves
        with self.org.db._lock:
            moves.reserve_task_uncommitted(SimpleNamespace(task=self.org.db.get_task('TASK-001'),
                agent='worker', session_id='sess-current', identity='current'))
        self.assertIsNotNone(moves.producers.reserve('job', 'JOB-002'))
        body = await self.receipt()
        self.assertEqual((body['sessions'], body['jobs']), ([], []))
        code, out, err, _ = await invoke_cli(self.client, 'cmd_cleanup_owner_idle')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out), body)
        print('cleanup owner-idle (ASGI)', code, out.strip())
        # A retained preparation of the same task with a different SID still blocks.
        with self.org.db._lock:
            moves.reserve_task_uncommitted(SimpleNamespace(task=self.org.db.get_task('TASK-001'),
                agent='worker', session_id='sess-previous', identity='previous'))
        other = await self.receipt('owner_live_session')
        self.assertEqual(other['sessions'], [{'kind': 'task', 'id': 'TASK-001'}])

    async def test_other_task_session(self) -> None:
        self.org.sessions.set_active('TASK-002', 'worker', 'sess-visit', org_slug='alpha')
        body = await self.receipt('owner_live_session')
        self.assertEqual(body['sessions'], [{'kind': 'task', 'id': 'TASK-002'}])
        self.assertNotIn('sess-visit', str(body))

    async def test_untracked_executor_survives_startup(self) -> None:
        from runtime.daemon.__main__ import _sweep_on_startup

        db = self.org.db
        self.org.sessions.clear('TASK-001', 'worker')
        db.update_task('TASK-001', status=TaskStatus.PENDING, current_session_id=None)
        seed(self.org, 'TASK-002', status=TaskStatus.IN_PROGRESS)
        db.update_task('TASK-002', current_session_id='sess-survivor', executor_pid=os.getpid())
        _sweep_on_startup(db, self.org.orchestrator._queue, self.org.slug, self.org.orchestrator)
        survivor = db.get_task('TASK-002')
        self.assertEqual((survivor.status, survivor.block_kind, survivor.executor_pid),
                         (TaskStatus.IN_PROGRESS, None, os.getpid()))
        self.assertEqual(self.org.sessions.count_active(), 0)
        self.assertFalse(self.org.orchestrator._team_moves.blockers())
        db.update_task('TASK-001', status=TaskStatus.IN_PROGRESS)
        self.bind_caller()
        body = await self.receipt('owner_live_session')
        self.assertEqual(body['sessions'], [{'kind': 'task', 'id': 'TASK-002'}])
        self.assertNotIn('sess-survivor', str(body))

    async def test_parked_owner_without_executor(self) -> None:
        seed(self.org, 'TASK-002', status=TaskStatus.IN_PROGRESS, block=BlockKind.DELEGATED)
        seed(self.org, 'TASK-003', parent='TASK-002', status=TaskStatus.PENDING)
        self.org.db.update_task('TASK-002', current_session_id='sess-previous')
        self.assertEqual((await self.receipt())['sessions'], [])
        self.org.db.update_task('TASK-002', executor_pid=os.getpid())
        await self.receipt('owner_idle_unknown')

    def reaped_pid(self) -> int:
        with subprocess.Popen([sys.executable, '-c', 'pass']) as child:
            self.assertEqual(child.wait(timeout=5), 0)
            return child.pid

    async def test_delegation_retains_reaped_executor(self) -> None:
        from runtime.infrastructure.db.tasks import Committed, RetryClaim

        db = self.org.db
        seed(self.org, 'TASK-002', status=TaskStatus.IN_PROGRESS)
        pid = self.reaped_pid()
        db.update_task('TASK-002', current_session_id='sess-parent', executor_pid=pid)
        db.insert_task_result('TASK-002', 'worker', 'sess-parent', 'Delegate', 90)
        result = db.get_latest_task_result('TASK-002', 'worker', 'sess-parent')
        claim = RetryClaim.from_task(db.get_task('TASK-002'), result_row_id=result['id'])
        child = TaskRecord(id='TASK-003', assigned_agent='manager', team='retiring',
                           parent_task_id='TASK-002', task_type='subtask', brief='Delegated work')
        self.assertIsInstance(db.try_delegate('TASK-002', child, parent_note='Waiting',
                                            expected_claim=claim), Committed)
        parked = db.get_task('TASK-002')
        self.assertEqual((parked.block_kind, parked.executor_pid), (BlockKind.DELEGATED, pid))
        await self.receipt()
        db.update_task('TASK-002', executor_pid=os.getpid())
        await self.receipt('owner_idle_unknown')
        db.update_task('TASK-002', executor_pid=pid, current_session_id='sess-mismatch')
        await self.receipt('owner_idle_unknown')

    def historical_attempt(self, status: TaskStatus, *, settled: bool, steps: int = 1) -> None:
        from runtime.orchestrator.task_pause import fingerprint

        db = self.org.db
        seed(self.org, 'TASK-002', status=TaskStatus.PENDING)
        store = db._task_pause_store
        with store.writer('TASK-002'):
            row = store.ensure_uncommitted('TASK-002')
            row['journal']['entries'].append(dict(
                id='prior', org=self.org.slug, root_task_id='TASK-002', task_id='TASK-002',
                agent='worker', session_id='sess-prior', owner='ordinary', owner_identity={},
                fingerprint=fingerprint(db.get_task('TASK-002')), generation=0, phase='unknown',
                retry={}, context=dict(execution_unknown=True, producer_settled=True) if settled else {},
                started_at=None, captured_generation=None))
            store.save_journal_uncommitted(row)
        db.update_task('TASK-002', status=status, orchestration_step_count=steps,
                       current_session_id='sess-prior' if steps else None,
                       executor_pid=self.reaped_pid() if steps else None)

    async def test_closed_result_with_retained_uncertainty(self) -> None:
        self.historical_attempt(TaskStatus.COMPLETED, settled=True)
        db = self.org.db
        db.insert_task_result('TASK-002', 'worker', 'sess-other', 'Wrong session', 90)
        await self.receipt('owner_idle_unknown')
        db.insert_task_result('TASK-002', 'worker', 'sess-prior', 'Finished', 90)
        await self.receipt()
        db.update_task('TASK-002', executor_pid=os.getpid())
        await self.receipt('owner_idle_unknown')

    async def test_unmarked_completed_attempt(self) -> None:
        self.historical_attempt(TaskStatus.COMPLETED, settled=False)
        db = self.org.db
        db.insert_task_result('TASK-002', 'worker', 'sess-prior', 'Finished', 90)
        await self.receipt()
        self.org.sessions.set_active('TASK-002', 'worker', 'sess-prior', org_slug='alpha')
        await self.receipt('owner_live_session')

    async def test_retained_preparation_after_release(self) -> None:
        self.historical_attempt(TaskStatus.COMPLETED, settled=True)
        db, moves = self.org.db, self.org.orchestrator._team_moves
        db.insert_task_result('TASK-002', 'worker', 'sess-prior', 'Finished', 90)
        invocation = SimpleNamespace(task=db.get_task('TASK-002'), agent='worker',
                                     session_id='sess-prior', identity='prior', unsettled=False)
        with db._lock:
            invocation.move_reservation = moves.reserve_task_uncommitted(invocation)
            invocation.move_reservation.possible_launch = True
        moves.release_task(invocation)
        self.assertIs(moves.blockers()[0]['owner_live'], False)
        await self.receipt()
        moves.release_task(invocation, failed=True)
        await self.receipt('owner_idle_unknown')

    def returned(self) -> None:
        self.org.db.insert_audit_log('TASK-002', 'worker', 'memory_runtime_terminal', dict(
            org=self.org.slug, task_id='TASK-002', agent='worker', session_id='sess-prior',
            outcome='returned', binding_known=True, launched_callbacks=1, returncode=1))

    async def test_superseded_attempt_needs_own_return(self) -> None:
        self.historical_attempt(TaskStatus.COMPLETED, settled=True, steps=2)
        db = self.org.db
        db.insert_task_result('TASK-002', 'worker', 'sess-prior', 'Waiting', 90, status='blocked')
        db.update_task('TASK-002', current_session_id='sess-next')
        db.insert_task_result('TASK-002', 'worker', 'sess-next', 'Finished', 90)
        await self.receipt('owner_idle_unknown')
        self.returned()
        await self.receipt()

    async def test_settled_failed_executor(self) -> None:
        self.historical_attempt(TaskStatus.FAILED, settled=True)
        await self.receipt('owner_idle_unknown')
        self.returned()
        await self.receipt()

    async def test_failed_before_binding(self) -> None:
        self.historical_attempt(TaskStatus.FAILED, settled=True, steps=0)
        await self.receipt('owner_idle_unknown')
        self.org.db.insert_audit_log('TASK-002', 'worker', 'task_native_launch_boundary', dict(
            kind='refused', invocation_id='prior', session_id='sess-prior', count=1,
            disposition='unclosed_preparation'))
        await self.receipt()

    async def test_unmarked_zombie_cancellation(self) -> None:
        self.historical_attempt(TaskStatus.CANCELLED, settled=False)
        db = self.org.db
        db.update_task('TASK-002', cancelled_at=STAMP, zombie_flagged_at=STAMP)
        db.insert_audit_log('TASK-002', 'worker', 'task_native_launch_boundary', dict(
            kind='started', invocation_id='prior', session_id='sess-prior', count=0))
        await self.receipt('owner_idle_unknown')
        db.insert_audit_log('TASK-002', 'worker', 'zombie_cancelled', dict(reason='Expired'))
        await self.receipt()
        db.update_task('TASK-002', executor_pid=os.getpid())
        await self.receipt('owner_idle_unknown')

    async def test_unresolved_visit_binding(self) -> None:
        from scripts.workflow_storage_fixture import populate_sequential

        db = self.org.db
        with db._lock:
            populate_sequential(db, org_slug=self.org.slug)
        await self.receipt()
        db.execute("UPDATE tasks SET assigned_agent='worker' WHERE id='visit-task'")
        db.commit()
        await self.receipt('owner_idle_unknown')

    async def test_unresolved_preparation_after_task_end(self) -> None:
        from runtime.orchestrator.task_pause import fingerprint

        db = self.org.db
        seed(self.org, 'TASK-002')
        store = db._task_pause_store
        with store.writer('TASK-002'):
            row = store.ensure_uncommitted('TASK-002')
            row['journal']['entries'].append(dict(
                id='prior', org=self.org.slug, root_task_id='TASK-002', task_id='TASK-002',
                agent='worker', session_id='sess-prior', owner='ordinary', owner_identity={},
                fingerprint=fingerprint(db.get_task('TASK-002')), generation=0, phase='unknown',
                retry={}, context={'execution_unknown': True}, started_at=None, captured_generation=None))
            store.save_journal_uncommitted(row)
        await self.receipt('owner_idle_unknown')

    async def test_return_history_bound_and_duplicate(self) -> None:
        self.historical_attempt(TaskStatus.FAILED, settled=True)
        self.returned()
        db = self.org.db
        # The coherent read joins the caller transaction. Roll back just
        # the padding to test duplicate matching independently of overflow.
        db.execute('BEGIN')
        try:
            for i in range(255):
                db.insert_audit_log_uncommitted('TASK-002', 'worker', 'memory_runtime_terminal',
                                                dict(session_id=f'sess-other-{i}'))
            await self.receipt()
            db.insert_audit_log_uncommitted('TASK-002', 'worker', 'memory_runtime_terminal',
                                            dict(session_id='sess-extra'))
            with self.subTest(history='unique in overflowing prefix'):
                await self.receipt('owner_idle_unknown')
        finally:
            db.rollback()
        await self.receipt()
        self.returned()
        await self.receipt('owner_idle_unknown')

    async def callback_exit(self, owner, callback) -> None:
        from runtime.daemon.__main__ import _sweep_on_startup
        from runtime.orchestrator.producer_move import ProducerMoveAdmission
        from runtime.orchestrator.thread_move import ThreadMoveAdmission
        from runtime.platform.session_backend import CleanupStatus, Receipt, TerminalReason

        db, orch = self.org.db, self.org.orchestrator
        moves = orch._team_moves
        self.assertTrue(owner.commit())
        with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'],
                              stdin=subprocess.PIPE) as child:
            owner.on_started()
            await callback()
            await self.receipt('owner_live_session')
            self.org.sessions.clear('TASK-001', 'worker')
            db.update_task('TASK-001', status=TaskStatus.PENDING, current_session_id=None)
            moves.threads = ThreadMoveAdmission(moves)
            moves.producers = ProducerMoveAdmission(moves)
            _sweep_on_startup(db, orch._queue, self.org.slug, orch)
            db.update_task('TASK-001', status=TaskStatus.IN_PROGRESS)
            self.bind_caller()
            self.assertTrue(owner.state.attempts[-1].launched)
            self.assertFalse(owner.state.attempts[-1].settled)
            self.assertIsNone(child.poll())
            await self.receipt('owner_idle_unknown')
            child.communicate(timeout=5)
            self.assertEqual(child.returncode, 0)
        # The lost registry cannot supply exit proof. Only the original
        # writer can publish both attempt and producer settlement.
        clean = Receipt('synthetic', 'success', CleanupStatus.CLEAN, 0, True, 0)
        owner.terminal(SimpleNamespace(receipt=clean, terminal_reason=TerminalReason.SUCCESS, cleanup_error=None))
        await self.receipt('owner_idle_unknown')
        owner.finish(deferred=False, failed=False)
        await self.receipt()

    async def thread_callback(self, action: str) -> None:
        from runtime.models import ThreadMessageKind, ThreadRecord

        db = self.org.db
        db.insert_thread(ThreadRecord(id='THR-001', subject='Synthetic callback'))
        db.add_thread_participant('THR-001', 'worker', added_by='founder')
        db.record_conversational_arrival(thread_id='THR-001', speaker='founder',
            kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic', recipients=['worker'])
        token = db.get_reply_delivery_state('THR-001', 'worker').queued_invocation_token
        owner = db._team_move_coordinator.threads.reserve(token)
        owner.claim = db.peek_conversational_reply(token)
        owner.retry_schedule('host', ())

        async def commit_callback():
            body = dict(thread_id='THR-001', speaker='worker', invocation_token=token, in_response_to_seq=1)
            if action == 'reply':
                body['body_markdown'] = 'Synthetic reply'
            response = await self.client.post(f'{PREFIX}/threads/THR-001/{action}', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(db.get_pending_invocation(token))

        await self.callback_exit(owner, commit_callback)

    async def test_reply_after_registry_loss(self) -> None:
        await self.thread_callback('reply')

    async def test_decline_after_registry_loss(self) -> None:
        await self.thread_callback('decline')

    async def test_dream_after_registry_loss(self) -> None:
        from scripts.test_agent_retirement import seed_future
        from runtime.models import DreamStatus

        seed_future(self.org)
        db = self.org.db
        owner = db._team_move_coordinator.producers.reserve('dream', 'DRM-001')
        db.update_dream('DRM-001', status=DreamStatus.RUNNING)

        async def complete():
            db.commit_dream_completion('DRM-001', 'worker', summary='Done', transcript_path='synthetic',
                                       new_learnings_count=0, founder_thread_id=None, publications=[])

        await self.callback_exit(owner, complete)

    async def test_wake_after_registry_loss(self) -> None:
        from scripts.test_agent_retirement import seed_future
        from runtime.models import WorkHourStatus

        seed_future(self.org)
        db = self.org.db
        owner = db._team_move_coordinator.producers.reserve('wake', 'WH-001')
        db.work_hours.update('WH-001', status=WorkHourStatus.RUNNING)

        async def spawn():
            response = await self.client.post(f'{PREFIX}/work-hours/WH-001/spawn',
                json=dict(summary='Done', routines=[dict(brief='Synthetic')]))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(db.work_hours.get('WH-001').status, WorkHourStatus.COMPLETED)

        await self.callback_exit(owner, spawn)

    async def test_schedule_after_registry_loss(self) -> None:
        from scripts.test_agent_retirement import seed_future
        from runtime.models import ScheduleStatus

        seed_future(self.org)
        db = self.org.db
        db.schedules.update('SCH-001', status=ScheduleStatus.FIRING)
        owner = db._team_move_coordinator.producers.reserve('schedule', 'SCH-001')

        async def spawn():
            response = await self.client.post(f'{PREFIX}/schedules/SCH-001/spawn', json=dict(summary='Done'))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(db.schedules.get('SCH-001').fire_count, 1)

        await self.callback_exit(owner, spawn)

    async def daily_schedule(self, *, count: int | None = None):
        tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
        rule = dict(freq='DAILY', interval=1, time='12:00', tz='UTC')
        rule.update(dict(until=tomorrow) if count is None else dict(count=count))
        response = await self.client.post(f'{PREFIX}/schedules', json=dict(
            task_id='TASK-001', session_id='sess-current', agent='worker', kind='recurring',
            source_instruction='Daily check', normalized_brief='Check', start_date=tomorrow, recurrence=rule))
        self.assertEqual(response.status_code, 200, response.text)
        return self.org.db.schedules.get(response.json()['schedule_id'])

    async def test_schedule_stale_final_recurrence(self) -> None:
        from runtime.daemon.schedule_scheduler import schedule_due_schedules

        record = await self.daily_schedule()
        await self.receipt()
        self.assertEqual(schedule_due_schedules(org=self.org, now=record.fire_at + timedelta(minutes=5)), 0)
        ended = self.org.db.schedules.get(record.id)
        self.assertEqual((ended.status, ended.end_reason, ended.fire_count, ended.last_fired_at),
                         ('fired', 'date_ended', 0, None))
        await self.receipt()
        self.org.db.schedules.update(record.id, fire_count=1)
        await self.receipt('owner_idle_unknown')

    async def two_schedule_fires(self, second: str) -> None:
        from runtime.daemon.schedule_scheduler import schedule_due_schedules
        from runtime.orchestrator.producer_move import ProducerMoveAdmission
        from runtime.platform.session_backend import CleanupStatus, Receipt, TerminalReason

        moves = self.org.orchestrator._team_moves
        record = await self.daily_schedule(count=2)
        for evidence in ('clean', second):
            self.assertEqual(schedule_due_schedules(org=self.org, now=record.fire_at), 1)
            job = await asyncio.wait_for(self.org.schedule_queue.get(), timeout=2)
            self.assertEqual(job.schedule_id, record.id)
            if evidence == 'conflicting':
                # Two clean launches, but the latter belongs to a different
                # fire instant than the one the scheduler actually claimed.
                self.org.db.schedules.update(record.id, fire_at=record.fire_at + timedelta(minutes=1))
            if evidence != 'missing':
                owner = moves.producers.reserve('schedule', record.id)
                self.assertTrue(owner.commit())
                owner.on_started()
            response = await self.client.post(f'{PREFIX}/schedules/{record.id}/spawn', json=dict(summary='Done'))
            self.assertEqual(response.status_code, 200, response.text)
            updated = self.org.db.schedules.get(record.id)
            self.assertEqual(updated.fire_count, record.fire_count + 1)
            record = updated
            if evidence != 'missing':
                clean = Receipt('synthetic', 'success', CleanupStatus.CLEAN, 0, True, 0)
                owner.terminal(SimpleNamespace(receipt=clean, terminal_reason=TerminalReason.SUCCESS,
                                               cleanup_error=None))
                owner.finish()
            self.org.schedule_queue.release(job)
            moves.producers = ProducerMoveAdmission(moves)
            if evidence == 'clean':
                await self.receipt()
            else:
                await self.receipt('owner_idle_unknown')
        self.assertEqual((record.fire_count, record.end_reason), (2, 'count_exhausted'))

    async def test_schedule_occurrence_returns(self) -> None:
        await self.two_schedule_fires('clean')
        await self.two_schedule_fires('missing')

    async def test_schedule_conflicting_occurrence(self) -> None:
        await self.two_schedule_fires('conflicting')

    async def test_thread_before_start_and_after_claim(self) -> None:
        from runtime.models import ThreadMessageKind, ThreadRecord
        db = self.org.db
        db.insert_thread(ThreadRecord(id='THR-001', subject='Synthetic reply'))
        db.add_thread_participant('THR-001', 'worker', added_by='founder')
        db.record_conversational_arrival(thread_id='THR-001', speaker='founder',
            kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic', recipients=['worker'])
        token = db.get_reply_delivery_state('THR-001', 'worker').queued_invocation_token
        await self.receipt()
        owner = db._team_move_coordinator.threads.reserve(token)
        body = await self.receipt('owner_live_session')
        self.assertEqual(body['sessions'], [{'kind': 'thread', 'id': 'THR-001'}])
        owner.claim = db.peek_conversational_reply(token)
        owner.retry_schedule('host', ())
        owner.commit()
        self.assertEqual(await self.receipt('owner_live_session'), body)
        self.assertNotIn(token, str(body))

    async def test_scheduled_dream_and_wake(self) -> None:
        from scripts.test_agent_retirement import seed_future
        from runtime.models import DreamStatus, ScheduleStatus, WorkHourStatus
        seed_future(self.org)
        await self.receipt()
        self.assertIsNotNone(self.org.orchestrator._team_moves.producers.reserve('dream', 'DRM-001'))
        preparing = await self.receipt('owner_live_session')
        self.assertEqual(preparing['sessions'], [{'kind': 'dream', 'id': 'DRM-001'}])
        self.org.db.update_dream('DRM-001', status=DreamStatus.RUNNING)
        self.org.db.work_hours.update('WH-001', status=WorkHourStatus.RUNNING)
        self.org.db.schedules.update('SCH-001', status=ScheduleStatus.FIRING)
        body = await self.receipt('owner_live_session')
        self.assertCountEqual(body['sessions'], [
            {'kind': 'dream', 'id': 'DRM-001'}, {'kind': 'wake', 'id': 'WH-001'},
            {'kind': 'schedule', 'id': 'SCH-001'}])

    async def test_pending_and_running_behind_history(self) -> None:
        seed(self.org, 'TASK-002')
        await self.receipt()
        self.job(1, JobStatus.PENDING)
        self.job(2, JobStatus.RUNNING)
        for i in range(3, 205):
            self.job(i, JobStatus.COMPLETED)
        body = await self.receipt('owner_nonterminal_job')
        self.assertCountEqual(body['jobs'], ['JOB-001', 'JOB-002'])
        code, out, _, _ = await invoke_cli(self.client, 'cmd_cleanup_owner_idle')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), body)
        print('cleanup owner-idle (ASGI)', code, out.strip())

    async def test_cross_agent_and_stale_refused(self) -> None:
        for params in ({'agent': 'manager'}, {'session_id': 'sess-old'}):
            with self.subTest(params=params):
                response = await self.read(**params)
                self.assertEqual(response.status_code, 409)
                self.assertNotIn('sessions', response.json())

    async def test_unreadable_store_unknown_status_and_partial_tracker(self) -> None:
        db = self.org.db
        with patch.object(self.org.sessions, 'iter_active', return_value=[]):
            await self.receipt('owner_idle_unknown')
        seed(self.org, 'TASK-002')
        self.job(1, JobStatus.PENDING)
        db.execute("UPDATE jobs SET status='unrecognized' WHERE id='JOB-001'")
        db.commit()
        await self.receipt('owner_idle_unknown')
        db.execute('ALTER TABLE jobs RENAME TO unavailable_jobs')
        db.commit()
        await self.receipt('owner_idle_unknown')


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
