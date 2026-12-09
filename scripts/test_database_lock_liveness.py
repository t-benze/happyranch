"""Standalone private SQLite exercises for #1992; no daemon or providers."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, contextmanager
from collections.abc import Awaitable, Callable, Iterator
import json
import logging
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
    """Private holders use events, never elapsed sleeps, to order contention."""

    async def test_named_lock_operations_contend_off_loop_and_keep_results(self) -> None:
        from runtime.daemon.routes import tasks, threads
        from runtime.models import ThreadRecord
        from runtime.orchestrator import run_step
        from runtime.orchestrator.run_step import _kill_jobs_for_terminating_task
        from runtime.orchestrator.workflow_continuation import _control_capture, _start_capture
        for phase in ('root', 'retry', 'guests', 'postcommit', 'kill', 'backstop'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    queue = TaskQueue()
                    queue.bind_loop(asyncio.get_running_loop())
                    task = TaskRecord(id='TASK-2033', brief='synthetic', assigned_agent='worker',
                        team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id='sess-synthetic')
                    org.db.insert_task(task)
                    if phase == 'guests':
                        org.db.insert_thread(ThreadRecord(id='THR-2033', subject='Synthetic'))
                        invited = await client.post('/api/v1/orgs/alpha/threads/THR-2033/guests',
                            json={'app_id': 'codex_desktop'})
                        self.assertEqual(invited.status_code, 200, invited.text)
                    held, contender = threading.Event(), threading.Event()
                    holders, failures = [], []
                    acquire = org.db._lock.acquire
                    def publish() -> None:
                        try:
                            with org.db._lock:
                                held.set()
                                if not contender.wait(3):
                                    raise AssertionError('named lock operation never contended')
                                queue.enqueue(org.slug, 'TASK-holder')
                        except BaseException as exc:
                            failures.append(exc)
                        finally:
                            held.clear()
                    def start_holder() -> None:
                        if holders:
                            return
                        holder = threading.Thread(target=publish, name='named-lock-holder', daemon=True)
                        holders.append(holder)
                        holder.start()
                        self.assertTrue(held.wait(3))
                    def observed_acquire(*args: Any, **kwargs: Any) -> bool:
                        if held.is_set() and threading.current_thread() not in holders:
                            contender.set()
                        return acquire(*args, **kwargs)
                    with patch.object(org.db._lock, 'acquire', side_effect=observed_acquire):
                        if phase in ('root', 'retry', 'guests'):
                            module, name = (tasks, 'persist_root_task') if phase == 'root' else (
                                (tasks, '_reconciliation_boundary') if phase == 'retry' else (threads, '_guests_with_activity'))
                            original = getattr(module, name)
                            def enter(*args: Any, **kwargs: Any) -> Any:
                                start_holder()
                                return original(*args, **kwargs)
                            with patch.object(module, name, side_effect=enter):
                                if phase == 'root':
                                    response = await client.post('/api/v1/orgs/alpha/tasks',
                                        json={'brief': 'Synthetic root', 'team': 'retiring', 'owner': 'manager'})
                                    self.assertEqual(response.status_code, 200, response.text)
                                    self.assertEqual(org.db.get_task(response.json()['task_id']).brief, 'Synthetic root')
                                elif phase == 'retry':
                                    response = await client.get('/api/v1/orgs/alpha/tasks/TASK-2033/retry-verification',
                                        params={'mode': 'retry', 'target_agent': 'worker'})
                                    self.assertEqual(response.status_code, 200, response.text)
                                    self.assertTrue(response.json()['advisory'])
                                else:
                                    response = await client.get('/api/v1/orgs/alpha/threads/THR-2033')
                                    self.assertEqual(response.status_code, 200, response.text)
                                    self.assertEqual(response.json()['guests'][0]['read_from_seq'], 0)
                                    self.assertFalse(response.json()['guests'][0]['listening'])
                        elif phase == 'postcommit':
                            async with org.orchestrator._workflow_continuation.callback_admission(task.id, None):
                                start_holder()
                            self.assertIsNone(_control_capture.get())
                            self.assertIsNone(_start_capture.get())
                        else:
                            # Opaque process controls are not exercised; the real
                            # ownership preflight and SQLite backstop still run.
                            original_effect = run_step._attachment_owned_effect
                            def effect(*args: Any, **kwargs: Any) -> Any:
                                start_holder()
                                return original_effect(*args, **kwargs)
                            with patch('runtime.daemon.jobs_runner.terminate_jobs_for_task', new_callable=AsyncMock) as drain, \
                                    patch.object(run_step, '_attachment_owned_effect',
                                        side_effect=effect if phase == 'backstop' else original_effect):
                                work = _kill_jobs_for_terminating_task(org.orchestrator, task.id,
                                    recovery_job_ids=('JOB-synthetic',), current_owner=lambda: True)
                                if phase == 'kill':
                                    start_holder()
                                await work
                                drain.assert_awaited_once()
                        for holder in holders:
                            await asyncio.to_thread(holder.join, 3)
                            self.assertFalse(holder.is_alive())
                        self.assertEqual(failures, [])
                        self.assertEqual(queue._queue.get_nowait(), (org.slug, 'TASK-holder', None))
                    self.assertFalse(org.db._conn.in_transaction)
                    self.assertFalse(org.db_lock.locked())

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

    async def test_instill_operations_contend_off_loop_and_keep_memory_receipts(self) -> None:
        from scripts.verify_knowledge_instill import confirmation, fixture as knowledge_fixture
        for action in ('submit', 'retry', 'eligibility'):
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


class RuntimeHealthTests(unittest.IsolatedAsyncioTestCase):
    """Observable notices/logs through real cached admission owners; no daemon."""

    def state(self) -> Any:
        from runtime.config import Settings
        from runtime.daemon.state import DaemonState
        from runtime.orchestrator.host_supervisor import build_default_host_supervisor
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.runtime import RuntimeDir
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        state = DaemonState(runtime=RuntimeDir.init(scratch / 'runtime'), settings=Settings())
        self.addCleanup(state.metrics_store.close)
        self.addCleanup(state.direct_connect_authority_store.close)
        state.host_supervisor = build_default_host_supervisor(backend=PassthroughBackend())
        return state

    async def test_admission_episode_notice_warning_clear_and_no_database(self) -> None:
        from runtime.daemon import runtime_health as health
        from runtime.daemon.host_session_store import compose_host_sessions_block
        class ForbiddenDatabase:
            def __getattribute__(self, name: str) -> Any:
                raise AssertionError('alert accessed database: ' + name)
        state = self.state()
        state.orgs['synthetic'] = SimpleNamespace(_runner_admission_closed=True, db=ForbiddenDatabase())
        residue = state.host_supervisor._residue
        generation = residue.note_measurement_failure('measurement_unhealthy', cause_id='record-synthetic')
        secondary = residue.note_measurement_failure('cleanup_discovery', cause_id='record-secondary')
        clock = [0.0]
        with patch.object(health, 'time', SimpleNamespace(monotonic=lambda: clock[0])), \
                self.assertLogs(health.logger, level='INFO') as logs:
            monitor = health.RuntimeHealthMonitor()
            monitor.bind(state)
            monitor.sample()
            clock[0] = 59.9
            monitor.sample()
            self.assertNotIn('host_admission', monitor.snapshot()['by_kind'])
            clock[0] = 60.1
            monitor.sample()
            monitor.sample()
            view = monitor.snapshot()
            self.assertEqual(view['by_kind'].get('host_admission', 0), 1)
            self.assertEqual(view['by_kind'].get('org_admission', 0), 1)
            host = next(n for n in view['notices'] if n['kind'] == 'host_admission')
            self.assertEqual(host['cause_id'], 'record-synthetic')
            self.assertEqual(host['cause'], 'measurement_unhealthy')
            self.assertEqual(host['causes'], [
                {'cause': 'measurement_unhealthy', 'cause_id': 'record-synthetic', 'generation': generation},
                {'cause': 'cleanup_discovery', 'cause_id': 'record-secondary', 'generation': secondary},
            ])
            # Existing public surface carries no org/record/reason or stacks.
            public = compose_host_sessions_block(state, public=True)['stability_notices']
            self.assertEqual(public['by_kind']['host_admission'], 1)
            self.assertNotIn('record-synthetic', str(public))
            # A busy observation is UNKNOWN; never a false recovery.
            held, release = threading.Event(), threading.Event()
            def busy() -> None:
                with residue._lock:
                    held.set()
                    release.wait(2)
            worker = threading.Thread(target=busy)
            worker.start()
            try:
                self.assertTrue(held.wait(1))
                monitor.sample()
                self.assertEqual(monitor.snapshot()['by_kind']['host_admission'], 1)
                clock[0] += 60.1
                monitor.sample()
                self.assertEqual(monitor.snapshot()['by_kind']['observation_unavailable'], 1)
            finally:
                release.set()
                worker.join(1)
            residue.handle_successful_reprobe(cause_id='record-synthetic', generation=generation)
            residue.handle_successful_reprobe(cause_id='record-secondary', generation=secondary)
            state.orgs['synthetic']._runner_admission_closed = False
            monitor.serving()
            monitor.sample()
            monitor.sample()
            self.assertEqual(monitor.snapshot()['active_count'], 0)
            # A later episode warns again, without repeats within either one.
            residue.note_measurement_failure('measurement_unhealthy', cause_id='record-next')
            monitor.sample()
            clock[0] += 60.1
            monitor.sample()
            warnings = [r for r in logs.records if r.levelno == logging.WARNING]
            self.assertEqual(sum('episode=host_admission:' in r.getMessage() for r in warnings), 2)
            self.assertEqual(sum('episode=org_admission:' in r.getMessage() for r in warnings), 1)
            self.assertTrue(any('cleared episode=host_admission:' in r.getMessage() for r in logs.records))
            self.assertTrue(any('cleared episode=org_admission:' in r.getMessage() for r in logs.records))

    async def test_live_notices_excluded_from_metrics_persistence(self) -> None:
        import json
        from datetime import datetime, timezone
        import httpx
        from fastapi import FastAPI
        from runtime.daemon import metrics_history, metrics_store, runtime_health as health
        from runtime.daemon.routes.health import router as health_router
        from runtime.daemon.routes.metrics import router as metrics_router

        state = self.state()
        cause = 'synthetic-held-cause-' + 'x' * 179  # Exactly 200 characters.
        state.broken_orgs = {f'org-{i:036d}': cause for i in range(64)}
        clock = [0.0]
        monitor = health.RuntimeHealthMonitor(boot_origin=0)
        monitor.bind(state)
        with patch.object(health, 'time', SimpleNamespace(monotonic=lambda: clock[0])), \
                patch.object(health.logger, 'warning'):
            monitor.sample()
            clock[0] = 60.1
            monitor.serving()
            monitor.sample()

        app = FastAPI()
        app.state.daemon = state
        app.include_router(health_router, prefix='/api/v1')
        app.include_router(metrics_router, prefix='/api/v1')
        with patch('runtime.daemon.paths.read_token', return_value='synthetic-health-token'):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url='http://synthetic') as client:
                response = await client.get('/api/v1/health')
                self.assertEqual(response.status_code, 200)
                public = response.json()['host_sessions']['stability_notices']
                self.assertEqual(public['by_kind']['org_admission'], 64)
                self.assertNotIn(cause, response.text)
                self.assertNotIn('notices', public)
                self.assertEqual((await client.get('/api/v1/metrics')).status_code, 401)
                response = await client.get('/api/v1/metrics',
                    headers={'Authorization': 'Bearer synthetic-health-token'})
                self.assertEqual(response.status_code, 200)
                live = response.json()['host_sessions']['stability_notices']
                self.assertEqual(live['by_kind']['org_admission'], 64)
                self.assertEqual(live['active_count'], public['active_count'])
                self.assertEqual(len(live['notices']), 64)
                self.assertTrue(any(n.get('cause') == cause for n in live['notices']))

        # Exercise the actual scheduler/startup writer and its real SQLite store.
        state._metrics_serving = True
        state._last_metrics_snapshot_at = float('-inf')
        now = datetime.now(timezone.utc)
        with patch.object(state.metrics_store, 'append_snapshot',
                          wraps=state.metrics_store.append_snapshot) as append:
            metrics_store.maybe_persist_metrics_snapshot(state, now)
        self.assertFalse(state.metrics_registry.persist_failed)
        self.assertEqual(state.metrics_store.row_count(), 1)
        original = append.call_args.args[1]
        self.assertEqual(original['host_sessions']['stability_notices']['by_kind']['org_admission'], 64)
        live_bytes = len(json.dumps(original, separators=(',', ':')).encode())
        self.assertGreater(live_bytes, metrics_history.MAX_SNAPSHOT_BYTES)
        saved = state.metrics_store.query(limit=1)[0]['snapshot_json']
        self.assertNotIn('stability_notices', json.loads(saved)['host_sessions'])
        self.assertNotIn('stability_notices', saved)
        self.assertNotIn(cause, saved)
        self.assertLessEqual(len(saved.encode()), 16384)
        # Removing only the new live field must yield byte-identical history.
        baseline = dict(original, host_sessions=dict(original['host_sessions']))
        baseline['host_sessions'].pop('stability_notices')
        state.metrics_store.append_snapshot(now.isoformat(), baseline)
        rows = state.metrics_store.query(limit=2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row['snapshot_json'] == saved for row in rows))
        self.assertEqual(monitor.snapshot()['by_kind']['org_admission'], 64)
        print(f'64 held orgs: live={live_bytes} bytes, persisted={len(saved.encode())} bytes; '
              'notice-free baseline byte-identical')

    async def test_boot_notice_conditions_and_healthy_resolution(self) -> None:
        from runtime.daemon import runtime_health as health
        for condition in ('held', 'attachment', 'host', 'incomplete', 'slow', 'healthy'):
            with self.subTest(condition=condition):
                clock = [0.0]
                state = self.state()
                with patch.object(health, 'time', SimpleNamespace(monotonic=lambda: clock[0])), \
                        patch.object(health.logger, 'warning') as warning, \
                        patch.object(health.logger, 'info') as info:
                    monitor = health.RuntimeHealthMonitor()
                    if condition != 'incomplete':
                        monitor.bind(state)
                    if condition == 'held':
                        state.broken_orgs['synthetic'] = 'org_database_busy'
                        monitor.serving()
                    elif condition == 'attachment':
                        state._attachment_swap_failed = True
                        monitor.serving()
                    elif condition == 'host':
                        generation = state.host_supervisor._residue.note_measurement_failure('measurement_unhealthy')
                        monitor.serving()
                    elif condition == 'healthy':
                        monitor.serving()
                    monitor.sample()
                    self.assertEqual('boot' in monitor.snapshot()['by_kind'], condition in ('held', 'attachment'))
                    clock[0] = 60.1
                    if condition == 'slow':
                        monitor.serving()
                    monitor.sample()
                    monitor.sample()
                    if condition == 'healthy':
                        warning.assert_not_called()
                    else:
                        self.assertTrue(any('episode=%s' in str(c.args[0]) and c.args[1] == 'boot'
                                            for c in warning.call_args_list))
                    state.broken_orgs.clear()
                    state._attachment_swap_failed = False
                    if condition == 'host':
                        state.host_supervisor._residue.handle_successful_reprobe(cause_id='legacy', generation=generation)
                    if condition == 'incomplete':
                        monitor.bind(state)
                        monitor.serving()
                    monitor.sample()
                    monitor.sample()
                    self.assertNotIn('boot', monitor.snapshot()['by_kind'])
                    if condition != 'healthy':
                        self.assertTrue(any(c.args[1] == 'boot' for c in info.call_args_list))
                        self.assertIn('boot', monitor.snapshot(public=True)['last_resolved'])

    async def test_watchdog_detects_real_loop_freeze_without_database_lock(self) -> None:
        from runtime.daemon import runtime_health as health
        state = self.state()
        monitor = health.RuntimeHealthMonitor()
        monitor.bind(state)
        alert, release = threading.Event(), threading.Event()
        records, notices, threads = [], [], []
        class Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                if 'episode=loop_freeze' in record.getMessage():
                    records.append(record)
                    notices.append(monitor.snapshot(public=True))
                    threads.append(threading.current_thread().name)
                    if record.levelno == logging.WARNING:
                        alert.set()
                        release.set()
        handler = Capture()
        health.logger.addHandler(handler)
        old_level = health.logger.level
        health.logger.setLevel(logging.INFO)
        try:
            with patch.object(health, 'FREEZE_SECONDS', .04), \
                    patch.object(health, 'HEARTBEAT_SECONDS', .005), \
                    patch.object(health, 'POLL_SECONDS', .005):
                monitor.watch_loop(asyncio.get_running_loop())
                monitor.serving()
                monitor.start()
                def synthetic_loop_freeze() -> str:
                    private_local = 'synthetic-private-local-SQL-parameter'
                    release.wait(2)  # Real blocked loop, independent watchdog.
                    return private_local
                synthetic_loop_freeze()
                self.assertTrue(alert.is_set(), 'watchdog waited for frozen loop to resume')
                self.assertEqual(notices[0]['by_kind'].get('loop_freeze', 0), 1)
                deadline = asyncio.get_running_loop().time() + 1
                while len(records) < 2 and asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(.005)
                self.assertEqual([r.levelno for r in records], [logging.WARNING, logging.INFO])
                self.assertNotIn('loop_freeze', monitor.snapshot()['by_kind'])
                self.assertIn('loop_freeze', monitor.snapshot(public=True)['last_resolved'])
                self.assertIn('synthetic_loop_freeze', records[0].getMessage())
                self.assertNotIn('synthetic-private-local', records[0].getMessage())
                self.assertEqual(threads, ['runtime-health-watchdog'] * 2)
        finally:
            monitor.stop()
            if monitor._thread is not None:
                monitor._thread.join(1)
                self.assertFalse(monitor._thread.is_alive())
            health.logger.removeHandler(handler)
            health.logger.setLevel(old_level)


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


class StartupSamplingLivenessTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_recovery_keeps_loop_live_and_joins_before_readiness(self) -> None:
        from runtime.daemon import app as daemon_app, dream_scheduler
        from scripts.test_agent_retirement import seed_future
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    seed_future(org)
                    org.db.update_dream('DRM-001', status='running')
                    org.db.work_hours.update('WH-001', status='running')
                    org.db.schedules.update('SCH-001', status='firing')
                    state = client._transport.app.state.daemon
                    loop = asyncio.get_running_loop()
                    original = dream_scheduler.recover_running_dreams
                    entered = threading.Event()
                    def recover(candidate: Any) -> int:
                        entered.set()
                        return original(candidate)
                    with held_lock(org.db, seconds=.8) as release, \
                            patch.object(dream_scheduler, 'recover_running_dreams', side_effect=recover):
                        started = time.monotonic()
                        heartbeats = []
                        loop.call_later(.02, lambda: heartbeats.append(time.monotonic() - started))
                        work = asyncio.create_task(daemon_app._recover_startup_sources(state))
                        try:
                            await asyncio.sleep(.05)
                            self.assertTrue(entered.is_set())
                            self.assertTrue(heartbeats)
                            self.assertLess(max(heartbeats), .3, 'source recovery blocked the loop heartbeat')
                            self.assertFalse(work.done(), 'startup readiness outran native recovery')
                            if cancelled:
                                work.cancel()
                                await asyncio.sleep(.02)
                                self.assertFalse(work.done(), 'cancellation abandoned native recovery')
                            release.set()
                            if cancelled:
                                with self.assertRaises(asyncio.CancelledError):
                                    await work
                            else:
                                await work
                        finally:
                            release.set()
                            await asyncio.gather(work, return_exceptions=True)
                    self.assertEqual(org.db.get_dream('DRM-001').status.value, 'failed')
                    self.assertEqual(org.db.work_hours.get('WH-001').status.value, 'failed')
                    self.assertEqual(org.db.schedules.get('SCH-001').status.value, 'failed')
                    audits = org.db.execute("SELECT payload FROM audit_log WHERE action='schedule_failed'").fetchall()
                    self.assertEqual(len(audits), 1)
                    self.assertEqual(json.loads(audits[0]['payload']), {'reason': 'daemon_restart'})

    async def test_source_recovery_validates_history_once_and_preserves_owned_rows(self) -> None:
        from datetime import datetime, timedelta, timezone
        from runtime.daemon.dream_scheduler import recover_running_dreams
        from runtime.infrastructure.producer_admission import ProducerLifecycle
        from runtime.models import (DreamRecord, DreamStatus, ScheduleKind, ScheduleRecord,
                                    ScheduleStatus, WorkHourMode, WorkHourRecord, WorkHourStatus)
        from runtime.orchestrator.producer_move import owner_for
        from runtime.orchestrator.team_move import DeferredTeamMove

        for kind, table in (('dream', 'dreams'), ('wake', 'work_hours'), ('schedule', 'schedules')):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, _):
                    now = datetime.now(timezone.utc)
                    admission = owner_for(org.db)
                    recover = (lambda: recover_running_dreams(org)) if kind == 'dream' else (
                        org.db.work_hours.recover_running if kind == 'wake' else org.db.schedules.recover_firing)
                    with patch.object(admission.store, 'history_uncommitted',
                            wraps=admission.store.history_uncommitted) as empty_reader:
                        recover()
                    self.assertEqual(empty_reader.call_count, 0, 'empty recovery read producer history')

                    def lifecycle(source: str, occurrence: str | None = None) -> Any:
                        return ProducerLifecycle(org_slug=org.slug, kind=kind, source_id=source,
                            occurrence_id=occurrence or source, agent_id='worker', session_id='sess-synthetic',
                            preparation_id='synthetic', enqueued_at=now.isoformat(), retry_initialized=False)

                    names = ('unowned', 'open', 'settled', 'deferred', 'unknown', 'older-unknown')
                    for i, name in enumerate(names):
                        if kind == 'dream':
                            org.db.insert_dream(DreamRecord(id=name, agent_name='worker',
                                local_date=f'2026-12-{i + 1:02}', scheduled_for=now,
                                window_end=now + timedelta(hours=1), status=DreamStatus.RUNNING))
                        elif kind == 'wake':
                            org.db.work_hours.insert(WorkHourRecord(id=name, agent_name='worker',
                                local_date='2026-12-01', slot=name, mode=WorkHourMode.CONTINUOUS,
                                scheduled_for=now, status=WorkHourStatus.RUNNING))
                        else:
                            org.db.schedules.insert(ScheduleRecord(id=name, agent_name='worker', team='retiring',
                                kind=ScheduleKind.ONE_SHOT, fire_at=now, normalized_brief='Synthetic',
                                source_instruction='Synthetic', status=ScheduleStatus.FIRING))
                    # Real strict reader, including unrelated terminal history and
                    # a preserved older occurrence behind a settled newer one.
                    history = []
                    for i in range(1024):
                        initial = lifecycle(f'history-{i}')
                        history.extend((initial, initial.model_copy(update={'producer_settled': True})))
                    for name in names[1:]:
                        initial = lifecycle(name)
                        history.append(initial)
                        if name != 'open':
                            history.append(initial.model_copy(update=dict(producer_settled=True,
                                deferred=name == 'deferred', failed_cleanup=name in ('unknown', 'older-unknown'))))
                    newer = lifecycle('older-unknown', 'newer')
                    history.extend((newer, newer.model_copy(update={'producer_settled': True})))
                    with org.db._lock:
                        for s in history:
                            org.db.insert_audit_log_uncommitted(s.source_id, s.agent_id,
                                'producer_move_lifecycle', s.model_dump(mode='json'))
                        org.db._conn.commit()
                        # Compare with the original complete per-source decision,
                        # and independently pin its observable preservation table.
                        old = {name: admission.preserve_uncommitted(kind, name, 'worker') for name in names}
                    self.assertEqual(old, dict(zip(names, (False, True, False, True, True, True))))
                    with patch.object(admission.store, 'history_uncommitted',
                            wraps=admission.store.history_uncommitted) as reader:
                        recover()
                    statuses = {r['id']: (r['status'], r['error']) for r in org.db.execute(f'SELECT * FROM {table}')}
                    self.assertEqual(statuses, {name: (('firing' if kind == 'schedule' else 'running', None)
                        if old[name] else ('failed', 'daemon_restart')) for name in names})
                    self.assertEqual(reader.call_count, 1, 'recovery repeated the exhaustive producer scan')
                    # No cache survives a pass: an unrelated malformed tail must
                    # refuse before any remaining source can be changed.
                    org.db.insert_audit_log('unrelated', 'worker', 'producer_move_lifecycle', {'invalid': True})
                    before = [tuple(r) for r in org.db.execute(f'SELECT * FROM {table} ORDER BY id')]
                    with self.assertRaises(DeferredTeamMove) as raised:
                        recover()
                    self.assertEqual(raised.exception.code, 'team_move_producer_evidence_unavailable')
                    self.assertEqual([tuple(r) for r in org.db.execute(f'SELECT * FROM {table} ORDER BY id')], before)

    async def test_startup_publication_keeps_loop_live_and_precedes_workers(self) -> None:
        from runtime.daemon import app as daemon_app
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    state = client._transport.app.state.daemon
                    loop = asyncio.get_running_loop()
                    original = org.orchestrator._rediscover_returned
                    observations = []
                    entered = threading.Event()
                    def rediscover(*, queue: Any) -> None:
                        entered.set()
                        original(queue=queue)  # Real workflow discovery takes the held DB lock.
                        queue.enqueue(org.slug, 'TASK-synthetic-publication')
                        observations.append('published')
                    def start_workers(_state: Any) -> None:
                        self.assertEqual(observations, ['published'])
                        self.assertEqual(state.queue._queue.get_nowait(),
                            (org.slug, 'TASK-synthetic-publication', None))
                        self.assertIs(org.orchestrator._thread_queue, org.thread_queue)
                        self.assertIs(org.orchestrator._main_loop, loop)
                        observations.append('workers')
                    with held_lock(org.db, seconds=.8) as release, \
                            patch.object(org.orchestrator, '_rediscover_returned', side_effect=rediscover), \
                            patch.object(daemon_app, 'ensure_workers_started', side_effect=start_workers):
                        started = time.monotonic()
                        heartbeats = []
                        loop.call_later(.02, lambda: heartbeats.append(time.monotonic() - started))
                        work = asyncio.create_task(daemon_app._wire_then_start_workers(state, loop))
                        try:
                            await asyncio.sleep(.05)
                            self.assertTrue(entered.is_set())
                            self.assertTrue(heartbeats)
                            self.assertLess(max(heartbeats), .3, 'startup publication blocked the loop heartbeat')
                            self.assertFalse(work.done(), 'startup owner retired before its native read')
                            self.assertEqual(observations, [])
                            if cancelled:
                                work.cancel()
                                await asyncio.sleep(.02)
                                self.assertFalse(work.done(), 'cancellation abandoned startup publication')
                            release.set()
                            if cancelled:
                                with self.assertRaises(asyncio.CancelledError):
                                    await work
                                self.assertEqual(observations, ['published'])
                                self.assertEqual(state.queue._queue.get_nowait(),
                                    (org.slug, 'TASK-synthetic-publication', None))
                            else:
                                await work
                                self.assertEqual(observations, ['published', 'workers'])
                        finally:
                            release.set()
                            await asyncio.gather(work, return_exceptions=True)

    async def test_metrics_sampling_keeps_loop_live_and_joins_serialized_append(self) -> None:
        from datetime import datetime, timezone
        from runtime.daemon import metrics_store
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled), tempfile.TemporaryDirectory() as temp:
                async with fixture(Path(temp) / 'org') as (org, client):
                    state = client._transport.app.state.daemon
                    self.assertEqual(state.metrics_store.row_count(), 0)
                    loop = asyncio.get_running_loop()
                    with held_lock(org.db, seconds=.8) as release:
                        started = time.monotonic()
                        heartbeats = []
                        loop.call_later(.02, lambda: heartbeats.append(time.monotonic() - started))
                        metrics_store.start_metrics_persistence(state)
                        work = state._metrics_startup_task
                        try:
                            await asyncio.sleep(.05)
                            self.assertTrue(heartbeats)
                            self.assertLess(max(heartbeats), .3, 'metrics sampling blocked the loop heartbeat')
                            self.assertFalse(work.done(), 'sampler retired before its native read')
                            # Both real scheduler callers use this same native writer.
                            await joined_thread(metrics_store.maybe_persist_metrics_snapshot,
                                state, datetime.now(timezone.utc))
                            self.assertEqual(state.metrics_store.row_count(), 0)
                            if cancelled:
                                work.cancel()
                                await asyncio.sleep(.02)
                                self.assertFalse(work.done(), 'cancellation abandoned the sampler')
                            release.set()
                            if cancelled:
                                with self.assertRaises(asyncio.CancelledError):
                                    await work
                            else:
                                await work
                            self.assertEqual(state.metrics_store.row_count(), 1)
                            self.assertIsNotNone(state.metrics_registry.last_persist_success_at)
                            self.assertFalse(state.metrics_registry.persist_failed)
                            self.assertTrue(state._metrics_persist_lock.acquire(blocking=False))
                            state._metrics_persist_lock.release()
                            await joined_thread(metrics_store.maybe_persist_metrics_snapshot,
                                state, datetime.now(timezone.utc))
                            self.assertEqual(state.metrics_store.row_count(), 1, 'throttle lost across workers')
                        finally:
                            release.set()
                            await asyncio.gather(work, return_exceptions=True)
                            state._metrics_serving = False


if __name__ == '__main__':
    unittest.main()
