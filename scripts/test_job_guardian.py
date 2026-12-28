"""Focused real-process job checks; outside the retired Python unit suite.

Run: uv run --frozen python -B -m unittest scripts.test_job_guardian -v
"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, asynccontextmanager
from collections.abc import AsyncIterator
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from runtime.daemon.job_fence_observation import observe_job_fences
from runtime.daemon.job_guardian import helper_argv, launch_observed, read_record, timeout_observed, write_record
from runtime.daemon.jobs_runner import run_job
from runtime.infrastructure.database import Database
from runtime.infrastructure.org_access_fence import OrgAccessFence, org_access_key
from runtime.models import JobInterpreter, JobRecord, JobStatus, TaskRecord, TaskStatus


ROOT = Path(__file__).resolve().parents[1]


class JobGuardianTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix='job-budget-')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.home = self.root / 'daemon'
        self.org = self.root / 'runtime/orgs/scratch'
        (self.org / 'jobs').mkdir(parents=True)
        (self.home / 'org-access-fences').mkdir(parents=True, mode=0o700)

    def run_script(self, script: str, budget: int | None) -> object:
        return asyncio.run(run_job(script_text=script, interpreter='bash', cwd=str(self.org),
            stdout_path=str(self.org / 'jobs/JOB-1.out'), stderr_path=str(self.org / 'jobs/JOB-1.err'),
            max_runtime_seconds=budget, publish=lambda _event: None))

    def test_unbounded_direct_launch_and_normal_exit(self) -> None:
        result = self.run_script('echo $$; echo unbounded; exit 7', None)
        self.assertEqual((result.status, result.exit_code, result.reason), ('completed', 7, None))
        self.assertIn('unbounded', result.stdout_head)
        self.assertFalse((self.org / 'jobs/JOB-1.err.timeout.json').exists())

    def test_bounded_normal_exit_without_exhaustion(self) -> None:
        result = self.run_script('echo normal; exit 0', 20)
        self.assertEqual((result.status, result.exit_code, result.reason), ('completed', 0, None))
        self.assertFalse(timeout_observed(str(self.org / 'jobs/JOB-1.err')))

    def test_daemon_and_guardian_report_same_timeout_even_zero_exit(self) -> None:
        result = self.run_script("trap 'exit 0' TERM; while :; do sleep .1; done", 1)
        self.assertEqual((result.status, result.reason), ('failed', 'timeout'))
        self.assertTrue(timeout_observed(str(self.org / 'jobs/JOB-1.err')))

    @unittest.skipUnless(sys.platform == 'linux', 'Linux process-state observation')
    def test_background_group_remains_bounded_after_script_exit(self) -> None:
        result = self.run_script(
            "python3 -c 'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)' & echo $!; exit 0", 1)
        self.assertEqual((result.status, result.reason), ('failed', 'timeout'))
        self.assertTrue(timeout_observed(str(self.org / 'jobs/JOB-1.err')))
        self.assertLess(result.duration_ms, 8000, 'guardian waited for the daemon fallback')
        pid = int(result.stdout_head.strip())
        try:
            state = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()[0]
        except FileNotFoundError:
            state = 'absent'
        self.assertIn(state, ('absent', 'Z'))

    @unittest.skipUnless(sys.platform == 'linux', 'Linux /proc demonstration')
    def test_parent_loss_group_kill_marker_and_boot_diagnostics(self) -> None:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        old_subreaper = ctypes.c_int()
        self.assertEqual(libc.prctl(37, ctypes.byref(old_subreaper), 0, 0, 0), 0)
        self.assertEqual(libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(lambda: libc.prctl(36, old_subreaper.value, 0, 0, 0))
        # The harness owns only this scratch flock. It launches the shipping
        # guardian exactly as run_job does, then is killed without cleanup.
        fence = self.home / 'org-access-fences' / (org_access_key(self.org) + '.lock')
        err = self.org / 'jobs/JOB-1.err'
        ready = self.root / 'pids.json'
        payload = """import json,os,signal,subprocess,sys,time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'],pass_fds=(int(sys.argv[2]),))
with open(sys.argv[1],'w') as stream: json.dump([os.getpid(),child.pid],stream)
time.sleep(60)
"""
        harness = """import fcntl,json,os,subprocess,sys,time
fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600)
fcntl.flock(fd,fcntl.LOCK_SH)
argv=[str(fd) if value=='FENCE_FD' else value for value in json.loads(sys.argv[2])]
child=subprocess.Popen(argv,pass_fds=(fd,),start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
print(child.pid,flush=True)
time.sleep(60)
"""
        argv = [*helper_argv(), '--seconds', '3', '--stderr-path', str(err), '--job-id', 'JOB-1',
                '--fence-fd', 'FENCE_FD', sys.executable, '-c', payload, str(ready), 'FENCE_FD']
        parent = subprocess.Popen([sys.executable, '-c', harness, str(fence), json.dumps(argv)],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(parent.stdout.close)
        pgid = int(parent.stdout.readline())

        owned_descendants = [pgid]
        def cleanup() -> None:
            if parent.poll() is None:
                parent.kill()
            parent.wait(timeout=5)
            for pid in owned_descendants:
                try:
                    if os.waitpid(pid, os.WNOHANG)[0] == 0:
                        os.kill(pid, signal.SIGKILL)
                        os.waitpid(pid, 0)
                except ChildProcessError:
                    pass

        self.addCleanup(cleanup)
        end = time.monotonic() + 2
        while not ready.exists() and time.monotonic() < end:
            time.sleep(.02)
        self.assertTrue(ready.exists(), 'job script did not start')
        pids = json.loads(ready.read_text())
        owned_descendants.extend(pids)
        inode = fence.stat().st_ino
        global_before = [line for line in Path('/proc/locks').read_text().splitlines() if f':{inode} ' in line]
        self.assertTrue(global_before, 'scratch flock not present before parent loss')
        # The script, not the guardian, must own the inherited fence.
        guardian_fd_locks = [p.read_text() for p in Path(f'/proc/{pgid}/fdinfo').iterdir()]
        self.assertFalse(any(f':{inode} ' in text for text in guardian_fd_locks))
        # An earlier external shutdown request must not cancel the independent
        # budget when the supervising parent then disappears.
        os.killpg(pgid, signal.SIGTERM)
        parent.kill()
        self.assertEqual(parent.wait(timeout=2), -signal.SIGKILL)
        self.assertFalse(timeout_observed(str(err)), 'parent loss consumed budget')
        holder = observe_job_fences(self.home, self.org, ['JOB-1'])
        self.assertEqual(holder.status, 'observed', holder)
        self.assertTrue({h.pid for h in holder.holders}.issuperset(pids), holder)
        self.assertTrue(all(h.pgid == pgid and h.age_seconds >= 0 for h in holder.holders))
        mixed = observe_job_fences(self.home, self.org, ['JOB-legacy', 'JOB-1'])
        self.assertEqual(mixed.status, 'unavailable')
        identity_path = Path(str(err) + '.process.json')
        identity_bytes = identity_path.read_bytes()
        identity = json.loads(identity_bytes)
        identity['start_ticks'] += 1
        identity_path.write_text(json.dumps(identity))
        reused = observe_job_fences(self.home, self.org, ['JOB-1'])
        self.assertEqual((reused.status, reused.holders), ('unavailable', []))
        identity_path.write_bytes(identity_bytes)
        mixed = observe_job_fences(self.home, self.org, ['JOB-2', 'JOB-1'])
        self.assertEqual(mixed.status, 'unavailable')
        self.assertTrue(mixed.holders, 'legacy identity hid a known blocker')

        # A separate boot observation uses real SQLite retained running rows,
        # then the actual jobs-show route and workflow hold evidence reader.
        db = Database(self.org / 'happyranch.db')
        self.addCleanup(db.close)
        db.insert_job(JobRecord(id='JOB-1', task_id='TASK-scratch', agent_name='builder',
            title='scratch budget', rationale='synthetic', script_text='sleep 60', interpreter='bash',
            status=JobStatus.RUNNING, max_runtime_seconds=3, created_at=datetime.now(timezone.utc).isoformat()))
        before = db.get_job('JOB-1').model_dump()
        self.assertEqual(db.recover_orphaned_running_jobs(now_iso='2026-01-01T00:00:00Z'), ['JOB-1'])
        from runtime.daemon.routes.jobs import get_job_route
        from runtime.daemon.org_integrity_monitor import runtime_key
        from runtime.daemon.workflow_setup_status import read_setup_status
        from runtime.daemon.routes.workflow_setup import _running_job_ids
        from runtime.daemon.job_guardian import write_record
        namespace = self.home / 'backups/workflow-sequential' / runtime_key(self.org.parent.parent) / 'scratch'
        namespace.mkdir(parents=True, mode=0o700)
        write_record(namespace / 'hold.json', dict(format='workflow-setup-hold@1',
            runtime_key=runtime_key(self.org.parent.parent), org_slug='scratch',
            reason='writer_exclusion_unproven', state='not_installed',
            attempt_time=datetime.now(timezone.utc).isoformat()))
        with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(self.home)):
            self.assertIsNone(_running_job_ids(None))
            self.assertIsNone(_running_job_ids(SimpleNamespace(db=db)))
            access = OrgAccessFence.acquire(self.org, deadline=time.monotonic()+.1)
            db._org_access_fence = access
            try:
                job_ids = _running_job_ids(SimpleNamespace(db=db))
                self.assertEqual(job_ids, ['JOB-1'])
                status = asyncio.run(get_job_route('scratch', 'JOB-1', SimpleNamespace(db=db, root=self.org), has_bearer=True))
                setup = read_setup_status(self.home, self.org.parent.parent, 'scratch', job_ids=job_ids)
            finally:
                del db._org_access_fence
                access.close()
        self.assertEqual(status['liveness'], 'job_liveness_unknown')
        self.assertTrue(status['fence_observation']['holders'])
        self.assertEqual(setup.reason, 'writer_exclusion_unproven')
        self.assertIn('JOB-1 PID=', setup.writer_blockers.detail)
        self.assertIn('PGID=', setup.writer_blockers.detail)
        lsof = subprocess.run(['lsof', '-p', ','.join(map(str, pids))], capture_output=True, text=True, timeout=2)
        self.assertEqual(lsof.returncode, 0, lsof.stderr)
        held_lines = [line for line in lsof.stdout.splitlines() if str(fence) in line]
        self.assertTrue(held_lines, 'lsof did not show inherited fence after parent loss')
        print(json.dumps(dict(stage='before_budget_after_parent_SIGKILL', parent_exit=-9,
            proc_locks_before_parent_loss=global_before, lsof_exit=lsof.returncode, lsof_fence=held_lines,
            job_status=status['fence_observation'], hold_reason=setup.writer_blockers.model_dump()), sort_keys=True))
        end = time.monotonic() + 9
        while time.monotonic() < end:
            live = []
            for pid in [pgid, *pids]:
                try:
                    if Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()[0] != 'Z':
                        live.append(pid)
                except FileNotFoundError:
                    pass
            if not live:
                break
            time.sleep(.05)
        self.assertFalse(live, f'whole original process group survived budget: {live}')
        self.assertTrue(timeout_observed(str(err)), 'external TERM disabled the independent timeout marker')
        marker = read_record(Path(str(err) + '.timeout.json'))
        self.assertEqual((marker['reason'], marker['max_runtime_seconds']), ('timeout', 3))
        # A real nonblocking EX attempt is stronger than global lock absence.
        fd = os.open(fence, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        global_after = [line for line in Path('/proc/locks').read_text().splitlines() if f':{inode} ' in line]
        self.assertFalse(global_after)
        after = observe_job_fences(self.home, self.org, ['JOB-1'])
        self.assertEqual(after.exhausted_jobs, ['JOB-1'])
        self.assertEqual(db.get_job('JOB-1').model_dump(), before, 'observation rewrote retained job')
        print(json.dumps(dict(stage='after_budget', proc_locks=global_after, exclusive_probe='acquired and closed',
            marker=marker, process_states='absent or zombie; no live group members', retained_row='unchanged'), sort_keys=True))

    def test_observation_unavailable_without_proc_or_identity(self) -> None:
        write_record(self.org / 'jobs/JOB-1.err.timeout.json', {'reason': 'timeout'})
        with patch('runtime.daemon.job_fence_observation.sys.platform', 'darwin'):
            result = observe_job_fences(self.home, self.org, ['JOB-1'])
        self.assertEqual((result.status, result.holders), ('unavailable', []))
        self.assertEqual(result.exhausted_jobs, ['JOB-1'])
        self.assertIn('never proof', result.detail)
        (self.home / 'org-access-fences' / (org_access_key(self.org) + '.lock')).touch()
        missing = observe_job_fences(self.home, self.org, ['JOB-1'])
        self.assertEqual(missing.status, 'unavailable')
        self.assertIn('identity unavailable: JOB-1', missing.detail)
        exhausted = observe_job_fences(self.home, self.org, ['JOB-1'] * 1025)
        self.assertEqual(exhausted.status, 'unavailable')

    def test_frozen_helper_uses_hidden_dispatch(self) -> None:
        with patch.object(sys, 'frozen', True, create=True):
            self.assertEqual(helper_argv(), [sys.executable, '--job-guardian'])


class GuardianPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        from runtime.daemon import jobs_runner
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(jobs_runner, '_JOBS_SHUTTING_DOWN', False))
        stack.enter_context(patch.object(jobs_runner, '_ORCH_RESOLVER', None))
        stack.enter_context(patch.object(jobs_runner, '_RESUME_MAIN_LOOP', None))
        for name in ('_INFLIGHT', '_RUNNER_TASKS', '_KILL_REASON_OVERRIDE'):
            stack.enter_context(patch.dict(getattr(jobs_runner, name), clear=True))
        self.scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='guardian-result-')))

    async def launch(self, org: object, job_id: str, script: str, budget: int | None) -> object:
        from runtime.daemon import jobs_runner
        from runtime.daemon.routes import jobs
        task_id = job_id.replace('JOB-', 'TASK-', 1)
        org.db.insert_task(TaskRecord(id=task_id, brief='Synthetic guardian result',
            assigned_agent='worker', team='retiring', status=TaskStatus.IN_PROGRESS,
            current_session_id='sess-synthetic-' + job_id))
        org.db.insert_job(JobRecord(id=job_id, task_id=task_id, agent_name='worker',
            title='Synthetic guardian result', rationale='Focused regression', script_text=script,
            interpreter=JobInterpreter.PYTHON3, max_runtime_seconds=budget,
            created_at='2026-11-19T00:00:00+00:00'))
        admitted = await jobs._run_job_core(org, job_id=job_id, cwd_override=None, timeout_override=None)
        self.assertEqual(admitted['status'], 'running', admitted)
        registration = jobs_runner._RUNNER_TASKS[(org.db, job_id)]
        self.addAsyncCleanup(self.reap, registration)
        return registration

    async def reap(self, registration: object) -> None:
        proc = registration.process
        if proc is not None and proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        if not registration.task.done():
            registration.task.cancel()
        await asyncio.gather(registration.task, return_exceptions=True)

    async def test_bounded_shutdown_preserves_cleanup_and_single_term(self) -> None:
        from runtime.daemon import jobs_runner
        from scripts.test_agent_retirement import fixture
        async with fixture(self.scratch / 'shutdown') as (org, _client):
            runs = []
            for job_id, budget in (('JOB-901', None), ('JOB-902', 60)):
                prefix = self.scratch / job_id
                script = f"""import signal,time
from pathlib import Path
prefix = {str(prefix)!r}
cleaning = False
def stop(sig, frame):
    global cleaning
    with open(prefix + '.terms', 'a') as stream: stream.write('TERM\\n')
    if cleaning: return
    cleaning = True
    time.sleep(8)
    Path(prefix + '.complete').touch()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
Path(prefix + '.ready').touch()
while True: time.sleep(.1)
"""
                runs.append(await self.launch(org, job_id, script, budget))
            async def ready() -> None:
                while not all((self.scratch / (r.job_id + '.ready')).exists() for r in runs):
                    for r in runs:
                        if r.task.done():
                            self.fail(f'job exited before ready: {org.db.get_job(r.job_id)}')
                    await asyncio.sleep(.02)
            await asyncio.wait_for(ready(), 5)
            jobs_runner.begin_job_shutdown()
            await asyncio.wait_for(asyncio.gather(*(r.task for r in runs)), 14)
            for r in runs:
                with self.subTest(job=r.job_id):
                    row = org.db.get_job(r.job_id)
                    self.assertEqual((row.status.value, row.reason, row.exit_code),
                                     ('failed', 'daemon_shutdown', 0))
                    self.assertEqual((self.scratch / (r.job_id + '.terms')).read_text(), 'TERM\n')
                    self.assertTrue((self.scratch / (r.job_id + '.complete')).exists())
                    self.assertFalse(timeout_observed(row.stderr_path))

    async def test_helper_launch_failures_persist_failed_and_script_exits_complete(self) -> None:
        from scripts.test_agent_retirement import fixture
        # Faults exist only in the real helper's child interpreter. Production
        # argv, launch, output pumps, terminal CAS and audit writer still run.
        wrapper = """import errno,os,runpy,stat,subprocess,sys
from unittest.mock import patch
fault = sys.argv.pop(1)
helper = sys.argv.pop(1)
original = os.open
original_fsync = os.fsync
original_popen = subprocess.Popen
launch_fd = parent_fd = None
def admission_open(path, *args, **kwargs):
    global launch_fd, parent_fd
    if str(path).endswith('.' + fault + '.json'):
        raise OSError(errno.ENOSPC, 'synthetic guardian ' + fault)
    if launch_fd is not None and args[0] & os.O_DIRECTORY:
        if fault == 'launch_dir_open':
            raise OSError(errno.EIO, 'synthetic guardian ' + fault)
        parent_fd = original(path, *args, **kwargs)
        return parent_fd
    fd = original(path, *args, **kwargs)
    if str(path).endswith('.launch.json'):
        launch_fd = fd
    return fd
def admission_fsync(fd):
    if (fault == 'launch_file_fsync' and fd == launch_fd
            and stat.S_ISREG(os.fstat(fd).st_mode)) or (fault == 'launch_dir_fsync' and fd == parent_fd):
        raise OSError(errno.EIO, 'synthetic guardian ' + fault)
    return original_fsync(fd)
def inner_popen(argv, *args, **kwargs):
    if len(argv) == 2 and argv[-1] == '-':
        raise OSError(errno.EAGAIN, 'synthetic guardian popen')
    return original_popen(argv, *args, **kwargs)
with patch('os.open', side_effect=admission_open), patch('os.fsync', side_effect=admission_fsync):
    if fault == 'popen':
        with patch('subprocess.Popen', side_effect=inner_popen):
            runpy.run_path(helper, run_name='__main__')
    else:
        runpy.run_path(helper, run_name='__main__')
"""
        publication_faults = ('launch_file_fsync', 'launch_dir_open', 'launch_dir_fsync')
        for fault in ('timeout', 'process', 'popen', *publication_faults, None):
            with self.subTest(fault=fault):
                async with fixture(self.scratch / str(fault)) as (org, _client):
                    sentinel = self.scratch / (str(fault) + '.ran')
                    script = f'from pathlib import Path\nPath({str(sentinel)!r}).touch()\nraise SystemExit(1)\n'
                    if fault in publication_faults:
                        # Keep the real script alive until helper admission
                        # fails, without relying on process scheduling order.
                        script = ('import time\nfrom pathlib import Path\n'
                                  f'while not Path({str(sentinel) + ".release"!r}).exists(): time.sleep(.01)\n'
                                  + script)
                    with ExitStack() as stack:
                        if fault is not None:
                            stack.enter_context(patch('runtime.daemon.jobs_runner.helper_argv', return_value=[
                                sys.executable, '-c', wrapper, fault, str(ROOT / 'runtime/daemon/job_guardian.py')]))
                        r = await self.launch(org, 'JOB-1', script, 60)
                        await asyncio.wait_for(asyncio.shield(r.task), 8)
                    row = org.db.get_job('JOB-1')
                    audits = org.db.execute("SELECT action,payload FROM audit_log WHERE action IN "
                        "('job_run_failed','job_run_completed') ORDER BY id").fetchall()
                    print(json.dumps(dict(fault=fault, status=row.status.value, reason=row.reason,
                        exit_code=row.exit_code, launch_record=launch_observed(row.stderr_path),
                        script_completed=sentinel.exists(), audit_actions=[a['action'] for a in audits])))
                    self.assertEqual(len(audits), 1)
                    if fault is None:
                        self.assertEqual((row.status.value, row.reason, row.exit_code), ('completed', None, 1))
                        self.assertTrue(sentinel.exists())
                        self.assertEqual(audits[0]['action'], 'job_run_completed')
                    else:
                        if fault in publication_faults:
                            self.assertTrue(launch_observed(row.stderr_path), 'fault did not follow JSON flush')
                        self.assertFalse(sentinel.exists(), 'script completed despite helper admission failure')
                        self.assertIn('synthetic guardian ' + fault, row.stderr_head)
                        self.assertIn('synthetic guardian ' + fault, Path(row.stderr_path).read_text())
                        self.assertEqual((row.status.value, row.reason), ('failed', 'spawn_failed'))
                        self.assertEqual(audits[0]['action'], 'job_run_failed')
                        self.assertEqual(json.loads(audits[0]['payload'])['reason'], 'spawn_failed')


@unittest.skipUnless(sys.platform == 'linux', 'Linux retained-job death proof')
class RetainedJobStopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        import ctypes
        from runtime.daemon import jobs_runner
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(jobs_runner, '_JOBS_SHUTTING_DOWN', False))
        self.stack.enter_context(patch.object(jobs_runner, '_ORCH_RESOLVER', None))
        self.stack.enter_context(patch.object(jobs_runner, '_RESUME_MAIN_LOOP', None))
        for name in ('_INFLIGHT', '_RUNNER_TASKS', '_KILL_REASON_OVERRIDE'):
            self.stack.enter_context(patch.dict(getattr(jobs_runner, name), clear=True))
        from runtime.platform.passthrough_backend import PassthroughBackend
        backend = PassthroughBackend()
        backend.name = 'synthetic-passthrough'
        self.stack.enter_context(patch('runtime.platform.backend_factory.select_session_backend',
                                      return_value=backend))
        self.scratch = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='retained-stop-')))
        self.reaped: set[int] = set()
        # Adopt/reap only this test's orphaned children, so zombies cannot make
        # a positive process-group absence assertion pass accidentally.
        libc = ctypes.CDLL(None, use_errno=True)
        old = ctypes.c_int()
        self.assertEqual(libc.prctl(37, ctypes.byref(old), 0, 0, 0), 0)
        self.assertEqual(libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(lambda: libc.prctl(36, old.value, 0, 0, 0))

    async def wait_file(self, path: Path) -> None:
        async def wait() -> None:
            while not path.exists():
                await asyncio.sleep(.01)
        await asyncio.wait_for(wait(), 10)

    async def reap_pid(self, pid: int) -> None:
        if pid in self.reaped:
            return
        async def wait() -> None:
            while True:
                try:
                    if os.waitpid(pid, os.WNOHANG)[0] == pid:
                        return
                except ChildProcessError:
                    if not Path(f'/proc/{pid}').exists():
                        return
                await asyncio.sleep(.01)
        await asyncio.wait_for(wait(), 5)
        self.reaped.add(pid)

    @asynccontextmanager
    async def retained(self, *, member: bool = False, separate_group: bool = False,
                       automatic: bool = False, detached: bool = False, extra_org: bool = False) -> AsyncIterator[tuple[object, object, dict, Path]]:
        from runtime.config import Settings
        from runtime.daemon.app import create_app
        from runtime.daemon.state import DaemonState
        from runtime.runtime import RuntimeDir
        import httpx
        root = self.scratch / str(time.monotonic_ns())
        ready = root.with_suffix('.ready')
        script = f"""import json,os,signal,time
from pathlib import Path
signal.signal(signal.SIGTERM, lambda *_: Path({str(ready) + '.signalled'!r}).touch())
child = os.fork() if {member!r} else 0
if {member!r} and not child and {separate_group!r}: os.setpgid(0, 0)
if {member!r} and not child and {detached!r}:
    os.setsid()
    os.chdir('/')
    os.environ.clear()
    os.closerange(3, 1024)
    fd = os.open('/dev/null', os.O_RDWR)
    for target in (0, 1, 2): os.dup2(fd, target)
    if fd > 2: os.close(fd)
if not {member!r} or child:
    Path({str(ready)!r}).write_text(json.dumps(dict(pid=os.getpid(), member=child)))
while not Path({str(ready) + '.exit'!r}).exists(): time.sleep(.1)
"""
        harness = r"""import asyncio,os,sys
os.umask(0o077)
from pathlib import Path
from scripts.test_agent_retirement import fixture
from runtime.platform.passthrough_backend import PassthroughBackend
from unittest.mock import patch
from runtime.daemon.routes.jobs import _run_job_core
from runtime.models import BlockKind,JobRecord,TaskRecord,TaskStatus
async def main():
    with patch('runtime.platform.backend_factory.select_session_backend', return_value=PassthroughBackend()):
        async with fixture(Path(sys.argv[1])) as (org, client):
            org.db.insert_task(TaskRecord(id='TASK-901', brief='Synthetic retained job waiter',
                assigned_agent='worker', team='retiring', status=TaskStatus.IN_PROGRESS,
                current_session_id='sess-synthetic-retained'))
            if sys.argv[3] == 'automatic':
                org.sessions.set_active('TASK-901', 'worker', 'sess-synthetic-retained', org_slug='alpha')
                with patch.object(org.db, 'next_job_id', return_value='JOB-901'):
                    result = await client.post('/api/v1/orgs/alpha/jobs/submit', json=dict(
                        task_id='TASK-901', session_id='sess-synthetic-retained',
                        title='Synthetic retained job', rationale='Focused restart regression',
                        script=sys.argv[2], interpreter='python3', persistent=True))
                assert result.status_code == 201, result.text
            else:
                org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                    title='Synthetic retained job', rationale='Focused restart regression', script_text=sys.argv[2], interpreter='python3',
                    persistent=True, created_at='2026-11-19T00:00:00+00:00'))
                await _run_job_core(org, job_id='JOB-901', cwd_override=None, timeout_override=None)
            org.db.update_task('TASK-901', block_kind=BlockKind.BLOCKED_ON_JOB,
                blocked_on_job_ids='["JOB-901"]')
            await asyncio.Event().wait()
asyncio.run(main())
"""
        log = self.stack.enter_context((self.scratch / (root.name + '.log')).open('w+'))
        daemon = subprocess.Popen([sys.executable, '-B', '-c', harness, str(root), script,
                                   'automatic' if automatic else 'founder'],
            cwd=ROOT, stdout=log, stderr=log)
        pids = None
        state = None
        try:
            try:
                await self.wait_file(ready)
            except TimeoutError:
                log.flush()
                log.seek(0)
                self.fail('synthetic launcher failed: ' + log.read())
            pids = json.loads(ready.read_text())
            daemon.kill()  # Actual supervising process/registration loss.
            self.assertEqual(daemon.wait(timeout=5), -signal.SIGKILL)
            if extra_org:
                import shutil
                from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
                beta = root / 'runtime/orgs/beta'
                shutil.copytree(root / 'runtime/orgs/alpha/org', beta / 'org')
                (beta / 'workspaces/worker').mkdir(parents=True)
                beta_db = initialize_fresh_org_database(beta / 'happyranch.db', expected_org_slug='beta')
                from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
                from runtime.orchestrator._paths import OrgPaths
                initialize_fresh_reviewer_agents(OrgPaths(beta), beta_db)
                beta_db.close()
            from runtime.daemon import jobs_runner
            with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(root / 'home'), HOME=str(root / 'home')), \
                    patch.object(jobs_runner, '_ORCH_RESOLVER', None), \
                    patch.object(jobs_runner, '_RESUME_MAIN_LOOP', None), \
                    patch.object(jobs_runner, '_JOBS_SHUTTING_DOWN', False):
                state = DaemonState.from_runtime(RuntimeDir(root / 'runtime'), Settings())
                org = state.orgs['alpha']
                self.assertEqual(org.db.recover_orphaned_running_jobs(now_iso='2026-11-19T01:00:00Z'), ['JOB-901'])
                org.orchestrator._queue = state.queue
                org.orchestrator._main_loop = asyncio.get_running_loop()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                        base_url='http://synthetic.test', headers={'Authorization': 'Bearer synthetic-founder-token'}) as client:
                    shown = await client.get('/api/v1/orgs/alpha/jobs/JOB-901')
                    self.assertEqual(shown.json()['liveness'], 'job_liveness_unknown', shown.text)
                    yield org, client, pids, ready
        finally:
            if daemon.poll() is None:
                daemon.kill()
                daemon.wait(timeout=5)
            if pids is not None:
                for pid in (pids['pid'], pids['member']):
                    if not pid or pid in self.reaped:
                        continue
                    # waitpid proves this exact child is still ours before any
                    # cleanup signal; never target a reaped/reused numeric ID.
                    try:
                        if os.waitpid(pid, os.WNOHANG)[0] == 0:
                            os.kill(pid, signal.SIGKILL)
                            await self.reap_pid(pid)
                    except ChildProcessError:
                        pass
            if state is not None:
                await state.close_all()

    @asynccontextmanager
    async def recovery_runtime(self, org: object, client: object) -> AsyncIterator[object]:
        """Populated real lifespan/consumer/admission; only provider simulated."""
        import importlib.util
        from runtime.daemon.__main__ import _initialize_runnable_startup
        from runtime.orchestrator.executors import ExecutorResult
        from runtime.platform.session_backend import LaunchSpec

        app = client._transport.app
        state = app.state.daemon
        workspace = org.root / 'workspaces/worker'
        (workspace / 'AGENTS.md').write_text('Synthetic initialized worker.\n')
        if not (workspace / 'CLAUDE.md').is_symlink():
            (workspace / 'CLAUDE.md').symlink_to('AGENTS.md')
        for other in state.orgs.values():
            other_workspace = other.root / 'workspaces/worker'
            other_workspace.mkdir(parents=True, exist_ok=True)
            (other_workspace / 'AGENTS.md').write_text('Synthetic initialized worker.\n')
            if not (other_workspace / 'CLAUDE.md').is_symlink():
                (other_workspace / 'CLAUDE.md').symlink_to('AGENTS.md')
        _initialize_runnable_startup(state)  # NOT_PROVEN lock is intentional.
        if state.host_cleanup_recovery is not None:
            await asyncio.to_thread(state.host_cleanup_recovery.turn)
        self.assertIs(state.orgs['alpha'], org)
        loop = asyncio.get_running_loop()
        prompts = []
        ticks = asyncio.Queue()
        permits = asyncio.Queue()

        async def timer(delay: float) -> None:
            self.assertEqual(delay, 30)
            ticks.put_nowait(None)
            await permits.get()

        def spec(**kwargs: object) -> LaunchSpec:
            return LaunchSpec(argv=('/never-launch-synthetic-provider',), cwd=str(workspace))

        def run(**kwargs: object) -> object:
            validator = kwargs.get('pre_launch_validator')
            if validator is not None:
                validator()
            sid = kwargs['session_id']
            prompts.append((sid, kwargs['prompt']))
            target, task_id = next((candidate, tid) for candidate in state.orgs.values()
                for tid, agent, active_sid in candidate.sessions.iter_active() if active_sid == sid)
            future = asyncio.run_coroutine_threadsafe(client.post(f'/api/v1/orgs/{target.slug}/tasks/{task_id}/completion',
                json=dict(agent='worker', session_id=sid, status='completed', confidence=90,
                          output_summary='Synthetic provider completed',
                          decision=dict(action='done', summary='Synthetic provider completed'))), loop)
            response = future.result(timeout=5)
            self.assertEqual(response.status_code, 200, response.text)
            return ExecutorResult(success=True, duration_seconds=0, session_id=sid, returncode=0)

        adapter = SimpleNamespace(build_launch_spec=spec, run=run)
        def forbidden_signal(*args: object, **kwargs: object) -> None:
            raise AssertionError(f'automatic path attempted signal: {args}')

        with ExitStack() as stack:
            async def parked(*args: object, **kwargs: object) -> None:
                return None
            for module, name in (
                ('thread_queue', 'thread_worker_loop'), ('thread_breaker_scheduler', 'thread_breaker_scheduler_loop'),
                ('dream_queue', 'dream_worker_loop'), ('dream_scheduler', 'dream_scheduler_loop'),
                ('wake_queue', 'wake_worker_loop'), ('work_hours_scheduler', 'work_hours_scheduler_loop'),
                ('schedule_queue', 'schedule_worker_loop'), ('schedule_scheduler', 'schedule_scheduler_loop'),
                ('zombie_reaper', 'zombie_reaper_loop'), ('disk_sweeper', 'disk_sweeper_loop'),
                ('exchange_reaper', 'exchange_reaper_loop'),
                ('direct_connect_projection_sweep', 'direct_connect_projection_sweep_loop'),
                ('workspace_cleanup_scheduler', 'workspace_cleanup_scheduler_loop'),
                ('shared_artifacts_scheduler', 'shared_artifacts_scheduler_loop'),
            ):
                stack.enter_context(patch(f'runtime.daemon.{module}.{name}', side_effect=parked))
            stack.enter_context(patch.object(org, 'start_dashboard_projection',
                side_effect=lambda *_: asyncio.create_task(asyncio.sleep(0))))
            for candidate in state.orgs.values():
                stack.enter_context(patch.object(candidate.orchestrator, '_build_executor', return_value=adapter))
                if candidate is not org:
                    stack.enter_context(patch.object(candidate, 'start_dashboard_projection',
                        side_effect=lambda *_: asyncio.create_task(asyncio.sleep(0))))
            stack.enter_context(patch('os.kill', side_effect=forbidden_signal))
            stack.enter_context(patch('os.killpg', side_effect=forbidden_signal))
            if importlib.util.find_spec('runtime.daemon.job_recovery') is not None:
                stack.enter_context(patch('runtime.daemon.job_recovery.asyncio', SimpleNamespace(sleep=timer)))
            async with app.router.lifespan_context(app):
                yield SimpleNamespace(app=app, state=state, ticks=ticks, permits=permits, prompts=prompts)

    async def completed_pass(self, runtime: object) -> None:
        await asyncio.wait_for(runtime.ticks.get(), 6)

    async def tick(self, runtime: object) -> None:
        runtime.permits.put_nowait(None)
        await self.completed_pass(runtime)

    async def assert_recovered(self, org: object, runtime: object, *, reason: str = 'orphaned_process_dead') -> None:
        async def wait() -> None:
            while org.db.get_job('JOB-901').status.value == 'running':
                await asyncio.sleep(.01)
        try:
            await asyncio.wait_for(wait(), 5)
        except TimeoutError:
            pass
        row = org.db.get_job('JOB-901')
        self.assertEqual(row.status.value, 'failed', 'persisted retained job row must leave running at startup')
        self.assertEqual((row.reason, row.exit_code, row.duration_ms), (reason, None, None))
        async def admitted() -> None:
            while not runtime.prompts or org.db.get_task('TASK-901').status.value != 'completed':
                await asyncio.sleep(.01)
        try:
            await asyncio.wait_for(admitted(), 5)
        except TimeoutError:
            print('ADMISSION DIAGNOSTIC', org.db.get_task('TASK-901').model_dump(),
                  [a for a in org.db.get_audit_logs('TASK-901') if a['action'] in
                   {'task_native_launch_boundary', 'session_start', 'session_end', 'orchestration_step'}], flush=True)
            raise
        audits = org.db.get_audit_logs('TASK-901')
        failed = [a for a in audits if a['action'] == 'job_run_failed']
        resumed = [a for a in audits if a['action'] == 'task_resumed_from_jobs']
        starts = [a for a in audits if a['action'] == 'session_start']
        self.assertEqual((len(failed), len(resumed), len(starts), len(runtime.prompts)), (1, 1, 1, 1))
        self.assertEqual(failed[0]['agent'], row.reviewed_by)
        sid, prompt = runtime.prompts[0]
        self.assertEqual(starts[0]['payload']['session_id'], sid)
        for text in ('Outcome unknown', 'on-disk results before rerunning', 'happyranch jobs show JOB-901',
                     'happyranch jobs output JOB-901', row.stdout_path, row.stderr_path):
            self.assertIn(text, prompt)
        self.assertEqual(org.db.get_task('TASK-901').orchestration_step_count, 1)
        print(json.dumps(dict(case='automatic', status=row.status.value, reason=row.reason,
            terminal_audits=len(failed), resume_audits=len(resumed), sessions=len(starts), received_sid=sid)))

    async def test_recovery_startup_and_replay(self) -> None:
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                async with self.retained(automatic=automatic) as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    outputs = [(p, Path(p).read_bytes()) for p in
                               (org.db.get_job('JOB-901').stdout_path, org.db.get_job('JOB-901').stderr_path)]
                    async with self.recovery_runtime(org, client) as runtime:
                        await self.assert_recovered(org, runtime)
                        await self.completed_pass(runtime)
                        for _ in range(3):
                            await self.tick(runtime)
                        self.assertEqual(len(runtime.prompts), 1)
                        self.assertEqual([(p, Path(p).read_bytes()) for p, _ in outputs], outputs)
                    from runtime.config import Settings
                    from runtime.daemon.state import DaemonState
                    from runtime.daemon.app import create_app
                    from runtime.runtime import RuntimeDir
                    import httpx
                    state = DaemonState.from_runtime(RuntimeDir(org.root.parent.parent), Settings())
                    reopened = state.orgs['alpha']
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                            base_url='http://synthetic.test', headers={'Authorization': 'Bearer synthetic-founder-token'}) as again:
                        async with self.recovery_runtime(reopened, again) as replay:
                            await self.completed_pass(replay)
                            for _ in range(3):
                                await self.tick(replay)
                            self.assertEqual(replay.prompts, [])
                            self.assertEqual(reopened.db.get_task('TASK-901').orchestration_step_count, 1)
                            audits = reopened.db.get_audit_logs('TASK-901')
                            self.assertEqual([sum(a['action'] == action for a in audits) for action in
                                ('job_run_failed', 'task_resumed_from_jobs', 'session_start')], [1, 1, 1])

    async def test_recovery_finished_history_does_not_consume_slots(self) -> None:
        from runtime.daemon import jobs_runner
        for case in ('startup', 'general', 'lost_delivery'):
            with self.subTest(case=case):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    # History sorts before the live fixture in both keysets.
                    # Insert atomically through the existing private row owners.
                    with org.db._lock:
                        org.db._conn.execute('BEGIN IMMEDIATE')
                        for number in range(2000):
                            task_id = f'TASK-0{number:04d}'
                            org.db._insert_task_uncommitted(TaskRecord(id=task_id,
                                assigned_agent='worker', team='retiring', brief='Finished history',
                                status=TaskStatus.COMPLETED))
                            org.db._insert_job_uncommitted(JobRecord(id=f'JOB-0{number:04d}',
                                task_id=task_id, agent_name='worker', title='Finished history',
                                rationale='Discovery regression', script_text='true', interpreter='bash',
                                status=JobStatus.COMPLETED, created_at='2026-11-19T00:00:00Z'))
                        org.db._conn.commit()
                    if case == 'general':
                        # No priority waiter: the running-job keyset must find it.
                        org.db.update_task('TASK-901', status=TaskStatus.COMPLETED, block_kind=None)
                    with ExitStack() as faults:
                        if case == 'lost_delivery':
                            faults.enter_context(patch.object(jobs_runner, 'retry_terminal_job_waiter',
                                side_effect=RuntimeError('synthetic first-pass delivery loss')))
                        async with self.recovery_runtime(org, client) as runtime:
                            await self.completed_pass(runtime)
                            faults.close()
                            await self.tick(runtime)
                            self.assertEqual(org.db.get_job('JOB-901').status, JobStatus.FAILED,
                                'finished history must not delay closure beyond the second pass')
                            if case == 'general':
                                self.assertEqual(runtime.prompts, [])
                                self.assertEqual(org.db.get_task('TASK-901').status, TaskStatus.COMPLETED)
                            else:
                                await self.assert_recovered(org, runtime)
                                await self.tick(runtime)
                                self.assertEqual(len(runtime.prompts), 1)

    async def test_recovery_periodic_previous_supervisor(self) -> None:
        async with self.retained() as (org, client, pids, ready):
            async with self.recovery_runtime(org, client) as runtime:
                await self.completed_pass(runtime)
                self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                self.assertEqual(runtime.prompts, [])
                # Exit only our positively owned child outside the no-signal observation guard.
                ready.with_suffix(ready.suffix + '.exit').touch()
                await self.reap_pid(pids['pid'])
                await self.tick(runtime)
                await self.tick(runtime)  # Independent waiter lane; at most two ticks.
                await self.assert_recovered(org, runtime)

    async def test_recovery_live_descendants_and_unknown(self) -> None:
        for case in ('live', 'group_member', 'session_member', 'no_record', 'corrupt', 'fence', 'actor'):
            with self.subTest(case=case):
                async with self.retained(member=case in {'group_member', 'session_member'},
                        separate_group=case == 'session_member') as (org, client, pids, ready):
                    if case != 'live':
                        os.kill(pids['pid'], signal.SIGKILL)
                        await self.reap_pid(pids['pid'])
                    if case == 'no_record':
                        self.missing_record(org)
                    if case == 'corrupt':
                        (org.root / 'jobs/JOB-901.err.process.json').write_text('{')
                    if case == 'actor':
                        self.set_job(org, reviewed_by='other')
                    before = org.db.get_job('JOB-901').model_dump()
                    with ExitStack() as faults:
                        if case == 'fence':
                            faults.enter_context(patch('runtime.daemon.job_death.observe_job_fences',
                                side_effect=OSError('synthetic unavailable fence observation')))
                        async with self.recovery_runtime(org, client) as runtime:
                            await self.completed_pass(runtime)
                            terminal_before = org.db.execute("SELECT count(*) FROM audit_log WHERE action='job_run_failed'").fetchone()[0]
                            for _ in range(3):
                                await self.tick(runtime)
                            self.assertEqual(org.db.get_job('JOB-901').model_dump(), before)
                            self.assertEqual(org.db.execute("SELECT count(*) FROM audit_log WHERE action='job_run_failed'").fetchone()[0], terminal_before)
                            self.assertEqual(runtime.prompts, [])

    async def test_recovery_terminal_owner_and_prior_boot(self) -> None:
        for status in ('completed', 'failed', 'cancelled', 'superseded'):
            with self.subTest(status=status):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    self.missing_record(org)
                    self.witness(org)  # Explicit synthetic historical boot in private data.
                    org.db.update_task('TASK-901', status=TaskStatus(status))
                    before = org.db.get_task('TASK-901').model_dump()
                    async with self.recovery_runtime(org, client) as runtime:
                        await self.completed_pass(runtime)
                        row = org.db.get_job('JOB-901')
                        self.assertEqual((row.status.value, row.reason, row.exit_code), ('failed', 'prior_boot_process_dead', None))
                        for _ in range(3):
                            await self.tick(runtime)
                        self.assertEqual(org.db.get_task('TASK-901').model_dump(), before)
                        self.assertEqual(runtime.prompts, [])
                        self.assertEqual(org.db.execute("SELECT count(*) FROM audit_log WHERE action='job_run_failed'").fetchone()[0], 1)

    async def test_recovery_pause_malformed_and_resume(self) -> None:
        from runtime.models import BlockKind
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            response = await client.post('/api/v1/orgs/alpha/tasks/TASK-901/pause', json={'expected_generation': 0})
            self.assertEqual(response.status_code, 200, response.text)
            async with self.recovery_runtime(org, client) as runtime:
                await self.completed_pass(runtime)
                self.assertEqual(org.db.get_job('JOB-901').status.value, 'failed')
                for number, raw in enumerate(('{', '[]', '{"JOB-901":null}', '[42]')):
                    org.db.insert_task(TaskRecord(id=f'TASK-M{number}', assigned_agent='worker', team='retiring',
                        brief='Synthetic malformed waiter', status=TaskStatus.IN_PROGRESS,
                        block_kind=BlockKind.BLOCKED_ON_JOB, blocked_on_job_ids=raw))
                    org.db.update_task(f'TASK-M{number}', blocked_on_job_ids=raw)
                baseline = (org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0],
                    [tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls ORDER BY root_task_id').fetchall()],
                    org.db.get_task('TASK-901').model_dump())
                for _ in range(3):
                    await self.tick(runtime)
                    self.assertEqual(runtime.state.queue._queue.qsize(), 0)
                self.assertEqual((org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0],
                    [tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls ORDER BY root_task_id').fetchall()],
                    org.db.get_task('TASK-901').model_dump()), baseline)
                self.assertEqual(runtime.prompts, [])
                response = await client.post('/api/v1/orgs/alpha/tasks/TASK-901/resume', json={'expected_generation': 1})
                self.assertEqual(response.status_code, 200, response.text)
                await self.assert_recovered(org, runtime)
                for _ in range(3):
                    await self.tick(runtime)
                self.assertEqual(len(runtime.prompts), 1)

    async def test_recovery_already_queued_is_quiet(self) -> None:
        from runtime.daemon.queue import _TrackedAsyncQueue
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            gate = asyncio.Event()
            original_get = _TrackedAsyncQueue.get
            async def gated_get(queue: object) -> object:
                await gate.wait()
                return await original_get(queue)
            with patch.object(_TrackedAsyncQueue, 'get', new=gated_get):
                async with self.recovery_runtime(org, client) as runtime:
                    try:
                        await self.completed_pass(runtime)
                        self.assertEqual(runtime.state.queue._queue.qsize(), 1)
                        journal = [tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls').fetchall()]
                        audits = org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0]
                        task_before = org.db.get_task('TASK-901').model_dump()
                        for _ in range(3):
                            await self.tick(runtime)
                            self.assertEqual(runtime.state.queue._queue.qsize(), 1)
                            self.assertEqual(org.db.get_task('TASK-901').model_dump(), task_before)
                            self.assertFalse(org.db.execute("SELECT 1 FROM audit_log WHERE action='session_start'").fetchall())
                            self.assertEqual(org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0], audits)
                            self.assertEqual([tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls').fetchall()], journal)
                            self.assertEqual(runtime.prompts, [])
                    finally:
                        gate.set()
                    await self.assert_recovered(org, runtime)

    async def test_recovery_lost_notification_and_restart(self) -> None:
        from runtime.daemon.state import DaemonState
        from runtime.config import Settings
        from runtime.runtime import RuntimeDir
        from runtime.daemon.app import create_app
        import httpx
        for loss in ('event', 'delivery', 'restart'):
            with self.subTest(loss=loss):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    with ExitStack() as faults:
                        if loss == 'event':
                            from runtime.daemon.event_bus import job_topic
                            publish = org.event_bus.publish
                            async def lose_terminal(topic: str, event: dict) -> None:
                                if topic == job_topic('JOB-901') and event.get('kind') == 'terminal':
                                    raise RuntimeError('synthetic lost job terminal event')
                                await publish(topic, event)
                            faults.enter_context(patch.object(org.event_bus, 'publish', side_effect=lose_terminal))
                        if loss in {'delivery', 'restart'}:
                            faults.enter_context(patch('runtime.daemon.jobs_runner.retry_terminal_job_waiter',
                                side_effect=RuntimeError('synthetic lost waiter delivery')))
                        async with self.recovery_runtime(org, client) as runtime:
                            await self.completed_pass(runtime)
                            self.assertEqual(org.db.get_job('JOB-901').status.value, 'failed')
                            if loss == 'event':
                                await self.assert_recovered(org, runtime)
                            elif loss == 'delivery':
                                faults.close()
                                for _ in range(2):
                                    await self.tick(runtime)
                                await self.assert_recovered(org, runtime)
                    if loss == 'restart':
                        state = DaemonState.from_runtime(RuntimeDir(org.root.parent.parent), Settings())
                        reopened = state.orgs['alpha']
                        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                base_url='http://synthetic.test', headers={'Authorization': 'Bearer synthetic-founder-token'}) as again:
                            async with self.recovery_runtime(reopened, again) as runtime:
                                await self.assert_recovered(reopened, runtime)
                                await self.completed_pass(runtime)
                                for _ in range(3):
                                    await self.tick(runtime)
                                self.assertEqual(len(runtime.prompts), 1)

    async def test_recovery_fair_pages_and_history_order(self) -> None:
        await self.fairness_schedule(deadline=False)
        await self.fairness_schedule(deadline=True)
        await self.fairness_schedule(deadline=False, fault='audit')
        await self.fairness_schedule(deadline=False, fault='org')

    async def fairness_schedule(self, *, deadline: bool, fault: str | None = None) -> None:
        from runtime.models import BlockKind
        async with self.retained(extra_org=True) as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            org.db.update_task('TASK-901', status=TaskStatus.COMPLETED)
            response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
            self.assertEqual(response.status_code, 200, response.text)
            async with self.recovery_runtime(org, client) as runtime:
                await self.completed_pass(runtime)
                controls = []
                for candidate in runtime.state.orgs.values():
                    (candidate.root / 'jobs').mkdir(exist_ok=True)
                    for lane, count in (('H', 9), ('G', 3), ('000', 3)):
                        for number in range(1, count + 1):
                            task_id = f'TASK-2H{number}' if lane == 'H' else f'TASK-{lane}{number}'
                            job_id = f'JOB-{100 + number if lane == "G" else 200 + number if lane == "H" else 300 + number}'
                            terminal = lane == '000'
                            candidate.db.insert_task(TaskRecord(id=task_id, assigned_agent='worker', team='retiring',
                                brief='Synthetic finite recovery schedule', status=TaskStatus.IN_PROGRESS if lane != 'G' else TaskStatus.COMPLETED,
                                block_kind=BlockKind.BLOCKED_ON_JOB if lane != 'G' else None,
                                blocked_on_job_ids=json.dumps([job_id]) if lane != 'G' else None))
                            if lane != 'G':
                                candidate.db.update_task(task_id, blocked_on_job_ids=json.dumps([job_id]))
                            stamp = '2026-11-19T00:00:00+00:00'
                            cwd = str(candidate.root / 'workspaces/worker')
                            candidate.db.insert_job(JobRecord(id=job_id, task_id=task_id, agent_name='worker',
                                title='Synthetic finite candidate', rationale='Bounded cursor test', script_text='pass',
                                interpreter=JobInterpreter.PYTHON3, status=JobStatus.COMPLETED if terminal else JobStatus.RUNNING,
                                reviewed_by='founder', reviewed_at=stamp, started_at=stamp, created_at=stamp,
                                cwd_resolved=cwd, persistent=True, finished_at=stamp if terminal else None))
                            if not terminal:
                                candidate.db.insert_audit_log(task_id, 'founder', 'job_run_started', dict(
                                    script_request_id=job_id, cwd_resolved=cwd, timeout_seconds=None,
                                    interpreter='python3', reviewer='founder'))
                                if number != count:
                                    (candidate.root / 'jobs' / (job_id + '.err.process.json')).write_text('{')
                                else:
                                    controls.append((candidate, job_id))
                    candidate.db.insert_audit_log('TASK-history', 'worker', 'task_scratch_report',
                        dict(boot_id='00000000-0000-4000-8000-000000000001', decision='unavailable'))
                from runtime.daemon.job_recovery import JobRecovery
                selections = []
                next_job = JobRecovery._next_job
                def selected(owner: object, *args: object) -> object:
                    discovery.active = True
                    try:
                        result = next_job(owner, *args)
                        selections.append((args[0].slug, result))
                        return result
                    finally:
                        discovery.active = False
                observer = patch.object(JobRecovery, '_next_job', new=selected)
                observer.start()
                self.addCleanup(observer.stop)
                from runtime.daemon import job_recovery
                expired = [False]
                real_candidate = JobRecovery._candidate
                def clock() -> float:
                    return time.monotonic() + (2 if expired[0] else 0)
                def timed_candidate(owner: object, *args: object) -> object:
                    seen = args[2]
                    before = len(seen)
                    result = real_candidate(owner, *args)
                    if len(seen) > before:
                        expired[0] = True
                    return result
                timing = ExitStack()
                if deadline:
                    timing.enter_context(patch.object(job_recovery, 'time', SimpleNamespace(monotonic=clock)))
                    timing.enter_context(patch.object(JobRecovery, '_candidate', new=timed_candidate))
                self.addCleanup(timing.close)
                fault_active = [fault is not None]
                fault_scope = ExitStack()
                self.addCleanup(fault_scope.close)
                if fault == 'org':
                    fetch = org.db.fetch_all_readonly
                    def unavailable(sql: str, *args: object, original=fetch, **kwargs: object) -> object:
                        if fault_active[0] and ('FROM tasks WHERE id>?' in sql or 'SELECT id,status FROM jobs' in sql):
                            raise OSError('synthetic one-pass selection failure')
                        return original(sql, *args, **kwargs)
                    fault_scope.enter_context(patch.object(org.db, 'fetch_all_readonly', side_effect=unavailable))
                if fault == 'audit':
                    insert = org.db.insert_audit_log_uncommitted
                    def audit_failure(*args: object, **kwargs: object) -> object:
                        if fault_active[0] and args[0] == 'TASK-2H9' and args[2] == 'job_run_failed':
                            fault_active[0] = False
                            raise RuntimeError('synthetic isolated row audit failure')
                        return insert(*args, **kwargs)
                    fault_scope.enter_context(patch.object(org.db, 'insert_audit_log_uncommitted', side_effect=audit_failure))
                metadata = [0]
                discovery = threading.local()
                counting = ExitStack()
                self.addCleanup(counting.close)
                for candidate in runtime.state.orgs.values():
                    fetch = candidate.db.fetch_all_readonly
                    status = candidate.db.get_job_status
                    def counted_fetch(sql: str, *args: object, original=fetch, **kwargs: object) -> object:
                        result = original(sql, *args, **kwargs)
                        if 'FROM tasks WHERE id>?' in sql or 'SELECT id,status FROM jobs' in sql:
                            metadata[0] += len(result)
                        return result
                    def counted_status(*args: object, original=status, **kwargs: object) -> object:
                        result = original(*args, **kwargs)
                        if getattr(discovery, 'active', False) and result is not None:
                            metadata[0] += 1
                        return result
                    counting.enter_context(patch.object(candidate.db, 'fetch_all_readonly', side_effect=counted_fetch))
                    counting.enter_context(patch.object(candidate.db, 'get_job_status', side_effect=counted_status))
                    print('RECOVERY QUERY PLANS', candidate.slug,
                        [tuple(r) for r in candidate.db.execute('EXPLAIN QUERY PLAN SELECT id,status FROM jobs WHERE id>? ORDER BY id LIMIT 1', ('',)).fetchall()],
                        [tuple(r) for r in candidate.db.execute('EXPLAIN QUERY PLAN SELECT id FROM tasks WHERE id>? ORDER BY id LIMIT 1', ('',)).fetchall()], flush=True)
                limit = 48 if deadline else 9 if fault == 'audit' else 4 if fault == 'org' else 3
                for pass_number in range(1, limit + 1):
                    metadata[0] = 0
                    selections.clear()
                    expired[0] = False
                    pass_started = time.monotonic()
                    await self.tick(runtime)
                    print('FAIR PASS', pass_number, time.monotonic() - pass_started,
                          [(c.slug, j, c.db.get_job(j).status.value) for c, j in controls], selections, metadata[0], flush=True)
                    if pass_number == 1:
                        self.assertTrue(all(c.db.get_job(j).status.value == 'running' for c, j in controls))
                    self.assertLessEqual(metadata[0] + sum(j is not None for _, j in selections), 64)
                    self.assertLessEqual(len(selections), 8)
                    if fault == 'org':
                        fault_active[0] = False
                    if deadline:
                        self.assertLessEqual(sum(j is not None for _, j in selections), 1)
                    for slug in ('alpha', 'beta'):
                        self.assertLessEqual(sum(s == slug for s, _ in selections), 4)
                    async def drained() -> None:
                        while runtime.state.queue._native_work or runtime.state.queue._queue.qsize():
                            await asyncio.sleep(.01)
                    await asyncio.wait_for(drained(), 5)
                    if not deadline and fault != 'org' and pass_number == 2:
                        self.assertTrue(all(candidate.db.get_task(f'TASK-000{i}').status.value == 'completed'
                            for candidate in runtime.state.orgs.values() for i in range(1, 4)))
                    if fault == 'audit' and pass_number == 3:
                        self.assertTrue(all(c.db.get_job(j).status.value == 'failed' for c, j in controls if j == 'JOB-103'))
                    if deadline and pass_number == 24:
                        self.assertTrue(all(c.db.get_job(j).status.value == 'failed' for c, j in controls if j == 'JOB-103'))
                    if deadline and all(c.db.get_job(j).status.value == 'failed' for c, j in controls):
                        break
                timing.close()
                counting.close()
                fault_scope.close()
                observer.stop()
                self.assertTrue(all(c.db.get_job(j).status.value == 'failed' for c, j in controls))
                async def completed_waiters() -> None:
                    while any(candidate.db.get_task(f'TASK-000{i}').status.value != 'completed'
                            for candidate in runtime.state.orgs.values() for i in range(1, 4)):
                        await asyncio.sleep(.01)
                await asyncio.wait_for(completed_waiters(), 5)
                # At steady state only malformed/unprovable records remain.
                with ExitStack() as observers:
                    from runtime.orchestrator.producer_move import owner_for
                    readers = [observers.enter_context(patch.object(owner_for(candidate.db), 'history_uncommitted',
                        wraps=owner_for(candidate.db).history_uncommitted)) for candidate in runtime.state.orgs.values()]
                    for _ in range(3):
                        await self.tick(runtime)
                    self.assertTrue(all(reader.call_count == 0 for reader in readers))

    async def test_recovery_stop_winners_and_writer_rollback(self) -> None:
        from runtime.daemon import job_settlement
        for winner in ('stop', 'sweep', 'rollback'):
            with self.subTest(winner=winner):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    entered, release = threading.Event(), threading.Event()
                    proof = job_settlement._retained_job_death_proof
                    def stop_barrier(*args: object) -> object:
                        result = proof(*args)
                        if not entered.is_set():
                            entered.set()
                            if not release.wait(5):
                                raise TimeoutError('manual winner barrier not released')
                        return result
                    with ExitStack() as faults:
                        if winner == 'stop':
                            faults.enter_context(patch.object(job_settlement, '_retained_job_death_proof', side_effect=stop_barrier))
                            self.addCleanup(release.set)
                        if winner == 'rollback':
                            insert = org.db.insert_audit_log_uncommitted
                            def fail_audit(*args: object, **kwargs: object) -> object:
                                if len(args) > 2 and args[2] == 'job_run_failed':
                                    raise RuntimeError('synthetic terminal audit failure')
                                return insert(*args, **kwargs)
                            faults.enter_context(patch.object(org.db, 'insert_audit_log_uncommitted', side_effect=fail_audit))
                        async with self.recovery_runtime(org, client) as runtime:
                            if winner == 'stop':
                                try:
                                    async def observed() -> None:
                                        while not entered.is_set():
                                            await asyncio.sleep(.005)
                                    await asyncio.wait_for(observed(), 5)
                                    response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                                    self.assertEqual(response.status_code, 200, response.text)
                                finally:
                                    release.set()
                            await self.completed_pass(runtime)
                            if winner == 'rollback':
                                self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                                self.assertFalse(org.db.execute("SELECT 1 FROM audit_log WHERE action='job_run_failed'").fetchall())
                                faults.close()
                                for _ in range(2):
                                    await self.tick(runtime)
                            await self.assert_recovered(org, runtime)
                            response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                            self.assertEqual((response.status_code, response.json()['detail']['code']), (409, 'not_running'))

    async def test_recovery_native_readiness_and_shutdown_join(self) -> None:
        from runtime.daemon import job_settlement, jobs_runner
        for observation in (1, 2):
            with self.subTest(observation=observation):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    entered, release = threading.Event(), threading.Event()
                    phase = [0]
                    thread_ids = []
                    original_proof, original_open = job_settlement._retained_job_death_proof, Path.open
                    def proof(*args: object) -> object:
                        phase[0] += 1
                        return original_proof(*args)
                    def reader(path: Path, *args: object, **kwargs: object) -> object:
                        if str(path) == '/proc/sys/kernel/random/boot_id' and phase[0] == observation and not entered.is_set():
                            thread_ids.append(threading.get_ident())
                            entered.set()
                            if not release.wait(5):
                                raise TimeoutError('native reader barrier was not released')
                        return original_open(path, *args, **kwargs)
                    state = client._transport.app.state.daemon
                    closed = []
                    close_all = state.close_all
                    async def close() -> None:
                        closed.append(True)
                        await close_all()
                    with patch.object(job_settlement, '_retained_job_death_proof', side_effect=proof), \
                            patch.object(Path, 'open', new=reader), patch.object(state, 'close_all', side_effect=close):
                        context = self.recovery_runtime(org, client)
                        started = time.monotonic()
                        runtime = await context.__aenter__()
                        self.assertLess(time.monotonic() - started, 1)
                        exit_task = None
                        try:
                            async def wait_entered() -> None:
                                while not entered.is_set():
                                    await asyncio.sleep(.005)
                            await asyncio.wait_for(wait_entered(), 5)
                            self.assertNotEqual(thread_ids[0], threading.get_ident())
                            heartbeat = time.monotonic()
                            for _ in range(3):
                                await asyncio.sleep(.025)
                            self.assertLess(time.monotonic() - heartbeat, .5)
                            exit_task = asyncio.create_task(context.__aexit__(None, None, None))
                            async def joining() -> None:
                                while not any(t.get_coro().__qualname__ == 'job_recovery_loop' and t.cancelling()
                                              for t in asyncio.all_tasks()):
                                    await asyncio.sleep(.005)
                            await asyncio.wait_for(joining(), 1)
                            self.assertEqual(closed, [])
                            exit_task.cancel()  # Repeated shutdown cancellation cannot abandon native work.
                            await asyncio.sleep(.01)
                            self.assertEqual(closed, [])
                        finally:
                            release.set()
                            if exit_task is None:
                                exit_task = asyncio.create_task(context.__aexit__(None, None, None))
                            try:
                                await asyncio.wait_for(asyncio.shield(exit_task), 5)
                            except asyncio.CancelledError:
                                pass
                        self.assertEqual(closed, [True])
                        self.assertFalse(any(t.get_coro().__qualname__ == 'job_recovery_loop' for t in asyncio.all_tasks()))

    async def test_recovery_two_jobs_registered_finalizer(self) -> None:
        from runtime.daemon.routes import jobs
        from runtime.daemon import jobs_runner
        from runtime.models import BlockKind
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            result_ready, release = asyncio.Event(), asyncio.Event()
            spawn = jobs._spawn_job
            async def finish_later(**kwargs: object) -> object:
                result = await spawn(**kwargs)
                result_ready.set()
                await release.wait()
                return result
            org.db.insert_job(JobRecord(id='JOB-902', task_id='TASK-901', agent_name='worker',
                title='Synthetic registered finalizer', rationale='Two-job predicate and winner', script_text='exit 7',
                interpreter=JobInterpreter.BASH, persistent=True, created_at=datetime.now(timezone.utc).isoformat()))
            with patch.object(jobs, '_spawn_job', side_effect=finish_later):
                await jobs._run_job_core(org, job_id='JOB-902', cwd_override=None, timeout_override=None)
                registration = jobs_runner._RUNNER_TASKS[(org.db, 'JOB-902')]
                try:
                    await asyncio.wait_for(result_ready.wait(), 5)
                    org.db.update_task('TASK-901', block_kind=BlockKind.BLOCKED_ON_JOB,
                        blocked_on_job_ids='["JOB-901","JOB-902"]')
                    async with self.recovery_runtime(org, client) as runtime:
                        await self.completed_pass(runtime)
                        for _ in range(2):
                            await self.tick(runtime)
                        self.assertEqual(org.db.get_job('JOB-901').status.value, 'failed')
                        self.assertEqual(org.db.get_job('JOB-902').status.value, 'running')
                        self.assertIs(jobs_runner._RUNNER_TASKS[(org.db, 'JOB-902')], registration)
                        self.assertEqual(runtime.prompts, [])
                        release.set()
                        await asyncio.wait_for(asyncio.shield(registration.task), 5)
                        actual = org.db.get_job('JOB-902')
                        self.assertEqual((actual.status.value, actual.exit_code, actual.reason), ('completed', 7, None))
                        await self.assert_recovered(org, runtime)
                finally:
                    release.set()
                    await asyncio.wait_for(asyncio.shield(registration.task), 5)

    async def test_recovery_reused_leader_and_manual_parity(self) -> None:
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            occupant = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
            try:
                record_path = org.root / 'jobs/JOB-901.err.process.json'
                identity = json.loads(record_path.read_text())
                fields = Path(f'/proc/{occupant.pid}/stat').read_text().rpartition(')')[2].split()
                identity.update(pid=occupant.pid, pgid=occupant.pid, sid=occupant.pid, start_ticks=int(fields[19]) + 1)
                record_path.write_text(json.dumps(identity))
                async with self.recovery_runtime(org, client) as runtime:
                    await self.completed_pass(runtime)
                    for _ in range(3):
                        await self.tick(runtime)
                    self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                    self.assertIsNone(occupant.poll())
                    response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                    self.assertEqual(response.status_code, 200, response.text)
                    await self.assert_recovered(org, runtime)
            finally:
                if occupant.poll() is None:
                    occupant.terminate()
                occupant.wait(timeout=5)

    async def test_recovery_final_leader_read_and_slow_history(self) -> None:
        from runtime.daemon import job_settlement
        from runtime.orchestrator.producer_move import owner_for
        for fault in ('leader_read', 'slow_history'):
            with self.subTest(fault=fault):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    original_proof, original_open = job_settlement._retained_job_death_proof, Path.open
                    observations, final_done = [0], [False]
                    def proof(*args: object) -> object:
                        final_done[0] = False
                        observations[0] += 1
                        result = original_proof(*args)
                        final_done[0] = observations[0] % 2 == 0
                        return result
                    def reader(path: Path, *args: object, **kwargs: object) -> object:
                        if fault == 'leader_read' and final_done[0] and str(path) == f'/proc/{pids["pid"]}/stat':
                            raise PermissionError('synthetic unreadable leader at final veto')
                        return original_open(path, *args, **kwargs)
                    admission = owner_for(org.db)
                    history = admission.history_uncommitted
                    delayed = [False]
                    def slow_history() -> object:
                        if not delayed[0] and observations[0]:
                            delayed[0] = True
                            time.sleep(1.1)
                        return history()
                    with ExitStack() as faults:
                        faults.enter_context(patch.object(job_settlement, '_retained_job_death_proof', side_effect=proof))
                        faults.enter_context(patch.object(Path, 'open', new=reader))
                        if fault == 'slow_history':
                            faults.enter_context(patch.object(admission, 'history_uncommitted', side_effect=slow_history))
                        async with self.recovery_runtime(org, client) as runtime:
                            await self.completed_pass(runtime)
                            if fault == 'leader_read':
                                self.assertGreaterEqual(observations[0], 2)
                                self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                                self.assertEqual(runtime.prompts, [])
                            else:
                                self.assertTrue(delayed[0])
                                self.assertEqual(org.db.get_job('JOB-901').status.value, 'failed',
                                    'slow exhaustive history cannot refuse a positively proved candidate')
                            faults.close()
                            for _ in range(2):
                                await self.tick(runtime)
                            await self.assert_recovered(org, runtime)

    async def test_recovery_native_hold_and_cancel(self) -> None:
        from runtime.daemon import job_settlement
        from runtime.infrastructure.team_move_store import Diagnostic, FounderAdmission, Phase, TeamMoveStore
        import hashlib
        for case in ('team_hold', 'cancel'):
            with self.subTest(case=case):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    entered, release = threading.Event(), threading.Event()
                    proof = job_settlement._retained_job_death_proof
                    def barrier(*args: object) -> object:
                        result = proof(*args)
                        if not entered.is_set():
                            entered.set()
                            if not release.wait(5):
                                raise TimeoutError('hold/cancel candidate barrier not released')
                        return result
                    with patch.object(job_settlement, '_retained_job_death_proof', side_effect=barrier):
                        async with self.recovery_runtime(org, client) as runtime:
                            try:
                                async def observed() -> None:
                                    while not entered.is_set():
                                        await asyncio.sleep(.005)
                                await asyncio.wait_for(observed(), 5)
                                if case == 'cancel':
                                    response = await client.post('/api/v1/orgs/alpha/tasks/TASK-901/cancel', json={})
                                    self.assertEqual(response.status_code, 200, response.text)
                                else:
                                    z = '0' * 64
                                    expected = {n + '_digest': z for n in ('canonical', 'roster', 'naming', 'profile',
                                        'dependency', 'policy', 'skill_selection', 'permission')}
                                    expected.update(authority_namespace='synthetic', authority_generation=1,
                                        authority_digest=z, agent_revisions=[z, z])
                                    identity = dict(device=0, inode=1, mode=448)
                                    empty = hashlib.sha256(b'').hexdigest()
                                    request = dict(version=1, org_slug=org.slug, source_team='consultant', target_team='default',
                                        target_principal='founder', affected_agents=['consultant_codex', 'consultant_head'],
                                        demote='consultant_head', retire_source=True, drain_threads=False, expected=expected,
                                        files=[dict(path=p, identity=identity, before_base64='', before_digest=empty,
                                            after_base64='', after_digest=empty) for p in
                                            ('org/agents/consultant_codex.md', 'org/agents/consultant_head.md', 'org/teams.yaml')],
                                        workspaces=[dict(agent_id=a, path=str(self.scratch / 'synthetic-workspaces' / a), identity=identity)
                                            for a in ('consultant_codex', 'consultant_head')])
                                    org.db.execute("UPDATE tasks SET team='default' WHERE id='TASK-901'")
                                    org.db._conn.commit()
                                    store = TeamMoveStore(org.db, org.slug)
                                    hold = store.reserve(operation_key='synthetic-recovery-hold',
                                        request_bytes=json.dumps(request, sort_keys=True, separators=(',', ':')).encode(),
                                        admission=FounderAdmission(principal='founder', boundary='_require_human', org_slug=org.slug,
                                            admission_id='synthetic-validator-data', admitted_at='2026-11-19T00:00:00+00:00'))
                                    self.assertEqual(hold['active_slot'], 1)
                            finally:
                                release.set()
                            await self.completed_pass(runtime)
                            if case == 'cancel':
                                async def cancelled_job() -> None:
                                    while org.db.get_job('JOB-901').status.value == 'running':
                                        await asyncio.sleep(.01)
                                await asyncio.wait_for(cancelled_job(), 5)
                                self.assertEqual((org.db.get_job('JOB-901').status.value, org.db.get_job('JOB-901').reason), ('failed', 'task_ended'))
                                self.assertEqual(org.db.get_task('TASK-901').status.value, 'cancelled')
                                self.assertEqual(runtime.prompts, [])
                            else:
                                self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                                self.assertEqual(runtime.prompts, [])
                                ended = store.transition(hold['operation_id'], expected_revision=1,
                                    phase=Phase.ABANDONED, diagnostic=Diagnostic(code='synthetic-release'))
                                self.assertIsNone(ended['active_slot'])
                                org.db.execute("UPDATE tasks SET team='retiring' WHERE id='TASK-901'")
                                org.db._conn.commit()
                                for _ in range(2):
                                    await self.tick(runtime)
                                await self.assert_recovered(org, runtime)

    async def test_recovery_authentic_history_refusals(self) -> None:
        from runtime.daemon import job_settlement
        for fault in ('actor', 'producer', 'pause', 'attachment'):
            with self.subTest(fault=fault):
                async with self.retained() as (org, client, pids, ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    proof = job_settlement._retained_job_death_proof
                    original = [None]
                    injected = [False]
                    def inject(*args: object) -> object:
                        result = proof(*args)
                        if result is not None and not injected[0]:
                            injected[0] = True
                            with org.db._lock:
                                if fault == 'actor':
                                    row = org.db._conn.execute("SELECT id,payload FROM audit_log WHERE action='job_run_started'").fetchone()
                                    original[0] = tuple(row)
                                    org.db._conn.execute('UPDATE audit_log SET payload=? WHERE id=?', ('{}', row['id']))
                                elif fault == 'producer':
                                    original[0] = org.db.insert_audit_log_uncommitted('JOB-synthetic-invalid', 'worker',
                                        'producer_move_lifecycle', {'synthetic': 'malformed history'})
                                elif fault == 'pause':
                                    row = org.db._conn.execute("SELECT root_task_id,admission_journal_json FROM task_pause_controls WHERE root_task_id='TASK-901'").fetchone()
                                    original[0] = tuple(row)
                                    org.db._conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?', ('{', row['root_task_id']))
                                else:
                                    original[0] = org.slug
                                    org.slug = 'stale-attachment'
                                org.db._conn.commit()
                        return result
                    with patch.object(job_settlement, '_retained_job_death_proof', side_effect=inject):
                        async with self.recovery_runtime(org, client) as runtime:
                            await self.completed_pass(runtime)
                            self.assertTrue(injected[0])
                            self.assertEqual(org.db.get_job('JOB-901').status.value, 'running')
                            self.assertEqual(runtime.prompts, [])
                            with org.db._lock:
                                if fault == 'actor':
                                    org.db._conn.execute('UPDATE audit_log SET payload=? WHERE id=?', (original[0][1], original[0][0]))
                                elif fault == 'producer':
                                    org.db._conn.execute('DELETE FROM audit_log WHERE id=?', (original[0],))
                                elif fault == 'pause':
                                    org.db._conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?', (original[0][1], original[0][0]))
                                else:
                                    org.slug = original[0]
                                org.db._conn.commit()
                            for _ in range(2):
                                await self.tick(runtime)
                            await self.assert_recovered(org, runtime)

    async def test_recovery_prior_boot_prompt(self) -> None:
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            self.missing_record(org)
            self.witness(org)
            async with self.recovery_runtime(org, client) as runtime:
                await self.assert_recovered(org, runtime, reason='prior_boot_process_dead')
                await self.completed_pass(runtime)
                for _ in range(3):
                    await self.tick(runtime)
                self.assertEqual(len(runtime.prompts), 1)

    async def test_recovery_registration_preparation_gap(self) -> None:
        from runtime.daemon import jobs_runner
        from runtime.daemon.routes import jobs
        from runtime.models import BlockKind
        from runtime.orchestrator.producer_move import owner_for
        async with self.retained() as (org, client, pids, ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            entered, release = threading.Event(), threading.Event()
            read_registration = jobs_runner._registration_record
            def registration_record(*args: object) -> object:
                record = read_registration(*args)
                if args[0] == 'JOB-902':
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError('native registration gate was not released')
                return record
            org.db.insert_job(JobRecord(id='JOB-902', task_id='TASK-901', agent_name='worker',
                title='Synthetic preparation gap', rationale='Real native preparation and loop registration',
                script_text='exit 7', interpreter=JobInterpreter.BASH, persistent=True,
                created_at=datetime.now(timezone.utc).isoformat()))
            with patch.object(jobs_runner, '_registration_record', side_effect=registration_record):
                preparing = asyncio.create_task(jobs._run_job_core(org, job_id='JOB-902',
                    cwd_override=None, timeout_override=None))
                try:
                    async def native_ready() -> None:
                        while not entered.is_set():
                            await asyncio.sleep(.005)
                    await asyncio.wait_for(native_ready(), 5)
                    self.witness(org)  # Explicit historical boot fixture; no proof stub.
                    org.db.update_task('TASK-901', block_kind=BlockKind.BLOCKED_ON_JOB,
                        blocked_on_job_ids='["JOB-901","JOB-902"]')
                    async with self.recovery_runtime(org, client) as runtime:
                        await self.completed_pass(runtime)
                        self.assertNotIn((org.db, 'JOB-902'), jobs_runner._RUNNER_TASKS)
                        self.assertIn(('job', 'JOB-902'), owner_for(org.db).live)
                        self.assertEqual(org.db.get_job('JOB-902').status.value, 'running')
                        self.assertEqual(runtime.prompts, [])
                        release.set()
                        await asyncio.wait_for(asyncio.shield(preparing), 5)
                        registration = jobs_runner._RUNNER_TASKS.get((org.db, 'JOB-902'))
                        if registration is not None:
                            await asyncio.wait_for(asyncio.shield(registration.task), 5)
                        row = org.db.get_job('JOB-902')
                        self.assertEqual((row.status.value, row.exit_code, row.reason), ('completed', 7, None))
                        await self.assert_recovered(org, runtime)
                finally:
                    release.set()
                    await asyncio.wait_for(asyncio.shield(preparing), 5)

    async def stop(self, org: object, client: object, *, accepted: bool, session: bool = False,
                   reason: str = 'orphaned_process_dead', wakes: int = 1) -> object:
        before = org.db.get_job('JOB-901').model_dump()
        audit_count = org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0]
        output = {name: Path(before[name]).read_bytes() for name in ('stdout_path', 'stderr_path')}
        journals = [tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls').fetchall()]
        request = {}
        if session:
            org.sessions.set_active('TASK-901', 'worker', 'sess-synthetic-retained', org_slug='alpha')
            request = dict(headers={'Authorization': ''},
                           params=dict(task_id='TASK-901', session_id='sess-synthetic-retained'))
        with patch('os.killpg', wraps=os.killpg) as group_signal, patch('os.kill', wraps=os.kill) as pid_signal, \
                patch.object(org.event_bus, 'publish', wraps=org.event_bus.publish) as hints:
            result = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop', **request)
            group_signal.assert_not_called()
            pid_signal.assert_not_called()
        row = org.db.get_job('JOB-901')
        print(json.dumps(dict(route='POST /api/v1/orgs/alpha/jobs/JOB-901/stop', http=result.status_code,
            response=result.json(), job_status=row.status.value, reason=row.reason, exit_code=row.exit_code,
            owner_queue_size=org.orchestrator._queue._queue.qsize(), signalled=False,
            stop_caller='session' if session else 'founder', run_actor=before['reviewed_by']), sort_keys=True))
        self.assertEqual([tuple(r) for r in org.db.execute('SELECT * FROM task_pause_controls').fetchall()], journals)
        if accepted:
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual((row.status.value, row.reason, row.exit_code, row.duration_ms), ('failed', reason, None, None))
            self.assertIsNotNone(row.finished_at)
            queue = org.orchestrator._queue._queue
            self.assertEqual(queue.qsize(), wakes, 'existing terminal path wake count')
            audits = org.db.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='job_run_failed'").fetchall()
            self.assertEqual(len(audits), 1)
            start = org.db.execute("SELECT agent FROM audit_log WHERE task_id='TASK-901' "
                "AND action IN ('job_auto_started','job_run_started')").fetchall()
            self.assertEqual(len(start), 1)
            self.assertEqual(start[0]['agent'], before['reviewed_by'])
            self.assertEqual(tuple(audits[0][:2]), ('TASK-901', start[0]['agent']),
                             'terminal audit must preserve original run initiator')
            self.assertEqual(json.loads(audits[0]['payload']), dict(script_request_id='JOB-901',
                exit_code=None, duration_ms=None, reason=reason))
            again = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
            self.assertEqual(again.status_code, 409)
            self.assertEqual(again.json()['detail']['code'], 'not_running')
            self.assertEqual(queue.qsize(), wakes)
        else:
            hints.assert_not_called()
            self.assertEqual(result.status_code, 409, result.text)
            self.assertEqual(result.json()['detail']['code'], 'job_liveness_unknown')
            self.assertEqual(row.model_dump(), before)
            self.assertEqual(org.db.execute('SELECT count(*) FROM audit_log').fetchone()[0], audit_count)
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 0)
            self.assertFalse(org.db.execute("SELECT 1 FROM audit_log WHERE action='job_run_failed'").fetchall())
        self.assertEqual({name: Path(before[name]).read_bytes() for name in output}, output)
        return result

    def missing_record(self, org: object) -> None:
        (org.root / 'jobs/JOB-901.err.process.json').unlink()

    def set_job(self, org: object, **values: object) -> None:
        for key, value in values.items():
            org.db.execute(f'UPDATE jobs SET {key}=? WHERE id=?', (value, 'JOB-901'))
        org.db._conn.commit()

    def witness(self, org: object, payload: object = None, *, action: str = 'task_scratch_report') -> int:
        # Synthetic native audit history; never copied to a live org.
        witness = org.db.insert_audit_log('TASK-999', 'worker', action,
            payload if payload is not None else dict(boot_id='00000000-0000-4000-8000-000000000001',
                                                     decision='unavailable'))
        if payload is not None:  # Preserve falsy malformed/nonobject fixtures.
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (json.dumps(payload), witness))
            org.db._conn.commit()
        return witness

    async def test_audit_prior_boot_stop(self) -> None:
        for automatic, session, terminal in ((False, False, False), (True, True, False), (False, False, True)):
            with self.subTest(automatic=automatic, session=session, terminal=terminal):
                async with self.retained(automatic=automatic) as (org, client, pids, _ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    self.missing_record(org)
                    self.witness(org)
                    if terminal:
                        org.db.update_task('TASK-901', status=TaskStatus.COMPLETED)
                    with patch('runtime.daemon.job_fence_observation._read', side_effect=PermissionError('unrelated proc denial')):
                        await self.stop(org, client, accepted=True, session=session,
                                        reason='prior_boot_process_dead', wakes=0 if terminal else 1)

    async def test_audit_fetches_exclude_competing_writer(self) -> None:
        for lookup in ('start', 'report'):
            with self.subTest(lookup=lookup):
                async with self.retained() as (org, client, pids, _ready):
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    self.missing_record(org)
                    self.witness(org)
                    connection = org.db._conn
                    fetching, probed, fetched = (threading.Event() for _ in range(3))
                    overlaps, competing_rows, errors = [], [], []
                    armed = True

                    def compete() -> None:
                        acquired = False
                        try:
                            if not fetching.wait(5):
                                raise AssertionError('lookup never reached fetchall')
                            acquired = org.db._lock.acquire(blocking=False)
                            overlaps.append(acquired)
                            if acquired:
                                # A buggy fetch now overlaps an actual SQLite
                                # read inside another thread's DB lock hold.
                                competing_rows.extend(connection.execute('SELECT id FROM jobs').fetchall())
                            probed.set()
                            if acquired:
                                if not fetched.wait(5):
                                    raise AssertionError('fetch did not complete')
                            else:
                                with org.db._lock:
                                    competing_rows.extend(connection.execute('SELECT id FROM jobs').fetchall())
                        except BaseException as exc:
                            errors.append(repr(exc))
                        finally:
                            if acquired:
                                org.db._lock.release()
                            probed.set()

                    class Cursor:
                        def __init__(self, cursor: object) -> None:
                            self.cursor = cursor

                        def fetchall(self) -> list:
                            fetching.set()
                            try:
                                if not probed.wait(5):
                                    raise AssertionError('competing lock probe did not finish')
                                return self.cursor.fetchall()
                            finally:
                                fetched.set()

                    class Connection:
                        def __getattr__(self, name: str) -> object:
                            return getattr(connection, name)

                        def execute(self, sql: str, parameters: object = ()) -> object:
                            nonlocal armed
                            cursor = connection.execute(sql, parameters)
                            needle = ('SELECT id,agent,action,payload' if lookup == 'start'
                                      else 'INDEXED BY idx_audit_log_action')
                            if armed and needle in sql:
                                armed = False
                                return Cursor(cursor)
                            return cursor

                    competitor = threading.Thread(target=compete, name='retained-stop-writer')
                    competitor.start()
                    try:
                        with patch.object(org.db, '_conn', Connection()):
                            await self.stop(org, client, accepted=True, reason='prior_boot_process_dead')
                    finally:
                        fetching.set()
                        fetched.set()
                        await asyncio.to_thread(competitor.join, 5)
                    self.assertFalse(competitor.is_alive(), 'competing writer did not finish')
                    self.assertEqual(errors, [])
                    self.assertEqual([row['id'] for row in competing_rows], ['JOB-901'])
                    self.assertEqual(overlaps, [False], f'{lookup} fetch overlapped the competing DB lock holder')

    async def test_audit_evidence_negatives(self) -> None:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        invalid = [{}, dict(boot_id=None), dict(boot_id=17), dict(boot_id='bad'),
                   dict(boot_id=boot.upper()), [], 'text', dict(origin_boot_id='00000000-0000-4000-8000-000000000001'),
                   dict(boot_id=boot)]
        async with self.retained(member=True, detached=True) as (org, client, pids, ready):
            self.missing_record(org)
            async def detached() -> None:
                while os.getsid(pids['member']) != pids['member']:
                    await asyncio.sleep(.01)
            await asyncio.wait_for(detached(), 2)
            # Old/contradictory wall times never create a kernel-boot witness.
            org.db.execute("UPDATE jobs SET created_at='1900-01-01T00:00:00Z', reviewed_at='1900-01-01T00:00:01Z', "
                           "started_at='1900-01-01T00:00:02Z' WHERE id='JOB-901'")
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)
            start = org.db.execute("SELECT id FROM audit_log WHERE action='job_run_started'").fetchone()[0]
            for payload in invalid:
                with self.subTest(payload=payload):
                    witness = self.witness(org, payload)
                    await self.stop(org, client, accepted=False)
                    org.db.execute('DELETE FROM audit_log WHERE id=?', (witness,))
                    org.db._conn.commit()
            for raw in ('{', '[' * 1100 + '0' + ']' * 1100):
                witness = self.witness(org)
                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (raw, witness))
                org.db._conn.commit()
                await self.stop(org, client, accepted=False)
                org.db.execute('DELETE FROM audit_log WHERE id=?', (witness,))
                org.db._conn.commit()
            for action in ('memory_added', 'repository_preparation'):
                self.witness(org, dict(boot_id='00000000-0000-4000-8000-000000000001'), action=action)
            # W before S grants nothing. A separate W=S cannot exist under
            # audit_log's unique id and single-action row contract.
            org.db.execute("INSERT INTO audit_log(id,task_id,agent,action,payload,timestamp) "
                           "VALUES(0,'TASK-999','worker','task_scratch_report',?, '1900-01-01')",
                           (json.dumps(dict(boot_id='00000000-0000-4000-8000-000000000001')),))
            org.db._conn.commit()
            self.assertGreater(start, 0)
            await self.stop(org, client, accepted=False)  # live leader
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            await self.stop(org, client, accepted=False)  # surviving separate group
            self.assertTrue(Path(f"/proc/{pids['member']}").exists())
            self.assertFalse(Path(str(ready) + '.signalled').exists())
            os.kill(pids['member'], signal.SIGKILL)
            await self.reap_pid(pids['member'])
            await self.stop(org, client, accepted=False)  # positively reaped execution

    async def test_audit_bounds_and_platform(self) -> None:
        from runtime.daemon import job_death
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        async with self.retained() as (org, client, pids, _ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            self.missing_record(org)
            # A production-shaped indexed history. Only the finite suffix may
            # be decoded, regardless of its size or the negative result.
            org.db.execute("""WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<1000000)
                INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                SELECT 'TASK-999','worker','task_scratch_report',?, '1900-01-01' FROM n""",
                (json.dumps(dict(boot_id=boot)),))
            org.db._conn.commit()
            start = org.db.execute("SELECT id FROM audit_log WHERE action='job_run_started'").fetchone()[0]
            candidates = org.db.execute("SELECT id FROM audit_log WHERE action='task_scratch_report' AND id>? "
                                        "ORDER BY id LIMIT 65", (start,)).fetchall()
            old = json.dumps(dict(boot_id='00000000-0000-4000-8000-000000000001'))
            plan = org.db.execute("EXPLAIN QUERY PLAN SELECT id FROM audit_log INDEXED BY idx_audit_log_action "
                                 "WHERE action='task_scratch_report' AND id>? ORDER BY id LIMIT 64", (start,)).fetchall()
            print('bounded query plan:', [tuple(row) for row in plan])
            self.assertTrue(any('idx_audit_log_action' in row['detail'] and 'rowid>?' in row['detail'] for row in plan))
            original_loads = json.loads
            with patch.object(job_death.json, 'loads', wraps=original_loads) as decoded:
                await self.stop(org, client, accepted=False)
                # Shared json module also serves ASGI and actor validation;
                # count only these known witness payloads.
                self.assertEqual(sum(call.args[0] == json.dumps(dict(boot_id=boot)) for call in decoded.call_args_list), 64)
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (old, candidates[0]['id']))
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', ('x' * 65537, candidates[63]['id']))
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)  # Charge/validate the whole returned batch.
            org.db.execute('UPDATE audit_log SET payload=? WHERE id IN (?,?)',
                           (json.dumps(dict(boot_id=boot)), candidates[0]['id'], candidates[63]['id']))
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (old, candidates[64]['id']))
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)  # candidate 65 grants nothing
            # 64 maximum-sized candidates total 4 MiB, below the inherited
            # 16 MiB cap. Candidate and per-payload bounds make aggregate byte
            # exhaustion unreachable for admitted data, even with boot reads.
            maximum = json.dumps(dict(boot_id=boot, padding=''))
            maximum = json.dumps(dict(boot_id=boot, padding='x' * (65536 - len(maximum))))
            self.assertEqual(len(maximum.encode()), 65536)
            org.db.execute('UPDATE audit_log SET payload=? WHERE id BETWEEN ? AND ?',
                           (maximum, candidates[0]['id'], candidates[63]['id']))
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)
            org.db.execute('UPDATE audit_log SET payload=? WHERE id BETWEEN ? AND ?',
                           (json.dumps(dict(boot_id=boot)), candidates[0]['id'], candidates[63]['id']))
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (old, candidates[63]['id']))
            org.db._conn.commit()
            first = candidates[0]['id']
            for payload in ('x' * 65537, '{'):
                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (payload, first))
                org.db._conn.commit()
                if len(payload) > 65536:
                    with patch.object(job_death.json, 'loads', wraps=original_loads) as decoded:
                        await self.stop(org, client, accepted=False)
                        self.assertFalse(any(call.args[0] == payload for call in decoded.call_args_list))
                else:
                    # Malformed JSON consumes a candidate but is not a witness.
                    org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (json.dumps(dict(boot_id=boot)), first))
                    org.db._conn.commit()
            for platform in ('darwin',):
                with patch.object(job_death.sys, 'platform', platform):
                    await self.stop(org, client, accepted=False)
            original_open = Path.open
            for fault in ('unreadable', 'malformed', 'changed'):
                reads = 0

                def boot_read(path: Path, *args: object, **kwargs: object) -> object:
                    nonlocal reads
                    if path == Path('/proc/sys/kernel/random/boot_id'):
                        import io
                        reads += 1
                        if fault == 'unreadable':
                            raise PermissionError('synthetic boot denial')
                        return io.BytesIO(b'bad' if fault == 'malformed' else
                            (boot.encode() if reads == 1 else b'00000000-0000-4000-8000-000000000002'))
                    return original_open(path, *args, **kwargs)

                with self.subTest(boot=fault), patch.object(Path, 'open', boot_read):
                    await self.stop(org, client, accepted=False)
            # Exhaustion and SQL errors go through the actual helper, not a
            # replacement proof. Never accept results returned after deadline.
            original_fetch = org.db.fetch_all_readonly
            for fault in ('sql', 'busy', 'late', 'late_start'):
                def execute(sql: str, parameters: object = ()) -> object:
                    needle = ('SELECT id,agent,action,payload' if fault == 'late_start'
                              else 'INDEXED BY idx_audit_log_action')
                    if needle in sql:
                        if fault in ('sql', 'busy'):
                            import sqlite3
                            raise sqlite3.OperationalError('database is locked' if fault == 'busy' else 'synthetic I/O')
                        time.sleep(2.01)
                    return original_fetch(sql, parameters)
                with self.subTest(fault=fault), patch.object(org.db, 'fetch_all_readonly', side_effect=execute):
                    await self.stop(org, client, accepted=False)
            await self.stop(org, client, accepted=True, reason='prior_boot_process_dead')  # candidate 64

    async def test_audit_final_proof_changes(self) -> None:
        from runtime.daemon.routes import jobs
        from runtime.daemon import jobs_runner
        async with self.retained() as (org, client, pids, _ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            path = org.root / 'jobs/JOB-901.err.process.json'
            original_record = path.read_bytes()
            self.missing_record(org)
            witness = self.witness(org)
            start = dict(org.db.execute("SELECT * FROM audit_log WHERE action='job_run_started'").fetchone())
            from runtime.daemon import job_settlement
            proof = job_settlement._retained_job_death_proof
            # The barrier is the existing to_thread boundary, before acquisition
            # of the real writer. Every result is still proved by shipping code.
            for change in ('start_removed', 'start_duplicated', 'start_replaced', 'witness_removed', 'witness_boot',
                           'current_boot', 'valid_record', 'malformed_record', 'dangling_record',
                           'parent_replaced', 'job_changed', 'org_changed', 'attachment', 'registration'):
                before = org.db.get_job('JOB-901')
                calls = 0
                extra = None
                moved = path.parent.with_name('jobs-held')
                saved_db = org.db
                saved_slug = org.slug

                def collect(*args: object) -> dict | None:
                    nonlocal calls, extra
                    calls += 1
                    result = proof(*args)
                    if calls == 1:
                        if change == 'start_removed':
                            org.db.execute('DELETE FROM audit_log WHERE id=?', (start['id'],))
                        elif change == 'start_duplicated':
                            extra = org.db.insert_audit_log_uncommitted('TASK-901', start['agent'], start['action'], json.loads(start['payload']))
                        elif change == 'start_replaced':
                            org.db.execute('UPDATE audit_log SET id=id+10000 WHERE id=?', (start['id'],))
                        elif change == 'witness_removed':
                            org.db.execute('DELETE FROM audit_log WHERE id=?', (witness,))
                        elif change == 'witness_boot':
                            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?',
                                (json.dumps(dict(boot_id='00000000-0000-4000-8000-000000000003')), witness))
                        elif change == 'valid_record':
                            path.write_bytes(original_record)
                        elif change == 'malformed_record':
                            path.write_text('{')
                        elif change == 'dangling_record':
                            path.symlink_to('not-present')
                        elif change == 'parent_replaced':
                            path.parent.rename(moved)
                            path.parent.mkdir()
                        elif change == 'job_changed':
                            self.set_job(org, stdout_head='changed')
                        elif change == 'org_changed':
                            org.slug = 'changed'
                        elif change == 'attachment':
                            org.db = SimpleNamespace()
                        elif change == 'registration':
                            jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')] = SimpleNamespace(org_slug='wrong')
                        saved_db._conn.commit()
                    elif change == 'current_boot' and result is not None:
                        # A real boot-file change is supplied in the separate
                        # boot fault table; here compare its changed identity.
                        result = result | dict(boot_id='00000000-0000-4000-8000-000000000004')
                    return result

                with self.subTest(change=change), patch('runtime.daemon.job_settlement._retained_job_death_proof', side_effect=collect):
                    response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                    self.assertIn(response.status_code, (404, 409), response.text)
                org.db, org.slug = saved_db, saved_slug
                self.assertIsNone(org.db.get_job('JOB-901').finished_at)
                self.assertFalse(org.db.execute("SELECT 1 FROM audit_log WHERE action='job_run_failed'").fetchall())
                self.assertEqual(org.orchestrator._queue._queue.qsize(), 0)
                jobs_runner._RUNNER_TASKS.pop((org.db, 'JOB-901'), None)
                if path.is_symlink() or path.exists():
                    path.unlink()
                if moved.exists():
                    path.parent.rmdir()
                    moved.rename(path.parent)
                if extra is not None:
                    org.db.execute('DELETE FROM audit_log WHERE id=?', (extra,))
                if change == 'start_replaced':
                    org.db.execute('UPDATE audit_log SET id=? WHERE id=?', (start['id'], start['id'] + 10000))
                if change == 'start_removed':
                    org.db.execute('INSERT INTO audit_log(id,task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?,?)',
                        tuple(start[key] for key in ('id', 'task_id', 'agent', 'action', 'payload', 'timestamp')))
                if change == 'witness_removed':
                    org.db.execute("INSERT INTO audit_log(id,task_id,agent,action,payload,timestamp) "
                        "VALUES(?,'TASK-999','worker','task_scratch_report',?, '1900-01-01')",
                        (witness, json.dumps(dict(boot_id='00000000-0000-4000-8000-000000000001'))))
                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?',
                    (json.dumps(dict(boot_id='00000000-0000-4000-8000-000000000001')), witness))
                self.set_job(org, stdout_head=before.stdout_head)
                org.db._conn.commit()
            # An unrelated append cannot invalidate the same stable witness.
            def append(*args: object) -> dict | None:
                result = proof(*args)
                self.witness(org, dict(boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip()))
                return result
            with patch('runtime.daemon.job_settlement._retained_job_death_proof', side_effect=append):
                await self.stop(org, client, accepted=True, reason='prior_boot_process_dead')

    async def test_audit_selector_and_auth(self) -> None:
        import errno
        async with self.retained() as (org, client, pids, _ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            path = org.root / 'jobs/JOB-901.err.process.json'
            original = path.read_bytes()
            self.missing_record(org)
            self.witness(org)
            real_lstat = Path.lstat
            for number in (errno.EACCES, errno.EIO):
                def lstat(value: Path, *args: object, **kwargs: object) -> object:
                    if value == path:
                        raise OSError(number, 'synthetic leaf metadata failure')
                    return real_lstat(value, *args, **kwargs)
                with self.subTest(errno=number), patch.object(Path, 'lstat', lstat):
                    await self.stop(org, client, accepted=False)
            for kind in ('malformed', 'wrong_job', 'truncated', 'dangling', 'directory', 'unreadable', 'fifo'):
                with self.subTest(record=kind):
                    if kind == 'dangling':
                        path.symlink_to('missing')
                    elif kind == 'directory':
                        path.mkdir()
                    elif kind == 'fifo':
                        os.mkfifo(path)
                    else:
                        path.write_bytes(b'{' if kind in ('malformed', 'truncated') else original.replace(b'JOB-901', b'JOB-902'))
                    if kind == 'unreadable':
                        with patch('runtime.daemon.job_guardian.os.open', side_effect=PermissionError('synthetic read denial')):
                            await self.stop(org, client, accepted=False)
                    else:
                        await self.stop(org, client, accepted=False)
                    path.rmdir() if kind == 'directory' else path.unlink()
            moved = path.parent.with_name('jobs-held')
            path.parent.rename(moved)
            try:
                # Safe outputs remain accessible for the assertion helper.
                for kind in ('missing', 'symlink'):
                    with self.subTest(parent=kind):
                        if kind == 'symlink':
                            path.parent.symlink_to(moved, target_is_directory=True)
                        response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
                        self.assertEqual(response.status_code, 409, response.text)
                        if kind == 'symlink':
                            path.parent.unlink()
                self.assertEqual(org.db.get_job('JOB-901').status, JobStatus.RUNNING)
            finally:
                moved.rename(path.parent)
            # Existing start validation owns the actor. Valid witness must not
            # mask malformed/duplicate/mismatched starts or invalid timestamps.
            start = dict(org.db.execute("SELECT * FROM audit_log WHERE action='job_run_started'").fetchone())
            for payload in ('{', '[]', '{}', '[' * 1100 + '0' + ']' * 1100,
                            json.dumps(json.loads(start['payload']) | dict(reviewer='worker'))):
                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (payload, start['id']))
                org.db._conn.commit()
                await self.stop(org, client, accepted=False)
            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (start['payload'], start['id']))
            duplicate = org.db.insert_audit_log_uncommitted('TASK-901', start['agent'], start['action'], json.loads(start['payload']))
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)
            org.db.execute('DELETE FROM audit_log WHERE id=?', (duplicate,))
            org.db._conn.commit()
            for actor in (None, 'worker', 'other'):
                self.set_job(org, reviewed_by=actor)
                await self.stop(org, client, accepted=False)
            self.set_job(org, reviewed_by='founder')
            original_started = org.db.get_job('JOB-901').started_at
            for stamp in ('2020-01-01T00:00:00', '1900-01-01T00:00:00Z'):
                self.set_job(org, started_at=stamp)
                await self.stop(org, client, accepted=False)
            self.set_job(org, started_at=original_started)
            for params in ({}, dict(task_id='TASK-901', session_id='wrong')):
                response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop',
                                             headers={'Authorization': ''}, params=params)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()['detail']['code'], 'session_mismatch')
            response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop', headers={'Authorization': 'Bearer wrong'})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], 'session_mismatch')
            with patch.object(org.sessions, 'is_recovery_session', return_value=True):
                org.sessions.set_active('TASK-901', 'worker', 'sess-synthetic-retained', org_slug='alpha')
                response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop', headers={'Authorization': ''},
                    params=dict(task_id='TASK-901', session_id='sess-synthetic-retained'))
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()['detail']['code'], 'recovery_purpose_forbidden')
            await self.stop(org, client, accepted=True, reason='prior_boot_process_dead')

    async def test_audit_winner_rollback_and_notifications(self) -> None:
        async with self.retained() as (org, client, pids, _ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            self.missing_record(org)
            self.witness(org)
            before = org.db.get_job('JOB-901')
            with patch.object(org.db, 'insert_audit_log_uncommitted', side_effect=OSError('synthetic audit failure')):
                with self.assertRaisesRegex(OSError, 'synthetic audit failure'):
                    await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
            self.assertEqual(org.db.get_job('JOB-901'), before)
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 0)
            with patch.object(org.event_bus, 'publish', side_effect=OSError('synthetic hint failure')):
                responses = await asyncio.gather(*(client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop') for _ in range(2)))
            self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
            self.assertEqual(org.db.get_job('JOB-901').reason, 'prior_boot_process_dead')
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 1)
            self.assertEqual(org.db.execute("SELECT count(*) FROM audit_log WHERE action='job_run_failed'").fetchone()[0], 1)

    async def test_audit_two_job_waiter_and_notification_failure(self) -> None:
        from runtime.daemon.routes import jobs
        from runtime.models import BlockKind
        async with self.retained() as (org, client, pids, _ready):
            os.kill(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            self.missing_record(org)
            self.witness(org)
            org.db.insert_task(TaskRecord(id='TASK-902', brief='independent waiter', assigned_agent='worker',
                team='retiring', status=TaskStatus.IN_PROGRESS, current_session_id='sess-other',
                block_kind=BlockKind.BLOCKED_ON_JOB, blocked_on_job_ids='["JOB-901","JOB-902"]'))
            org.db.update_task('TASK-902', blocked_on_job_ids='["JOB-901","JOB-902"]')
            org.db.insert_job(JobRecord(id='JOB-902', task_id='TASK-902', agent_name='worker', title='other',
                rationale='waiter', script_text='true', interpreter='bash', status=JobStatus.RUNNING,
                created_at='2026-11-19T00:00:00Z'))
            with patch('runtime.daemon.jobs_runner.fire_resume_check_for_job', side_effect=OSError('synthetic notifier failure')):
                await self.stop(org, client, accepted=True, reason='prior_boot_process_dead', wakes=0)
            self.assertEqual(org.db.get_task('TASK-902').block_kind, BlockKind.BLOCKED_ON_JOB)
            # The existing notification path is idempotent and waits for ALL
            # jobs; a failed postcommit notification cannot undo the job CAS.
            jobs.fire_resume_check_for_job(org, 'JOB-901')
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 1)
            self.assertEqual(org.db.get_task('TASK-902').block_kind, BlockKind.BLOCKED_ON_JOB)
            org.db.transition_job_to_terminal('JOB-902', status=JobStatus.COMPLETED, exit_code=0,
                finished_at='2026-11-19T00:00:01Z', duration_ms=1, stdout_head='', stderr_head='', reason='')
            jobs.fire_resume_check_for_job(org, 'JOB-902')
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 2)
            # Repeat Stop has no new effects; duplicate external notifications
            # retain their existing queue/CAS semantics.
            response = await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
            self.assertEqual(response.status_code, 409)
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 2)

    async def test_audit_real_finalizer_wins(self) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.daemon.routes import jobs
        from runtime.daemon import jobs_runner
        from runtime.models import BlockKind
        from runtime.daemon.jobs_runner import JobRunResult
        from runtime.daemon.queue import TaskQueue
        from fastapi import HTTPException
        entered, finish = asyncio.Event(), asyncio.Event()

        async def spawn(**_kwargs: object) -> JobRunResult:
            entered.set()
            await finish.wait()
            return JobRunResult(status='failed', exit_code=23, duration_ms=7,
                stdout_head='winner', stderr_head='', stdout_bytes=6, stderr_bytes=0,
                truncated_stdout=False, truncated_stderr=False, reason='timeout')

        async with fixture(self.scratch / 'finalizer') as (org, client):
            org.orchestrator._queue = TaskQueue()
            org.orchestrator._main_loop = asyncio.get_running_loop()
            org.db.insert_task(TaskRecord(id='TASK-901', assigned_agent='worker', team='retiring',
                brief='finalizer race', status=TaskStatus.IN_PROGRESS, current_session_id='sess-synthetic-finalizer'))
            org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                title='finalizer race', rationale='synthetic execution result', script_text='true', interpreter='bash',
                created_at='2026-11-19T00:00:00Z'))
            with patch.object(jobs, '_spawn_job', side_effect=spawn):
                admitted = await jobs._run_job_core(org, job_id='JOB-901', cwd_override=None, timeout_override=None)
                self.assertEqual(admitted['status'], 'running', admitted)
                registration = jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')]
                await asyncio.wait_for(entered.wait(), 5)
                registration = jobs_runner._RUNNER_TASKS.pop((org.db, 'JOB-901'))
                self.witness(org)
                org.db.update_task('TASK-901', block_kind=BlockKind.BLOCKED_ON_JOB, blocked_on_job_ids='["JOB-901"]')
                from runtime.daemon import job_settlement
                proof = job_settlement._retained_job_death_proof
                loop = asyncio.get_running_loop()

                async def win() -> None:
                    jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')] = registration
                    finish.set()
                    await asyncio.wait_for(asyncio.shield(registration.task), 5)

                def collect(*args: object) -> dict | None:
                    result = proof(*args)
                    self.assertIsNotNone(result, 'initial audit proof must reach the finalizer barrier')
                    asyncio.run_coroutine_threadsafe(win(), loop).result(timeout=10)
                    return result

                try:
                    with patch('runtime.daemon.job_settlement._retained_job_death_proof', side_effect=collect), \
                            patch.object(org.event_bus, 'publish', wraps=org.event_bus.publish) as hints, \
                            patch.object(jobs, 'fire_resume_check_for_job', wraps=jobs.fire_resume_check_for_job) as wakes:
                        # At this existing transaction seam an earlier route
                        # classification has already admitted unknown liveness.
                        # The real finalizer wins before writer acquisition.
                        with self.assertRaises(HTTPException) as caught:
                            await jobs._stop_dead_retained_job(org, org.db.get_job('JOB-901'),
                                refusal=HTTPException(409, detail=dict(code='job_liveness_unknown')))
                        self.assertEqual(caught.exception.status_code, 409)
                        self.assertEqual(caught.exception.detail['code'], 'not_running')
                        self.assertEqual(hints.call_count, 1)
                        self.assertEqual(wakes.call_count, 1)
                    winner = org.db.get_job('JOB-901')
                    self.assertEqual((winner.status, winner.reason, winner.exit_code, winner.duration_ms),
                                     (JobStatus.FAILED, 'timeout', 23, 7))
                    audits = org.db.execute("SELECT payload FROM audit_log WHERE action='job_run_failed'").fetchall()
                    self.assertEqual(len(audits), 1)
                    self.assertEqual(json.loads(audits[0]['payload'])['reason'], 'timeout')
                    self.assertEqual(org.orchestrator._queue._queue.qsize(), 1)
                finally:
                    jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')] = registration
                    finish.set()
                    await asyncio.wait_for(asyncio.shield(registration.task), 5)
                    jobs_runner._RUNNER_TASKS.pop((org.db, 'JOB-901'), None)

    async def test_dead_group_stop_terminalizes_and_wakes_owner(self) -> None:
        for automatic, session in ((False, False), (True, False), (True, True)):
            with self.subTest(automatic=automatic, session=session):
                async with self.retained(automatic=automatic) as (org, client, pids, _ready):
                    os.killpg(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    self.assertEqual(org.db.get_job('JOB-901').reviewed_by, 'worker' if automatic else 'founder')
                    await self.stop(org, client, accepted=True, session=session)
                    if automatic:
                        # The retained authority reader authenticates the actual
                        # submit/terminal rows independently of the Stop caller.
                        job = org.db.execute("SELECT * FROM jobs WHERE id='JOB-901'").fetchone()
                        self.assertTrue(org.db._retained_v2_job_source_uncommitted(job,
                            SimpleNamespace(session_id='sess-synthetic-retained', attempts=(object(),))))

    async def test_manager_retained_stop(self) -> None:
        import httpx
        from runtime.daemon import jobs_runner

        url = '/api/v1/orgs/alpha/jobs/JOB-901/stop'
        for prior_boot in (False, True):
            with self.subTest(prior_boot=prior_boot):
                async with self.retained(automatic=True) as (org, client, pids, ready):
                    bindings = []
                    for agent, team in (('manager', 'retiring'), ('keeper', 'engineering')):
                        task = f'TASK-{902 + len(bindings)}'
                        sid = f'sess-test-{agent}'
                        org.db.insert_task(TaskRecord(id=task, brief='Stop caller', assigned_agent=agent,
                            team=team, status=TaskStatus.IN_PROGRESS, current_session_id=sid))
                        org.sessions.set_active(task, agent, sid, org_slug=org.slug)
                        bindings.append(dict(task_id=task, session_id=sid))
                    before = org.db.get_job('JOB-901')
                    output = Path(before.stdout_path).read_bytes(), Path(before.stderr_path).read_bytes()

                    async def stop(binding: dict[str, str]) -> httpx.Response:
                        return await client.post(url, headers={'Authorization': ''}, params=binding)

                    async def assert_unknown() -> None:
                        response = await stop(bindings[0])
                        self.assertEqual((response.status_code, response.json()['detail']['code']),
                                         (409, 'job_liveness_unknown'))
                        self.assertEqual(org.db.get_job('JOB-901'), before)

                    notifications = []
                    notify = jobs_runner.fire_resume_check_for_job

                    def observe(owner: object, job_id: str) -> None:
                        notifications.append((job_id, org.db.in_transaction, org.db.get_job_status(job_id)))
                        notify(owner, job_id)

                    with (patch('os.killpg', wraps=os.killpg) as group, patch('os.kill', wraps=os.kill) as single,
                          patch.object(jobs_runner, 'fire_resume_check_for_job', side_effect=observe)):
                        await assert_unknown()
                        Path(str(ready) + '.exit').touch()
                        await self.reap_pid(pids['pid'])
                        if prior_boot:
                            self.missing_record(org)
                            self.witness(org)
                            start = org.db.execute(
                                "SELECT id,payload FROM audit_log WHERE action='job_auto_started'").fetchone()
                            update = "UPDATE audit_log SET payload=? WHERE id=?"
                            org.db.execute(update, ('{', start['id']))
                            org.db.commit()
                            await assert_unknown()
                            org.db.execute(update, (start['payload'], start['id']))
                            org.db.commit()
                            duplicate = org.db.insert_audit_log(
                                'TASK-901', 'worker', 'job_auto_started', json.loads(start['payload']))
                            await assert_unknown()
                            org.db.execute("DELETE FROM audit_log WHERE id=?", (duplicate,))
                            org.db.commit()
                        else:
                            path = org.root / 'jobs/JOB-901.err.process.json'
                            original = path.read_bytes()
                            path.write_text(json.dumps(json.loads(original) | {'job_id': 'JOB-902'}))
                            await assert_unknown()
                            path.write_bytes(original)
                        denied = await stop(bindings[1])
                        self.assertEqual((denied.status_code, denied.json()['detail']['code']), (409, 'session_mismatch'))
                        self.assertEqual(org.db.get_job('JOB-901'), before)
                        self.assertEqual(notifications, [])
                        responses = await asyncio.wait_for(asyncio.gather(stop(bindings[0]), stop(bindings[0])), 10)
                        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
                        self.assertEqual(notifications, [('JOB-901', False, 'failed')])
                        group.assert_not_called()
                        single.assert_not_called()
                    row = org.db.get_job('JOB-901')
                    reason = 'prior_boot_process_dead' if prior_boot else 'orphaned_process_dead'
                    self.assertEqual((row.status, row.reason, row.exit_code, row.duration_ms), ('failed', reason, None, None))
                    self.assertEqual((row.agent_name, row.task_id, row.reviewed_by), ('worker', 'TASK-901', 'worker'))
                    self.assertEqual((Path(row.stdout_path).read_bytes(), Path(row.stderr_path).read_bytes()), output)
                    audits = org.db.execute("SELECT task_id,agent,action,payload FROM audit_log WHERE action IN "
                                            "('job_stopped','job_run_failed')").fetchall()
                    self.assertEqual(len(audits), 1)
                    self.assertEqual(tuple(audits[0][:3]), ('TASK-901', 'worker', 'job_run_failed'))
                    self.assertEqual(json.loads(audits[0]['payload']), dict(script_request_id='JOB-901',
                                     exit_code=None, duration_ms=None, reason=reason))
                    self.assertEqual(org.orchestrator._queue._queue.qsize(), 1)

    async def test_alive_group_stop_refuses_without_signalling(self) -> None:
        async with self.retained() as (org, client, pids, ready):
            await self.stop(org, client, accepted=False)
            self.assertTrue(Path(f"/proc/{pids['pid']}").exists())
            self.assertFalse(Path(str(ready) + '.signalled').exists())

    async def test_dead_leader_surviving_member_refuses(self) -> None:
        for separate_group in (False, True):
            with self.subTest(separate_group=separate_group):
                async with self.retained(member=True, separate_group=separate_group) as (org, client, pids, _ready):
                    if separate_group:
                        async def changed_group() -> None:
                            while os.getpgid(pids['member']) != pids['member']:
                                await asyncio.sleep(.01)
                        await asyncio.wait_for(changed_group(), 2)
                    os.kill(pids['pid'], signal.SIGKILL)
                    await self.reap_pid(pids['pid'])
                    self.assertTrue(Path(f"/proc/{pids['member']}").exists())
                    await self.stop(org, client, accepted=False)
                    # A member that moved groups still belongs to the old SID.
                    if separate_group:
                        os.kill(pids['member'], signal.SIGKILL)
                        await self.reap_pid(pids['member'])

    async def test_missing_invalid_identity_and_unavailable_fence_refuse(self) -> None:
        async with self.retained() as (org, client, pids, _ready):
            os.killpg(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            path = org.root / 'jobs/JOB-901.err.process.json'
            original = path.read_bytes()
            path.unlink()  # Identity sidecar only; never a fence or hold.
            await self.stop(org, client, accepted=False)
            for changed in ({'job_id': 'JOB-902'}, {'start_ticks': None}, {'pid': True},
                            {'boot_id': 'invalid'}, {'started_at': 'invalid'}):
                with self.subTest(identity=changed):
                    path.write_text(json.dumps(json.loads(original) | changed))
                    await self.stop(org, client, accepted=False)
            path.write_bytes(original)
            with patch('runtime.daemon.job_death.sys.platform', 'darwin'):
                await self.stop(org, client, accepted=False)
            with patch('runtime.daemon.job_death.Path.iterdir', side_effect=OSError('synthetic census I/O')):
                await self.stop(org, client, accepted=False)
            with patch('runtime.daemon.job_death.Path.iterdir', side_effect=lambda *_:
                       iter(Path('/proc') / f'entry-{i}' for i in range(65537))):
                await self.stop(org, client, accepted=False)
            with patch('runtime.daemon.job_fence_observation._read', side_effect=PermissionError('synthetic proc denial')):
                await self.stop(org, client, accepted=False)

    async def test_reused_pid_needs_empty_group_and_observed_fence(self) -> None:
        from runtime.daemon.job_guardian import process_identity
        async with self.retained() as (org, client, pids, _ready):
            os.killpg(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            # Real unrelated process with a different PGID/SID, synthetic old
            # start pin: deterministic PID-reuse evidence without forcing reuse.
            unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
            try:
                identity = process_identity(unrelated.pid)
                identity.update(job_id='JOB-901', pgid=unrelated.pid, sid=unrelated.pid,
                                start_ticks=identity['start_ticks'] - 1)
                path = org.root / 'jobs/JOB-901.err.process.json'
                path.write_text(json.dumps(identity))
                with patch('runtime.daemon.job_fence_observation._read', side_effect=OSError('synthetic unavailable')):
                    await self.stop(org, client, accepted=False)
                await self.stop(org, client, accepted=True)
                self.assertIsNone(unrelated.poll(), 'reused unrelated PID was signalled')
            finally:
                unrelated.kill()
                unrelated.wait(timeout=5)

    async def test_final_proof_recheck_and_audit_rollback(self) -> None:
        from runtime.daemon.job_death import prove_job_dead
        async with self.retained() as (org, client, pids, _ready):
            os.killpg(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            start = dict(org.db.execute("SELECT * FROM audit_log WHERE action='job_run_started'").fetchone())
            for actor in (None, 'other', 'worker'):
                with self.subTest(reviewed_by=actor):
                    org.db.execute("UPDATE jobs SET reviewed_by=? WHERE id='JOB-901'", (actor,))
                    org.db._conn.commit()
                    await self.stop(org, client, accepted=False)
            org.db.execute("UPDATE jobs SET reviewed_by='founder' WHERE id='JOB-901'")
            for changed in (dict(agent='worker'), dict(payload='{'), dict(payload='[]'), dict(payload='{}'),
                            dict(payload=json.dumps(json.loads(start['payload']) | {'reviewer': 'worker'})),
                            dict(action='job_auto_started'), dict(task_id='TASK-902')):
                with self.subTest(start_evidence=changed):
                    org.db.execute("UPDATE audit_log SET agent=?,payload=?,action=?,task_id=? WHERE id=?",
                        tuple(changed.get(k, start[k]) for k in ('agent', 'payload', 'action', 'task_id')) + (start['id'],))
                    org.db._conn.commit()
                    await self.stop(org, client, accepted=False)
            org.db.execute("UPDATE audit_log SET agent=?,payload=?,action=?,task_id=? WHERE id=?",
                tuple(start[k] for k in ('agent', 'payload', 'action', 'task_id', 'id')))
            duplicate = org.db.insert_audit_log_uncommitted('TASK-901', start['agent'], start['action'],
                json.loads(start['payload']))
            org.db._conn.commit()
            await self.stop(org, client, accepted=False)
            org.db.execute('DELETE FROM audit_log WHERE id=?', (duplicate,))
            org.db._conn.commit()
            path = org.root / 'jobs/JOB-901.err.process.json'
            original = path.read_bytes()
            calls = 0

            def change_identity(*args: object) -> dict | None:
                nonlocal calls
                calls += 1
                if calls == 2:
                    identity = json.loads(original)
                    identity['start_ticks'] += 1
                    path.write_text(json.dumps(identity))
                return prove_job_dead(*args)

            with patch('runtime.daemon.job_death.prove_job_dead', side_effect=change_identity):
                await self.stop(org, client, accepted=False)
            self.assertEqual(calls, 2, 'final proof was not recollected')
            path.write_bytes(original)
            before = org.db.get_job('JOB-901').model_dump()
            with patch.object(org.db, 'insert_audit_log_uncommitted', side_effect=OSError('synthetic audit failure')):
                with self.assertRaisesRegex(OSError, 'synthetic audit failure'):
                    await client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop')
            self.assertEqual(org.db.get_job('JOB-901').model_dump(), before)
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 0)
            await self.stop(org, client, accepted=True)

    async def test_prior_boot_and_concurrent_stop_single_terminal(self) -> None:
        import uuid
        async with self.retained() as (org, client, pids, _ready):
            os.killpg(pids['pid'], signal.SIGKILL)
            await self.reap_pid(pids['pid'])
            path = org.root / 'jobs/JOB-901.err.process.json'
            path.write_text(json.dumps(json.loads(path.read_text()) | {'boot_id': str(uuid.uuid4())}))
            responses = await asyncio.gather(*(client.post('/api/v1/orgs/alpha/jobs/JOB-901/stop') for _ in range(2)))
            self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
            self.assertEqual(org.db.get_job('JOB-901').reason, 'orphaned_process_dead')
            self.assertEqual(org.orchestrator._queue._queue.qsize(), 1)
            self.assertEqual(len(org.db.execute("SELECT 1 FROM audit_log WHERE action='job_run_failed'").fetchall()), 1)


@unittest.skipUnless(sys.platform == 'linux', 'Linux transient user-scope process venue')
class JobScopeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        import ctypes
        self.libc = ctypes.CDLL(None, use_errno=True)
        original = ctypes.c_int()
        self.assertEqual(self.libc.prctl(37, ctypes.byref(original), 0, 0, 0), 0)
        self.assertEqual(self.libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(self.libc.prctl, 36, original.value, 0, 0, 0)

    async def exercise(self, *, read_error: bool = False, fallback: bool = False,
                       budget: int | None = None, lost_scope: bool = False) -> None:
        from scripts.test_agent_retirement import fixture
        from runtime.daemon import jobs_runner
        from runtime.daemon.routes import jobs
        from runtime.daemon.sessions import OrgFenceGuardian
        from runtime.platform.linux_systemd import LinuxSystemdBackend
        release, observed = asyncio.Event(), asyncio.Event()
        original_spawn = jobs._spawn_job
        results = []
        registration = None
        child_pid = None

        async def hold_terminal(**kwargs):
            try:
                result = await original_spawn(**kwargs)
                results.append(result)
                return result
            finally:
                observed.set()
                await release.wait()

        script = ("import subprocess,sys\n"
                  "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'], "
                  "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                  "print(child.pid,flush=True)\n"
                  "sys.exit(7)\n") if not fallback else "print('fallback')\n"
        with tempfile.TemporaryDirectory(prefix='job-scope-') as temp:
            async with fixture(Path(temp) / 'org') as (org, _client):
                daemon_guardian = OrgFenceGuardian(org.db._org_access_fence)
                org.db.insert_task(TaskRecord(id='TASK-901', brief='Disposable scope fixture',
                    assigned_agent='worker', team='retiring', status=TaskStatus.IN_PROGRESS,
                    current_session_id='sess-synthetic-scope'))
                org.db.insert_job(JobRecord(id='JOB-901', task_id='TASK-901', agent_name='worker',
                    title='Disposable scope fixture', rationale='Linux job closure', script_text=script,
                    interpreter=JobInterpreter.PYTHON3, persistent=True, max_runtime_seconds=budget,
                    created_at='2026-12-12T00:00:00+00:00'))
                try:
                    with ExitStack() as stack:
                        if fallback:
                            stack.enter_context(patch.object(LinuxSystemdBackend, 'probe',
                                return_value=LinuxSystemdBackend()._unhealthy(time.monotonic(), 'synthetic unavailable')))
                        stack.enter_context(patch.object(jobs, '_spawn_job', side_effect=hold_terminal))
                        launched = await jobs._run_job_core(org, job_id='JOB-901', cwd_override=None, timeout_override=None)
                        self.assertEqual(launched['status'], 'running')
                        registration = jobs_runner._RUNNER_TASKS[(org.db, 'JOB-901')]
                        await asyncio.wait_for(observed.wait(), 15)
                        self.assertTrue(results, org.db.get_job('JOB-901'))
                        result = results[0]
                        self.assertEqual((result.status, result.exit_code), ('completed', 0 if fallback else 7), result)
                        self.assertIsNotNone(registration.process.returncode)
                        fd = registration.org_fence_fd
                        self.assertIsNotNone(fd, 'process return alone released the duplicate fence fd')
                        os.fstat(fd)
                        if not fallback:
                            child_pid = int(result.stdout_head.strip())
                            try:
                                state = Path(f'/proc/{child_pid}/stat').read_text().rpartition(')')[2].split()[0]
                            except FileNotFoundError:
                                state = 'absent'
                            self.assertIn(state, ('absent', 'Z'), 'setsid descendant survived job end')
                            identity = read_record(Path(registration.process_stderr_path + '.process.json'))
                            scope = identity['scope']
                            self.assertTrue(LinuxSystemdBackend()._observe_cleanup(scope['unit'], scope['cgroup'],
                                time.monotonic()+2, expected_invocation=scope['invocation_id']).quiescent)
                            self.assertNotEqual(LinuxSystemdBackend()._proc_cgroup(os.getpid()), scope['cgroup'])
                            self.assertIsNone(daemon_guardian.process.poll(), 'job teardown killed the daemon fence guardian')
                            self.assertNotEqual(LinuxSystemdBackend()._proc_cgroup(daemon_guardian.process.pid), scope['cgroup'])
                        else:
                            self.assertIn('fallback', Path(registration.process_stderr_path).read_text())
                        if lost_scope:
                            identity_path = Path(registration.process_stderr_path + '.process.json')
                            damaged = read_record(identity_path)
                            del damaged['scope']
                            identity_path.write_text(json.dumps(damaged))
                        with ExitStack() as native:
                            if read_error:
                                native.enter_context(patch.object(LinuxSystemdBackend, '_cleanup_members',
                                    side_effect=PermissionError('synthetic cgroup read denial')))
                            release.set()
                            await asyncio.wait_for(asyncio.shield(registration.task), 10)
                        if read_error or lost_scope:
                            self.assertEqual(registration.org_fence_fd, fd)
                            os.fstat(fd)  # Native unreadability must leave the original duplicate open.
                        else:
                            self.assertIsNone(registration.org_fence_fd)
                            with self.assertRaises(OSError):
                                os.fstat(fd)
                        self.assertEqual(org.db.get_job('JOB-901').exit_code, 0 if fallback else 7)
                finally:
                    release.set()
                    if registration is not None:
                        if registration.process is not None and registration.process.returncode is None:
                            os.killpg(registration.process.pid, signal.SIGKILL)
                            await asyncio.wait_for(registration.process.wait(), 5)
                        if not registration.task.done():
                            registration.task.cancel()
                        await asyncio.gather(registration.task, return_exceptions=True)
                        if registration.org_fence_fd is not None:
                            os.close(registration.org_fence_fd)
                            registration.org_fence_fd = None
                    if child_pid is None and results and not fallback:
                        child_pid = int(results[0].stdout_head.strip())
                    if child_pid is not None:
                        try:
                            if os.waitpid(child_pid, os.WNOHANG)[0] == 0:
                                os.kill(child_pid, signal.SIGKILL)
                                os.waitpid(child_pid, 0)
                        except ChildProcessError:
                            pass
                    if registration is not None and registration.process is not None:
                        while True:
                            try:
                                if os.waitpid(-registration.process.pid, os.WNOHANG)[0] == 0:
                                    break
                            except ChildProcessError:
                                break
                    if daemon_guardian.process.poll() is None:
                        daemon_guardian.close_confirmed()
                    await asyncio.sleep(0)

    async def test_setsid_escape_and_fence_ordering(self) -> None:
        await self.exercise()

    async def test_bounded_setsid_escape_preserves_exit(self) -> None:
        await self.exercise(budget=20)

    async def test_scope_read_error_keeps_fence_open(self) -> None:
        await self.exercise(read_error=True)

    async def test_lost_scope_identity_keeps_fence_open(self) -> None:
        await self.exercise(lost_scope=True)

    async def test_backend_unavailable_uses_visible_option_a_fallback(self) -> None:
        await self.exercise(fallback=True)

    async def check_launcher_loss(self, *, kill_group: bool = False, lost_scope: bool = False) -> None:
        from runtime.daemon.job_death import prove_job_dead
        from runtime.daemon.job_scope import job_scope_empty, prepare_job_scope
        from runtime.platform.linux_systemd import LinuxSystemdBackend
        backend = LinuxSystemdBackend()
        with tempfile.TemporaryDirectory(prefix='job-scope-restart-') as temp:
            root = Path(temp)
            home, org = root / 'home', root / 'org'
            (home / 'org-access-fences').mkdir(parents=True)
            (org / 'jobs').mkdir(parents=True)
            (home / 'org-access-fences' / (org_access_key(org) + '.lock')).touch(mode=0o600)
            err, ready = org / 'jobs/JOB-901.err', root / 'ready.json'
            unit = prepare_job_scope(str(err), 'JOB-901')
            self.assertIsNotNone(unit, 'healthy Linux scope venue required')
            payload = ("import json,os,signal,subprocess,sys,time; "
                "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                "child=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)'],start_new_session=True); "
                f"open({str(ready)!r},'w').write(json.dumps([os.getpid(),child.pid])); "
                "time.sleep(60)")
            command = backend.scope_argv(unit, 'happyranch.slice', tuple([
                *helper_argv(), '--seconds', '2', '--scope-unit', unit,
                '--stderr-path', str(err), '--job-id', 'JOB-901', sys.executable, '-c', payload]))
            launcher = ("import json,subprocess,sys,time; "
                "child=subprocess.Popen(json.loads(sys.argv[1]),start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); "
                "print(child.pid,flush=True); time.sleep(60)")
            parent = subprocess.Popen([sys.executable, '-c', launcher, json.dumps(command)], stdout=subprocess.PIPE, text=True)
            owned = []
            scope = None
            try:
                guardian = int(parent.stdout.readline())
                owned.append(guardian)
                end = time.monotonic() + 3
                while not ready.exists() and time.monotonic() < end:
                    await asyncio.sleep(.02)
                self.assertTrue(ready.exists(), 'scoped script did not start')
                owned.extend(json.loads(ready.read_text()))
                identity_path = Path(str(err) + '.process.json')
                identity_bytes = identity_path.read_bytes()
                identity = read_record(identity_path)
                scope = identity['scope']
                parent.kill()  # Only this fixture's direct, unreaped launcher.
                self.assertEqual(parent.wait(timeout=2), -signal.SIGKILL)
                self.assertEqual(backend._cleanup_unit(unit, time.monotonic()+2).active, 'active')
                self.assertFalse(job_scope_empty(identity), 'parent death falsely emptied the job scope')
                self.assertIsNone(prove_job_dead(home, org, 'JOB-901'))
                if kill_group:
                    # Model an abrupt original-group kill: the setsid child is
                    # still in the scope after BOTH group/session members reap.
                    os.killpg(guardian, signal.SIGKILL)
                    for pid in owned[:2]:
                        os.waitpid(pid, 0)
                    del owned[:2]
                    self.assertFalse(job_scope_empty(identity))
                    if lost_scope:
                        damaged = dict(identity)
                        del damaged['scope']
                        identity_path.write_text(json.dumps(damaged))
                    self.assertIsNone(prove_job_dead(home, org, 'JOB-901'),
                        'retained recovery ignored the surviving scope member')
                    backend._teardown_and_verify(unit, scope['cgroup'], 1)
                # Otherwise the guardian's original budget survives parent loss.
                end = time.monotonic() + 9
                while not job_scope_empty(identity) and time.monotonic() < end:
                    await asyncio.sleep(.05)
                if not kill_group:
                    self.assertTrue(timeout_observed(str(err)))
                self.assertTrue(job_scope_empty(identity), 'independent guardian left scope populated after budget')
                for pid in owned:
                    os.waitpid(pid, 0)
                owned.clear()
                # Whole-scope KILL also kills the guardian's systemctl child.
                # Reap adopted test-owned members of this original group.
                while True:
                    try:
                        os.waitpid(-guardian, 0)
                    except ChildProcessError:
                        break
                identity_path.write_bytes(identity_bytes)
                self.assertIsNotNone(prove_job_dead(home, org, 'JOB-901'))
            finally:
                if parent.poll() is None:
                    parent.kill()
                parent.wait(timeout=2)
                parent.stdout.close()
                if ready.exists():
                    owned.extend(pid for pid in json.loads(ready.read_text()) if pid not in owned)
                cg = scope['cgroup'] if scope is not None else backend._cleanup_unit(unit, time.monotonic()+2).cgroup
                if cg:
                    backend._teardown_and_verify(unit, cg, 1)
                for pid in owned:
                    try:
                        if os.waitpid(pid, os.WNOHANG)[0] == 0:
                            os.kill(pid, signal.SIGKILL)
                            os.waitpid(pid, 0)
                    except ChildProcessError:
                        pass
                if owned:
                    while True:
                        try:
                            if os.waitpid(-guardian, os.WNOHANG)[0] == 0:
                                break
                        except ChildProcessError:
                            break

    async def test_scope_survives_launcher_loss_and_guardian_cleans_escape(self) -> None:
        await self.check_launcher_loss()

    async def test_retained_recovery_requires_scope_empty_after_group_reap(self) -> None:
        await self.check_launcher_loss(kill_group=True)

    async def test_retained_recovery_rejects_lost_scope_identity(self) -> None:
        await self.check_launcher_loss(kill_group=True, lost_scope=True)

    async def test_output_cap_cleans_escape_holding_output_pipes(self) -> None:
        from runtime.daemon.job_scope import job_scope_empty
        from runtime.platform.linux_systemd import LinuxSystemdBackend
        with tempfile.TemporaryDirectory(prefix='job-scope-cap-') as temp:
            root = Path(temp)
            err, ready = root / 'job.err', root / 'ready'
            script = ("import subprocess,sys,time\n"
                "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],start_new_session=True)\n"
                f"open({str(ready)!r},'w').write(str(child.pid))\n"
                "print('x'*10000,flush=True)\n"
                "time.sleep(60)\n")
            identity = None
            try:
                result = await asyncio.wait_for(run_job(script_text=script, interpreter='python3', cwd=temp,
                    stdout_path=str(root / 'job.out'), stderr_path=str(err), max_runtime_seconds=None,
                    max_output_bytes=100, publish=lambda event: None), 10)
                self.assertEqual((result.status, result.reason, result.exit_code), ('failed', 'output_cap', -signal.SIGKILL))
                identity = read_record(Path(str(err) + '.process.json'))
                self.assertTrue(job_scope_empty(identity), 'cap-killed group left the escaped pipe holder alive')
                pid = int(ready.read_text())
                try:
                    state = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()[0]
                except FileNotFoundError:
                    state = 'absent'
                self.assertIn(state, ('absent', 'Z'))
            finally:
                if identity is None and Path(str(err) + '.process.json').exists():
                    identity = read_record(Path(str(err) + '.process.json'))
                if identity is not None:
                    scope = identity['scope']
                    LinuxSystemdBackend()._teardown_and_verify(scope['unit'], scope['cgroup'], 1)
                if ready.exists():
                    pid = int(ready.read_text())
                    try:
                        if os.waitpid(pid, os.WNOHANG)[0] == 0:
                            os.kill(pid, signal.SIGKILL)
                            os.waitpid(pid, 0)
                    except ChildProcessError:
                        pass
                if identity is not None:
                    while True:
                        try:
                            if os.waitpid(-identity['pid'], os.WNOHANG)[0] == 0:
                                break
                        except ChildProcessError:
                            break


if __name__ == '__main__':
    unittest.main()
