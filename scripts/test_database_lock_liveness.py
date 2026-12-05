"""Standalone private SQLite exercises for #1992; no daemon or providers."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, asynccontextmanager, contextmanager
from collections.abc import Awaitable, Callable, Iterator
import logging
import os
import signal
import sqlite3
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.daemon.queue import TaskQueue
from runtime.daemon.org_state import OrgState
from runtime.daemon.zombie_reaper import zombie_reaper_loop
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.database import Database
from runtime.infrastructure.db import lock_diagnostics
from runtime.infrastructure.task_pause_controls import TaskPauseStore, install_pause_schema
from runtime.models import BlockKind, JobInterpreter, JobRecord, TaskRecord, TaskStatus
from runtime.orchestrator.task_pause import discover_pause_work, discover_root_pause_work
from runtime.orchestrator.workflow_continuation import WorkflowContinuation
from runtime.workflows.sequential_settlement import sweep_sequential
from scripts.test_agent_retirement import fixture


@contextmanager
def private_org() -> Iterator[tuple[Any, TaskQueue]]:
    with tempfile.TemporaryDirectory() as temp:
        db = Database(Path(temp) / 'org.db')
        queue = TaskQueue()
        org = SimpleNamespace(slug='synthetic', db=db, workflow_sequential_dispatch=None)
        org._runner_admission_closed = False
        org._runner_tasks = set()
        org._runner_lifetime = lambda: OrgState._runner_lifetime(org)
        org.orchestrator = SimpleNamespace(_db=db, _queue=queue, _sessions=None)
        org.orchestrator._workflow_continuation = WorkflowContinuation(org)
        install_pause_schema(db, org_slug=org.slug)
        db._task_pause_store = TaskPauseStore(db, org.slug)
        try:
            yield org, queue
        finally:
            db.close()


@contextmanager
def held_lock(db: Database, *, context: str = 'raw', seconds: float = 1.0) -> Iterator[threading.Event]:
    entered, release = threading.Event(), threading.Event()
    failures = []
    def synthetic_holder() -> None:
        try:
            owner = (db.coherent_read_view() if context == 'read' else
                     db.workflow_schema_transaction() if context == 'schema' else db._lock)
            with owner:
                with db._lock:  # Nested ownership must retain the outer holder.
                    entered.set()
                    release.wait(seconds)  # Failsafe also lets pre-fix loop hangs terminate.
        except BaseException as exc:
            failures.append(exc)
    thread = threading.Thread(target=synthetic_holder, name='synthetic-db-holder', daemon=True)
    thread.start()
    if not entered.wait(3):
        raise AssertionError('holder failed to enter')
    try:
        yield release
    finally:
        release.set()
        thread.join(3)
        assert not thread.is_alive(), 'private holder did not retire'
        if failures:
            raise failures[0]


class ReaperLivenessTests(unittest.IsolatedAsyncioTestCase):
    async def test_enrollment_batches_keep_loop_live_and_original_identity(self) -> None:
        from runtime.daemon.routes import agents
        from runtime.orchestrator.context_builder import ContextBuilder
        from runtime.workflows.profile_coordinator import _ConsumerWriterInterval
        for phase in ('proposal', 'recheck', 'canonical', 'initial_name', 'approval'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org', pending=phase == 'approval') as (org, client):
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    failures, holders = [], []
                    entered, contending = threading.Event(), threading.Event()
                    loop_thread = threading.current_thread()
                    acquire = org.db._lock.acquire
                    prepare, initial = agents.prepare_initial_agent_name, agents.create_initial_agent_name
                    canonical = _ConsumerWriterInterval.canonical_change
                    calls = 0
                    def holder() -> None:
                        try:
                            with org.db._lock:
                                entered.set()
                                if not contending.wait(2):
                                    raise AssertionError('enrollment operation never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            entered.clear()
                    def start_holder() -> None:
                        thread = threading.Thread(target=holder, daemon=True)
                        holders.append(thread)
                        thread.start()
                        self.assertTrue(entered.wait(2))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if entered.is_set() and threading.current_thread() not in holders:
                            contending.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('enrollment acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    def proposed(*args: Any, **kwargs: Any) -> Any:
                        nonlocal calls
                        calls += 1
                        if (phase == 'proposal' and calls == 1) or (phase == 'recheck' and calls == 2):
                            start_holder()
                        return prepare(*args, **kwargs)
                    def named(*args: Any, **kwargs: Any) -> Any:
                        if phase == 'initial_name':
                            start_holder()
                        return initial(*args, **kwargs)
                    @contextmanager
                    def canonical_change(interval: Any):
                        if phase in ('canonical', 'approval'):
                            start_holder()
                        with canonical(interval):
                            yield
                    with patch.object(agents, 'prepare_initial_agent_name', side_effect=proposed), \
                            patch.object(agents, 'create_initial_agent_name', side_effect=named), \
                            patch.object(_ConsumerWriterInterval, 'canonical_change', new=canonical_change), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire), \
                            patch.object(ContextBuilder, 'ensure_workspace_ready'), \
                            patch.object(ContextBuilder, 'create_agent_dirs'):
                        if phase == 'approval':
                            response = await client.post(f'/api/v1/orgs/{org.slug}/agents/worker/approve')
                        else:
                            response = await client.post(f'/api/v1/orgs/{org.slug}/agents', json={
                                'display_name': 'Synthetic-Manager', 'role': 'manager', 'new_team': 'synthetic_team',
                                'description': 'Synthetic description', 'system_prompt': 'Synthetic prompt'})
                        self.assertEqual(response.status_code, 200, response.text)
                        for thread in holders:
                            await asyncio.to_thread(thread.join, 2)
                            self.assertFalse(thread.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(len(holders), 1)
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    if phase != 'approval':
                        self.assertEqual(response.json()['canonical_id'], 'synthetic_manager')
                        self.assertEqual(org.teams.manager_for_team('synthetic_team').name, 'synthetic_manager')
                        self.assertEqual(org.db.execute('SELECT current_label FROM identity_name_owners '
                            'WHERE canonical_id=?', ('synthetic_manager',)).fetchone()[0], 'Synthetic-Manager')
                    else:
                        self.assertTrue((org.root / 'org/agents/worker.md').is_file())
                        self.assertFalse((org.root / 'org/agents/_pending/worker.md').exists())
                    self.assertFalse(org.db._conn.in_transaction)
                    org.workflow_authority.verify_admission_ready()

    async def test_cancelled_enrollment_keeps_original_bootstrap_tail(self) -> None:
        from runtime.daemon.routes import agents
        from runtime.orchestrator.context_builder import ContextBuilder
        from runtime.workflows.profile_coordinator import _ConsumerWriterInterval
        for approval in (False, True):
            with self.subTest(approval=approval), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org', pending=approval) as (org, _):
                    loop = asyncio.get_running_loop()
                    canonical = _ConsumerWriterInterval.canonical_change
                    @contextmanager
                    def cancel_after_canonical(interval: Any):
                        with canonical(interval):
                            yield
                        loop.call_soon_threadsafe(work.cancel)
                    with patch.object(_ConsumerWriterInterval, 'canonical_change', new=cancel_after_canonical), \
                            patch.object(ContextBuilder, 'ensure_workspace_ready') as ready, \
                            patch.object(ContextBuilder, 'create_agent_dirs') as directories:
                        operation = (agents.approve_agent(org.slug, 'worker', org) if approval else
                            agents.founder_create_agent(org.slug, agents.FounderCreateAgentBody(
                                display_name='Synthetic-Worker', role='worker', team='retiring',
                                description='Synthetic description', system_prompt='Synthetic prompt'), org))
                        work = asyncio.create_task(operation)
                        with self.assertRaises(asyncio.CancelledError):
                            await work
                        ready.assert_called_once()
                        directories.assert_called_once()
                    identity = 'worker' if approval else 'synthetic_worker'
                    self.assertTrue((org.root / 'org/agents' / f'{identity}.md').is_file())
                    self.assertFalse(org.teams_lock.locked())
                    self.assertFalse(org.workflow_authority._async_writer_lock.locked())
                    org.workflow_authority.verify_admission_ready()

    async def test_naming_native_batches_preserve_publication_and_claims(self) -> None:
        from runtime.identities import registry
        for phase in ('enter', 'exit', 'rename_capture', 'rename_transaction'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    failures, holders = [], []
                    entered, contending = threading.Event(), threading.Event()
                    loop_thread = threading.current_thread()
                    acquire, refresh, transaction = org.db._lock.acquire, registry.refresh_names, registry.transaction
                    calls = 0
                    def holder() -> None:
                        try:
                            with org.db._lock:
                                entered.set()
                                if not contending.wait(2):
                                    raise AssertionError('naming operation never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                    def start_holder() -> None:
                        thread = threading.Thread(target=holder, daemon=True)
                        holders.append(thread)
                        thread.start()
                        self.assertTrue(entered.wait(2))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if entered.is_set() and threading.current_thread() not in holders:
                            contending.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('naming acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    def projected(*args: Any, **kwargs: Any) -> Any:
                        nonlocal calls
                        calls += 1
                        if (phase in ('enter', 'rename_capture') and calls == 1) or (phase == 'exit' and calls == 2):
                            start_holder()
                        return refresh(*args, **kwargs)
                    @contextmanager
                    def rename_transaction(*args: Any, **kwargs: Any):
                        if phase == 'rename_transaction' and sys._getframe(2).f_code.co_name in ('rename', 'rename_owner'):
                            start_holder()
                        with transaction(*args, **kwargs) as conn:
                            yield conn
                    with patch.object(registry, 'refresh_names', side_effect=projected), \
                            patch.object(registry, 'transaction', new=rename_transaction), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if phase.startswith('rename'):
                            result = await registry.rename_owner(org, kind='agent', canonical_id='worker',
                                label='Synthetic-Worker', expected_revision=1)
                            self.assertEqual((result.canonical_id, result.current_label, result.revision),
                                ('worker', 'Synthetic-Worker', 2))
                        else:
                            async with org.workflow_authority.async_writer_interval(publisher='naming-liveness') as interval:
                                async with registry.naming_writer(org, interval):
                                    self.assertEqual(org.naming_readiness, 'ready')
                        for thread in holders:
                            await asyncio.to_thread(thread.join, 2)
                            self.assertFalse(thread.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(len(holders), 1)
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    if phase.startswith('rename'):
                        current = registry.classify(org, 'Synthetic-Worker')
                        self.assertEqual((current.canonical_id, current.current_label, current.revision),
                            ('worker', 'Synthetic-Worker', 2))
                        rows = org.db.get_audit_logs_by_action('identity_name_changed')
                        self.assertEqual(len(rows), 1)
                        self.assertEqual(rows[0]['payload']['old_revision'], 1)
                    self.assertFalse(org.db._conn.in_transaction)
                    self.assertFalse(org.teams_lock.locked())

    async def test_producer_lifecycle_native_operations_leave_loop_live(self) -> None:
        from runtime.orchestrator import producer_move
        for phase in ('lookup', 'reserve', 'finish', 'redelivery'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    org.db.insert_task(TaskRecord(id='TASK-901', brief='synthetic producer',
                        assigned_agent='worker', team='retiring', status=TaskStatus.IN_PROGRESS,
                        current_session_id='sess-synthetic'))
                    org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                        title='synthetic', rationale='producer ownership', script_text='pass',
                        interpreter=JobInterpreter.PYTHON3, created_at='2026-12-05T00:00:00Z'))
                    admission = producer_move.owner_for(org.db)
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    failures, holders = [], []
                    contending = threading.Event()
                    acquire = org.db._lock.acquire
                    loop_thread = threading.current_thread()
                    selected = (producer_move.owner_for if phase in ('lookup', 'redelivery') else
                        admission.reserve if phase == 'reserve' else producer_move.ProducerPreparation.finish)
                    def holder() -> None:
                        try:
                            with org.db._lock:
                                entered.set()
                                if not contending.wait(2):
                                    raise AssertionError('producer operation never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                    def operation(*args: Any, **kwargs: Any) -> Any:
                        thread = threading.Thread(target=holder, daemon=True)
                        holders.append(thread)
                        thread.start()
                        self.assertTrue(entered.wait(2))
                        return selected(*args, **kwargs)
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if entered.is_set() and threading.current_thread() not in holders:
                            contending.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('producer acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    entered = threading.Event()
                    target, name = ((producer_move, 'owner_for') if phase in ('lookup', 'redelivery') else
                        (admission, 'reserve') if phase == 'reserve' else (producer_move.ProducerPreparation, 'finish'))
                    seen = []
                    async def action(owner: Any) -> str:
                        seen.append(owner)
                        return 'native-action'
                    with patch.object(target, name, side_effect=operation, autospec=phase == 'finish'), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if phase == 'redelivery':
                            await producer_move.redeliver_native_jobs(org)
                        else:
                            self.assertEqual(await producer_move.run_native_producer(org, 'job', 'JOB-901', action),
                                'native-action')
                        for thread in holders:
                            await asyncio.to_thread(thread.join, 2)
                            self.assertFalse(thread.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    if seen:
                        self.assertTrue(seen[0].state.producer_settled)
                        self.assertFalse(seen[0].owner_live)
                        self.assertNotIn(('job', 'JOB-901'), admission.live)
                    self.assertFalse(org.db._conn.in_transaction)

    async def test_cancelled_producer_reservation_settles_returned_owner(self) -> None:
        from runtime.orchestrator import producer_move
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, _):
                org.db.insert_task(TaskRecord(id='TASK-901', brief='synthetic producer',
                    assigned_agent='worker', team='retiring', status=TaskStatus.IN_PROGRESS,
                    current_session_id='sess-synthetic'))
                org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                    title='synthetic', rationale='producer cancellation', script_text='pass',
                    interpreter=JobInterpreter.PYTHON3, created_at='2026-12-05T00:00:00Z'))
                admission = producer_move.owner_for(org.db)
                reserve = admission.reserve
                loop = asyncio.get_running_loop()
                returned = []
                def cancelled_reserve(*args: Any) -> Any:
                    owner = reserve(*args)
                    returned.append(owner)
                    loop.call_soon_threadsafe(work.cancel)
                    return owner
                action = AsyncMock()
                with patch.object(admission, 'reserve', side_effect=cancelled_reserve):
                    work = asyncio.create_task(producer_move.run_native_producer(org, 'job', 'JOB-901', action))
                    with self.assertRaises(asyncio.CancelledError):
                        await work
                action.assert_not_awaited()
                self.assertEqual(len(returned), 1)
                self.assertTrue(returned[0].state.producer_settled)
                self.assertTrue(returned[0].state.failed_cleanup)
                self.assertFalse(returned[0].owner_live)
                self.assertNotIn(('job', 'JOB-901'), admission.live)

    async def test_writer_reservations_join_entry_exit_and_keep_receipts(self) -> None:
        from runtime.orchestrator import producer_move
        from runtime.workflows import authority, profile_coordinator
        for consumer in (False, True):
            for phase in (('enter', 'exit', 'publish') if consumer else ('enter', 'exit')):
                with self.subTest(consumer=consumer, phase=phase), tempfile.TemporaryDirectory() as temp:
                    async with fixture(Path(temp) / 'org') as (org, _):
                        queue = TaskQueue()
                        queue.bind_loop(asyncio.get_running_loop())
                        held, contender = threading.Event(), threading.Event()
                        failures, holders = [], []
                        acquire = org.db._lock.acquire
                        native = producer_move.native_writer
                        publish_current = org.workflow_authority.publish_after_supported_change
                        generation = org.workflow_authority.capture_admission().ready.generation
                        loop_thread = threading.current_thread()
                        def publish() -> None:
                            try:
                                with org.db._lock:
                                    held.set()
                                    if not contender.wait(3):
                                        raise AssertionError('writer reservation never contended')
                                    queue.enqueue(org.slug, 'TASK-holder')
                            except BaseException as exc:
                                failures.append(exc)
                            finally:
                                held.clear()
                        def start_holder() -> None:
                            holder = threading.Thread(target=publish, name='writer-db-holder', daemon=True)
                            holders.append(holder)
                            holder.start()
                            self.assertTrue(held.wait(3))
                        def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                            if held.is_set() and threading.current_thread() not in holders:
                                contender.set()
                                if threading.current_thread() is loop_thread:
                                    failures.append('writer reservation acquired Database lock on loop')
                            return acquire(*args, **kwargs)
                        def finish_publication(**kwargs: Any) -> bool:
                            if phase == 'publish':
                                start_holder()
                            return publish_current(**kwargs)
                        @contextmanager
                        def ordered_writer(*args: Any, **kwargs: Any):
                            if phase == 'enter':
                                start_holder()
                            with native(*args, **kwargs) as disposition:
                                try:
                                    yield disposition
                                finally:
                                    if phase == 'exit':
                                        start_holder()
                        with patch.object(producer_move, 'native_writer', new=ordered_writer), \
                                patch.object(authority, 'native_writer', new=ordered_writer), \
                                patch.object(profile_coordinator, 'native_writer', new=ordered_writer), \
                                patch.object(org.db._lock, 'acquire', side_effect=observed_acquire), \
                                patch.object(org.workflow_authority, 'publish_after_supported_change', side_effect=finish_publication):
                            interval = (org._profile_coordinator.consumer_writer(org=org, publisher='liveness-writer',
                                consumer='worker', preserve=True) if consumer else
                                org.workflow_authority.async_writer_interval(publisher='liveness-writer'))
                            async with interval as selected:
                                self.assertIsNotNone(selected.native_disposition.writer_id)
                                if phase == 'publish':
                                    def change() -> None:
                                        with selected.canonical_change():
                                            pass
                                    await joined_thread(change)
                            for holder in holders:
                                await asyncio.to_thread(holder.join, 3)
                                self.assertFalse(holder.is_alive())
                            self.assertEqual(failures, [])
                            self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        rows = org.db.get_audit_logs_by_action('team_move_native_writer')
                        self.assertEqual([row['payload']['state'] for row in rows
                            if row['payload']['publisher'] == 'liveness-writer'], ['active', 'settled'])
                        self.assertEqual(producer_move.owner_for(org.db).writers, {})
                        self.assertEqual(org.workflow_authority.capture_admission().ready.generation,
                            generation + (phase == 'publish'))
                        self.assertFalse(org.db._conn.in_transaction)
                        self.assertFalse(org.workflow_authority._async_writer_lock.locked())

    async def test_terminal_job_drain_native_intervals_contend_off_loop(self) -> None:
        from runtime.daemon import jobs_runner
        from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task, _HumanFailedRecoveryOperation
        for phase in ('owner', 'backstop', 'owner_cancel', 'human'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    org.db.insert_task(TaskRecord(id='TASK-901', brief='Synthetic terminal task',
                        assigned_agent='worker', team='retiring', status=TaskStatus.COMPLETED))
                    org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                        title='Synthetic stranded job', rationale='Native backstop liveness', script_text='pass',
                        interpreter=JobInterpreter.PYTHON3, status='running', created_at='2026-12-05T00:00:00Z'))
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    held, contender = threading.Event(), threading.Event()
                    failures, holders = [], []
                    acquire = org.db._lock.acquire
                    terminate = jobs_runner.terminate_jobs_for_task
                    loop_thread = threading.current_thread()
                    loop = asyncio.get_running_loop()
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('job drain native interval never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def start_holder() -> None:
                        holder = threading.Thread(target=publish, name='job-drain-db-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() not in holders:
                            contender.set()
                            if phase == 'owner_cancel':
                                loop.call_soon_threadsafe(drain.cancel)
                            if threading.current_thread() is loop_thread:
                                failures.append('job drain acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    async def stop(*args: Any, **kwargs: Any) -> None:
                        await terminate(*args, **kwargs)
                        if phase == 'backstop':
                            start_holder()
                    with patch.object(org.db._lock, 'acquire', side_effect=observed_acquire), \
                            patch.object(jobs_runner, 'terminate_jobs_for_task', side_effect=stop), \
                            patch('runtime.orchestrator.run_step._await_root_worktree_batch', new_callable=AsyncMock) as batch:
                        roots = [object()] if phase == 'owner_cancel' else None
                        human = (_HumanFailedRecoveryOperation('TASK-901', 'worker', 'sess-synthetic', 1,
                            phase='drain_jobs') if phase == 'human' else None)
                        drain = _kill_jobs_for_terminating_task(org.orchestrator, 'TASK-901',
                            current_owner=lambda: True, root_transitions=roots, human_recovery_operation=human)
                        self.assertIsNotNone(drain)
                        if phase in ('owner', 'owner_cancel', 'human'):
                            start_holder()
                        if phase == 'owner_cancel':
                            with self.assertRaises(asyncio.CancelledError):
                                await drain
                        else:
                            await drain
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        if human is not None:
                            self.assertEqual(await asyncio.wait_for(asyncio.wrap_future(human.completion), 3),
                                'not_applicable')
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        if phase == 'owner_cancel':
                            batch.assert_awaited_once_with(org.orchestrator, roots, teardown_incomplete=True)
                        else:
                            batch.assert_not_awaited()
                    job = org.db.get_job('JOB-901')
                    if phase in ('owner_cancel', 'human'):
                        self.assertEqual(job.status.value, 'running')
                        self.assertIsNone(job.finished_at)
                    else:
                        self.assertEqual((job.status.value, job.reason), ('failed', 'task_ended'))
                        self.assertIsNotNone(job.finished_at)
                    self.assertFalse(org.db._conn.in_transaction)

    async def test_dispatcher_native_blocks_contend_off_loop_and_keep_refusals(self) -> None:
        from runtime.workflows.sequential_engine import SequentialRefusal
        for service in ('callback', 'launch', 'advance', 'generic', 'generic_capture', 'record', 'render',
                        'final', 'repository', 'start'):
            with self.subTest(service=service), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    loop = asyncio.get_running_loop()
                    queue = TaskQueue()
                    queue.bind_loop(loop)
                    task = TaskRecord(id='TASK-ordinary', brief='Synthetic non-workflow task',
                        assigned_agent='worker', team='retiring')
                    org.db.insert_task(task)
                    dispatcher = org.workflow_sequential_dispatch
                    held, contender = threading.Event(), threading.Event()
                    failures, holders = [], []
                    acquire = org.db._lock.acquire
                    capture = org.workflow_authority.capture_admission
                    gate, take_gate = org.db_lock, org.db_lock.acquire
                    loop_thread = threading.current_thread()
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('dispatcher native block never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def start_holder() -> None:
                        holder = threading.Thread(target=publish, name='dispatcher-db-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() not in holders:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('dispatcher acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    async def observed_gate() -> bool:
                        result = await take_gate()
                        if service not in ('callback', 'launch', 'generic_capture', 'start'):
                            start_holder()
                        return result
                    def observed_capture() -> Any:
                        if service == 'generic_capture':
                            start_holder()
                        return capture()
                    with patch.object(org.db._lock, 'acquire', side_effect=observed_acquire), \
                            patch.object(org.workflow_authority, 'capture_admission', side_effect=observed_capture), \
                            patch.object(gate, 'acquire', new=observed_gate), \
                            patch.object(org.orchestrator, '_main_loop', new=loop):
                        if service in ('callback', 'launch', 'start'):
                            start_holder()
                        with self.assertRaises(SequentialRefusal) as refusal:
                            if service == 'callback':
                                async with dispatcher.callback_admission(task.id):
                                    self.fail('ordinary task admitted as a sequential callback')
                            elif service == 'launch':
                                await dispatcher._commit_pause_launch(SimpleNamespace(task=task), None)
                            elif service == 'advance':
                                await asyncio.to_thread(dispatcher._advance, 'seq-run-missing',
                                    visit_id='seq-visit-missing', result_id=1,
                                    expected_run={}, expected_visit={'task_id': task.id})
                            elif service.startswith('generic'):
                                await asyncio.to_thread(dispatcher._advance_generic, 'seq-run-missing',
                                    visit_id='seq-visit-missing')
                            elif service == 'final':
                                from runtime.workflows.sequential_coding_final import SequentialCodingFinalSelection
                                await asyncio.to_thread(SequentialCodingFinalSelection(org).select,
                                    task_id=task.id, principal='worker', session_id='sess-synthetic', change=b'{}')
                            elif service == 'repository':
                                from runtime.workflows.sequential_repository_preflight import SequentialRepositoryPreflight
                                from runtime.workflows.sequential_repository_records import RepositoryPreflightRequest
                                request = RepositoryPreflightRequest(repo_key='synthetic', base='main', scope=('file.py',))
                                await asyncio.to_thread(SequentialRepositoryPreflight(org)._selected,
                                    task.id, 'worker', 'sess-synthetic', request)
                            elif service == 'start':
                                from runtime.workflows.sequential_start import _consume
                                from runtime.infrastructure.db.tasks import RetryClaim
                                await _consume(dispatcher, RetryClaim.from_task(task), None, None, None)
                            elif service == 'record':
                                await asyncio.to_thread(dispatcher._record_preparation_free_refusal,
                                    task.id, 'sess-synthetic')
                            else:
                                await asyncio.to_thread(dispatcher._render_node_instruction,
                                    task.id, 'worker', 'sess-synthetic')
                        expected = ('sequential_queue_unavailable' if service in ('launch', 'record', 'render')
                            else 'sequential_coding_final_unavailable' if service == 'final'
                            else 'sequential_start_unavailable' if service == 'start'
                            else 'sequential_carrier_identity_conflict')
                        self.assertEqual(refusal.exception.code, expected)
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    self.assertEqual(org.db.get_task(task.id), task)
                    self.assertFalse(org.db._conn.in_transaction)
                    self.assertFalse(gate.locked())
                    self.assertFalse(org.teams_lock.locked())
                    self.assertFalse(org.workflow_authority._async_writer_lock.locked())

    async def test_sequential_cancel_operations_contend_off_loop_and_keep_refusals(self) -> None:
        from runtime.workflows import sequential_cancel, sequential_mixed_cancel, sequential_cancel_close
        from runtime.workflows.sequential_engine import SequentialRefusal
        for service in ('selected', 'mixed', 'close'):
            for phase in ('capture', 'writer'):
                with self.subTest(service=service, phase=phase), tempfile.TemporaryDirectory() as temp:
                    async with fixture(Path(temp) / 'org') as (org, _):
                        queue = TaskQueue()
                        queue.bind_loop(asyncio.get_running_loop())
                        held, contender = threading.Event(), threading.Event()
                        failures, holders = [], []
                        acquire = org.db._lock.acquire
                        capture = org.workflow_authority.capture_admission
                        gate = org.db_lock
                        take_gate = gate.acquire
                        original = TaskRecord(id='TASK-ordinary', brief='Synthetic ordinary task',
                            assigned_agent='worker', team='retiring')
                        org.db.insert_task(original)
                        loop_thread = threading.current_thread()
                        def publish() -> None:
                            try:
                                with org.db._lock:
                                    held.set()
                                    if not contender.wait(3):
                                        raise AssertionError('cancel operation never contended')
                                    queue.enqueue(org.slug, 'TASK-holder')
                            except BaseException as exc:
                                failures.append(exc)
                            finally:
                                held.clear()
                        def start_holder() -> None:
                            holder = threading.Thread(target=publish, name='cancel-db-holder', daemon=True)
                            holders.append(holder)
                            holder.start()
                            self.assertTrue(held.wait(3))
                        def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                            if held.is_set() and threading.current_thread() not in holders:
                                contender.set()
                                if threading.current_thread() is loop_thread:
                                    failures.append('cancel acquired Database lock on loop')
                            return acquire(*args, **kwargs)
                        def observed_capture() -> Any:
                            if phase == 'capture':
                                start_holder()
                            return capture()
                        async def observed_gate() -> bool:
                            result = await take_gate()
                            if phase == 'writer':
                                start_holder()
                            return result
                        with patch.object(org.workflow_authority, 'capture_admission', side_effect=observed_capture), \
                                patch.object(gate, 'acquire', new=observed_gate), \
                                patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                            if service == 'close':
                                with self.assertRaises(sequential_cancel_close.CancelCloseError) as refusal:
                                    await sequential_cancel_close.operation(org, run_id='seq-run-' + 'a' * 64,
                                        key='liveness-close', command=None, revalidate=lambda: None)
                                self.assertEqual((refusal.exception.status, refusal.exception.code),
                                    (503, 'control_unavailable') if phase == 'writer' else (404, 'run_not_found'))
                            else:
                                operation = (sequential_cancel.cancel_selected if service == 'selected'
                                    else sequential_mixed_cancel.cancel_mixed)
                                with self.assertRaises(SequentialRefusal):
                                    await operation(org, original.id, cascade=True, actor='founder',
                                        rationale='Synthetic missing task', transitions=[])
                            for holder in holders:
                                await asyncio.to_thread(holder.join, 3)
                                self.assertFalse(holder.is_alive())
                            self.assertEqual(failures, [])
                            self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        self.assertFalse(org.db._conn.in_transaction)
                        self.assertFalse(gate.locked())
                        self.assertFalse(org.teams_lock.locked())
                        self.assertFalse(org.workflow_authority._async_writer_lock.locked())
                        self.assertEqual(org.db.get_task(original.id), original)

    async def test_instill_operations_contend_off_loop_and_keep_memory_receipts(self) -> None:
        from scripts.verify_knowledge_instill import confirmation, fixture as knowledge_fixture
        for action in ('submit', 'retry', 'show', 'list', 'eligibility'):
            with self.subTest(action=action), knowledge_fixture() as f:
                original = None
                if action in ('retry', 'show', 'list'):
                    original = await f.owner.submit('recipient', confirmation(f))
                queue = TaskQueue()
                queue.bind_loop(asyncio.get_running_loop())
                held, contender = threading.Event(), threading.Event()
                holders, failures = [], []
                acquire = f.db._lock.acquire
                def publish() -> None:
                    try:
                        with f.db._lock:
                            held.set()
                            if not contender.wait(3):
                                raise AssertionError('Instill operation never contended')
                            queue.enqueue(f.org.slug, 'TASK-holder')
                    except BaseException as exc:
                        failures.append(exc)
                def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                    if held.is_set() and threading.current_thread() not in holders:
                        contender.set()
                    return acquire(*args, **kwargs)
                with patch.object(f.db._lock, 'acquire', side_effect=observed_acquire):
                    holder = threading.Thread(target=publish, name='instill-db-holder', daemon=True)
                    holders.append(holder)
                    holder.start()
                    self.assertTrue(await asyncio.to_thread(held.wait, 3))
                    if action == 'submit':
                        result = await f.owner.submit('recipient', confirmation(f))
                    elif action in ('retry', 'show'):
                        result = await getattr(f.owner, action)(original.operation_id)
                    elif action == 'list':
                        result, = await f.owner.list('recipient')
                    else:
                        result = await f.owner.eligibility('recipient', f.archive['archive_id'])
                    await asyncio.to_thread(holder.join, 3)
                    self.assertFalse(holder.is_alive())
                    self.assertEqual(failures, [])
                    self.assertEqual(queue._queue.get_nowait(), (f.org.slug, 'TASK-holder', None))
                if action == 'eligibility':
                    self.assertTrue(result.recipient_eligible)
                    self.assertEqual(len(f.memory.list_entries()), 0)
                else:
                    self.assertEqual((result.state, result.imported, result.failed, result.pending), ('Succeeded', 2, 0, 0))
                    self.assertEqual(len(f.memory.list_entries()), 2)
                    if original is not None:
                        self.assertEqual(result, original)
                self.assertFalse(f.org.teams_lock.locked())
                self.assertFalse(f.org.db_lock.locked())
                self.assertFalse(f.db._conn.in_transaction)

    async def test_settings_native_read_and_write_preserve_receipt_and_replay(self) -> None:
        from runtime.workflows import sequential_release, sequential_settings
        from runtime.workflows.sequential_views import ProjectionRefusal
        for writing in (False, True):
            with self.subTest(writing=writing), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    compiled, = sequential_release.generic_start_catalog('release/happyranch/draft-review@1')
                    command = sequential_settings.GenericSettingsCommand(format='workflow-sequential-settings-put@2',
                        operation_key='liveness-settings', expected_generation=0,
                        definition=compiled.pin, limits=compiled.definition.limits)
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    held, contender = threading.Event(), threading.Event()
                    holders, failures = [], []
                    acquire = org.db._lock.acquire
                    native = sequential_settings.native_writer
                    gate = org.db_lock
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('settings operation never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                    def start_holder() -> None:
                        holder = threading.Thread(target=publish, name='settings-db-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() not in holders:
                            contender.set()
                        return acquire(*args, **kwargs)
                    @asynccontextmanager
                    async def observed_gate():
                        async with gate:
                            if not writing:
                                start_holder()
                            yield
                    @contextmanager
                    def observed_writer(*args: Any, **kwargs: Any):
                        start_holder()
                        with native(*args, **kwargs) as writer:
                            yield writer
                    with patch.object(org, 'db_lock', new=observed_gate()), \
                            patch.object(sequential_settings, 'native_writer', new=observed_writer), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if writing:
                            receipt = await sequential_settings.settings_operation(org, key=command.operation_key,
                                command=command, kind=command.format, revalidate=lambda: None)
                            self.assertEqual(receipt.command, command)
                            self.assertEqual(receipt.receipt.generation, 1)
                            self.assertEqual(receipt.original.snapshot.admission, 'Disabled')
                        else:
                            with self.assertRaises(ProjectionRefusal) as refusal:
                                await sequential_settings.settings_operation(org, key=command.operation_key,
                                    command=None, kind=command.format, revalidate=lambda: None)
                            self.assertEqual((refusal.exception.status, refusal.exception.code),
                                (404, 'sequential_settings_operation_not_found'))
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    if writing:
                        for replay_command in (command, None):
                            replay = await sequential_settings.settings_operation(org, key=command.operation_key,
                                command=replay_command, kind=command.format, revalidate=lambda: None)
                            self.assertEqual(replay.model_dump_json(), receipt.model_dump_json())
                        self.assertEqual(org.db.execute('SELECT COUNT(*) FROM workflow_seq_settings_operations').fetchone()[0], 1)
                        self.assertEqual(org.db.execute('SELECT generation FROM workflow_seq_settings').fetchall()[0][0], 1)
                    self.assertFalse(org.db._conn.in_transaction)
                    self.assertFalse(gate.locked())

    async def test_job_stop_signaling_contends_off_loop_and_keeps_cause(self) -> None:
        from runtime.daemon import jobs_runner
        from runtime.daemon.routes import jobs
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, client):
                org.db.insert_task(TaskRecord(id='TASK-901', brief='synthetic stop', assigned_agent='worker',
                    team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id='sess-synthetic'))
                org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                    title='synthetic stop', rationale='synthetic',
                    script_text="import time\nprint('stop-ready',flush=True)\ntime.sleep(30)\n",
                    interpreter=JobInterpreter.PYTHON3, created_at='2026-11-30T00:00:00+00:00'))
                ready = asyncio.Event()
                publish_event = org.event_bus.publish
                async def observe(topic: str, event: dict) -> None:
                    if 'stop-ready' in str(event):
                        ready.set()
                    await publish_event(topic, event)
                queue = TaskQueue()
                queue.bind_loop(asyncio.get_running_loop())
                held, contender = threading.Event(), threading.Event()
                holders, failures = [], []
                acquire = org.db._lock.acquire
                native_signal = jobs_runner._signal_registered_job
                def publish() -> None:
                    try:
                        with org.db._lock:
                            held.set()
                            if not contender.wait(3):
                                raise AssertionError('signal validation never contended')
                            queue.enqueue(org.slug, 'TASK-holder')
                    except BaseException as exc:
                        failures.append(exc)
                def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                    if held.is_set() and threading.current_thread() not in holders:
                        contender.set()
                    return acquire(*args, **kwargs)
                def contended_signal(*args: Any, **kwargs: Any) -> bool:
                    if not holders:
                        holder = threading.Thread(target=publish, name='job-stop-db-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    return native_signal(*args, **kwargs)
                with patch.object(jobs_runner, '_ORCH_RESOLVER', None), \
                        patch.object(jobs_runner, '_JOBS_SHUTTING_DOWN', False), \
                        patch.object(org.event_bus, 'publish', side_effect=observe):
                    await jobs._run_job_core(org, job_id='JOB-901', cwd_override=None, timeout_override=None)
                    registration = jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')]
                    try:
                        await asyncio.wait_for(ready.wait(), 5)
                        with patch.object(jobs_runner, '_signal_registered_job', side_effect=contended_signal), \
                                patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                            response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                            self.assertEqual(response.status_code, 200, response.text)
                            await asyncio.wait_for(asyncio.shield(registration.task), 5)
                            for holder in holders:
                                await asyncio.to_thread(holder.join, 3)
                                self.assertFalse(holder.is_alive())
                            self.assertEqual(failures, [])
                            self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        record = org.db.get_job('JOB-901')
                        self.assertEqual((record.status.value, record.reason, record.exit_code),
                            ('failed', 'founder_stop', -signal.SIGTERM))
                        self.assertEqual(len(org.db.get_audit_logs_by_action('job_stopped')), 1)
                    finally:
                        if registration.process is not None and registration.process.returncode is None:
                            os.killpg(registration.process.pid, signal.SIGKILL)
                            await registration.process.wait()
                        if not registration.task.done():
                            registration.task.cancel()
                        await asyncio.gather(registration.task, return_exceptions=True)
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)

    async def test_sequential_readers_keep_native_snapshots_off_loop(self) -> None:
        from runtime.workflows import sequential_start_discovery, sequential_task_transport, sequential_views
        for reader in ('projection', 'projection_v2', 'selected', 'start', 'start_v2'):
            for phase in (('source', 'capture', 'snapshot') if reader.startswith('start') else ('capture', 'snapshot')):
                with self.subTest(reader=reader, phase=phase), tempfile.TemporaryDirectory() as temp:
                    async with fixture(Path(temp) / 'org') as (org, _):
                        if reader.startswith('start'):
                            source = TaskRecord(id='TASK-source', brief='synthetic source', assigned_agent='manager',
                                team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id='sess-source')
                            org.db.insert_task(source)
                            org.sessions.set_active(source.id, source.assigned_agent, source.current_session_id)
                        queue = TaskQueue()
                        queue.bind_loop(asyncio.get_running_loop())
                        held, contender = threading.Event(), threading.Event()
                        failures, holders = [], []
                        acquire = org.db._lock.acquire
                        capture = org.workflow_authority.capture_admission
                        gate = org.db_lock

                        def publish() -> None:
                            try:
                                with org.db._lock:
                                    held.set()
                                    if not contender.wait(3):
                                        raise AssertionError('reader never contended')
                                    queue.enqueue(org.slug, 'TASK-holder')
                            except BaseException as exc:
                                failures.append(exc)

                        def start_holder() -> None:
                            holder = threading.Thread(target=publish, name='projection-db-holder', daemon=True)
                            holders.append(holder)
                            holder.start()
                            self.assertTrue(held.wait(3))

                        def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                            if held.is_set() and threading.current_thread() not in holders:
                                contender.set()
                            return acquire(*args, **kwargs)

                        def observed_capture() -> Any:
                            if phase == 'capture':
                                start_holder()
                            return capture()

                        @asynccontextmanager
                        async def observed_gate():
                            async with gate:
                                if phase == 'snapshot':
                                    start_holder()
                                yield

                        with patch.object(org.workflow_authority, 'capture_admission', side_effect=observed_capture), \
                                patch.object(org, 'db_lock', new=observed_gate()), \
                                patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                            if reader.startswith('start'):
                                if phase == 'source':
                                    start_holder()
                                operation = (sequential_start_discovery.read_start_context_v2 if reader == 'start_v2'
                                    else sequential_views.read_start_context)
                                value = await operation(org, task_id=source.id, principal=source.assigned_agent,
                                    session_id=source.current_session_id, selector=None, revalidate=lambda: None)
                                self.assertEqual(value.format, 'workflow-sequential-start-context@2' if reader == 'start_v2'
                                    else 'workflow-sequential-start-context@1')
                                self.assertTrue(value.definitions)
                                self.assertTrue(all(item.settings is None and item.admission == 'Disabled'
                                    for item in value.definitions))
                                self.assertEqual(org.db.get_task(source.id), source)
                            else:
                                with self.assertRaises(sequential_views.ProjectionRefusal) as refusal:
                                    if reader == 'selected':
                                        await sequential_task_transport.selected_read(org, task_id='TASK-missing',
                                            principal='worker', session_id='sess-synthetic', change=None, revalidate=lambda: None)
                                    else:
                                        operation = (sequential_views.read_projection_v2 if reader == 'projection_v2'
                                            else sequential_views.read_projection)
                                        await operation(org, kind='task', selected='TASK-missing')
                                self.assertEqual((refusal.exception.status, refusal.exception.code), (404, 'task_not_found'))
                            for holder in holders:
                                await asyncio.to_thread(holder.join, 3)
                                self.assertFalse(holder.is_alive())
                            self.assertEqual(failures, [])
                            self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        self.assertFalse(org.db._conn.in_transaction)
                        self.assertFalse(gate.locked())
                        self.assertIsNone(await asyncio.to_thread(org.db.get_task, 'TASK-missing'))

    async def test_cleanup_reservations_contend_off_loop_and_keep_receipts(self) -> None:
        from runtime.daemon import disk_sweeper, workspace_cleanup_scheduler
        from runtime.orchestrator import producer_move
        for disk in (False, True):
            for phase in ('enter', 'exit'):
                with self.subTest(disk=disk, phase=phase), tempfile.TemporaryDirectory() as temp:
                    async with fixture(Path(temp) / 'org') as (org, _):
                        queue = TaskQueue()
                        queue.bind_loop(asyncio.get_running_loop())
                        held, contender = threading.Event(), threading.Event()
                        failures, holders = [], []
                        acquire = org.db._lock.acquire
                        native = producer_move.native_writer

                        def publish() -> None:
                            try:
                                with org.db._lock:
                                    held.set()
                                    if not contender.wait(3):
                                        raise AssertionError('reservation never contended')
                                    queue.enqueue(org.slug, 'TASK-holder')
                            except BaseException as exc:
                                failures.append(exc)

                        def start_holder() -> None:
                            holder = threading.Thread(target=publish, name='cleanup-db-holder', daemon=True)
                            holders.append(holder)
                            holder.start()
                            self.assertTrue(held.wait(3))

                        def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                            if held.is_set() and threading.current_thread() not in holders:
                                contender.set()
                            return acquire(*args, **kwargs)

                        @contextmanager
                        def ordered_writer(*args: Any, **kwargs: Any):
                            if phase == 'enter':
                                start_holder()
                            with native(*args, **kwargs) as disposition:
                                try:
                                    yield disposition
                                finally:
                                    if phase == 'exit':
                                        start_holder()

                        worker = AsyncMock(return_value=dict(outcome='incomplete', orgs=[]))
                        with patch.object(producer_move, 'native_writer', new=ordered_writer), \
                                patch.object(workspace_cleanup_scheduler, 'native_writer', new=ordered_writer, create=True), \
                                patch.object(org.db._lock, 'acquire', side_effect=observed_acquire), \
                                patch.object(disk_sweeper, '_scheduled_admission', return_value={'state': 'allowed'}), \
                                patch.object(disk_sweeper, 'run_worker', new=worker):
                            if disk:
                                state = SimpleNamespace(orgs_snapshot=lambda: {org.slug: org})
                                report = await disk_sweeper._run_deletion_worker(
                                    state, Path(temp) / 'sweep.json', 'synthetic-date')
                                self.assertEqual(report['outcome'], 'incomplete')
                                worker.assert_awaited_once()
                                self.assertEqual(list(worker.call_args.kwargs['native_writers']), [str(org.root)])
                            else:
                                result = await workspace_cleanup_scheduler.trigger_cleanup(
                                    org, agent='synthetic-unassigned', enqueue=lambda *args: self.fail('unexpected enqueue'))
                                self.assertIsNone(result)
                            for holder in holders:
                                await asyncio.to_thread(holder.join, 3)
                                self.assertFalse(holder.is_alive())
                            self.assertEqual(failures, [])
                            self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                        publisher = 'disk_sweep' if disk else 'workspace_cleanup'
                        rows = org.db.get_audit_logs_by_action('team_move_native_writer')
                        self.assertEqual([row['payload']['state'] for row in rows
                            if row['payload']['publisher'] == publisher], ['active', 'unknown' if disk else 'settled'])
                        self.assertEqual(producer_move.owner_for(org.db).writers, {})

    async def test_job_registration_preserves_loop_heartbeat(self) -> None:
        # The admitted branch must also leave raw launch/callback installation
        # on its loop while its durable registration waits for the real DB.
        from runtime.daemon import jobs_runner
        from runtime.daemon.routes import jobs
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, _):
                org.db.insert_task(TaskRecord(id='TASK-901', brief='synthetic', assigned_agent='worker',
                    team='retiring', status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED,
                    current_session_id='sess-synthetic'))
                org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                    title='synthetic', rationale='synthetic', script_text='exit 0',
                    interpreter=JobInterpreter.BASH, created_at='2026-11-30T00:00:00+00:00'))
                original = jobs_runner._validate_registration
                loop = asyncio.get_running_loop()
                heartbeats = []
                def validate(registration: Any, **kwargs: Any) -> Any:
                    if registration.process is None:
                        with held_lock(org.db, seconds=.8) as release:
                            started = time.monotonic()
                            loop.call_soon_threadsafe(loop.call_later, .02,
                                lambda: heartbeats.append(time.monotonic() - started))
                            try:
                                return original(registration, **kwargs)
                            finally:
                                release.set()
                    return original(registration, **kwargs)
                with patch.object(jobs_runner, '_validate_registration', side_effect=validate):
                    result = await jobs._run_job_core(org, job_id='JOB-901', cwd_override=None, timeout_override=None)
                    self.assertEqual(result['status'], 'running', result)
                    registration = jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')]
                    await asyncio.wait_for(asyncio.shield(registration.task), 8)
                    await asyncio.sleep(.03)  # Observe even a timer starved until after registration.
                self.assertEqual(result['status'], 'running')
                self.assertEqual(org.db.get_job('JOB-901').exit_code, 0)
                self.assertTrue(heartbeats)
                self.assertLess(max(heartbeats), .3, 'job registration blocked the loop heartbeat')

    async def test_pending_job_admission_preserves_loop_heartbeat(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, _):
                root_id, job_id = 'TASK-901', 'JOB-901'
                org.db.insert_task(TaskRecord(id=root_id, brief='synthetic', assigned_agent='worker',
                    team='retiring', status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.BLOCKED_ON_JOB,
                    blocked_on_job_ids='["JOB-901"]', current_session_id='sess-synthetic'))
                org.db.insert_job(JobRecord(id=job_id, task_id=root_id, agent_name='worker',
                    title='synthetic', rationale='synthetic', script_text='exit 0',
                    interpreter=JobInterpreter.BASH, created_at='2026-11-30T00:00:00+00:00'))
                store = org.db._task_pause_store
                from runtime.orchestrator.task_pause import fingerprint
                with store.writer(root_id):
                    control = store.ensure_uncommitted(root_id)
                    control['journal']['entries'].append(dict(id=f'job:{job_id}', org=org.slug,
                        root_task_id=root_id, task_id=root_id, agent='worker', session_id='sess-synthetic',
                        owner='job', owner_identity={'job_id': job_id},
                        fingerprint=fingerprint(org.db.get_task(root_id)), generation=0, phase='pending_job',
                        retry={}, context={}, started_at=None, captured_generation=None))
                    store.save_journal_uncommitted(control)
                # Hold at the actual job admission boundary, after native root
                # discovery. Delegate every read; no admission/provenance is mocked.
                from runtime.daemon.routes import jobs
                original = jobs._run_job_core
                loop = asyncio.get_running_loop()
                heartbeats = []
                async def contended_admission(*args: Any, **kwargs: Any) -> dict:
                    with held_lock(org.db, seconds=.8) as release:
                        started = time.monotonic()
                        loop.call_later(.02, lambda: heartbeats.append(time.monotonic() - started))
                        try:
                            return await original(*args, **kwargs)
                        finally:
                            release.set()
                with patch.object(jobs, '_run_job_core', side_effect=contended_admission):
                    await discover_root_pause_work(org, org.orchestrator._queue, root_id, 0)
                self.assertTrue(heartbeats, 'actual pending-job admission branch was not reached')
                self.assertLess(max(heartbeats), .3, 'pending job admission blocked the loop heartbeat')
                self.assertEqual(org.db.get_job(job_id).status.value, 'pending')
                with org.db.coherent_read_view():
                    self.assertEqual(store.row_uncommitted(root_id)['journal']['entries'][0]['phase'], 'pending_job')

    async def test_native_sweep_blocks_close_and_joins_shutdown(self) -> None:
        # Distinct entrypoints share the same original-attachment contract.
        for stage in ('sequential', 'pause', 'zombie'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    entered, release = threading.Event(), threading.Event()
                    from runtime.workflows import sequential_settlement as settlement
                    from runtime.orchestrator import task_pause
                    from runtime.daemon import zombie_reaper
                    target, symbol = ((settlement, '_page') if stage == 'sequential' else
                        (task_pause, '_pause_discovery_page') if stage == 'pause' else
                        (zombie_reaper, '_sweep_org_zombies'))
                    native = getattr(target, symbol)
                    errors = []
                    def blocked(*args: Any, **kwargs: Any) -> Any:
                        entered.set()
                        release.wait(3)
                        try:
                            return native(*args, **kwargs)
                        except BaseException as exc:
                            errors.append(exc)
                            raise
                    state = SimpleNamespace(queue=org.orchestrator._queue,
                        orgs_snapshot=lambda: {org.slug: org})
                    operation = (lambda: sweep_sequential(org, state.queue, publish=False)) if stage == 'sequential' else (
                        (lambda: discover_pause_work(org, state.queue)) if stage == 'pause' else
                        (lambda: zombie_reaper_loop(state, interval_seconds=0)))
                    with patch.object(target, symbol, side_effect=blocked):
                        work = asyncio.create_task(operation())
                        drain = None
                        try:
                            async with asyncio.timeout(2):
                                while not entered.is_set():
                                    await asyncio.sleep(.005)
                            with self.assertRaisesRegex(RuntimeError, 'in_flight'):
                                org._assert_runners_idle()
                            with self.assertRaisesRegex(RuntimeError, 'in_flight'):
                                org.close()
                            self.assertIn(work, org._runner_tasks)
                            # Existing app shutdown fences starts, cancels registered
                            # callers, then gathers them before close_all.
                            org._runner_admission_closed = True
                            for runner in tuple(org._runner_tasks):
                                runner.cancel()
                            drain = asyncio.gather(*org._runner_tasks, return_exceptions=True)
                            await asyncio.sleep(.02)
                            self.assertFalse(drain.done(), 'shutdown abandoned the native DB user')
                        finally:
                            release.set()
                            work.cancel()
                            await asyncio.gather(work, return_exceptions=True)
                            if drain is not None:
                                await drain
                        self.assertEqual(errors, [], 'native work resumed on a closed DB')
                        self.assertEqual(org._runner_tasks, set())
                        org._assert_runners_idle()

    async def test_cancellation_survives_native_failure(self) -> None:
        with private_org() as (org, queue):
            entered, release = threading.Event(), threading.Event()
            def failed_page(*args: Any) -> None:
                entered.set()
                release.wait(2)
                raise sqlite3.OperationalError('synthetic native read failure')
            with patch('runtime.workflows.sequential_settlement._page', side_effect=failed_page), \
                    patch('runtime.workflows.sequential_settlement.observe_stalls') as later:
                work = asyncio.create_task(sweep_sequential(org, queue, publish=False))
                try:
                    async with asyncio.timeout(1):
                        while not entered.is_set():
                            await asyncio.sleep(.005)
                    work.cancel()
                    await asyncio.sleep(.02)
                    self.assertFalse(work.done())
                finally:
                    release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await work
                later.assert_not_called()

    async def responsive(self, org: Any, operation: Callable[[], Awaitable[Any]]) -> None:
        with held_lock(org.db) as release:
            work = asyncio.create_task(operation())
            start = time.monotonic()
            try:
                await asyncio.sleep(.05)
                elapsed = time.monotonic() - start
                self.assertLess(elapsed, .3, 'DB contention blocked the event loop heartbeat')
                self.assertFalse(work.done(), 'sweep did not wait for the held DB lock')
            finally:
                release.set()
                await work

    async def test_sequential_stages_preserve_loop_heartbeat(self) -> None:
        # Each independent failure domain must leave the loop responsive.
        for stage in ('settlement', 'publication', 'observation'):
            with self.subTest(stage=stage), private_org() as (org, queue), ExitStack() as patches:
                if stage != 'settlement':
                    patches.enter_context(patch('runtime.workflows.sequential_settlement.settle_closed_visits', new=AsyncMock()))
                await self.responsive(org, lambda: sweep_sequential(org, queue, publish=stage != 'observation'))

    async def test_pause_discovery_preserves_loop_heartbeat(self) -> None:
        with private_org() as (org, queue):
            await self.responsive(org, lambda: discover_pause_work(org, queue))

    async def test_pause_root_preserves_loop_heartbeat(self) -> None:
        with private_org() as (org, queue):
            org.db.insert_task(TaskRecord(id='TASK-1', brief='synthetic', status=TaskStatus.IN_PROGRESS))
            with org.db._task_pause_store.writer('TASK-1'):
                org.db._task_pause_store.ensure_uncommitted('TASK-1')
            await self.responsive(org, lambda: discover_root_pause_work(org, queue, 'TASK-1', 0))

    async def test_zombie_scan_preserves_loop_heartbeat(self) -> None:
        with private_org() as (org, queue):
            class EndTick(BaseException):
                pass
            ticks = 0
            class Metrics:
                def record_loop_tick(self, *args: Any) -> None:
                    nonlocal ticks
                    ticks += 1
                    raise EndTick
            state = SimpleNamespace(queue=queue, orgs_snapshot=lambda: {org.slug: org}, metrics_registry=Metrics())
            async def tick() -> None:
                try:
                    await zombie_reaper_loop(state, interval_seconds=0)
                except EndTick:
                    pass
            with patch('runtime.workflows.sequential_settlement.sweep_sequential', new=AsyncMock()), \
                    patch('runtime.orchestrator.task_pause.discover_pause_work', new=AsyncMock()), \
                    patch('runtime.daemon.zombie_reaper.HEARTBEAT_INTERVAL_SECONDS', 0):
                await self.responsive(org, tick)
            self.assertEqual(ticks, 1)

    async def test_native_publication_wakes_loop_consumer(self) -> None:
        queue = TaskQueue()
        loop = asyncio.get_running_loop()
        queue.bind_loop(loop)
        threads = []
        original_put = queue._queue.put_nowait
        loop_thread = threading.current_thread()
        def observe_put(item: tuple) -> None:
            self.assertIs(threading.current_thread(), loop_thread, 'raw queue insertion escaped its loop')
            threads.append(threading.current_thread())
            original_put(item)
        consumer = asyncio.create_task(queue._queue.get())
        await asyncio.sleep(0)
        with patch.object(queue._queue, 'put_nowait', side_effect=observe_put):
            published = await joined_thread(queue.enqueue_if_absent, 'synthetic', 'TASK-1', metadata={'synthetic': True})
        self.assertTrue(published or consumer.done())
        self.assertEqual(await asyncio.wait_for(consumer, .3), ('synthetic', 'TASK-1', {'synthetic': True}))
        self.assertEqual(threads, [threading.current_thread()])

    async def test_uncertain_loop_submission_keeps_queue_reservation(self) -> None:
        queue = TaskQueue()
        loop = asyncio.get_running_loop()
        queue.bind_loop(loop)
        callbacks = []
        def uncertain_submit(callback: Callable) -> None:
            callbacks.append(callback)
            raise RuntimeError('synthetic uncertain submission')
        transport = SimpleNamespace(call_soon_threadsafe=uncertain_submit)
        with patch.object(queue, '_publication_loop', transport):
            with self.assertRaisesRegex(RuntimeError, 'synthetic uncertain submission'):
                await joined_thread(queue.enqueue_if_absent, 'synthetic', 'TASK-1')
        self.assertIn(('synthetic', 'TASK-1'), queue._admission_reservations)
        self.assertTrue(queue._queue.empty())
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()  # An actual late insertion never authorizes a new retry.
        self.assertIn(('synthetic', 'TASK-1'), queue._admission_reservations)
        self.assertEqual(queue._queue.get_nowait(), ('synthetic', 'TASK-1', None))

    async def test_cancellation_retains_gate_until_worker_retires(self) -> None:
        entered, release = threading.Event(), threading.Event()
        gate = asyncio.Lock()
        def native() -> None:
            entered.set()
            release.wait(2)
        async def owner() -> None:
            async with gate:
                await joined_thread(native)
        task = asyncio.create_task(owner())
        try:
            while not entered.is_set():
                await asyncio.sleep(.005)
            task.cancel()
            await asyncio.sleep(.02)
            self.assertTrue(gate.locked(), 'cancel abandoned the still-running writer')
            self.assertFalse(task.done())
        finally:
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(gate.locked())


class PublicationDeadlockTests(unittest.IsolatedAsyncioTestCase):
    async def test_sequential_bridge_progresses_with_one_default_worker(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import ContextVar
        from runtime.workflows.sequential_engine import SequentialRefusal
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        marker = ContextVar('synthetic-worker-identity', default=None)
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, _):
                org.orchestrator._main_loop = loop
                source = TaskRecord(id='TASK-one-worker', brief='Synthetic non-workflow task',
                    assigned_agent='worker', team='retiring')
                org.db.insert_task(source)
                async def on_loop() -> tuple[int, str]:
                    async with org.db_lock:
                        return await joined_thread(lambda: (threading.get_ident(), marker.get()))
                def worker() -> tuple[int, int, str]:
                    token = marker.set('original-worker-context')
                    try:
                        nested, value = org.workflow_sequential_dispatch._on_loop(on_loop())
                        return threading.get_ident(), nested, value
                    finally:
                        marker.reset(token)
                original, nested, value = await asyncio.to_thread(worker)
                self.assertEqual(nested, original)
                self.assertEqual(value, 'original-worker-context')
                with self.assertRaises(SequentialRefusal) as refusal:
                    await asyncio.to_thread(org.workflow_sequential_dispatch._advance_generic,
                        'seq-run-missing', visit_id='seq-visit-missing')
                self.assertEqual(refusal.exception.code, 'sequential_carrier_identity_conflict')
                self.assertEqual(org.db.get_task(source.id), source)
                self.assertFalse(org.db._conn.in_transaction)
                self.assertFalse(org.db_lock.locked())
                retired = threading.Event()
                async def canceled_on_loop() -> None:
                    async with org.db_lock:
                        owner = asyncio.current_task()
                        def persist() -> None:
                            loop.call_soon_threadsafe(owner.cancel)
                            org.db.update_task(source.id, note='native-retired')
                            retired.set()
                        try:
                            await joined_thread(persist)
                        finally:
                            self.assertTrue(retired.is_set(), 'coroutine gate released before native retirement')
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.to_thread(org.workflow_sequential_dispatch._on_loop, canceled_on_loop())
                self.assertEqual(org.db.get_task(source.id).note, 'native-retired')
                self.assertFalse(org.db_lock.locked())
                self.assertIsNone(marker.get())

    async def test_completion_and_continuation_native_intervals_contend_off_loop(self) -> None:
        from runtime.workflows import recovery
        from runtime.orchestrator.workflow_continuation import _control_capture, _start_capture
        for phase in ('completion', 'replaced', 'prepare', 'postcommit'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    task = TaskRecord(id='TASK-2033', brief='synthetic callback', assigned_agent='worker',
                        team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id='sess-callback')
                    org.db.insert_task(task)
                    org.sessions.set_active(task.id, 'worker', 'sess-callback', org_slug=org.slug)
                    held, contender = threading.Event(), threading.Event()
                    failures, holders = [], []
                    acquire = org.db._lock.acquire
                    loop_thread = threading.current_thread()
                    loop = asyncio.get_running_loop()
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('callback native interval never contended')
                                if phase == 'replaced':
                                    loop.call_soon_threadsafe(org.sessions.set_active,
                                        task.id, 'worker', 'sess-replacement')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def start_holder() -> None:
                        holder = threading.Thread(target=publish, name='callback-db-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() not in holders:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('callback acquired Database lock on loop')
                        return acquire(*args, **kwargs)
                    native = recovery.classify_task
                    calls = 0
                    def classify(*args: Any, **kwargs: Any) -> Any:
                        nonlocal calls
                        calls += 1
                        if calls == 2:
                            start_holder()
                        return native(*args, **kwargs)
                    prior = org.db.get_latest_task_result
                    def read_prior(*args: Any, **kwargs: Any) -> Any:
                        start_holder()
                        return prior(*args, **kwargs)
                    with patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if phase in ('completion', 'replaced'):
                            with patch.object(recovery, 'classify_task', side_effect=classify):
                                response = await client.post('/api/v1/orgs/alpha/tasks/TASK-2033/completion',
                                    json=dict(agent='worker', session_id='sess-callback', status='completed',
                                        output_summary='Synthetic native callback', confidence=85))
                            result = org.db.get_latest_task_result(task.id, 'worker', 'sess-callback')
                            if phase == 'replaced':
                                self.assertEqual(response.status_code, 409, response.text)
                                self.assertEqual(response.json()['detail']['code'], 'session_mismatch')
                                self.assertIsNone(result)
                                self.assertEqual(org.sessions.get_active(task.id, 'worker'), 'sess-replacement')
                            else:
                                self.assertEqual(response.status_code, 200, response.text)
                                self.assertEqual(result['output_summary'], 'Synthetic native callback')
                                self.assertIsNone(org.sessions.get_active(task.id, 'worker'))
                        else:
                            with patch.object(org.db, 'get_latest_task_result',
                                    side_effect=read_prior if phase == 'prepare' else prior):
                                async with org.orchestrator._workflow_continuation.callback_admission(task.id, None):
                                    self.assertIsNotNone(_control_capture.get())
                                    if phase == 'postcommit':
                                        start_holder()
                            self.assertIsNone(_control_capture.get())
                            self.assertIsNone(_start_capture.get())
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    self.assertFalse(org.db._conn.in_transaction)
                    self.assertFalse(org.db_lock.locked())

    """Private holders use events, never elapsed sleeps, to order contention."""

    async def test_origin_mutations_contend_off_loop_and_preserve_results(self) -> None:
        from runtime.daemon.routes import tasks
        from runtime.models import ThreadRecord, ThreadMessageKind, ThreadInvocationPurpose
        for action in ('continue', 'supersede', 'revisit', 'thread'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    state = client._transport.app.state.daemon
                    state.queue.bind_loop(asyncio.get_running_loop())
                    task = TaskRecord(id='TASK-2033', brief='synthetic origin', team='retiring',
                        assigned_agent='worker', status=TaskStatus.COMPLETED if action == 'revisit'
                        else TaskStatus.ESCALATED,
                        dispatched_from_thread_id='THR-origin' if action == 'thread' else None)
                    if action == 'thread':
                        org.db.insert_thread(ThreadRecord(id='THR-origin', subject='Synthetic origin'))
                        org.db.add_thread_participant('THR-origin', 'manager', added_by='founder')
                        seq = org.db.append_thread_message(thread_id='THR-origin', speaker='founder',
                            kind=ThreadMessageKind.MESSAGE, body_markdown='Synthetic resolve')
                        token = org.db.mint_thread_invocation(thread_id='THR-origin', agent_name='manager',
                            triggering_seq=seq, purpose=ThreadInvocationPurpose.REPLY).invocation_token
                    org.db.insert_task(task)
                    held, contender = threading.Event(), threading.Event()
                    failures = []
                    native = tasks.assert_origin_unheld
                    acquire = org.db._lock.acquire
                    loop_thread = threading.current_thread()
                    holder = None
                    armed = False
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() is not holder:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('origin check acquired Database._lock on the loop')
                        return acquire(*args, **kwargs)
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('origin check never contended')
                                state.queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def ordered_check(*args: Any, **kwargs: Any) -> None:
                        nonlocal holder, armed
                        if not armed:
                            armed = True
                            holder = threading.Thread(target=publish, name='origin-db-holder', daemon=True)
                            holder.start()
                            if not held.wait(3):
                                raise AssertionError('holder did not enter its Database lock')
                        native(*args, **kwargs)
                    with patch.object(tasks, 'assert_origin_unheld', side_effect=ordered_check), \
                            patch('runtime.orchestrator.task_pause.assert_origin_unheld', side_effect=ordered_check), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if action == 'thread':
                            response = await client.post('/api/v1/orgs/alpha/threads/THR-origin/dispatch', json={
                                'thread_id': 'THR-origin', 'invocation_token': token, 'dispatcher': 'manager',
                                'brief': 'synthetic successor', 'target_agent': 'manager', 'team': 'retiring',
                                'resolves': task.id})
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertEqual(response.json()['superseded_task_id'], task.id)
                        elif action == 'revisit':
                            result = await tasks.revisit_from_notification(org, state,
                                task_id=task.id, founder_note='synthetic revisit', actor='founder')
                            new_id = result.new_root_id
                        else:
                            result = await tasks.resolve_escalation_in_process(org, state,
                                task_id=task.id, decision=action, rationale='synthetic resolution',
                                brief='synthetic successor' if action == 'supersede' else '')
                            self.assertEqual(result, 'pending' if action == 'continue' else 'superseded')
                        if holder is not None:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                    row = org.db.get_task(task.id)
                    self.assertEqual(row.status, TaskStatus.PENDING if action == 'continue' else
                        TaskStatus.COMPLETED if action == 'revisit' else TaskStatus.SUPERSEDED)
                    if action == 'revisit':
                        successor = org.db.get_task(new_id)
                        self.assertEqual(successor.revisit_of_task_id, task.id)
                        self.assertEqual(successor.status, TaskStatus.PENDING)
                    queued = []
                    while not state.queue._queue.empty():
                        queued.append(state.queue._queue.get_nowait()[1])
                    self.assertIn('TASK-holder', queued)
                    self.assertEqual(len(queued), 2)

    async def test_dispatcher_admission_contends_and_joins_before_launch(self) -> None:
        from runtime.daemon.dispatcher import Dispatcher
        for abandon in (False, True):
            with self.subTest(abandon=abandon), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    state = client._transport.app.state.daemon
                    queue = state.queue
                    loop = asyncio.get_running_loop()
                    queue.bind_loop(loop)
                    org.db.insert_task(TaskRecord(id='TASK-2033', brief='synthetic admission',
                        assigned_agent='worker', team='retiring'))
                    dispatcher = Dispatcher(state)
                    native = dispatcher.task_admission_allowed
                    acquire = org.db._lock.acquire
                    held, contender = threading.Event(), threading.Event()
                    failures, runs = [], []
                    holder = None
                    consumer = None
                    loop_thread = threading.current_thread()
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() is not holder:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('dispatcher admission blocked its loop on Database._lock')
                        return acquire(*args, **kwargs)
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('dispatcher admission did not contend')
                                if abandon:
                                    loop.call_soon_threadsafe(consumer.cancel)
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def ordered_admission(*args: Any, **kwargs: Any) -> bool:
                        nonlocal holder
                        holder = threading.Thread(target=publish, name='admission-db-holder', daemon=True)
                        holder.start()
                        if not held.wait(3):
                            raise AssertionError('holder did not acquire Database lock')
                        return native(*args, **kwargs)
                    with patch.object(dispatcher, 'task_admission_allowed', side_effect=ordered_admission), \
                            patch.object(dispatcher, 'run_step', side_effect=lambda *a, **k: runs.append(a[1])), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        queue.enqueue(org.slug, 'TASK-2033')
                        item = await queue._queue.get()
                        consumer = asyncio.create_task(queue._consume(dispatcher, item))
                        if abandon:
                            with self.assertRaises(asyncio.CancelledError):
                                await consumer
                        else:
                            await consumer
                        await queue.stop()
                        if holder is not None:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(runs, [] if abandon else ['TASK-2033'])
                        queue.assert_native_idle()
                        org._assert_runners_idle()
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))

    async def test_policy_controls_contend_off_loop_and_replay_exactly(self) -> None:
        from runtime.orchestrator import producer_move
        from runtime.workflows import authority
        for paired in (True, False):
            with self.subTest(paired=paired), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    state = client._transport.app.state.daemon
                    state.queue.bind_loop(asyncio.get_running_loop())
                    selector = org.db.ensure_authority_selector('retiring')
                    data = dict(policy_id='synthetic-liveness', title='Synthetic policy',
                        create_request_id='liveness-create', activation_request_id='liveness-activate',
                        based_on_selector_id=selector.selector_id, expected_selector_id=selector.selector_id,
                        action='bootstrap', what_to_escalate='Synthetic uncertainty',
                        what_not_to_escalate='Ordinary synthetic work',
                        acknowledge_shared_credential_attribution=True)
                    prefix = '/api/v1/orgs/alpha/agents/manager/team-escalation-policy/v2'
                    path = prefix + '/releases'
                    if not paired:
                        created = await client.post(path, json=data)
                        self.assertEqual(created.status_code, 201, created.text)
                        result = created.json()
                        replacement = {**data, 'create_request_id': 'liveness-create-2',
                            'activation_request_id': 'liveness-activate-2', 'title': 'Synthetic policy revision',
                            'based_on_selector_id': result['selector_id'],
                            'expected_selector_id': result['selector_id'], 'action': 'activate'}
                        selected = await client.post(path, json=replacement)
                        self.assertEqual(selected.status_code, 201, selected.text)
                        data = dict(release_id=result['receipt']['release_id'], request_id='liveness-select',
                            expected_selector_id=selected.json()['selector_id'], action='reactivate_rollback',
                            acknowledge_shared_credential_attribution=True)
                        path = prefix + '/activations'
                    held, contender = threading.Event(), threading.Event()
                    failures = []
                    native = producer_move.native_writer
                    acquire = org.db._lock.acquire
                    loop_thread = threading.current_thread()
                    holder = None
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() is not holder:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('policy native reservation waited for Database._lock on loop')
                        return acquire(*args, **kwargs)
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('policy reservation never contended')
                                state.queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    @contextmanager
                    def ordered_writer(*args: Any, **kwargs: Any):
                        nonlocal holder
                        holder = threading.Thread(target=publish, name='policy-db-holder', daemon=True)
                        holder.start()
                        if not held.wait(3):
                            raise AssertionError('holder did not acquire Database lock')
                        with native(*args, **kwargs) as disposition:
                            yield disposition
                    with patch.object(authority, 'native_writer', new=ordered_writer), \
                            patch.object(producer_move, 'native_writer', new=ordered_writer), \
                            patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        response = await client.post(path, json=data)
                        self.assertEqual(response.status_code, 201 if paired else 200, response.text)
                        if holder is not None:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                    self.assertEqual(state.queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    receipt = response.json()
                    self.assertEqual(org.db.get_authority_selector('retiring').selector_id, receipt['selector_id'])
                    replay = await client.post(path, json=data)
                    self.assertEqual(replay.status_code, response.status_code, replay.text)
                    self.assertEqual(replay.json(), receipt)

    async def test_canceled_policy_reservation_joins_and_keeps_unknown_receipt(self) -> None:
        from runtime.orchestrator import producer_move
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, client):
                selector = org.db.ensure_authority_selector('retiring')
                data = dict(policy_id='synthetic-canceled', title='Synthetic cancellation',
                    create_request_id='canceled-create', activation_request_id='canceled-activate',
                    based_on_selector_id=selector.selector_id, expected_selector_id=selector.selector_id,
                    action='bootstrap', what_to_escalate='Synthetic uncertainty',
                    what_not_to_escalate='Ordinary synthetic work',
                    acknowledge_shared_credential_attribution=True)
                entered, release = threading.Event(), threading.Event()
                native = producer_move.native_writer
                acquire = org.db._lock.acquire
                loop_thread = threading.current_thread()
                loop_waits = []
                before = org.db.execute('SELECT COUNT(*) FROM authority_policy_v2_control_audit').fetchone()[0]
                def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                    if entered.is_set() and threading.current_thread() is loop_thread:
                        loop_waits.append('canceled reservation cleanup acquired Database lock on loop')
                    return acquire(*args, **kwargs)
                @contextmanager
                def paused_writer(*args: Any, **kwargs: Any):
                    with native(*args, **kwargs) as disposition:
                        entered.set()
                        if not release.wait(3):
                            raise AssertionError('test did not release native reservation')
                        yield disposition
                with patch.object(producer_move, 'native_writer', new=paused_writer), \
                        patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                    work = asyncio.create_task(client.post(
                        '/api/v1/orgs/alpha/agents/manager/team-escalation-policy/v2/releases', json=data))
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                        work.cancel()
                        await asyncio.sleep(0)  # Deliver cancellation; event orders the native return.
                        self.assertFalse(work.done(), 'cancellation abandoned its native reservation')
                    finally:
                        release.set()
                        with self.assertRaises(asyncio.CancelledError):
                            await work
                    self.assertEqual(loop_waits, [])
                self.assertEqual(producer_move.owner_for(org.db).writers, {})
                self.assertEqual(org.db.get_authority_selector('retiring').selector_id, selector.selector_id)
                self.assertEqual(org.db.execute('SELECT COUNT(*) FROM authority_policy_v2_control_audit').fetchone()[0], before)
                rows = org.db.get_audit_logs_by_action('team_move_native_writer')
                states = [row['payload']['state'] for row in rows if
                    row['payload']['publisher'] == 'create_and_activate_team_escalation_policy_v2']
                self.assertEqual(states, ['active', 'unknown'])

    async def test_health_reads_native_counts_off_loop_and_preserves_idle(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, client):
                state = client._transport.app.state.daemon
                state.queue.bind_loop(asyncio.get_running_loop())
                host = dict(wired=True, backend=dict(healthy=True),
                    admission=dict(active=0, queue_depth=0, shutdown=False),
                    residue=dict(admission_blocked=False, survivors_count=0))
                with patch('runtime.daemon.routes.health.compose_host_sessions_block', return_value=host):
                    idle = await client.get('/api/v1/health')
                    self.assertEqual(idle.status_code, 200)
                    self.assertFalse(idle.json()['update_busy']['busy'], idle.text)
                    held, contender = threading.Event(), threading.Event()
                    failures = []
                    original_acquire = org.db._lock.acquire
                    loop_thread = threading.current_thread()
                    holder = None
                    def acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() is not holder:
                            contender.set()
                            if threading.current_thread() is loop_thread:
                                failures.append('health waited for Database._lock on its loop')
                        return original_acquire(*args, **kwargs)
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('health never reached the native read')
                                state.queue.enqueue(org.slug, 'TASK-2033')
                        except BaseException as exc:
                            failures.append(exc)
                    with patch.object(org.db._lock, 'acquire', side_effect=acquire):
                        holder = threading.Thread(target=publish, name='health-db-holder', daemon=True)
                        holder.start()
                        self.assertTrue(await asyncio.to_thread(held.wait, 3))
                        response = await client.get('/api/v1/health')
                        await asyncio.to_thread(holder.join, 3)
                        self.assertFalse(holder.is_alive())
                        self.assertFalse(failures, failures)
                        self.assertEqual(response.status_code, 200)
                        self.assertTrue(response.json()['update_busy']['busy'], response.text)
                        self.assertEqual(state.queue._queue.get_nowait(), (org.slug, 'TASK-2033', None))
                    idle = await client.get('/api/v1/health')
                    self.assertFalse(idle.json()['update_busy']['busy'], idle.text)

    async def test_sequential_bridge_refuses_held_writer_without_late_effect(self) -> None:
        from runtime.workflows.sequential_dispatch import SequentialDispatcher
        from runtime.workflows.sequential_engine import SequentialRefusal
        with private_org() as (org, _):
            loop = asyncio.get_running_loop()
            org.orchestrator._main_loop = loop
            dispatcher = SequentialDispatcher(org)
            org.db.insert_task(TaskRecord(id='TASK-2033', brief='synthetic'))
            applied = threading.Event()

            async def mutation() -> None:
                with org.db._lock:
                    org.db.update_task('TASK-2033', note='late loop effect')
                    applied.set()

            def held_writer() -> tuple[str, bool, str | None]:
                with org.db._lock:
                    org.db._conn.execute('BEGIN IMMEDIATE')
                    try:
                        try:
                            dispatcher._on_loop(mutation())
                        except SequentialRefusal as exc:
                            return exc.code, org.db._conn.in_transaction, org.db.get_task('TASK-2033').note
                        raise AssertionError('held writer unexpectedly waited for loop mutation')
                    finally:
                        org.db._conn.rollback()

            self.assertEqual(await joined_thread(held_writer), ('sequential_host_unavailable', True, None))
            # A refusal cannot leave a scheduled mutation behind after release.
            await asyncio.sleep(0)
            self.assertFalse(applied.is_set())
            self.assertIsNone(org.db.get_task('TASK-2033').note)

    async def test_attribute_reader_contends_while_db_holder_publishes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            async with fixture(Path(temp) / 'org') as (org, client):
                queue = TaskQueue()
                queue.bind_loop(asyncio.get_running_loop())
                held, contender, returned = threading.Event(), threading.Event(), threading.Event()
                failures = []
                original_acquire = org.db._lock.acquire
                holder = None

                def acquire(*args: Any, **kwargs: Any) -> bool:
                    if held.is_set() and threading.current_thread() is not holder:
                        contender.set()
                    return original_acquire(*args, **kwargs)

                def publish() -> None:
                    try:
                        with org.db._lock:
                            held.set()
                            if not contender.wait(3):
                                raise AssertionError('attribute reader never contended')
                            queue.enqueue(org.slug, 'TASK-2033')
                    except BaseException as exc:
                        failures.append(exc)
                    finally:
                        returned.set()

                with patch.object(org.db._lock, 'acquire', side_effect=acquire):
                    holder = threading.Thread(target=publish, name='attribute-db-holder', daemon=True)
                    holder.start()
                    self.assertTrue(await asyncio.to_thread(held.wait, 3))
                    response = await client.get('/api/v1/orgs/alpha/task-attributes/definitions')
                    self.assertTrue(await asyncio.to_thread(returned.wait, 3))
                    holder.join(1)
                    self.assertFalse(holder.is_alive())
                    self.assertFalse(failures, failures)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()['definitions'], [])
                    self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-2033', None))

    async def test_breaker_contends_while_db_holder_publishes(self) -> None:
        from runtime.daemon import thread_breaker_scheduler as breaker
        with private_org() as (org, queue):
            loop = asyncio.get_running_loop()
            queue.bind_loop(loop)
            held, contender, returned = threading.Event(), threading.Event(), threading.Event()
            failures = []
            original_acquire = org.db._lock.acquire
            holder = None

            def acquire(*args: Any, **kwargs: Any) -> bool:
                if held.is_set() and threading.current_thread() is not holder:
                    contender.set()  # the sweep has reached the actual DB lock
                return original_acquire(*args, **kwargs)

            def publish() -> None:
                try:
                    with org.db._lock:
                        held.set()
                        if not contender.wait(3):
                            raise AssertionError('breaker never contended on the DB lock')
                        queue.enqueue('synthetic', 'TASK-2033')
                except BaseException as exc:
                    failures.append(exc)
                finally:
                    returned.set()

            def held_uncommitted(agent: str) -> None:
                self.assertTrue(org.db._lock._is_owned())
                return None

            move = SimpleNamespace(threads=SimpleNamespace(
                runnable_tokens=lambda: [], held_uncommitted=held_uncommitted))
            org.db._team_move_coordinator = move
            org.root = Path('.')
            org.db_lock = asyncio.Lock()
            org.orchestrator.redeliver_team_move_tasks = lambda: None
            org.thread_queue = SimpleNamespace(put_once=AsyncMock())
            state = SimpleNamespace(orgs_snapshot=lambda: {org.slug: org}, settings=None)
            completed = asyncio.Event()
            # Stop this real sweep immediately after it reaches minting. The
            # agent loader is unrelated; no DB lock/queue operation is mocked.
            with patch.object(org.db._lock, 'acquire', side_effect=acquire), \
                    patch.object(org.db, 'sweep_thread_guests', return_value=[]), \
                    patch.object(org.db, 'list_reply_delivery_states', return_value=[SimpleNamespace(agent_name='worker')]), \
                    patch.object(org.db, 'mint_due_thread_reply_breaker_probes', side_effect=lambda **kw: []), \
                    patch('runtime.org_secrets.store.store_for', return_value=SimpleNamespace(probe=lambda: None, ready=lambda: True)), \
                    patch.object(breaker, 'load_agent', side_effect=lambda *a: completed.set()):
                holder = threading.Thread(target=publish, name='retry-feedback-holder', daemon=True)
                holder.start()
                self.assertTrue(await asyncio.to_thread(held.wait, 3))
                sweep = asyncio.create_task(breaker.thread_breaker_scheduler_loop(state))
                try:
                    await asyncio.wait_for(completed.wait(), 3)
                    self.assertTrue(await asyncio.to_thread(returned.wait, 3))
                    self.assertFalse(failures, failures)
                    self.assertEqual(queue._queue.get_nowait(), ('synthetic', 'TASK-2033', None))
                    heartbeat = loop.create_future()
                    loop.call_soon(heartbeat.set_result, 'serving')
                    self.assertEqual(await asyncio.wait_for(heartbeat, 1), 'serving')
                finally:
                    sweep.cancel()
                    await asyncio.gather(sweep, return_exceptions=True)
                    holder.join(1)
                    self.assertFalse(holder.is_alive())
            del org.db._team_move_coordinator

    async def test_timeout_refuses_late_put_and_preserves_retry_claim(self) -> None:
        from runtime.infrastructure.db.tasks import PendingRetry, RetryClaim
        from runtime.orchestrator.run_step import _reject_retry_link_decision
        with private_org() as (org, queue):
            task = TaskRecord(id='TASK-2033', brief='synthetic', assigned_agent='worker',
                team='synthetic', status=TaskStatus.IN_PROGRESS, current_session_id='sess-synthetic')
            org.db.insert_task(task)
            org.orchestrator._slug = org.slug
            claim = RetryClaim.from_task(task)
            callbacks = []
            queue.bind_loop(asyncio.get_running_loop())
            transport = SimpleNamespace(call_soon_threadsafe=callbacks.append)
            with patch.object(queue, '_publication_loop', transport), \
                    patch('runtime.daemon.queue.PUBLICATION_TIMEOUT_SECONDS', .02, create=True):
                with self.assertRaisesRegex(TimeoutError, 'task_queue_publication_timeout'):
                    await joined_thread(_reject_retry_link_decision, org.orchestrator,
                        task.id, task.assigned_agent, 1, 'synthetic invalid link', expected_claim=claim)
            self.assertEqual(len(callbacks), 1)
            self.assertEqual(org.db.get_task(task.id).status, TaskStatus.PENDING)
            before = tuple(org.db._conn.iterdump())
            callbacks[0]()  # definite refusal must prevent even a late loop put
            self.assertTrue(queue._queue.empty())
            self.assertEqual(tuple(org.db._conn.iterdump()), before)
            row = org.db.execute("SELECT id, output_summary FROM task_results WHERE task_id=?", (task.id,)).fetchone()
            pending = PendingRetry(claim, row['id'], row['output_summary'])
            # The SAME durable feedback remains admissible, with no new claim
            # or feedback allocation. The synchronous put still owns the writer.
            def enqueue() -> None:
                self.assertTrue(org.db._lock._is_owned())
                self.assertTrue(org.db._conn.in_transaction)
                queue.put_nowait(org.slug, task.id)
            self.assertEqual(await joined_thread(org.db.admit_retry_feedback, pending, enqueue), 'enqueued')
            self.assertEqual(queue._queue.qsize(), 1)
            self.assertEqual(queue._queue.get_nowait(), (org.slug, task.id, None))
            self.assertEqual(tuple(org.db._conn.iterdump()), before)
            org.db.update_task(task.id, status=TaskStatus.IN_PROGRESS)
            from runtime.infrastructure.db.tasks import LostClaim
            self.assertIsInstance(await joined_thread(org.db.admit_retry_feedback, pending, enqueue), LostClaim)
            self.assertTrue(queue._queue.empty())

    async def test_timeout_releases_bounded_reservation(self) -> None:
        from runtime.daemon.queue import _AttachmentNotificationQueue
        for attachment in (False, True):
            with self.subTest(attachment=attachment):
                queue = TaskQueue()
                callbacks = []
                queue.bind_loop(asyncio.get_running_loop())
                transport = SimpleNamespace(call_soon_threadsafe=callbacks.append)
                publisher = _AttachmentNotificationQueue(queue, transport, None) if attachment else queue
                with patch.object(queue, '_publication_loop', transport), \
                        patch('runtime.daemon.queue.PUBLICATION_TIMEOUT_SECONDS', .02, create=True):
                    with self.assertRaisesRegex(TimeoutError, 'task_queue_publication_timeout'):
                        await joined_thread(publisher.enqueue_if_absent, 'synthetic', 'TASK-2033')
                self.assertNotIn(('synthetic', 'TASK-2033'), queue._admission_reservations)
                callbacks[0]()
                self.assertTrue(queue._queue.empty())
                self.assertTrue(queue.enqueue_if_absent('synthetic', 'TASK-2033'))
                self.assertFalse(queue.enqueue_if_absent('synthetic', 'TASK-2033'))
                self.assertEqual(queue._queue.qsize(), 1)

    async def test_publisher_observes_original_insertion_error(self) -> None:
        for error in (ValueError('synthetic raw insertion failure'), TimeoutError('synthetic raw timeout')):
            with self.subTest(error=type(error).__name__):
                queue = TaskQueue()
                queue.bind_loop(asyncio.get_running_loop())
                with patch.object(queue._queue, 'put_nowait', side_effect=error):
                    with self.assertRaises(type(error)) as caught:
                        await joined_thread(queue.enqueue_if_absent, 'synthetic', 'TASK-2033')
                self.assertIs(caught.exception, error)
                self.assertTrue(queue._queue.empty())
                self.assertNotIn(('synthetic', 'TASK-2033'), queue._admission_reservations)

    async def test_completed_put_wins_timeout_observation_race(self) -> None:
        from concurrent.futures import Future
        class LateObservation(Future):
            def result(self, timeout: float | None = None) -> Any:
                value = super().result(timeout=timeout)
                if timeout != 0:
                    # Insertion completed before the waiter takes its timeout
                    # mutex. Inject only observation latency, never the put.
                    raise TimeoutError('synthetic delayed observation')
                return value
        queue = TaskQueue()
        queue.bind_loop(asyncio.get_running_loop())
        with patch('runtime.daemon.queue.Future', LateObservation):
            self.assertTrue(await joined_thread(queue.enqueue_if_absent, 'synthetic', 'TASK-2033'))
        self.assertEqual(queue._queue.qsize(), 1)
        self.assertEqual(queue._queue.get_nowait(), ('synthetic', 'TASK-2033', None))


class LockDiagnosticsTests(unittest.TestCase):
    def test_watchdog_reports_holder_and_waiter_during_hold(self) -> None:
        for context in ('raw', 'read', 'schema', 'synchronized'):
            with self.subTest(context=context), private_org() as (org, _):
                records, logged = [], threading.Event()
                class Capture(logging.Handler):
                    def emit(self, record: logging.LogRecord) -> None:
                        if 'ongoing hold' in record.getMessage():
                            records.append(record.getMessage())
                            logged.set()
                handler = Capture()
                log = logging.getLogger('happyranch.database.lock')
                log.addHandler(handler)
                waiter = None
                try:
                    with patch.object(lock_diagnostics, 'HOLD_SECONDS', .05), \
                            patch.object(lock_diagnostics, 'POLL_SECONDS', .02), ExitStack() as stack:
                        if context == 'synchronized':
                            from runtime.infrastructure.db._shared import _synchronized
                            release = threading.Event()
                            entered = threading.Event()
                            @_synchronized
                            def synthetic_synchronized_holder(db: Database) -> None:
                                entered.set()
                                release.wait(4)
                            holder = threading.Thread(target=synthetic_synchronized_holder, args=(org.db,),
                                                      name='synthetic-db-holder', daemon=True)
                            holder.start()
                            stack.callback(holder.join, 3)
                            stack.callback(release.set)
                            self.assertTrue(entered.wait(2))
                        else:
                            release = stack.enter_context(held_lock(org.db, context=context, seconds=4))
                        def synthetic_waiter() -> None:
                            org.db.list_tables()
                        waiter = threading.Thread(target=synthetic_waiter, name='synthetic-db-waiter', daemon=True)
                        waiter.start()
                        self.assertTrue(logged.wait(2), 'watchdog remained silent during held lock')
                        self.assertFalse(release.is_set(), 'diagnostic arrived only after release')
                        self.assertTrue(waiter.is_alive())
                        message = records[0]
                        self.assertIn('holder=synthetic-db-holder', message)
                        self.assertIn('synthetic_holder' if context != 'synchronized' else 'synthetic_synchronized_holder', message)
                        self.assertIn('synthetic-db-waiter', message)
                        self.assertIn('synthetic_waiter', message)
                        org.db._lock.report_overdue()
                        self.assertEqual(len(records), 1, 'watchdog ignored per-hold rate limit')
                finally:
                    if waiter is not None:
                        waiter.join(3)
                    log.removeHandler(handler)

    def assert_reader_released(self, db: Database) -> None:
        answered = threading.Event()
        errors = []
        def independent_reader() -> None:
            try:
                db.list_tables()
            except BaseException as exc:
                errors.append(exc)
            finally:
                answered.set()
        reader = threading.Thread(target=independent_reader, name='synthetic-next-reader', daemon=True)
        reader.start()
        try:
            self.assertTrue(answered.wait(.3), 'exception stranded the next thread on the RLock')
            self.assertEqual(errors, [])
        finally:
            if db._lock._is_owned():
                db._lock.release()  # Retire a pre-fix failure in this private fixture.
            reader.join(3)

    def test_wait_warning_failure_releases_lock(self) -> None:
        with private_org() as (org, _):
            log = logging.getLogger('happyranch.database.lock')
            with patch.object(org.db, '_lock_warn_threshold_seconds', -1), \
                    patch.object(log, 'warning', side_effect=RuntimeError('synthetic logging failure')):
                with self.assertRaisesRegex(RuntimeError, 'synthetic logging failure'):
                    org.db.list_tables()
            self.assert_reader_released(org.db)

    def test_census_setup_failure_releases_lock(self) -> None:
        with private_org() as (org, _):
            connection = org.db._conn
            org.db._conn = None  # Existing poisoned-connection representation.
            try:
                with self.assertRaises(AttributeError):
                    with org.db._memory_collection_read_budget():
                        self.fail('poisoned connection unexpectedly readable')
            finally:
                org.db._conn = connection
            self.assert_reader_released(org.db)

    def test_release_reader_serializes_with_shared_connection_owner(self) -> None:
        with private_org() as (org, _):
            completed = threading.Event()
            def reader() -> None:
                self.assertIsNone(org.db.get_authority_policy_v2_release('synthetic-missing'))
                completed.set()
            with held_lock(org.db) as release:
                worker = threading.Thread(target=reader, name='synthetic-release-reader', daemon=True)
                worker.start()
                try:
                    self.assertFalse(completed.wait(.05), 'public reader bypassed shared-connection owner')
                finally:
                    release.set()
                    worker.join(3)
            self.assertTrue(completed.is_set())


if __name__ == '__main__':
    unittest.main()
