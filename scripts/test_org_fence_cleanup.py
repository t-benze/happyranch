"""Real disposable guardian groups across test-runner exit boundaries (Linux)."""
from __future__ import annotations

from collections.abc import Iterator
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='owned /proc cwd evidence needs Linux')
SOURCE = Path(__file__).resolve().parents[1]
RUNNER = '''
import json, os, sys, time
from pathlib import Path
from scripts.org_fence_test_support import guardian_test_scope
from runtime.daemon.sessions import OrgFenceGuardian
from runtime.infrastructure.org_access_fence import OrgAccessFence
with guardian_test_scope():
    fence = OrgAccessFence.acquire(Path.cwd() / 'runtime/orgs/synthetic')
    guardian = OrgFenceGuardian(fence)
    fence.close()
    guardian.process.stdin.close()
    Path('ready.json').write_text(json.dumps({'pgid': os.getpgid(guardian.process.pid)}))
    if sys.argv[1] == 'failure':
        raise AssertionError('deliberate runner failure')
    if sys.argv[1] != 'normal':
        time.sleep(60)
'''


def members(pgid: int) -> list[dict]:
    rows = []
    # Read-only process metadata, filtered to the PGID recorded by this fixture.
    for line in subprocess.check_output(
        ['ps', '-eo', 'pid=,ppid=,pgid=,stat=,comm='], text=True,
    ).splitlines():
        pid, ppid, group, state, command = line.split(None, 4)
        if int(group) != pgid:
            continue
        try:
            cwd = os.readlink(f'/proc/{pid}/cwd')
        except FileNotFoundError:
            cwd = None
        rows.append(dict(pid=int(pid), ppid=int(ppid), pgid=pgid,
                         state=state, command=command, cwd=cwd))
    return rows


def live(rows: list[dict]) -> list[dict]:
    return [row for row in rows if not row['state'].startswith('Z')]


@pytest.fixture
def adopt_owned_children() -> Iterator[None]:
    # Reap even the unfixed reproducer's orphans, without involving PID 1.
    libc = ctypes.CDLL(None, use_errno=True)
    previous = ctypes.c_int()
    assert libc.prctl(37, ctypes.byref(previous), 0, 0, 0) == 0  # GET_CHILD_SUBREAPER
    assert libc.prctl(36, 1, 0, 0, 0) == 0  # SET_CHILD_SUBREAPER
    try:
        yield
    finally:
        assert libc.prctl(36, previous.value, 0, 0, 0) == 0


@pytest.mark.parametrize('mode', ['normal', 'failure', 'terminate', 'kill'])
def test_guardian_runner_cleanup(tmp_path: Path, adopt_owned_children: None, mode: str) -> None:
    (tmp_path / 'runtime/orgs/synthetic').mkdir(parents=True)
    (tmp_path / 'home').mkdir()
    runner = subprocess.Popen([sys.executable, '-c', RUNNER, mode], cwd=tmp_path,
        env={'PATH': os.defpath, 'PYTHONPATH': str(SOURCE),
             'HAPPYRANCH_DAEMON_HOME': str(tmp_path / 'home')},
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    pgid = None
    observed = {}
    try:
        deadline = time.monotonic() + 5
        while not (tmp_path / 'ready.json').exists() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (tmp_path / 'ready.json').exists(), ('real guardian handshake did not complete', runner.communicate(timeout=1))
        pgid = json.loads((tmp_path / 'ready.json').read_text())['pgid']
        assert pgid != os.getpgrp() and pgid != runner.pid
        if mode in ('terminate', 'kill'):
            # Ensure the real shell AND sleep are present before killing runner.
            while time.monotonic() < deadline:
                before = members(pgid)
                observed.update((row['pid'], row) for row in before)
                if any(row['command'] == 'sleep' for row in live(before)):
                    break
                time.sleep(.01)
            assert any(row['command'] == 'sleep' for row in live(before)), before
            print(json.dumps({'mode': mode, 'before_kill': before}), flush=True)
            runner.send_signal(signal.SIGTERM if mode == 'terminate' else signal.SIGKILL)
        assert runner.wait(timeout=5) == {'normal': 0, 'failure': 1, 'terminate': -15, 'kill': -9}[mode]
        deadline = time.monotonic() + 2
        while True:
            after = members(pgid)
            observed.update((row['pid'], row) for row in after)
            if not live(after) or time.monotonic() >= deadline:
                break
            time.sleep(.02)
        print(json.dumps({'mode': mode, 'runner_exit': runner.returncode,
                          'after_exit': after}), flush=True)
        assert not live(after), f'{mode}: surviving guardian helpers: {after}'
    finally:
        if runner.poll() is None:
            runner.kill()
        runner.wait(timeout=5)
        if pgid is not None:
            rows = members(pgid)
            observed.update((row['pid'], row) for row in rows)
            if live(rows):
                os.killpg(pgid, signal.SIGKILL)
            for pid in observed:
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
            remaining = members(pgid)
            print(json.dumps({'mode': mode, 'after_fixture_reap': remaining}), flush=True)
            assert not remaining, 'fixture-owned process cleanup failed'
