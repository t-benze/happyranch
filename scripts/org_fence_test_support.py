"""Test-only parent ownership for real OrgFenceGuardian shell processes.

The production script/fence/handshake run unchanged, inside an invocation-owned
process group. Only explicit test scopes install this launcher. No host census
or existing group is ever a cleanup target.
"""
from __future__ import annotations

import atexit
from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any


@contextmanager
def guardian_test_scope() -> Iterator[None]:
    """Cover normal teardown and runner death, including constructor failures."""
    original = subprocess.Popen
    if getattr(original, '_test_guardian_launcher', False):
        yield
        return
    from runtime.daemon.sessions import OrgFenceGuardian
    before = set(OrgFenceGuardian._held)
    owner = os.getpid()
    processes = []

    class TestGuardianPopen(original):
        _test_guardian_launcher = True

        def __init__(self, args: Any, *positional: Any, **kwargs: Any) -> None:
            is_guardian = (isinstance(args, (tuple, list)) and len(args) == 3
                           and list(args[:2]) == ['/bin/sh', '-c']
                           and isinstance(args[2], str)
                           and args[2].startswith("printf 'org-access-ready\\n'; ")
                           and kwargs.get('start_new_session') is True)
            if is_guardian:
                fds = ','.join(str(fd) for fd in kwargs.get('pass_fds', ()))
                args = [sys.executable, str(Path(__file__).resolve()), '--watch',
                        str(os.getpid()), fds, *args]
            super().__init__(args, *positional, **kwargs)
            if is_guardian:
                processes.append(self)

    def cleanup() -> None:
        if os.getpid() != owner:
            return  # A fork cannot acquire its parent's cleanup authority.
        for process in processes:
            if process.poll() is None:
                # The recorded leader is still our unreaped child: no PID reuse.
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=2)
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()
        # Synthetic test custody only, after all assertions; never native proof.
        for guardian in set(OrgFenceGuardian._held) - before:
            if guardian.process in processes:
                OrgFenceGuardian._held.discard(guardian)
        processes.clear()

    subprocess.Popen = TestGuardianPopen
    atexit.register(cleanup)
    try:
        yield
    finally:
        subprocess.Popen = original
        try:
            cleanup()
        finally:
            atexit.unregister(cleanup)


def watch(parent: int, fds: tuple[int, ...], argv: list[str]) -> int:
    """New-session leader; the real shell keeps stdin/stdout and locked FDs."""
    if os.getpgrp() != os.getpid():
        raise RuntimeError('test guardian watcher requires its own process group')
    stop = False

    def request_stop(signum: int, frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    if sys.platform == 'linux':
        # Adopt/reap the shell's sleep child as well, rather than leaving zombies
        # for PID 1. Other POSIX platforms still receive the whole-group signal.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise OSError(ctypes.get_errno(), 'test guardian subreaper')
    if stop or os.getppid() != parent:
        return 0  # Runner died before the wrapper could even launch its shell.
    child = subprocess.Popen(argv, pass_fds=fds)
    try:
        while child.poll() is None and not stop and os.getppid() == parent:
            time.sleep(.02)
        return child.returncode if child.returncode is not None else 0
    finally:
        # This watcher is the group's original leader and remains alive while
        # signalling it. The handler protects only the watcher, not exec'd peers.
        os.killpg(os.getpid(), signal.SIGTERM)
        deadline = time.monotonic() + .5
        while time.monotonic() < deadline:
            try:
                pid, _ = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if pid == 0:
                time.sleep(.01)
        else:
            os.killpg(os.getpid(), signal.SIGKILL)


if __name__ == '__main__':
    if sys.argv[1] != '--watch':
        raise SystemExit('test guardian watcher only')
    raise SystemExit(watch(int(sys.argv[2]), tuple(int(fd) for fd in sys.argv[3].split(',') if fd), sys.argv[4:]))
