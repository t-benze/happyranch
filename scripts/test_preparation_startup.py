"""THR-357 Fix 2: real prepare/refresh receipts and initial startup seam."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import patch

from scripts.test_agent_retirement import fixture, PREFIX
from scripts.mac_native.suite_repo_refresh import git, git_environment, stale_clone
from runtime.daemon import __main__ as entry
from runtime.daemon.lifetime_lock import LockProof
from runtime.infrastructure.memory_collection import CollectionObserver
from runtime.models import JobInterpreter, JobRecord, JobStatus, TaskRecord
from runtime.orchestrator.host_supervisor import build_default_host_supervisor
from runtime.orchestrator.task_pause import TaskInvocation
from runtime.orchestrator import workspace_adapters as adapters
from runtime.platform.macos_process_group import MacOSProcessGroupBackend

PROVEN = LockProof(True, False, 'earlier_lock_holders_gone', None)
ACTION = 'repository_preparation_startup_closed'


def capture(org: Any, proof: LockProof = PROVEN) -> Any:
    # Base production still reaches the observable assertion for RED evidence.
    try:
        from runtime.daemon.preparation_recovery import StartupPreparations
    except ImportError:
        return None
    return StartupPreparations(org.orchestrator, proof)


def sweep(org: Any, captured: Any) -> Any:
    kwargs = ({'startup_preparations': captured}
              if 'startup_preparations' in inspect.signature(entry._sweep_on_startup).parameters else {})
    return entry._sweep_on_startup(org.db, org.orchestrator._queue, org.slug,
                                   org.orchestrator, **kwargs)


def journal(org: Any) -> list[dict]:
    with org.db._lock:
        return deepcopy(org.db._task_pause_store.row_uncommitted('TASK-stuck')['journal']['entries'])


def audits(org: Any) -> list[tuple]:
    return [tuple(r) for r in org.db.execute('SELECT * FROM audit_log ORDER BY id')]


def seed(org: Any, scratch: Path, *, linked: bool = False, children: list[Any] | None = None,
         job_wait: bool = False, backend: Any = None) -> tuple[TaskInvocation, Path]:
    """Interrupt the real refresh worker before its original caller's completion.

    Default process-group cases use no service. Private Linux supplies its qualified backend.
    The fault drops subsequent emissions after an actual committed started row;
    the original supervisor still disposes/reaps the gate child for test hygiene.
    No receipt, PID, phase or executor/session-start evidence is fabricated.
    """
    generated, _, _ = stale_clone(scratch)
    workspace = org.root / 'workspaces' / 'worker'
    if linked:
        primary = scratch / 'primary'
        (generated / 'repos' / 'sample').rename(primary)
        (workspace / 'repos').mkdir()
        git(primary, 'worktree', 'add', '--detach', str(workspace / 'repos' / 'sample'), 'HEAD')
    else:
        (generated / 'repos').rename(workspace / 'repos')
    org.db.insert_task(TaskRecord(id='TASK-stuck', brief='Synthetic interrupted refresh',
                                  assigned_agent='worker', team='retiring'))
    if job_wait:
        org.db.update_task('TASK-stuck', status='in_progress', block_kind='blocked_on_job',
            blocked_on_job_ids='["JOB-synthetic"]', orchestration_step_count=1)
        org.db.insert_job(JobRecord(id='JOB-synthetic', task_id='TASK-stuck', agent_name='worker',
            title='Prior job', rationale='Interrupted continuation', script_text='pass',
            interpreter=JobInterpreter.PYTHON3, status=JobStatus.FAILED, created_at='2026-11-30T00:00:00+00:00'))
    observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
    org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
    owner = TaskInvocation(org.orchestrator, org.db.get_task('TASK-stuck'), 'worker', 'reserved-new-sid')
    owner.prepare()
    supervisor = build_default_host_supervisor(backend=MacOSProcessGroupBackend() if backend is None else backend)
    original = adapters._RepoPreparationEvidence.emit
    interrupted = False
    def emit(evidence: Any, phase: str, **facts: Any) -> int:
        nonlocal interrupted
        if interrupted:
            raise RuntimeError('synthetic interrupted emitter')
        result = original(evidence, phase, **facts)
        if phase == 'started':
            if children is not None:
                children.append(evidence.children[facts['request_ref']])
            interrupted = True
            raise RuntimeError('synthetic interruption after committed child start')
        return result
    work = []
    try:
        with patch.object(adapters._RepoPreparationEvidence, 'emit', emit):
            adapters._repo_refresh_batch(workspace, owner, supervisor,
                time.monotonic()+adapters._REPO_REFRESH_SECONDS, threading.Event(), work)
    finally:
        for record in work:
            record['lease'].__exit__(None, None, None)
    assert interrupted, ('must reach real started commit', [(r['evidence'].sequence if r['evidence'] else None, r['outcome']) for r in work], supervisor.probe())
    assert journal(org)[0]['phase'] == 'prepared'
    assert org.db.get_task('TASK-stuck').current_session_id is None
    history = org.db.repository_preparation_history_uncommitted('TASK-stuck')
    assert history[-1]['event']['phase'] == 'started'
    pid = history[-1]['event']['pid']
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pass
    else:
        raise AssertionError('original child must be reaped by its real supervisor')
    # Model process exit: local owner maps vanish; persistent evidence survives.
    org.db._task_pause_store._live.clear()
    org.orchestrator._team_moves._reservations.clear()
    observer.boot_id = 'next-daemon-boot'
    return owner, workspace / 'repos' / 'sample'


@contextmanager
def retained_refresh(org: Any, workspace: Path, invocation: TaskInvocation, *, resistant: bool):
    """Overlap one real controlled Git request with the original caller's failure.

    The Linux test process adopts only its orphaned fixture descendant and
    waits for that exact PID. The supervisor retains its own direct Popen.
    """
    import ctypes
    import signal
    from runtime.orchestrator import orchestrator
    from runtime.workflows.sequential_settlement import sweep_sequential

    prctl = ctypes.CDLL(None, use_errno=True).prctl
    previous = ctypes.c_int()
    assert prctl(37, ctypes.byref(previous), 0, 0, 0) == 0  # PR_GET_CHILD_SUBREAPER
    allowed = ('PATH', 'TMPDIR', 'TMP', 'TEMP', 'HAPPYRANCH_DAEMON_HOME', 'SQLITE_TMPDIR', 'LANG', 'LC_ALL')
    private = {name: os.environ[name] for name in allowed if name in os.environ}
    with patch.dict(os.environ, private, clear=True), tempfile.TemporaryDirectory() as temp, git_environment(Path(temp)):
        root = Path(temp)
        generated, _, _ = stale_clone(root)
        (generated / 'repos').rename(workspace / 'repos')
        (root / 'target').symlink_to(workspace / 'repos' / 'sample', target_is_directory=True)
        helper = root / 'git'
        helper.write_text("""#!/usr/bin/env python3
import os, signal, time
from pathlib import Path
root = Path(__file__).parent
if Path.cwd() != (root / 'target').resolve():
    raise SystemExit(97)
signal.alarm(25)
role = 'parent' if os.fork() else 'child'
def stop(*args):
    (root / (role + '-term')).touch()
    if not (root / 'resist').exists():
        os._exit(0)
signal.signal(signal.SIGTERM, stop)
(root / (role + '-pid')).write_text(str(os.getpid()))
(root / (role + '-ready')).touch()
while not (root / 'teardown').exists():
    time.sleep(.02)
""")
        helper.chmod(0o700)
        if resistant:
            (root / 'resist').touch()
        observer = CollectionObserver(org=org.slug, root=org.root, db=org.db)
        org.db._memory_collection_context = SimpleNamespace(db=org.db, memory_collection=observer)
        backend = MacOSProcessGroupBackend()
        supervisor = build_default_host_supervisor(backend=backend)
        report = supervisor.probe()
        assert report.healthy and report.backend == 'macos-process-group', 'group probe failed'
        signals = []
        signal_group = backend._signal_owned_group
        roles = ('parent', 'child')
        def ready():
            return all((root / (role + '-ready')).exists() for role in roles)

        def pid(role):
            return int((root / (role + '-pid')).read_text())

        def live(process):
            fields = Path(f'/proc/{process}/stat').read_text().rsplit(')', 1)[1].split()
            assert fields[0] != 'Z'
            return int(fields[2]), fields[19]  # process group and kernel start ticks

        def trace(session, sig):
            if ready() and session.pgid == pid('parent'):
                signals.append((sig, time.monotonic(), live(pid('child'))))
            signal_group(session, sig)

        fault = RuntimeError('controlled failure at refresh caller')
        skipped = []
        debug = adapters.logger.debug

        def trace_skip(message, *args, **kwargs):
            if isinstance(message, str) and message.startswith('repo refresh skipped: '):
                error = sys.exception()
                trace = error.__traceback__ if error else None
                while trace and trace.tb_next:
                    trace = trace.tb_next
                site = (trace.tb_frame.f_code.co_name, trace.tb_lineno) if trace else None
                skipped.append((message, type(error).__name__, site))
            debug(message, *args, **kwargs)

        def overlap(path, **kwargs):
            assert path == workspace and kwargs['preparation'] is invocation
            kwargs['host_supervisor'] = supervisor
            os.environ['PATH'] = str(root) + os.pathsep + os.environ['PATH']
            workers.append(pool.submit(adapters.refresh_workspace_repos, path, **kwargs))
            deadline = time.monotonic() + 8
            while not ready() and not workers[0].done() and time.monotonic() < deadline:
                time.sleep(.01)
            if not ready():
                result = type(workers[0].exception()).__name__ if workers[0].done() else 'pending'
                raise AssertionError(('Git fixture not ready', resistant, result, skipped,
                                      [e['phase'] for e in events()]))
            started = events()[-1]
            assert started['phase'] == 'started' and started['pid'] == pid('parent')
            raise fault

        def events():
            with org.db._lock:
                return [r['event'] for r in org.db.repository_preparation_history_uncommitted(invocation.task.id)]

        def reap():
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                child, status = os.waitpid(pid('child'), os.WNOHANG)
                if child:
                    return os.waitstatus_to_exitcode(status)
                time.sleep(.01)
            raise AssertionError('descendant still alive')

        async def verify(queue):
            nonlocal reaped
            import asyncio
            from dataclasses import replace
            assert ready(), ('helper did not launch', [e['phase'] for e in events()])
            started = events()[-1]
            assert started['phase'] == 'started' and started['pid'] == pid('parent')
            evidence = invocation._repository_preparations[started['obligation']]
            handle = evidence.children[started['request_ref']]
            assert handle.process is not None and handle.process.pid == started['pid']
            before = [live(pid(role)) for role in roles]
            assert all(group == started['pid'] != canary.pid for group, birth in before)
            # A stale reservation must not even latch a stop.
            reservation = invocation.move_reservation
            with patch.dict(reservation.coordinator._reservations, {invocation.identity: object()}):
                await sweep_sequential(org, queue, publish=False)
            assert not evidence.cancellation.cancelled and not signals
            # The same PID with a different creation identity is not the
            # recorded child, even with the same opaque request and token.
            stale = replace(handle, start_identity='different-birth')
            with patch.dict(evidence.children, {started['request_ref']: stale}), patch.object(
                    evidence, 'active_request', (stale, evidence.cancellation)):
                await sweep_sequential(org, queue, publish=False)
            await asyncio.sleep(.1)
            assert not evidence.cancellation.cancelled and not signals
            assert before == [live(pid(role)) for role in roles]
            await sweep_sequential(org, queue, publish=False)
            assert evidence.cancellation.cancelled, 'daemon did not request original opaque stop'
            error = await asyncio.to_thread(workers[0].exception, 6)
            expected = -signal.SIGKILL if resistant else 0
            assert handle.process.returncode == expected, handle.process.returncode
            status = await asyncio.to_thread(reap)
            reaped = True
            assert status == expected
            assert all((root / (role + '-term')).exists() for role in roles)
            assert [s[0] for s in signals] == ([signal.SIGTERM, signal.SIGKILL] if resistant else [signal.SIGTERM])
            if resistant:
                assert signals[1][1] - signals[0][1] >= .9 and signals[1][2] == before[1]
            assert not any(Path(f'/proc/{pid(role)}').exists() for role in roles)
            try:
                os.killpg(started['pid'], 0)
            except ProcessLookupError:
                pass
            else:
                raise AssertionError('containment not empty')
            assert live(canary.pid) == foreign and (other / 'marker').read_bytes() == b'unchanged'
            history = events()
            print('S4b retained Git pair reaped', resistant, 'phases', [e['phase'] for e in history],
                  'worker error', type(error).__name__, flush=True)
            assert [e['phase'] for e in history[-3:]] == ['consumed', 'finished', 'worker_returned']
            assert history[-3]['returncode'] == expected and history[-2]['complete'] and history[-1]['complete']
            assert history[-2]['receipt']['quiescent'] and not history[-2]['receipt']['survivors']
            assert not evidence.closed and not invocation._repository_worker_active
            assert invocation._repository_lease_releases_attempted
            assert invocation._repository_lease_release_error is None
            assert reservation.repository_obligations[evidence.obligation] is False
            assert canary.poll() is None

        workers = []
        other = root / 'unrelated'
        other.mkdir()
        (other / 'marker').write_bytes(b'unchanged')
        reaped = False
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(35)'], cwd=other,
                              start_new_session=True) as canary:
            try:
                foreign = live(canary.pid)
                assert prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
                with ThreadPoolExecutor(max_workers=1) as pool, patch.object(
                        orchestrator, 'refresh_workspace_repos', overlap), patch.object(
                        adapters.logger, 'debug', trace_skip), patch.object(
                        backend, '_signal_owned_group', trace):
                    try:
                        yield verify, fault
                    finally:
                        (root / 'teardown').touch()
            finally:
                canary.terminate()
                canary.wait(timeout=3)
                try:
                    if not reaped and (root / 'child-ready').exists():
                        reap()
                finally:
                    assert prctl(36, previous.value, 0, 0, 0) == 0


def qualify_private_preparation(task: str) -> None:
    """Exclusive synthetic use of the protected Linux venue, without a capture."""
    import fcntl
    import re
    import uuid
    from scripts.qa import runtime_copy as qa

    qa.require(re.fullmatch(r'TASK-[0-9]+', task) is not None, 'invalid_task')
    target = qa.qa_target(Path.home() / '.happyranch-qa' / (task + '-preparation'))
    parent = os.open(target.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
        qa.require(os.fstat(parent).st_uid == os.getuid() and not os.fstat(parent).st_mode & 0o002,
                   'unsafe_qa_parent')
        qa.require(not os.listdir(parent), 'competing_or_retained_tree')
        free = qa.target_free_bytes(target)
        qa.require(free >= 1024**3, 'insufficient_target_space')
        target.mkdir(mode=0o700)
        info = target.stat()
        identity = (info.st_dev, info.st_ino)
        launched = False
        result = dict(target_free_bytes_before=free)
        try:
            home, control, results = target / 'home', target / 'control', target / 'results'
            for directory in (home, control, results, home / 'host-cleanup', home / 'runtime'):
                directory.mkdir(mode=0o700)
            private = Path.home() / '.preparation-test'
            active = str(private / 'runtime')
            qa.write_json(home / 'runtimes.yaml', dict(active=active, registered=[active]))
            qa.write_json(home / 'executors.json', {})
            unit = 'hrqa-' + uuid.uuid4().hex + '.scope'
            user_run = '/run/user/' + str(os.getuid())
            manifest_path = control / 'manifest.json'
            qa.write_json(manifest_path, dict(
                unit=unit, live=str(private), copy=str(home), user_home=str(Path.home()),
                source=str(Path(__file__).resolve().parents[1]), results=str(results),
                copy_identity=[home.stat().st_dev, home.stat().st_ino], home_mode=0o700,
                python_roots=sorted({sys.prefix, sys.base_prefix}), adapter_mounts=[],
                host_pid=os.getpid(), namespaces={name: os.readlink('/proc/self/ns/' + name)
                    for name in ('pid', 'user', 'cgroup', 'ipc', 'net', 'uts')},
                sockets={name: qa.socket_identity(user_run + '/' + name) for name in ('bus', 'systemd/private')}))
            qa.require(os.listdir(parent) == [target.name] and os.path.samestat(os.fstat(parent), target.parent.stat())
                       and os.path.samestat(info, target.lstat()) and info.st_uid == os.getuid()
                       and not info.st_mode & 0o077, 'unverified_exclusive_tree')
            launcher = ['/usr/bin/env', '-i', 'PATH=/usr/bin:/bin', 'HOME=' + str(Path.home()),
                        'XDG_RUNTIME_DIR=' + user_run, 'LANG=C.UTF-8']
            launched = True
            launch = qa.private_command([*launcher, 'systemd-run', '--user', '--scope', '--unit=' + unit,
                '--property=Delegate=cpu memory pids', '--', sys.executable, str(Path(qa.__file__).resolve()),
                '_venue_preparation', str(manifest_path)], results / 'launch.private.log',
                timeout=440, manifest_path=manifest_path)
            result['venue_exit_code'] = launch.returncode
            for name, fields in (
                ('launch.private', ('scope_child_reaped',)),
                ('bwrap-launch.private', ('bwrap_reaped', 'bwrap_exit_code', 'refusal')),
                ('setup-stage.private', ('stage',)),
                ('observations', ('failure', 'failure_errno', 'controller_setup_phase', 'preflight',
                                  'daemon_reaped', 'private_manager_reaped', 'private_bus_reaped',
                                  'preparation_child_reaped'))):
                path = results / (name + '.json')
                if path.is_file():
                    data = json.loads(path.read_text())
                    result.update({key: data[key] for key in fields if key in data})
            cgroup = json.loads(manifest_path.read_text()).get('cgroup')
            qa.require(cgroup and Path(cgroup).name == unit, 'delegation_unconfirmed')
            deadline = time.monotonic() + 2
            while Path(cgroup).exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            result['owned_cgroup_absent'] = not Path(cgroup).exists()
            show = qa.command([*launcher, 'systemctl', '--user', 'show', unit, '-p', 'LoadState', '-p', 'ActiveState'])
            result['owned_scope_inactive'] = ('ActiveState=inactive' in show.stdout
                and (show.returncode == 0 or 'LoadState=not-found' in show.stdout))
            qa.require(launch.returncode == 0 and result.get('preparation_child_reaped') is True,
                       'private_preparation_unproved')
        finally:
            qa.teardown_runtime_tree(target, identity, launched, False, result)
            print(json.dumps(result, sort_keys=True), flush=True)
        qa.require(result['runtime_tree_deleted'], 'teardown_unproved')
    finally:
        os.close(parent)


async def private_preparation(backend: Any) -> None:
    """Run only after the protected private manager and native backend gates."""
    import asyncio
    from runtime.platform.linux_systemd import LinuxSystemdBackend
    if not isinstance(backend, LinuxSystemdBackend):
        raise RuntimeError('private_linux_required')
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp).resolve()
        with git_environment(scratch):
            async with fixture(scratch / 'org') as (org, _):
                children: list[Any] = []
                await asyncio.to_thread(seed, org, scratch, children=children, backend=backend)
                child, = children
                assert child.process is not None and child.process.returncode is not None


@contextmanager
def receipt_fault(db: Any) -> Iterator[Any]:
    with db._lock:
        db._conn.execute('BEGIN')
        try:
            yield db._conn
        finally:
            db._conn.rollback()


def isolated(test: unittest.TestCase) -> bool:
    if os.environ.get('HAPPYRANCH_TEST_PREPARATION_ISOLATED') == test.id():
        return True
    result = subprocess.run([sys.executable, '-B', '-W', 'ignore::ResourceWarning', '-m',
        'unittest', test.id(), '-v'], env=dict(os.environ, HAPPYRANCH_TEST_PREPARATION_ISOLATED=test.id()),
        capture_output=True, text=True, timeout=55)
    test.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr[-8000:])
    return False


class PreparationStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_previous_boot_closes_and_normal_continuation_admits(self) -> None:
        if not isolated(self):
            return
        await self.check_positive(registered=False)

    async def test_prepared_child_cleanup(self) -> None:
        """Use a real interrupted Git child, journal, startup receipt and cleanup store."""
        if not isolated(self):
            return
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
        from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupRecord, HostCleanupStore
        from runtime.infrastructure.thread_admission import PreviousDaemonProof
        from runtime.platform.session_backend import CleanupIdentity, CleanupProcessCheck

        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp).resolve()
            with git_environment(scratch):
                async with fixture(scratch/'org') as (org, client):
                    state = client._transport.app.state.daemon
                    children = []
                    old, _ = seed(org, scratch, children=children, job_wait=True)
                    child, = children
                    db = org.db
                    home = scratch/'private'
                    home.mkdir(mode=0o700)
                    store = HostCleanupStore(home, org.root.parent.parent)
                    directory = home/'host-cleanup'
                    directory.mkdir(mode=0o700)
                    template = HostCleanupRecord.parse((Path(__file__).parent/'fixtures/task-host-cleanup.json').read_bytes())
                    identity = CleanupIdentity(pid=child.root_pid, start_identity=child.start_identity)
                    unit = f'happyranch-session-{child.request_id}-12345678.scope'
                    target = template.target.model_copy(update=dict(unit=unit, expected_cgroup='/synthetic.slice/'+unit,
                        original_processes=(identity,)))
                    owner = CleanupOwner(runtime=store.runtime, org=org.slug, database=str(Path(db.db_path).resolve()),
                        agent_id='worker', session_id='reserved-new-sid', preparation_id=old.identity,
                        attempt_id=old.refusal_attempt_id)
                    sample = template.latest_observation.model_copy(update=dict(unit=unit,
                        original_checks=(CleanupProcessCheck(original=identity, result='absent'),)))
                    record = template.model_copy(update=dict(owner=owner, reserved_unit=unit, target=target,
                        remembered_processes=(identity,), latest_observation=sample))
                    path = directory/(record.record_id+'.json')
                    path.write_bytes(record.to_bytes())
                    path.chmod(0o600)
                    proof = PreviousDaemonProof(proven=True, transition_boot=False, reason=PROVEN.reason, previous_pid=None)
                    publisher = TaskCleanupPublisher(org, store.runtime, proof)
                    publisher.capture_boundary()
                    self.assertFalse(publisher.publish(record, sample), 'absence without startup receipt')
                    startup = capture(org)
                    org.orchestrator._startup_preparations = startup
                    sweep(org, startup)
                    self.assertEqual(journal(org), [])
                    self.assertTrue(publisher.publish(record, sample), 'receipt from this exact startup')
                    org.orchestrator._startup_preparations = None
                    self.assertFalse(publisher.publish(record, sample), 'unattributed post-cutoff row')
                    # A subsequent boot has only the committed receipt.
                    publisher = TaskCleanupPublisher(org, store.runtime, proof)
                    publisher.capture_boundary()
                    self.assertTrue(publisher.publish(record, sample))
                    self.assertFalse(TaskCleanupPublisher(org, store.runtime, None).publish(record, sample))
                    with receipt_fault(db) as conn:
                        conn.execute("""UPDATE tasks SET status='failed', block_kind=NULL,
                            completed_at='2026-12-01T08:30:00+00:00' WHERE id='TASK-stuck'""")
                        self.assertTrue(publisher.publish(record, sample), 'same failed job continuation')
                        conn.execute("UPDATE tasks SET orchestration_step_count=2 WHERE id='TASK-stuck'")
                        self.assertFalse(publisher.publish(record, sample), 'new task step')
                        conn.execute("UPDATE tasks SET orchestration_step_count=1, brief='changed' WHERE id='TASK-stuck'")
                        self.assertFalse(publisher.publish(record, sample), 'different task brief')
                    foreign = owner.model_copy(update=dict(attempt_id='0'*32))
                    for changed in (dict(owner=foreign), dict(remembered_complete=False),
                                    dict(reserved_unit=None), dict(phase='unresolved')):
                        self.assertFalse(publisher.publish(record.model_copy(update=changed), sample), changed.keys())
                    for changes in (dict(identity_matches=False), dict(process_checks_complete=False),
                                    dict(original_checks=()), dict(boot_id='')):
                        incomplete = sample.model_copy(update=changes)
                        self.assertFalse(publisher.publish(record.model_copy(update=dict(latest_observation=incomplete)),
                            incomplete), changes.keys())
                    wrong = identity.model_copy(update=dict(start_identity='stale'))
                    other = sample.model_copy(update=dict(original_checks=(CleanupProcessCheck(original=wrong, result='absent'),)))
                    self.assertFalse(publisher.publish(record.model_copy(update=dict(remembered_processes=(wrong,),
                        target=target.model_copy(update=dict(original_processes=(wrong,))), latest_observation=other)), other))

                    raw = db.execute('SELECT payload FROM audit_log WHERE action=?', (ACTION,)).fetchone()[0]
                    for defect in ('duplicate', 'unproven', 'journal', 'ids', 'child', 'launch', 'attempt',
                                   'malformed', 'worktree', 'overflow'):
                        with self.subTest(defect=defect), receipt_fault(db) as conn:
                            receipt = json.loads(raw)
                            if defect == 'launch':
                                db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'session_start',
                                    {'session_id': owner.session_id})
                            elif defect == 'attempt':
                                db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'task_native_launch_boundary',
                                    dict(session_id='other', invocation_id='other', attempt_id=owner.attempt_id,
                                         logical_owner='f'*64, kind='started', count=0))
                            elif defect == 'duplicate':
                                db.insert_audit_log_uncommitted('TASK-stuck', 'daemon', ACTION, receipt)
                            else:
                                if defect == 'unproven':
                                    receipt['lock_reason'] = 'previous_pid_unavailable'
                                if defect == 'journal':
                                    receipt['restored']['phase'] = 'running'
                                if defect == 'ids':
                                    receipt['history_ids'].pop()
                                if defect == 'child':
                                    receipt['children'][0]['pid'] += 1
                                if defect == 'malformed':
                                    receipt['repositories'][0]['worktree'] = 1
                                if defect == 'worktree':
                                    receipt['repositories'][0]['worktree'] = '/other/.claude/worktrees/TASK-stuck'
                                payload = ' ' * 65537 if defect == 'overflow' else json.dumps(receipt)
                                conn.execute('UPDATE audit_log SET payload=? WHERE action=?', (payload, ACTION))
                            self.assertFalse(publisher.publish(record, sample))
                    with db._lock:
                        before = tuple(db._conn.iterdump())
                    clock = [0.]
                    supervisor = build_default_host_supervisor()
                    recovery = HostCleanupRecovery(store, supervisor, monotonic=lambda: clock[0])
                    recovery.bind_orgs(state, PROVEN)
                    # A saved quiet sample is not fresh native proof.
                    with patch.object(recovery.backend, 'inspect_cleanup', create=True,
                            return_value=sample.model_copy(update=dict(identity_matches=False))):
                        recovery.turn()
                    self.assertTrue(path.exists())
                    self.assertFalse(supervisor._residue.evaluate().admit)
                    publish = recovery.publish_evidence

                    def conflict_on_retirement(candidate: HostCleanupRecord, observation: Any) -> bool | None:
                        if candidate.phase != 'retiring':
                            return publish(candidate, observation)
                        with receipt_fault(db):
                            db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'session_start',
                                {'session_id': owner.session_id})
                            return publish(candidate, observation)

                    with patch.object(recovery.backend, 'inspect_cleanup', create=True, return_value=sample):
                        with patch.object(recovery, 'publish_evidence', conflict_on_retirement):
                            clock[0] += 61
                            recovery.turn()
                        self.assertEqual(store.read(record.record_id).phase, 'retiring')
                        self.assertFalse(supervisor._residue.evaluate().admit)
                        for _ in range(3):
                            clock[0] += 61
                            recovery.turn()
                    self.assertFalse(path.exists())
                    self.assertTrue(supervisor._residue.evaluate().admit)
                    with db._lock:
                        self.assertEqual(tuple(db._conn.iterdump()), before)
                    self.assertIsNone(db.get_task('TASK-stuck').current_session_id)

    async def test_registered_worktree_closes(self) -> None:
        if not isolated(self):
            return
        await self.check_positive(registered=True)

    async def test_linked_repository_closes(self) -> None:
        if not isolated(self):
            return
        await self.check_positive(registered=False, linked=True)

    async def check_positive(self, *, registered: bool, linked: bool = False) -> None:
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            with git_environment(scratch):
                async with fixture(scratch/'org') as (org, _):
                    old, repo = seed(org, scratch, linked=linked)
                    if registered:
                        git(repo, 'worktree', 'add', '--detach', '.claude/worktrees/TASK-stuck', 'HEAD')
                    before = audits(org)
                    sweep(org, capture(org))
                    self.assertEqual(journal(org), [], 'proven prepared-only entry must close')
                    after = audits(org)
                    self.assertEqual(after[:len(before)], before)
                    closed = org.db.execute('SELECT agent,payload FROM audit_log WHERE action=?', (ACTION,)).fetchall()
                    self.assertEqual(len(closed), 1)
                    self.assertEqual(closed[0]['agent'], 'daemon')
                    receipt = json.loads(closed[0]['payload'])
                    self.assertEqual(receipt['original']['phase'], 'prepared')
                    self.assertTrue(receipt['restored']['context']['execution_unknown'])
                    self.assertIsNone(org.db.get_task('TASK-stuck').current_session_id)
                    successor = TaskInvocation(org.orchestrator, org.db.get_task('TASK-stuck'), 'worker', 'normal-next-sid')
                    successor.prepare()
                    self.assertTrue(successor.commit())
                    self.assertEqual(org.db.get_task('TASK-stuck').current_session_id, 'normal-next-sid')
                    self.assertNotEqual(successor.identity, old.identity)

    async def test_initial_load_captures_before_first_restore(self) -> None:
        if not isolated(self):
            return
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            with git_environment(scratch):
                async with fixture(scratch/'org') as (org, _):
                    seed(org, scratch)
                    runtime_root = org.root.parent.parent
                code = """import inspect,sys
from pathlib import Path
from runtime.config import Settings
from runtime.daemon.state import DaemonState
from runtime.daemon.lifetime_lock import LockProof
from runtime.daemon import __main__ as entry
from runtime.runtime import RuntimeDir
proof=LockProof(True,False,'earlier_lock_holders_gone',None)
kwargs={'startup_lock_proof':proof} if 'startup_lock_proof' in inspect.signature(DaemonState.from_runtime).parameters else {}
state=DaemonState.from_runtime(RuntimeDir.load(Path(sys.argv[1])),Settings(),**kwargs)
org=state.orgs['alpha']
try:
    with org.db._lock:
        assert org.db._task_pause_store.row_uncommitted('TASK-stuck')['journal']['entries'][0]['phase']=='unknown'
    captured=getattr(org.orchestrator,'_startup_preparations',None)
    assert captured is not None and captured.records[0]['phase']=='prepared', 'initial prepared population must survive first restore'
    entry._initialize_runnable_startup(state,lock_proof=proof)
    with org.db._lock:
        assert org.db._task_pause_store.row_uncommitted('TASK-stuck')['journal']['entries']==[], 'startup must close captured prepared entry'
    assert org.db.execute("SELECT COUNT(*) FROM audit_log WHERE action='repository_preparation_startup_closed'").fetchone()[0]==1
finally:
    import asyncio
    asyncio.run(state.close_all())
"""
                result = subprocess.run([sys.executable, '-B', '-W', 'ignore::ResourceWarning', '-c', code, str(runtime_root)],
                    env=dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(scratch/'org'/'home')),
                    capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr[-8000:])

    async def test_negative_proof_and_repository_matrix(self) -> None:
        cases = ('unproven', 'same_boot', 'possible_launch', 'job', 'live_child', 'eperm_child',
                 'missing_pid', 'missing_start_pin', 'attempt_without_start', 'new_entry',
                 'index_lock', 'repo_admin_lock', 'refs_lock', 'worktree_locked', 'broken_worktree', 'busy_lease',
                 'history_exhausted', 'native_payload_exhausted', 'malformed_boundary', 'duplicate_boundary', 'audit_failure', 'changed_entry')
        selected_case = os.environ.get('HAPPYRANCH_TEST_PREPARATION_CASE')
        if selected_case is None:
            # Source agreement is intentionally strict. Isolate real refresh
            # fixtures from earlier source-compilation/interning state; never
            # patch or relax that production check.
            def run_case(case: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run([sys.executable, '-B', '-W', 'ignore::ResourceWarning', '-m', 'unittest',
                    __name__ + '.PreparationStartupTests.test_negative_proof_and_repository_matrix', '-v'],
                    env=dict(os.environ, HAPPYRANCH_TEST_PREPARATION_CASE=case),
                    capture_output=True, text=True, timeout=20)
            with ThreadPoolExecutor(max_workers=4) as workers:
                results = list(workers.map(run_case, cases))
            for case, result in zip(cases, results, strict=True):
                with self.subTest(case=case):
                    self.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr[-8000:])
            return
        self.assertIn(selected_case, cases)
        for case in (selected_case,):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                scratch = Path(temp)
                with git_environment(scratch):
                    async with fixture(scratch/'org') as (org, client):
                        initial = capture(org) if case == 'new_entry' else None
                        prior, repo = seed(org, scratch, linked=case == 'repo_admin_lock')
                        proof = LockProof(False, True, 'previous_pid_probe_ambiguous', None) if case == 'unproven' else PROVEN
                        if case in {'possible_launch', 'job'}:
                            with org.db._task_pause_store.writer('TASK-stuck') as (_, row):
                                row['journal']['entries'][0]['phase' if case == 'possible_launch' else 'owner'] = case if case == 'possible_launch' else 'job'
                                org.db._task_pause_store.save_journal_uncommitted(row)
                        if case in {'missing_pid', 'missing_start_pin', 'attempt_without_start', 'history_exhausted'}:
                            row = org.db.execute("SELECT id,payload FROM audit_log WHERE action='repository_preparation' ORDER BY id DESC LIMIT 1").fetchone()
                            body = json.loads(row['payload'])
                            if case == 'attempt_without_start':
                                org.db.execute('DELETE FROM audit_log WHERE id=?', (row['id'],))
                            elif case == 'history_exhausted':
                                # Real appender below owns valid growth; this case proves the payload cap.
                                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', ('x'*16385, row['id']))
                            else:
                                body['pid' if case == 'missing_pid' else 'start_pin'] = None
                                org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (json.dumps(body), row['id']))
                        if case == 'index_lock':
                            (repo/'.git/index.lock').touch()
                        if case == 'repo_admin_lock':
                            admin = Path((repo / '.git').read_text()[8:].strip())
                            (admin / 'index.lock').touch()
                        if case == 'refs_lock':
                            (repo/'.git/refs/heads/retained.lock').touch()
                        if case == 'broken_worktree':
                            path = repo/'.claude/worktrees/TASK-stuck'
                            path.mkdir(parents=True)
                            (path/'.git').write_text('gitdir: /missing/admin\n')
                        if case == 'worktree_locked':
                            git(repo, 'worktree', 'add', '--detach', '.claude/worktrees/TASK-stuck', 'HEAD')
                            git(repo, 'worktree', 'lock', '.claude/worktrees/TASK-stuck')
                        if case == 'native_payload_exhausted':
                            org.db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'task_native_launch_boundary',
                                {'session_id': 'unrelated-old-sid', 'padding': 'x'*8192})
                        if case == 'malformed_boundary':
                            org.db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'task_native_launch_boundary',
                                {'session_id': 'unrelated-old-sid'})
                        if case == 'duplicate_boundary':
                            payload = json.dumps({'kind': 'started', 'logical_owner': 'd'*64, 'attempt_id': 'e'*32,
                                'invocation_id': 'f'*32, 'session_id': 'unrelated-old-sid', 'count': 0})
                            payload = payload.replace('"session_id": "unrelated-old-sid"',
                                '"session_id": "reserved-new-sid", "session_id": "unrelated-old-sid"')
                            audit_id = org.db.insert_audit_log_uncommitted('TASK-stuck', 'worker', 'task_native_launch_boundary', {})
                            org.db.execute('UPDATE audit_log SET payload=? WHERE id=?', (payload, audit_id))
                        org.db._conn.commit()
                        if case == 'same_boot':
                            org.db._memory_collection_context.memory_collection.boot_id = org.db.repository_preparation_history_uncommitted('TASK-stuck')[0]['event']['owner']['boot_id']
                        captured = capture(org, proof)
                        if case == 'new_entry':
                            captured = initial
                        if case == 'changed_entry':
                            with org.db._task_pause_store.writer('TASK-stuck') as (_, row):
                                row['journal']['entries'][0]['context']['audit_ids'] = [123]
                                org.db._task_pause_store.save_journal_uncommitted(row)
                        history = [tuple(r) for r in org.db.execute("SELECT * FROM audit_log WHERE action='repository_preparation'")]
                        from contextlib import ExitStack
                        filesystem_case = case in {'index_lock', 'repo_admin_lock', 'refs_lock', 'worktree_locked', 'broken_worktree', 'busy_lease'}
                        with ExitStack() as stack:
                            logs = stack.enter_context(self.assertLogs('happyranch.daemon', level='INFO')) if filesystem_case else None
                            if case == 'busy_lease':
                                stack.enter_context(adapters._repo_refresh_lease(repo, deadline=time.monotonic()+2, cancel_requested=None))
                            if case in {'live_child', 'eperm_child'}:
                                stack.enter_context(patch('os.kill', return_value=None) if case == 'live_child'
                                    else patch('os.kill', side_effect=PermissionError()))
                            if case == 'audit_failure':
                                real = org.db.insert_audit_log_uncommitted
                                def fail(task: str, agent: str, action: str, payload: dict) -> int:
                                    if action == ACTION:
                                        raise OSError('synthetic audit failure')
                                    return real(task, agent, action, payload)
                                stack.enter_context(patch.object(org.db, 'insert_audit_log_uncommitted', fail))
                            sweep(org, captured)
                        if filesystem_case:
                            expected_path = str(admin / 'index.lock') if case == 'repo_admin_lock' else str(repo)
                            self.assertIn(expected_path, '\n'.join(logs.output))
                        self.assertEqual(len(journal(org)), 1)
                        self.assertEqual([tuple(r) for r in org.db.execute("SELECT * FROM audit_log WHERE action='repository_preparation'")], history)
                        self.assertEqual(org.db.execute('SELECT COUNT(*) FROM audit_log WHERE action=?', (ACTION,)).fetchone()[0], 0)
                        response = await client.get(f'{PREFIX}/tasks/TASK-stuck/preparation-recovery')
                        if case == 'missing_pid':
                            self.assertEqual(response.status_code, 409, response.text)
                        elif case in {'history_exhausted', 'native_payload_exhausted'}:
                            self.assertEqual(response.status_code, 503, response.text)
                        else:
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertFalse(response.json()['eligible'])
                        if captured is not None:
                            # No same-boot retry after a veto heals.
                            captured.run()
                            self.assertEqual(len(journal(org)), 1)

    async def test_growth_is_candidate_local_at_real_startup(self) -> None:
        if not isolated(self):
            return
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            with git_environment(scratch):
                async with fixture(scratch/'org') as (org, _):
                    _, _ = seed(org, scratch)
                    from runtime.infrastructure.db.tasks import repository_preparation_event
                    original = org.db.repository_preparation_history_uncommitted('TASK-stuck')[0]['event']
                    # Real validated appender, separate valid obligation prefixes.
                    # Its scoped byte bound is exhausted; that is not empty history.
                    inventory = {'intervals': [{'id': i, 'kind': 'native', 'closed': True, 'failed': True}
                        for i in range(128)], 'retained': [], 'outer_closed': False}
                    for n in range(300):
                        obligation = f'{n+1:032x}'
                        try:
                            with org.db._task_pause_store.writer('TASK-stuck'):
                                for sequence, phase, facts in ((0, 'opened', {}), (1, 'worker_returned', {}),
                                        (2, 'outer_closed', {'inventory': inventory})):
                                    event = repository_preparation_event(original['owner'], original['repository'],
                                        obligation, sequence, phase, **facts)
                                    org.db.append_repository_preparation_uncommitted(event)
                        except ValueError:
                            break
                    from runtime.infrastructure.db.tasks import RepositoryPreparationError
                    with self.assertRaises(RepositoryPreparationError):
                        org.db.repository_preparation_history_uncommitted('TASK-stuck')
                    # Unrelated healthy prepared candidate uses actual prepare and receipt appender.
                    org.db.insert_task(TaskRecord(id='TASK-unrelated', brief='Other preparation', assigned_agent='worker', team='retiring'))
                    other = TaskInvocation(org.orchestrator, org.db.get_task('TASK-unrelated'), 'worker', 'other-sid')
                    other.prepare()
                    binding = dict(original['owner'], scope=other.task.id, native_id=other.task.id,
                        invocation_id=other.identity, attempt_id=other.refusal_attempt_id, session_id=other.session_id)
                    with org.db._task_pause_store.writer(other.task.id):
                        org.db.append_repository_preparation_uncommitted(repository_preparation_event(binding, original['repository'], 'f'*32, 0, 'opened'))
                    org.db._task_pause_store._live.clear()
                    org.orchestrator._team_moves._reservations.clear()
                    sweep(org, capture(org))
                    self.assertEqual(len(journal(org)), 1)
                    closed = org.db.execute('SELECT task_id FROM audit_log WHERE action=?', (ACTION,)).fetchall()
                    self.assertEqual([r[0] for r in closed], ['TASK-unrelated'])


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--private-preparation':
        qualify_private_preparation(sys.argv[2])
    else:
        unittest.main()
