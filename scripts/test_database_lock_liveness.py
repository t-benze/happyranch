"""Standalone private SQLite exercises for #1992; no daemon or providers."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, contextmanager
from collections.abc import Awaitable, Callable, Iterator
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
