"""A fresh, parent-owned logical audit on invented storage. Never mounts a copy."""
from __future__ import annotations

import asyncio
from contextlib import closing
import ctypes
import errno
import hashlib
import importlib.metadata
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
from tempfile import mkdtemp
import time
import tomllib
from types import SimpleNamespace


SOURCE = Path(__file__).resolve().parents[2]


def check(condition):
    if not condition:
        raise ValueError('unverified_integrity_evidence')


def unique(items):
    check(len(dict(items)) == len(items))
    return dict(items)


def read_private(path):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
          and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1048576)
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def source_digest():
    """Measure the mounted bytes as well as the host checkout, without Git in N."""
    digest = hashlib.sha256()
    files = [SOURCE / 'uv.lock', SOURCE / 'pyproject.toml', SOURCE / 'scripts/test_runtime_copy_diagnostics.py']
    files.extend(SOURCE / 'scripts' / name for name in
                 ('workflow_pending_layout_cases.py', 'workflow_storage_fixture.py'))
    for folder in ('runtime', 'cli'):
        files.extend((SOURCE / folder).rglob('*.py'))
    files.extend((SOURCE / 'scripts/qa').glob('runtime_copy*.py'))
    for path in sorted(files):
        check(path.resolve(strict=True) == path and path.is_file())
        digest.update(os.fsencode(path.relative_to(SOURCE)) + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def build():
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=SOURCE,
            env={'PATH': '/usr/bin:/bin', 'GIT_NO_LAZY_FETCH': '1'}, timeout=10, stderr=subprocess.DEVNULL)

    commit = git('rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    check(len(commit) == 40)
    tree = git('ls-tree', '-rz', commit, '--', 'runtime', 'cli', 'pyproject.toml', 'uv.lock',
               'scripts/workflow_pending_layout_cases.py', 'scripts/workflow_storage_fixture.py')
    paths = set()
    for row in tree.rstrip(b'\0').split(b'\0'):
        info, name = row.split(b'\t', 1)
        path = SOURCE / os.fsdecode(name)
        check(path.resolve(strict=True) == path)
        body = path.read_bytes()
        check(hashlib.sha1(b'blob %d\0' % len(body) + body).hexdigest().encode() == info.split()[-1])
        paths.add(path)
    check(all(p in paths for name in ('runtime','cli') for p in (SOURCE / name).rglob('*.py')))
    return dict(commit=commit, digest=source_digest())


def identity(challenge, role, phase, pid):
    return dict(challenge=challenge, role=role, phase=phase, pid=pid)


def attest(challenge, role, phase):
    check(source_digest() == challenge['build']['digest'])
    packages = tomllib.loads((SOURCE / 'uv.lock').read_text())['package']
    for name in ('uvicorn','fastapi','starlette','pydantic','pydantic-settings','pytest','pyyaml','cryptography'):
        version = importlib.metadata.version(name)
        check(any(p['name'] == name and p['version'] == version for p in packages))
    for name, module in tuple(sys.modules.items()):
        if name.startswith(('runtime.', 'scripts.', 'runtime_copy')) and getattr(module, '__file__', None):
            check(Path(module.__file__).resolve().is_relative_to(SOURCE))
    return identity(challenge, role, phase, os.getpid())


class CleanupUnresolved(RuntimeError):
    """No positive proof that the private tree can be released."""


def communicate(child: subprocess.Popen, body: bytes, cutoff: float, deadline: float) -> bytes | None:
    # Popen.__exit__ can wait indefinitely. Keep even the direct kill/wait
    # within the same deadline and never turn late completion into success.
    try:
        data, _ = child.communicate(body, timeout=max(0, cutoff - time.monotonic()))
        return data if child.returncode == 0 else None
    except Exception:
        child.kill()
        child.wait(timeout=max(0, deadline - time.monotonic()))
        return None
    finally:
        child.stdin.close()
        child.stdout.close()


def supervise(deadline: float) -> None:
    """Dedicated, single-purpose Linux parent. No other work runs in this interpreter."""
    check(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL)
    check(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0)  # PR_SET_CHILD_SUBREAPER
    body = sys.stdin.buffer.read()
    child = subprocess.Popen([sys.executable, '-B', '-m', 'scripts.qa.runtime_copy_companion'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    data = communicate(child, body, deadline - 2, deadline)
    # The direct child is reaped. Only descendants of that child can now
    # belong to us, even if setsid or a failed spawn observation hid a helper.
    # Any adoption invalidates the exercise, even if the last wait succeeds.
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError as error:
            check(error.errno == errno.ECHILD)
            print(json.dumps(dict(settled=True, pid=child.pid,
                                  data=data.hex() if data and len(data) < 4096 else None)))
            return
        data = None
        if not pid:
            time.sleep(.01)
    raise CleanupUnresolved


def run_companion(challenge: dict) -> tuple[dict, int]:
    """Keep deletion outside both the exercise and its independent wait owner."""
    root = Path(mkdtemp(prefix='qa-integrity-'))
    # No TemporaryDirectory finalizer. Lost custody must survive exception
    # unwinding, GC and interpreter shutdown without removing the database.
    try:
        check(stat.S_IMODE(root.stat().st_mode) == 0o700)
        env = dict(PATH='/usr/bin:/bin', PYTHONPATH=str(SOURCE), PYTHONNOUSERSITE='1',
                   PYTHONDONTWRITEBYTECODE='1', LC_ALL='C.UTF-8')
        for key in ('HOME','HAPPYRANCH_DAEMON_HOME','XDG_CACHE_HOME','TMPDIR'):
            (root / key).mkdir(mode=0o700)
            env[key] = str(root / key)
        # Reserve the last second for the owner's own exit and reap. The 48 s
        # exercise and all cleanup share the original 75 s outer bound.
        deadline = time.monotonic() + 75
        owner = subprocess.Popen([sys.executable, '-B', '-m', 'scripts.qa.runtime_copy_companion',
                                  '--supervise', str(deadline - 1)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env=env, cwd=root)
        packet = communicate(owner, json.dumps(challenge).encode(), deadline - .5, deadline)
        proof = json.loads(packet, object_pairs_hook=unique)
        check(proof['settled'] is True and type(proof['pid']) is int and proof['pid'] > 1)
        shutil.rmtree(root)
        check(not os.path.lexists(root))
    except Exception as error:
        raise CleanupUnresolved from error
    check(proof['data'] is not None)
    return json.loads(bytes.fromhex(proof['data']), object_pairs_hook=unique), proof['pid']


def grade_companion(receipt, challenge):
    grade = dict(status='FAIL', build_match=False, reaped=False, pages=None, rows=None, outcome=None)
    if type(receipt) is not tuple or len(receipt) != 2:
        return grade
    data, pid = receipt
    if (type(data) is not dict or type(pid) is not int or pid <= 1
            or data.get('identity') != identity(challenge, 'companion', 'preflight', pid)
            or type(data['identity']['pid']) is not int):
        return grade
    grade['build_match'] = True
    if (set(data) == {'identity','pages','rows','helpers','outcome','retired'}
            and data['retired'] is True and data['outcome'] == 'incomplete'
            and all(type(data[k]) is int for k in ('pages','rows','helpers'))
            and data['helpers'] == 10 and data['pages'] == data['helpers'] * 6 and data['rows'] == 2):
        grade.update(status='PASS', reaped=True, pages=data['pages'], rows=data['rows'], outcome='incomplete')
    return grade


class Exchange:
    """Observe the monitor's own subprocess and completed exchange, including EOF and wait."""
    def __init__(self, monitor, root, home):
        self.monitor = monitor
        self.root, self.home = root, home
        self.children = []
        self.results = []
        self.deliveries = []
        self.incomplete = False

    def observe(self, name, event, frame, value):
        from runtime.daemon.org_integrity_monitor import LOG, helper_argv
        if event != 'return':
            return
        args = frame.f_locals
        if name == 'emit':
            record = args['record']
            if record.name != LOG.name or not record.msg.startswith('workflow_logical_audit_attach'):
                return
            handler = args['self']
            check(handler.stream is sys.stderr and getattr(handler.format, '_org_secret_closed', False))
            check(record.args == (self.root.name,) and record.levelno == logging.INFO)
            task, = self.monitor.tasks
            check(not task.done() and args['msg'].endswith(' org=' + self.root.name))
            self.deliveries.append(record.msg)
        elif name == 'spawn':
            check([args['program'], *args['args']] == helper_argv('logical'))
            self.children.append(value)
        elif name == 'invoke':
            invocation = args['invocation']
            check(args['self'] is self.monitor and args['kind'] == 'logical'
                and args['request'] == dict(org=self.root.name, root=str(self.root), home=str(self.home),
                                             runtime_root=str(self.root.parent.parent), deadline=args['deadline'])
                and invocation.stopped
                and invocation.process is self.children[-1] and invocation.process.returncode == 0
                and invocation.exchange.result() is value)
            self.results.append(value)


def retained(db):
    with db.coherent_read_view():
        return {table: [tuple(row) for row in db.execute('SELECT * FROM ' + table + ' ORDER BY 1')]
                for table in ('workflow_seq_definitions','workflow_seq_runs','workflow_seq_events',
                              'workflow_seq_outputs','tasks','task_results','audit_log')} | {
            'fk': list(db.execute('PRAGMA foreign_key_check'))}


def progress(checkpoint, result, cycle, expected):
    from runtime.daemon.workflow_logical_audit import DOMAINS, FORMAT, REMAINING
    pages = cycle * 6
    visited = [DOMAINS[i % len(DOMAINS)] for i in range(pages-6, pages)]
    coverage = dict.fromkeys(DOMAINS, 0)
    if 'definitions' in visited:
        coverage['definitions'] = 2
    expected_result = dict(outcome='incomplete', reason=None, attempted_pages=7, visited=visited,
        retry_ranges=0, unrecorded_ranges=0, coverage=coverage, remaining=list(REMAINING),
        not_audited_compatibility={})
    check(json.dumps(result, sort_keys=True) == json.dumps(expected_result, sort_keys=True))
    check(all(type(checkpoint[key]) is int for key in ('rows','pages','next_domain','findings')))
    check(set(checkpoint['positions']) == set(DOMAINS)
          and all(type(value) is int for value in checkpoint['coverage'].values()))
    check(checkpoint['format'] == FORMAT and checkpoint['database_identity'] == expected
          and checkpoint['next_domain'] == pages % len(DOMAINS) and checkpoint['pages'] == pages
          and checkpoint['coverage'] == coverage and checkpoint['rows'] == sum(coverage.values())
          and checkpoint['outcome'] == result['outcome'] and checkpoint['remaining'] == list(REMAINING)
          and checkpoint['retries'] == [] and checkpoint['findings'] == 0 and checkpoint['scheduled_date'] is None)
    return checkpoint['rows']


async def exercise():
    from runtime.daemon import org_integrity_monitor as audit
    from runtime.runtime import RuntimeDir, daemon_home
    from runtime.org_secrets import output
    from runtime.org_secrets.keyring import OSKeyring
    from scripts.qa.runtime_copy_recorder import Startup, watching
    from scripts.test_runtime_copy_diagnostics import skeleton, load_org

    # One isolated interpreter. No OS backend, listener, service or daily launch.
    OSKeyring.read = lambda self: None
    OSKeyring.create = lambda self: check(False)
    root = skeleton(Path.cwd(), light=True)
    check(not (root / 'secrets').exists())
    runtime = RuntimeDir(root.parent.parent)
    output.set_logging_orgs(lambda: (root,))
    output.install_closed_secret_logging()
    logging.basicConfig(level=logging.INFO)
    checkpoint = daemon_home() / 'workflow-integrity' / audit.runtime_key(runtime.root) / root.name / 'logical-checkpoint.json'
    check(not checkpoint.exists())
    until = time.monotonic() + 34
    for cycle in range(1, 11):
        check(time.monotonic() < until)
        startup = Startup()
        with startup.watch(), closing(load_org(root)) as org:
            reader = startup.records[root.name]
            check(not startup.incomplete and reader['selection'] == 'light' and reader['operational']
                  and reader['light_reads'] > 0 and org._workflow_light_audit_pending
                  and not org._startup_publication_held)
            fence = org.db._org_access_fence
            before = retained(org.db)
            check(len(before['workflow_seq_definitions']) == 2 and not before['workflow_seq_runs']
                  and not before['workflow_seq_events'] and not before['fk'])
            expected = hashlib.sha256(audit._json(audit._db_identity(root, until))).hexdigest()
            monitor = audit.OrgIntegrityMonitor(SimpleNamespace(runtime=runtime))
            exchange = Exchange(monitor, root, daemon_home())
            with watching(exchange, {monitor.invoke: 'invoke', asyncio.create_subprocess_exec: 'spawn',
                                     logging.StreamHandler.emit: 'emit'}):
                try:
                    monitor.launch_light_attach(org)
                    task, = monitor.tasks
                    check(not task.done() and not org._workflow_light_audit_pending)
                    await asyncio.wait_for(asyncio.shield(task), 8)
                    check(not monitor.tasks and not monitor.in_flight)
                finally:
                    await monitor.close()
                    for process in exchange.children:
                        await asyncio.wait_for(process.wait(), 2)
            check(not exchange.incomplete and len(exchange.children) == len(exchange.results) == 1
                  and not monitor.tasks and not monitor.in_flight and not monitor.attempted and monitor.closed)
            check(exchange.deliveries == ['workflow_logical_audit_attached org=%s',
                                          'workflow_logical_audit_attach_incomplete org=%s'])
            result, = exchange.results
            rows = progress(read_private(checkpoint), result, cycle, expected)
            check(before == retained(org.db) and not org.db.in_transaction)
        check(fence._closed and org._local_close_complete)
        if rows:
            return dict(pages=cycle*6, rows=rows, helpers=cycle, outcome=result['outcome'], retired=True)
    check(False)


if __name__ == '__main__' and sys.argv[1:2] == ['--supervise']:
    supervise(float(sys.argv[2]))
elif __name__ == '__main__':
    challenge = json.load(sys.stdin, object_pairs_hook=unique)
    check(build() == challenge['build'])
    binding = attest(challenge, 'companion', 'preflight')
    # Use the original protected handler's stream, never a second formatter.
    with (Path.cwd() / 'delivery').open('x+') as stream:
        os.fchmod(stream.fileno(), 0o600)
        sys.stderr = stream
        facts = asyncio.run(asyncio.wait_for(exercise(), 48))
        stream.flush()
        stream.seek(0)
        lines = [line.rstrip() for line in stream if 'workflow_logical_audit_attach' in line]
        check(len(lines) == facts['helpers'] * 2)
        for index, line in enumerate(lines):
            kind = 'attach_incomplete' if index % 2 else 'attached'
            check(line.endswith('workflow_logical_audit_' + kind + ' org=scratch'))
        check(attest(challenge, 'companion', 'preflight') == binding and build() == challenge['build'])
        sys.stderr = sys.__stderr__
    print(json.dumps(dict(identity=binding, **facts)))
