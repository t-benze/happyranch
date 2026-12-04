"""Focused real-Git refresh checks, outside retired units and integration."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any, Iterator
import unittest
from unittest.mock import patch

from scripts.test_agent_retirement import fixture
from scripts.test_preparation_startup import isolated
from scripts.mac_native.suite_repo_refresh import git, git_environment, stale_clone
from runtime.infrastructure.memory_collection import CollectionObserver
from runtime.models import BlockKind, JobInterpreter, JobRecord, JobStatus, TaskRecord, TaskStatus
from runtime.orchestrator import workspace_adapters as adapters
from runtime.orchestrator.host_supervisor import build_default_host_supervisor
from runtime.orchestrator.task_pause import TaskInvocation
from runtime.platform.macos_process_group import MacOSProcessGroupBackend


class DeadlineLock:
    """Real private DB contention, with its duration advanced by a fake clock."""

    def __init__(self, lock: Any, clock: list[float]) -> None:
        self.lock, self.clock = lock, clock
        self.release_holder = threading.Event()
        self.holder: threading.Thread | None = None
        self.until = 0.0

    def hold(self, seconds: float) -> None:
        held = threading.Event()
        self.until = self.clock[0] + seconds
        def hold() -> None:
            with self.lock:
                held.set()
                self.release_holder.wait(5)
        self.holder = threading.Thread(target=hold)
        self.holder.start()
        assert held.wait(2), 'private DB lock holder did not start'

    def close(self) -> None:
        self.release_holder.set()
        if self.holder is not None:
            self.holder.join(2)
            assert not self.holder.is_alive()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if self.holder is not None and not self.release_holder.is_set() and not self.lock._is_owned():
            if not blocking:
                return False
            if timeout >= 0 and self.clock[0] + timeout < self.until:
                self.clock[0] += timeout
                return False
            self.clock[0] = max(self.clock[0], self.until)
            self.close()
        return self.lock.acquire(blocking, timeout)

    def __enter__(self) -> Any:
        self.acquire()
        return self

    def __exit__(self, *args: Any) -> None:
        self.lock.release()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.lock, name)


class DeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_lease_preserve_reserve(self) -> None:
        from runtime.platform.session_backend import CapabilityReport, Capability, CapabilityLevel
        for stage in ('scan', 'identity', 'lease'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder)
                with git_environment(scratch):
                    workspace, _, _ = stale_clone(scratch)
                    clock = [0.0]
                    detect = adapters.PersistentWorkspaceSetup.detect_repo_names
                    repository = adapters._repo_refresh_repository
                    def scan(path: Path) -> list[str]:
                        names = detect(path)
                        if stage == 'scan':
                            clock[0] = 18.0
                        return names
                    def identity(path: Path) -> dict:
                        value = repository(path)
                        if stage == 'identity':
                            clock[0] = 18.0
                        return value
                    class Cancel(threading.Event):
                        def wait(self, timeout: float | None = None) -> bool:
                            clock[0] += timeout
                            return False
                    report = CapabilityReport('synthetic', '1',
                        {Capability.KILLS_TREE_GUARANTEED: CapabilityLevel.GUARANTEED})
                    supervisor = SimpleNamespace(probe=lambda: report)
                    work = []
                    with adapters._repo_refresh_lease(workspace/'repos'/'sample',
                            deadline=time.monotonic()+2, cancel_requested=None), patch.object(
                            adapters, 'time', SimpleNamespace(monotonic=lambda: clock[0])), patch.object(
                            adapters.PersistentWorkspaceSetup, 'detect_repo_names', scan), patch.object(
                            adapters, '_repo_refresh_repository', identity):
                        results = adapters._repo_refresh_batch(workspace, object(), supervisor, 30.0, Cancel(), work)
                    self.assertEqual(results, {'sample': False})
                    self.assertEqual(work, [])
                    self.assertAlmostEqual(clock[0], 18.0, places=6)

    async def test_command_boundaries_keep_original_closure_budget(self) -> None:
        await self.cases(('before_intent', 'intent', 'attempted', 'before_start', 'started',
                         'running', 'late_reap', 'early_eof', 'capture_error',
                         'consumed', 'finished', 'worker_returned', 'outer_closed', 'closed',
                         'after_fetch', 'after_merge', 'before_submodule',
                         'sqlite_opened', 'sqlite_intent', 'sqlite_attempted', 'sqlite_started',
                         'sqlite_consumed', 'sqlite_finished', 'sqlite_worker_returned',
                         'sqlite_outer_closed', 'sqlite_closed', 'sqlite_five_seconds'))

    async def test_exhausted_reserve_and_unproven_end_still_refuse(self) -> None:
        await self.cases(('long_lock', 'unproven', 'hard_deadline',
                         'sqlite_long_lock', 'sqlite_cancel', 'sqlite_expired',
                         'sqlite_deadline', 'sqlite_scope_error'), refused=True)

    async def cases(self, cases: tuple[str, ...], *, refused: bool = False) -> None:
        selected = os.environ.get('HAPPYRANCH_TEST_REPO_DEADLINE_CASE')
        if selected is not None:
            self.assertIn(selected, cases)
            await self.deadline_case(selected, refused=refused)
            return
        # Match the owning startup suite's per-case source-compilation isolation.
        def run_case(case: str) -> Any:
            return subprocess.run([sys.executable, '-B', '-W', 'ignore::ResourceWarning',
                '-m', 'unittest', self.id(), '-v'], capture_output=True, text=True, timeout=20,
                env=dict(os.environ, HAPPYRANCH_TEST_REPO_DEADLINE_CASE=case))
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(run_case, cases))
        for case, result in zip(cases, results, strict=True):
            with self.subTest(boundary=case):
                self.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr[-8000:])

    async def deadline_case(self, boundary: str, *, refused: bool = False) -> None:
        from dataclasses import replace
        from runtime.orchestrator.launch_refusals import settle_refusal
        from runtime.platform.session_backend import CleanupStatus
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with git_environment(scratch):
                generated, _, _ = stale_clone(scratch)
                async with fixture(scratch/'org') as (org, _):
                    workspace = org.root/'workspaces'/'worker'
                    (generated/'repos').rename(workspace/'repos')
                    if boundary == 'before_submodule':
                        git(workspace/'repos'/'sample', 'config', 'submodule.recurse', 'true')
                    org.db.insert_task(TaskRecord(id='TASK-deadline', brief='Synthetic deadline',
                        assigned_agent='worker', team='retiring'))
                    observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
                    org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
                    owner = TaskInvocation(org.orchestrator, org.db.get_task('TASK-deadline'), 'worker', 'deadline-sid')
                    owner.prepare()
                    clock, fired, launches, reaps, stops = [0.0], [], [], [], []
                    kill_charged = False
                    lock = DeadlineLock(org.db._lock, clock)
                    sqlite_case = boundary.startswith('sqlite_')
                    sqlite_phase = boundary.removeprefix('sqlite_')
                    if sqlite_phase in {'five_seconds', 'long_lock'}:
                        sqlite_phase = 'finished'
                    elif sqlite_phase in {'cancel', 'expired', 'deadline', 'scope_error'}:
                        sqlite_phase = 'intent'
                    sqlite_holder = None
                    sqlite_release = threading.Event()
                    sqlite_waits, restored, transactions, sql, scope_errors = [], [], [], [], []
                    previous_timeout = org.db._conn.execute('PRAGMA busy_timeout').fetchone()[0]
                    self.assertEqual(org.db._conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
                    org.db._conn.set_trace_callback(sql.append)
                    emit = adapters._RepoPreparationEvidence.emit
                    revalidate = adapters._RepoPreparationEvidence.revalidate
                    close = adapters._repo_close_preparation
                    record = adapters._repo_native_record
                    child = adapters._repo_refresh_child
                    read = os.read
                    descriptors = set()

                    def sqlite_fault(evidence: Any, phase: str) -> None:
                        nonlocal sqlite_holder
                        if not sqlite_case or phase != sqlite_phase or fired:
                            return
                        fired.append(boundary)
                        clock[0] = (18.1 if phase in {'opened', 'intent', 'attempted'} else 20.0)
                        if phase in {'finished', 'worker_returned', 'outer_closed', 'closed'}:
                            charge_kill()
                        if boundary == 'sqlite_deadline':
                            clock[0] = 29.95
                        connection = sqlite3.connect(str(org.db.db_path), check_same_thread=False)
                        connection.execute('BEGIN IMMEDIATE')
                        started = time.monotonic()
                        duration = (5.0 if boundary == 'sqlite_five_seconds' else
                                    6.0 if boundary == 'sqlite_long_lock' else .3)

                        def release() -> None:
                            try:
                                if boundary == 'sqlite_cancel':
                                    sqlite_release.wait(.1)
                                    evidence.cancel_requested.set()
                                sqlite_release.wait(max(0.0, duration - (time.monotonic() - started)))
                                elapsed = time.monotonic() - started
                                clock[0] += elapsed
                                if boundary == 'sqlite_expired':
                                    clock[0] = 30.1
                                sqlite_waits.append(elapsed)
                                connection.rollback()
                            finally:
                                connection.close()
                        sqlite_holder = threading.Thread(target=release)
                        sqlite_holder.start()

                    def check_restored() -> None:
                        restored.append(org.db._conn.execute('PRAGMA busy_timeout').fetchone()[0])
                        transactions.append(org.db._conn.in_transaction)

                    def charge_kill() -> None:
                        nonlocal kill_charged
                        if not kill_charged:
                            clock[0] += 2.25  # Full TERM/KILL plus Linux exit capture.
                            if lock.holder is not None and not lock.release_holder.is_set():
                                # Charge the entire DB wait in addition to cleanup.
                                lock.until += 2.25
                            kill_charged = True

                    def fault(at: str) -> None:
                        if at != boundary or fired:
                            return
                        fired.append(at)
                        clock[0] = (30.1 if at == 'hard_deadline' else
                            18.1 if at in {'before_intent', 'intent', 'attempted', 'before_start'} else
                            30.0 - adapters._REPO_REFRESH_FINISH_SECONDS)
                        if at in {'finished', 'long_lock', 'worker_returned', 'outer_closed', 'closed',
                                  'after_fetch', 'after_merge', 'before_submodule'}:
                            charge_kill()
                        if at not in {'before_intent', 'unproven', 'hard_deadline'}:
                            lock.hold(11.0 if at == 'long_lock' else 5.0)

                    def observed_read(descriptor: int, size: int) -> bytes:
                        if descriptor in descriptors and not fired and boundary in {'early_eof', 'capture_error'}:
                            fault(boundary)
                            if boundary == 'capture_error':
                                raise OSError('synthetic capture failure')
                            return b''
                        return read(descriptor, size)

                    def observed_emit(evidence: Any, phase: str, **facts: Any) -> int:
                        if phase == 'finished':
                            fault('finished')
                            fault('long_lock')
                        if phase in {'worker_returned', 'outer_closed'}:
                            fault(phase)
                        result = emit(evidence, phase, **facts)
                        if phase in {'intent', 'attempted', 'started', 'consumed'}:
                            fault(phase)
                        if phase == 'finished' and facts.get('command') in {'fetch', 'merge'}:
                            fault('after_' + facts['command'])
                        # Reach closing records with an incomplete first identity.
                        if phase == 'finished' and (boundary in {'worker_returned', 'outer_closed', 'closed'}
                                or sqlite_case and sqlite_phase in {'worker_returned', 'outer_closed', 'closed'}):
                            clock[0] = 18.1
                        return result

                    def observed_revalidate(evidence: Any) -> None:
                        revalidate(evidence)
                        fault('before_intent')

                    def observed_record(invocation: Any, evidence: Any, body: dict) -> int:
                        sqlite_fault(evidence, body['phase'])
                        try:
                            return record(invocation, evidence, body)
                        finally:
                            if sqlite_case and fired and body['phase'] == sqlite_phase:
                                check_restored()

                    def observed_close(*args: Any) -> bool:
                        sqlite_fault(args[1], 'closed')
                        fault('closed')
                        try:
                            return close(*args)
                        finally:
                            if sqlite_case and fired and sqlite_phase == 'closed':
                                check_restored()

                    def observed_child(repo: Path, arguments: list[str], **kwargs: Any) -> Any:
                        if arguments[0] == 'submodule':
                            fault('before_submodule')
                        return child(repo, arguments, **kwargs)

                    class Backend(MacOSProcessGroupBackend):
                        def prepare(self, request: Any, policy: Any) -> Any:
                            pending = super().prepare(request, policy)
                            fault('before_start')
                            fault('hard_deadline')
                            return pending

                        def launch(self, pending: Any, spec: Any) -> Any:
                            running = super().launch(pending, spec)
                            launches.append(clock[0])
                            descriptors.update(pipe.fileno() for pipe in
                                (running.process.stdout, running.process.stderr) if pipe is not None)
                            evidence = adapters._repo_preparation.get()
                            poll = running.process.poll
                            wait = running.process.wait
                            def observed_wait(timeout: float | None = None) -> Any:
                                if boundary == 'late_reap' and kill_charged and not reaps:
                                    # Native stop is proven; direct-child consumption is .05s late.
                                    reaps.append(timeout)
                                    if timeout is not None and timeout < 0.05:
                                        raise subprocess.TimeoutExpired('synthetic late reap', timeout)
                                    clock[0] += 0.05
                                return wait(timeout=timeout)
                            def observed_poll() -> Any:
                                if boundary in {'running', 'late_reap'} and not fired:
                                    fault(boundary)
                                    return None
                                if boundary in {'early_eof', 'capture_error'} and not evidence.cancellation.cancelled:
                                    return None
                                return poll()
                            running.process.poll = observed_poll
                            running.process.wait = observed_wait
                            return running

                        def finish(self, *args: Any, **kwargs: Any) -> Any:
                            if adapters._repo_preparation.get().cancellation.cancelled:
                                stops.append(clock[0])
                            receipt = super().finish(*args, **kwargs)
                            if fired and (sqlite_case or boundary in {'started', 'running', 'late_reap', 'early_eof',
                                                      'capture_error', 'consumed'}):
                                charge_kill()
                            if boundary == 'unproven':
                                fault('unproven')
                                return replace(receipt, quiescent=False, cleanup_status=CleanupStatus.INCOMPLETE)
                            return receipt

                    supervisor = build_default_host_supervisor(backend=Backend())
                    read_budget = org.db._memory_collection_read_budget
                    @contextmanager
                    def observed_budget(**kwargs: Any) -> Iterator[None]:
                        if (boundary == 'sqlite_scope_error' and fired and not scope_errors
                                and org.db._conn.in_transaction):
                            scope_errors.append(True)
                            raise RuntimeError('synthetic read-budget entry failure')
                        with read_budget(**kwargs):
                            yield
                    result, error = None, None
                    try:
                        with patch.object(org.db, '_lock', lock), patch.object(adapters, 'time',
                                SimpleNamespace(monotonic=lambda: clock[0], sleep=time.sleep)), patch.object(
                                adapters._RepoPreparationEvidence, 'emit', observed_emit), patch.object(
                                adapters._RepoPreparationEvidence, 'revalidate', observed_revalidate), patch.object(
                                adapters, '_repo_close_preparation', observed_close), patch.object(
                                adapters, '_repo_native_record', observed_record), patch.object(
                                adapters, '_repo_refresh_child', observed_child), patch.object(
                                org.db, '_memory_collection_read_budget', observed_budget), patch.object(
                                os, 'read', observed_read):
                            try:
                                result = adapters.refresh_workspace_repos(workspace, preparation=owner,
                                    host_supervisor=supervisor, _deadline=30.0)
                            except (OSError, RuntimeError) as exc:
                                error = type(exc).__name__
                    finally:
                        lock.close()
                        sqlite_release.set()
                        if sqlite_holder is not None:
                            sqlite_holder.join(2)
                            self.assertFalse(sqlite_holder.is_alive())
                        org.db._conn.set_trace_callback(None)
                    history = org.db.repository_preparation_history_uncommitted('TASK-deadline')
                    phases = Counter(row['event']['phase'] for row in history)
                    self.assertEqual(fired, [boundary], (boundary, error, phases))
                    if sqlite_case:
                        self.assertEqual(restored, [previous_timeout], sql)
                        self.assertEqual(transactions, [False], sql)
                        self.assertEqual(len(sqlite_waits), 1)
                        if boundary != 'sqlite_deadline':
                            self.assertGreaterEqual(sqlite_waits[0], .25)
                        if boundary == 'sqlite_cancel':
                            self.assertIsNotNone(error)
                            self.assertEqual(phases['intent'], 0, 'cancel while waiting must stop fresh admission')
                            self.assertEqual(launches, [])
                        if boundary == 'sqlite_expired':
                            self.assertEqual(phases['intent'], 0, 'expiry while waiting must stop fresh admission')
                        if boundary == 'sqlite_deadline':
                            waits = [int(statement.split('=')[1]) for statement in sql
                                     if statement.startswith('PRAGMA busy_timeout=')]
                            self.assertTrue(any(0 <= value <= 50 for value in waits), waits)
                            self.assertEqual(phases['intent'], 0)
                        if boundary == 'sqlite_scope_error':
                            self.assertEqual(scope_errors, [True])
                            self.assertEqual(phases['intent'], 0)
                        if boundary == 'sqlite_long_lock':
                            self.assertEqual(phases['finished'], 0)
                            self.assertIn('PRAGMA busy_timeout=5500', sql)
                    if boundary == 'late_reap':
                        self.assertEqual(len(reaps), 1)
                        self.assertGreaterEqual(reaps[0], 0.05, 'stopped child needs its late consuming wait')
                    if refused:
                        self.assertTrue(settle_refusal(owner, OSError('synthetic refusal'), prepared=True))
                        self.assertEqual(org.db.get_task('TASK-deadline').status, TaskStatus.FAILED)
                        self.assertTrue(any(not e.closed or e.uncertain for e in owner._repository_preparations.values()))
                    else:
                        self.assertIsNone(error, (boundary, phases))
                        self.assertEqual(result, {'sample': False}, boundary)
                        self.assertTrue(all(e.closed and not e.uncertain for e in owner._repository_preparations.values()),
                            (boundary, phases))
                        self.assertEqual(phases['attempted'], phases['consumed'], (boundary, phases))
                        self.assertEqual(phases['consumed'], phases['finished'], (boundary, phases))
                        self.assertLess(clock[0], 30.0, boundary)
                        if boundary not in {'before_intent', 'intent', 'attempted', 'before_start'}:
                            self.assertTrue(kill_charged, boundary)
                            self.assertGreaterEqual(clock[0], 20.35 if sqlite_case else 27.25, boundary)
                            if boundary == 'sqlite_five_seconds':
                                self.assertGreaterEqual(clock[0], 27.25)
                        if boundary in {'running', 'late_reap', 'early_eof', 'capture_error'}:
                            self.assertTrue(stops, boundary)
                            self.assertLessEqual(max(stops), 20.0)
                        if boundary not in {'after_fetch', 'after_merge', 'before_submodule'}:
                            self.assertLessEqual(len(launches), 1, 'cutoff must stop the next child before its intent')
                        commands = [row['event']['command'] for row in history if row['event']['phase'] == 'attempted']
                        if boundary == 'after_fetch':
                            self.assertNotIn('merge', commands)
                        if boundary in {'after_merge', 'before_submodule'}:
                            self.assertIn('merge', commands)
                            self.assertNotIn('submodule', commands)
                        self.assertTrue(owner.commit(), 'proven original closure must allow ordinary task admission')


# Faults occur in an owned Git child's tail, after real Git exits successfully.
# Product observations, supervisor, journal, owner and closure are unpatched.
WRAPPER = '''#!{python}
import json, os, pathlib, subprocess, sys
root = pathlib.Path(__file__).parent
args = sys.argv[1:]
with (root/'calls').open('a') as stream:
    stream.write(json.dumps(args)+'\\n')
control = json.loads((root/'control').read_text())
def command_args(values):
    return [v for v in values if v not in ('--no-optional-locks', '--no-lazy-fetch')]
command = command_args(args)
calls = [json.loads(line) for line in (root/'calls').read_text().splitlines()]
matches = sum(command_args(a) == command for a in calls)
if command == control.get('trigger') and matches == control.get('nth', 1):
    result = subprocess.run(['/usr/bin/git', *args])
    if result.returncode == 0:
        action = control['action']
        if action == 'config':
            subprocess.run(['/usr/bin/git', 'config', 'merge.ff', 'false'], check=True)
        elif action == 'head':
            subprocess.run(['/usr/bin/git', 'update-ref', 'refs/heads/main', control['old']], check=True)
        elif action == 'branch':
            subprocess.run(['/usr/bin/git', 'symbolic-ref', 'HEAD', 'refs/heads/other'], check=True)
        elif action == 'transport':
            pathlib.Path('.git/remotes/origin').write_text('URL: '+control['other']+'\\n')
        (root/'fired').write_text(action)
    sys.exit(result.returncode)
os.execv('/usr/bin/git', ['git', *args])
'''


class RepoRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_hold_before_closure_defers_lease_error_and_pauses(self) -> None:
        if not isolated(self):
            return
        await self.held_lease_tail()

    async def test_hold_before_closure_missing_proof_stays_unknown(self) -> None:
        if not isolated(self):
            return
        await self.held_lease_tail('open_interval')

    async def test_hold_before_closure_unknown_cleanup_stays_unknown(self) -> None:
        if not isolated(self):
            return
        await self.held_lease_tail('cleanup_unavailable')

    async def held_lease_tail(self, fault: str | None = None) -> None:
        from runtime.orchestrator.run_step import run_step_impl
        from runtime.orchestrator.task_pause import current_invocation, settle_live
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with git_environment(scratch):
                generated, _, _ = stale_clone(scratch)
                async with fixture(scratch/'org') as (org, _):
                    workspace = org.root/'workspaces'/'worker'
                    (generated/'repos').rename(workspace/'repos')
                    git(workspace, 'clone', str(scratch/'origin.git'), str(workspace/'repos'/'second'))
                    org.db.insert_task(TaskRecord(id='TASK-root', brief='Synthetic held parent',
                        status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED,
                        assigned_agent='manager', team='retiring'))
                    child = TaskRecord(id='TASK-refused', parent_task_id='TASK-root',
                        brief='Synthetic held child', assigned_agent='worker', team='retiring')
                    org.db.insert_task(child)
                    observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
                    org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
                    supervisor = build_default_host_supervisor(backend=MacOSProcessGroupBackend())
                    original_lease, original_complete = adapters._repo_refresh_lease, adapters._repo_refresh_complete
                    released, owners = [], []

                    @contextmanager
                    def lease(*args: Any, **kwargs: Any) -> Iterator[Any]:
                        with original_lease(*args, **kwargs) as held:
                            yield held
                        released.append(args[0])
                        if len(released) % 2 == 1:
                            raise OSError('synthetic lease-release refusal')

                    def complete(preparation: Any, results: dict, work: list) -> dict:
                        org.db._task_pause_store.control('TASK-root', held=True, expected_generation=0,
                            actor='founder', sessions=org.sessions)
                        return original_complete(preparation, results, work)

                    def body(*args: Any, **kwargs: Any) -> None:
                        owner = current_invocation()
                        owners.append(owner)
                        adapters.refresh_workspace_repos(workspace, preparation=owner, host_supervisor=supervisor)
                        self.fail('the real lease error must reach the original run_step tail')

                    def tail(invocation: TaskInvocation, **kwargs: Any) -> None:
                        if fault == 'open_interval':
                            invocation._repository_effect_intervals.append(dict(
                                id=len(invocation._repository_effect_intervals), kind='native', closed=False, failed=False))
                        elif fault == 'cleanup_unavailable':
                            kwargs['cleanup'] = SimpleNamespace(kind='unknown',
                                reason='synthetic independently unavailable cleanup', processes=[])
                        return settle_live(invocation, **kwargs)

                    error = None
                    with patch.object(adapters, '_repo_refresh_lease', lease), patch.object(
                            adapters, '_repo_refresh_complete', complete), patch(
                            'runtime.orchestrator.run_step._run_step_body', body), patch(
                            'runtime.orchestrator.task_pause.settle_live', tail):
                        try:
                            run_step_impl(org.orchestrator, child.id)
                        except (OSError, RuntimeError) as exc:
                            error = exc
                    history = org.db.repository_preparation_history_uncommitted(child.id)
                    self.assertEqual(Counter(v['event']['phase'] for v in history)['closed'], 2,
                        f'Pause before closure must preserve both original finishing receipt streams: {error!r}; '
                        f'{Counter(v["event"]["phase"] for v in history)}; {owners[0].preparation_cause}')
                    self.assertIsNone(error, 'the held original lease OSError must be handled by production')
                    self.assertEqual(len(released), 2)
                    self.assertEqual(org.db.get_task(child.id).status, TaskStatus.PENDING)
                    self.assertEqual(org.db.get_task(child.id).orchestration_step_count, child.orchestration_step_count)
                    self.assertIsNone(org.db.get_task(child.id).current_session_id)
                    self.assertFalse(owners[0].launch_observed or owners[0].attempt_committed or owners[0].admitted)
                    self.assertEqual(org.db.execute("SELECT COUNT(*) FROM audit_log WHERE task_id=? "
                        "AND action='task_native_launch_boundary'", (child.id,)).fetchone()[0], 0)
                    store = org.db._task_pause_store
                    pause = store.projection('TASK-root')
                    self.assertTrue(pause['held'])
                    self.assertEqual(pause['control_state'], 'pausing' if fault else 'paused', pause)
                    self.assertEqual(pause['evidence_complete'], fault is None)
                    self.assertEqual(bool(pause['blockers']), fault is not None)
                    if fault:
                        self.assertTrue(any(b['kind'] == 'unknown' for b in pause['blockers']))
                    else:
                        with patch('runtime.orchestrator.run_step._run_step_body', body):
                            run_step_impl(org.orchestrator, child.id)
                        self.assertEqual(len(owners), 1, 'hold must veto a fresh preparation')
                        self.assertEqual(org.db.repository_preparation_history_uncommitted(child.id), history)
                        # Resume creates a fresh owner and ordinary refusal accounting.
                        store.control('TASK-root', held=False, expected_generation=1,
                            actor='founder', sessions=org.sessions)
                        with patch.object(adapters, '_repo_refresh_lease', lease), patch(
                                'runtime.orchestrator.run_step._run_step_body', body):
                            run_step_impl(org.orchestrator, child.id)
                        self.assertEqual(len(owners), 2)
                        self.assertNotEqual(owners[0].identity, owners[1].identity)
                        self.assertEqual(org.db.get_task(child.id).status, TaskStatus.FAILED)
                        self.assertEqual(org.db.execute("SELECT COUNT(*) FROM audit_log WHERE task_id=? "
                            "AND action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'",
                            (child.id,)).fetchone()[0], 1)

    async def test_refused_tail_retains_unknown_without_positive_closure(self) -> None:
        if not isolated(self):
            return
        from runtime.orchestrator.launch_refusals import settle_refusal
        from runtime.orchestrator.task_pause import release_live, settle_live
        for fault in ('possible_launch', 'launch_observed', 'unclosed', 'missing', 'unreadable',
                      'cleanup_live', 'cleanup_unavailable', 'running_job'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder)
                with git_environment(scratch):
                    generated, _, _ = stale_clone(scratch)
                    async with fixture(scratch/'org') as (org, _):
                        workspace = org.root/'workspaces'/'worker'
                        (generated/'repos').rename(workspace/'repos')
                        org.db.insert_task(TaskRecord(id='TASK-root', brief='Synthetic held parent',
                            status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED,
                            assigned_agent='manager', team='retiring'))
                        org.db.insert_task(TaskRecord(id='TASK-refused', parent_task_id='TASK-root',
                            brief='Synthetic refused child', assigned_agent='worker', team='retiring'))
                        observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
                        org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
                        owner = TaskInvocation(org.orchestrator, org.db.get_task('TASK-refused'), 'worker', 'refused-sid')
                        owner.prepare()
                        supervisor = build_default_host_supervisor(backend=MacOSProcessGroupBackend())
                        adapters.refresh_workspace_repos(workspace, preparation=owner, host_supervisor=supervisor)
                        self.assertTrue(settle_refusal(owner, OSError('synthetic refusal'), prepared=True))
                        cleanup = None
                        if fault == 'possible_launch':
                            owner.attempt_committed = owner.unsettled = True
                        elif fault == 'launch_observed':
                            owner.launch_observed = True
                        elif fault in {'unclosed', 'missing'}:
                            org.db._conn.execute("DELETE FROM audit_log WHERE task_id='TASK-refused' "
                                "AND action='repository_preparation'" +
                                (" AND json_extract(payload,'$.phase')='closed'" if fault == 'unclosed' else ''))
                            org.db._conn.commit()
                        elif fault == 'cleanup_live':
                            cleanup = SimpleNamespace(kind='unknown', reason='synthetic live cleanup', processes=['synthetic-process'])
                        elif fault == 'cleanup_unavailable':
                            cleanup = SimpleNamespace(kind='unknown', reason='synthetic unavailable cleanup', processes=[])
                        elif fault == 'running_job':
                            org.db.insert_job(JobRecord(id='JOB-synthetic', task_id='TASK-refused', agent_name='worker',
                                title='Synthetic running row', rationale='', script_text='true',
                                interpreter=JobInterpreter.BASH, status=JobStatus.RUNNING, created_at='2026-11-24T00:00:00Z'))
                        if fault == 'unreadable':
                            org.db._conn.set_authorizer(lambda action, table, *_: sqlite3.SQLITE_DENY
                                if action == sqlite3.SQLITE_READ and table == 'audit_log' else sqlite3.SQLITE_OK)
                        try:
                            # Reach the genuine tail after removal from the producer registry.
                            with patch('runtime.orchestrator.task_pause.settle_live'):
                                release_live(owner, failed=True)
                            settle_live(owner, failed=True, cleanup=cleanup)
                        finally:
                            org.db._conn.set_authorizer(None)
                        store = org.db._task_pause_store
                        store.control('TASK-root', held=True, expected_generation=0, actor='founder', sessions=org.sessions)
                        pause = store.projection('TASK-root')
                        self.assertEqual(pause['control_state'], 'pausing', pause)
                        self.assertFalse(pause['evidence_complete'])
                        self.assertTrue(any(b['kind'] == 'unknown' for b in pause['blockers']))
                        self.assertTrue(pause['held'])

    async def test_refused_lease_tail_closes_every_repository_and_pauses(self) -> None:
        if not isolated(self):
            return
        from runtime.orchestrator.run_step import run_step_impl
        from runtime.orchestrator.task_pause import current_invocation, settle_live
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with git_environment(scratch):
                generated, _, _ = stale_clone(scratch)
                async with fixture(scratch/'org') as (org, _):
                    workspace = org.root/'workspaces'/'worker'
                    (generated/'repos').rename(workspace/'repos')
                    git(workspace, 'clone', str(scratch/'origin.git'), str(workspace/'repos'/'second'))
                    org.db.insert_task(TaskRecord(id='TASK-root', brief='Synthetic parent',
                        status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED,
                        assigned_agent='manager', team='retiring'))
                    org.db.insert_task(TaskRecord(id='TASK-refused', parent_task_id='TASK-root',
                        brief='Synthetic refusal', assigned_agent='worker', team='retiring'))
                    observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
                    org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
                    supervisor = build_default_host_supervisor(backend=MacOSProcessGroupBackend())
                    original_lease = adapters._repo_refresh_lease
                    released = []
                    owners = []

                    @contextmanager
                    def lease(*args: Any, **kwargs: Any) -> Iterator[Any]:
                        with original_lease(*args, **kwargs) as held:
                            yield held
                        released.append(args[0])
                        if len(released) == 1:
                            raise OSError('synthetic lease-release refusal')

                    def body(*args: Any, **kwargs: Any) -> None:
                        owner = current_invocation()
                        owners.append(owner)
                        adapters.refresh_workspace_repos(workspace, preparation=owner, host_supervisor=supervisor)
                        self.fail('lease refusal must reach the native refusal boundary')

                    def held_tail(invocation: TaskInvocation, **kwargs: Any) -> None:
                        org.db._task_pause_store.control('TASK-root', held=True, expected_generation=0,
                            actor='founder', sessions=org.sessions)
                        return settle_live(invocation, **kwargs)

                    with patch.object(adapters, '_repo_refresh_lease', lease), patch(
                            'runtime.orchestrator.run_step._run_step_body', body), patch(
                            'runtime.orchestrator.task_pause.settle_live', held_tail):
                        run_step_impl(org.orchestrator, 'TASK-refused')
                    owner = owners[0]
                    self.assertEqual(org.db.get_task('TASK-refused').status, TaskStatus.FAILED)
                    self.assertFalse(owner.launch_observed)
                    self.assertEqual(len(released), 2, 'one lease failure must not abandon later original tails')
                    history = org.db.repository_preparation_history_uncommitted('TASK-refused')
                    self.assertEqual(Counter(v['event']['phase'] for v in history)['closed'], 2)
                    self.assertTrue(all(owner.move_reservation.repository_obligations.values()))
                    store = org.db._task_pause_store
                    pause = store.projection('TASK-root')
                    self.assertEqual(pause['control_state'], 'paused', pause)
                    self.assertTrue(pause['evidence_complete'])
                    self.assertEqual(pause['blockers'], [])
                    self.assertTrue(pause['held'])
                    self.assertIsNone(org.db.get_task('TASK-refused').current_session_id)

    async def refresh(self, case: str, *, control: dict | None = None,
                      recursive: bool = False) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with git_environment(scratch):
                generated, old, target = stale_clone(scratch)
                async with fixture(scratch/'org') as (org, _):
                    workspace = org.root/'workspaces'/'worker'
                    (generated/'repos').rename(workspace/'repos')
                    clone = workspace/'repos'/'sample'
                    if case in {'equal', 'legacy_equal'}:
                        git(clone, 'fetch', 'origin')
                        git(clone, 'merge', '--ff-only', target)
                    elif case == 'diverged':
                        git(clone, 'config', 'user.name', 'Synthetic Refresh')
                        git(clone, 'config', 'user.email', 'refresh@example.invalid')
                        (clone/'local').write_text('local\n')
                        git(clone, 'add', 'local')
                        git(clone, 'commit', '-m', 'local')
                    if recursive:
                        git(clone, 'config', 'submodule.recurse', 'true')
                    if case == 'legacy_equal':
                        git(clone, 'config', '--unset-all', 'remote.origin.url')
                        (clone/'.git'/'remotes').mkdir()
                        (clone/'.git'/'remotes'/'origin').write_text('URL: '+str(scratch/'origin.git')+'\n')
                        git(scratch, 'clone', '--bare', str(scratch/'origin.git'), str(scratch/'other.git'))
                    if control and control['action'] == 'branch':
                        git(clone, 'update-ref', 'refs/heads/other', target)
                    before = git(clone, 'rev-parse', 'HEAD')
                    binary = scratch/'bin'
                    binary.mkdir()
                    settings = dict(control or {}, old=old, other=str(scratch/'other.git'))
                    if 'trigger' in settings:
                        settings['trigger'] = [target if part == 'TARGET' else part for part in settings['trigger']]
                    (binary/'control').write_text(json.dumps(settings))
                    (binary/'git').write_text(WRAPPER.format(python=sys.executable))
                    (binary/'git').chmod(0o700)
                    os.environ['PATH'] = str(binary)+os.pathsep+os.environ['PATH']
                    org.db.insert_task(TaskRecord(id='TASK-refresh', brief='Synthetic refresh',
                        assigned_agent='worker', team='retiring'))
                    observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
                    org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
                    owner = TaskInvocation(org.orchestrator, org.db.get_task('TASK-refresh'), 'worker', 'refresh-sid')
                    owner.prepare()
                    receipts = []
                    supervisor = build_default_host_supervisor(backend=MacOSProcessGroupBackend(), publisher=receipts.append)
                    result = adapters.refresh_workspace_repos(workspace, preparation=owner, host_supervisor=supervisor)
                    calls = [json.loads(line) for line in (binary/'calls').read_text().splitlines()]
                    history = org.db.repository_preparation_history_uncommitted('TASK-refresh')
                    self.assertEqual(len(receipts), len(calls))
                    self.assertTrue(all(r.quiescent is True for r in receipts))
                    self.assertTrue(owner._repository_preparations)
                    self.assertTrue(all(e.closed and not e.uncertain for e in owner._repository_preparations.values()))
                    self.assertEqual(Counter(r['event']['phase'] for r in history),
                        Counter(dict.fromkeys(('intent', 'attempted', 'started', 'consumed', 'finished'), len(calls)))
                        + Counter(dict.fromkeys(('opened', 'worker_returned', 'outer_closed', 'closed'), 1)))
                    return dict(result=result, calls=[[v for v in a if v not in
                        ('--no-optional-locks', '--no-lazy-fetch')] for a in calls],
                        before=before, after=git(clone, 'rev-parse', 'HEAD'), target=target,
                        fired=(binary/'fired').read_text() if (binary/'fired').exists() else None)

    async def test_forward_call_budget(self) -> None:
        if not isolated(self):
            return
        row = await self.refresh('forward')
        self.assertEqual(row['result'], {'sample': True})
        self.assertEqual(row['after'], row['target'])
        self.assertEqual(len(row['calls']), 29)

    async def test_diverged_call_budget(self) -> None:
        if not isolated(self):
            return
        row = await self.refresh('diverged')
        self.assertEqual(row['result'], {'sample': False})
        self.assertEqual(row['after'], row['before'])
        self.assertEqual(len(row['calls']), 21)

    async def test_equal_target_skips_merge_and_submodule(self) -> None:
        if not isolated(self):
            return
        row = await self.refresh('equal', recursive=True)
        self.assertEqual(row['result'], {'sample': True})
        self.assertEqual(row['before'], row['after'])
        self.assertEqual(row['after'], row['target'])
        self.assertFalse(any(a[0] in {'merge', 'merge-base', 'submodule'} for a in row['calls']))
        self.assertEqual(len(row['calls']), 20)

    async def check_equal_window(self, action: str, trigger: list[str], nth: int = 1) -> None:
        row = await self.refresh('equal', control=dict(action=action, trigger=trigger, nth=nth))
        self.assertEqual(row['fired'], action)
        self.assertEqual(row['result'], {'sample': False})
        self.assertFalse(any(a[0] == 'merge' for a in row['calls']))

    async def test_equal_target_config_window(self) -> None:
        if not isolated(self):
            return
        await self.check_equal_window('config', ['cat-file', '-t', 'TARGET'])

    async def test_equal_target_head_window(self) -> None:
        if not isolated(self):
            return
        await self.check_equal_window('head', ['remote', 'get-url', '--all', 'origin'], 3)

    async def test_equal_target_branch_window(self) -> None:
        if not isolated(self):
            return
        await self.check_equal_window('branch', ['remote', 'get-url', '--all', 'origin'], 3)

    async def test_legacy_transport_change_is_detected(self) -> None:
        if not isolated(self):
            return
        row = await self.refresh('legacy_equal', control=dict(action='transport',
            trigger=['cat-file', '-t', 'TARGET']))
        self.assertEqual(row['fired'], 'transport')
        self.assertEqual(row['result'], {'sample': False})
        self.assertEqual(row['after'], row['before'])
        self.assertFalse(any(a[0] == 'merge' for a in row['calls']))


class IdentityTests(unittest.TestCase):
    def observe(self, repo: Path, arguments: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        self.calls.append(arguments)
        result = subprocess.run(['git', '--no-lazy-fetch', *arguments], cwd=repo,
            capture_output=True, timeout=5)
        if result.returncode != 0:
            raise subprocess.SubprocessError('repository_refresh_probe_unavailable')
        return result

    def identity(self, clone: Path) -> adapters._RepoRefreshIdentity:
        self.calls = []
        with patch.object(adapters, '_repo_refresh_observe', self.observe):
            return adapters._repo_refresh_identity(clone, deadline=time.monotonic()+10, cancel_requested=None)

    def test_identity_fields_and_call_budget(self) -> None:
        for object_format in ('sha1', 'sha256'):
            with self.subTest(object_format=object_format), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder)
                with git_environment(scratch):
                    os.environ['GIT_DEFAULT_HASH'] = object_format
                    workspace, old, _ = stale_clone(scratch)
                    clone = workspace/'repos'/'sample'
                    git(clone, 'branch', '-m', 'feature/refresh')
                    git(clone, 'config', 'branch.feature/refresh.merge', 'refs/heads/feature/refresh')
                    git(clone, 'update-ref', 'refs/remotes/origin/feature/refresh', old)
                    identity = self.identity(clone)
                    self.assertEqual(identity.branch_ref, 'refs/heads/feature/refresh')
                    self.assertEqual(identity.head, old)
                    self.assertEqual(identity.upstream, 'refs/remotes/origin/feature/refresh')
                    self.assertEqual(identity.object_format, object_format)
                    self.assertEqual(identity.config, subprocess.check_output(['git', 'config', '--includes', '--null',
                        '--show-scope', '--show-origin', '--get-regexp', adapters._repo_refresh_config_selector('feature/refresh')], cwd=clone))
                    self.assertEqual(identity.transport, subprocess.check_output(['git', 'remote', 'get-url', '--all', 'origin'], cwd=clone))
                    self.assertEqual(len(self.calls), 3)

    def test_identity_rejects_unusable_controls(self) -> None:
        for case in ('detached', 'unborn', 'missing_upstream', 'blob_head', 'blob_upstream', 'tag_head', 'wrong_mapping'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder)
                with git_environment(scratch):
                    workspace, old, _ = stale_clone(scratch)
                    clone = workspace/'repos'/'sample'
                    if case == 'detached':
                        git(clone, 'checkout', '--detach')
                    elif case == 'unborn':
                        git(clone, 'symbolic-ref', 'HEAD', 'refs/heads/unborn')
                    elif case == 'missing_upstream':
                        git(clone, 'update-ref', '-d', 'refs/remotes/origin/main')
                    elif case.startswith('blob_'):
                        blob = git(clone, 'rev-parse', 'HEAD:value.txt')
                        ref = 'refs/heads/main' if case == 'blob_head' else 'refs/remotes/origin/main'
                        # Git correctly disallows installing noncommits in heads;
                        # model on-disk corruption without a product test seam.
                        (clone/'.git'/ref).write_text(blob+'\n')
                    elif case == 'tag_head':
                        git(clone, '-c', 'user.name=Synthetic', '-c', 'user.email=refresh@example.invalid',
                            'tag', '-a', 'synthetic', '-m', 'tag', old)
                        (clone/'.git'/'refs/heads/main').write_text(git(clone, 'rev-parse', 'refs/tags/synthetic')+'\n')
                    elif case == 'wrong_mapping':
                        git(clone, 'config', '--add', 'remote.origin.fetch', '+refs/tags/*:refs/tags/*')
                    error, message = ((ValueError, 'repository_refresh_commit_unavailable')
                        if case in {'blob_head', 'tag_head'} else
                        (subprocess.SubprocessError, 'unsupported_refresh_configuration')
                        if case == 'wrong_mapping' else
                        (subprocess.SubprocessError, 'repository_refresh_probe_unavailable'))
                    with self.assertRaisesRegex(error, '^'+message+'$'):
                        self.identity(clone)

    def test_identity_preserves_type_only_head_admission(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with git_environment(scratch):
                workspace, _, _ = stale_clone(scratch)
                clone = workspace/'repos'/'sample'
                # The old admission checks HEAD's object type, not commit-body
                # validity. Do not turn a later Git failure into a no-effect skip.
                oid = subprocess.check_output(['git', 'hash-object', '--literally',
                    '-t', 'commit', '-w', '--stdin'], input=b'synthetic malformed commit\n', cwd=clone).decode().strip()
                (clone/'.git'/'refs/heads/main').write_text(oid+'\n')
                identity = self.identity(clone)
                self.assertEqual(identity.head, oid)
                self.assertEqual(identity.branch_ref, 'refs/heads/main')
                self.assertEqual(identity.upstream, 'refs/remotes/origin/main')
