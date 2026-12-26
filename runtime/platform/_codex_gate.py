"""Private Linux task handoff. No target bytes in the scope command."""

from __future__ import annotations

import math
import os
import select
from contextvars import ContextVar
import stat
import sys
import time

from runtime.platform.session_backend import BackendLaunchError, PendingHandle, RunningHandle

_current = ContextVar("codex_task_scope", default=None)


class _TaskOwner:
    """Marker independent of the worker-local context."""


class _TaskPending(PendingHandle):
    pass


class _TaskRunning(RunningHandle):
    pass


class _TaskArgs(tuple):
    pass


_WAIT = r"""
import os
try:
    import signal, sys
    env = {}
    with open('/proc/self/environ', 'rb') as f:
        raw = f.read()
    if not raw.endswith(b'\0'):
        os._exit(125)
    for item in raw[:-1].split(b'\0'):
        k, v = item.split(b'=', 1)
        if not k or k in env:
            os._exit(125)
        env[k] = v
    for name in ('SIGPIPE', 'SIGXFSZ', 'SIGXFZ'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    r, w = os.pipe2(os.O_CLOEXEC)
    if os.write(w, b'R') != 1:
        os._exit(125)
    left = int(sys.argv[1])
    data = bytearray()
    while left:
        chunk = os.read(0, min(65536, left))
        if not chunk:
            os._exit(125)
        data.extend(chunk)
        left -= len(chunk)
    os.close(r)
    if not data.endswith(b'\0'):
        os._exit(125)
    args = tuple(bytes(data[:-1]).split(b'\0'))
    if not args[0].startswith(b'/'):
        os._exit(125)
    view = memoryview(b'\0'.join(args) + b'\0')
    while view:
        n = os.write(w, view)
        if n <= 0:
            os._exit(125)
        view = view[n:]
    if os.read(0, 1) == b'Y':
        os.execve(args[0], args, env)
except BaseException:
    pass
os._exit(125)
"""


def _require(ok):
    if not ok:
        raise BackendLaunchError("Codex task handoff unavailable")


def _identity(info):
    return info.st_dev, info.st_ino


def _frame(argv):
    parts = [os.fsencode(arg) for arg in argv]
    _require(parts and parts[0].startswith(b"/"))
    _require(all(b"\0" not in arg and len(arg) < 32 * os.sysconf("SC_PAGE_SIZE") for arg in parts))
    return b"\0".join(parts) + b"\0"


class WaitingImage:
    def __init__(self, argv, cwd, env, deadline):
        self.deadline = deadline
        self.limit = os.sysconf("SC_ARG_MAX")
        self.frame = _frame(argv)
        self.command = (sys.executable, "-I", "-B", "-S", "-c", _WAIT, str(len(self.frame)))
        self.exe = _identity(os.stat(sys.executable))
        self.cwd = _identity(os.stat(cwd))
        self.environment = {os.fsencode(k): os.fsencode(v) for k, v in env.items()}
        space = sum(len(k) + len(v) + 10 for k, v in self.environment.items())
        _require(space + max(len(_frame(v)) + len(v) * 8 + len(os.fsencode(v[0])) + 1
                             for v in (argv, self.command)) <= self.limit)
        self.reader = self.directory = None
        self.birth = self.channel = None
        self.sent = False

    def _remaining(self):
        remaining = self.deadline - time.monotonic()
        _require(remaining > 0)
        return remaining

    def _read(self, name):
        fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC, dir_fd=self.directory)
        with os.fdopen(fd, "rb") as stream:
            data = stream.read(self.limit + 1)
        _require(len(data) <= self.limit)
        return data

    def _sample(self, waiting):
        self._remaining()
        _require(self.proc.poll() is None)
        fields = self._read("stat").rsplit(b") ", 1)[1].split()
        _require(fields[0] in (b"R", b"S", b"D") and int(fields[1]) == os.getpid())
        ticks = int(fields[19])
        _require(ticks > 0 and (self.birth is None or ticks == self.birth))
        self.birth = ticks
        code, end, stack = map(int, fields[23:26])
        start_arg, end_arg = map(int, fields[45:47])
        _require(0 < code < end and stack > 0 and 0 < start_arg < end_arg)
        image = _identity(os.stat("exe", dir_fd=self.directory))
        cmd = self._read("cmdline")
        _require(cmd.endswith(b"\0") and len(cmd) == end_arg - start_arg)
        if waiting:
            _require(image == self.exe and cmd == _frame(self.command))
            _require(_identity(os.stat("cwd", dir_fd=self.directory)) == self.cwd)
        return image, cmd, ticks, stack, code, end, start_arg, end_arg

    def _pipes(self, initial):
        directory = os.open("fd", os.O_DIRECTORY | os.O_RDONLY, dir_fd=self.directory)
        try:
            names = os.listdir(directory)
        finally:
            os.close(directory)
        _require(len(names) == (5 if initial else 4))
        extra = {}
        std = [self.proc.stdin, self.proc.stdout, self.proc.stderr]
        for name in names:
            fd = int(name)
            info = os.stat("fd/" + name, dir_fd=self.directory)
            _require(stat.S_ISFIFO(info.st_mode))
            flags, = [int(line.split()[1], 8) for line in self._read("fdinfo/" + name).splitlines()
                      if line.startswith(b"flags:")]
            if fd < 3:
                _require(_identity(info) == _identity(os.fstat(std[fd].fileno())))
                _require(flags & os.O_ACCMODE == (os.O_RDONLY if fd == 0 else os.O_WRONLY))
            else:
                _require(flags & os.O_CLOEXEC)
                extra[flags & os.O_ACCMODE] = (name, _identity(info))
        channel = extra[os.O_WRONLY][1]
        _require(channel not in {_identity(os.fstat(stream.fileno())) for stream in std})
        if initial:
            _require(extra[os.O_RDONLY][1] == channel)
            if self.reader is None:
                self.reader = os.open("fd/" + extra[os.O_RDONLY][0],
                                      os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=self.directory)
                self.channel = _identity(os.fstat(self.reader))
        _require(channel == self.channel)

    def attach(self, proc, invocation):
        self.proc = proc
        self.directory = os.open(f"/proc/{proc.pid}", os.O_DIRECTORY | os.O_RDONLY | os.O_CLOEXEC)
        while True:
            self._remaining()
            _require(proc.poll() is None)
            try:
                first = self._sample(True)
                self._pipes(True)
                self._pipes(True)
                _require(first == self._sample(True))
                break
            except (BackendLaunchError, FileNotFoundError, KeyError):
                if self.reader is not None:
                    raise
                time.sleep(min(.005, self._remaining()))
        raw = self._read("environ")
        _require(raw.endswith(b"\0"))
        items = raw[:-1].split(b"\0")
        env = dict(item.split(b"=", 1) for item in items)
        _require(len(env) == len(items))
        _require(env == self.environment or env == {**self.environment, b"INVOCATION_ID": invocation.encode()})
        _require(self._receive(1) == b"R")

    def _wait(self, fd, event):
        poller = select.poll()
        poller.register(fd, event | select.POLLIN if event == select.POLLHUP else event)
        ready = poller.poll(math.ceil(1000 * self._remaining()))
        self._remaining()
        # Never accept HUP with unread bytes, POLLNVAL or a mixed mask.
        _require(ready == [(fd, event)])

    def _receive(self, size):
        data = bytearray()
        while len(data) < size:
            self._wait(self.reader, select.POLLIN)
            part = os.read(self.reader, min(65536, size - len(data)))
            _require(part)
            data.extend(part)
        return bytes(data)

    def stage(self, revalidate):
        first = self._sample(True)
        self._pipes(True)
        _require(first == self._sample(True))
        fd = self.proc.stdin.fileno()
        os.set_blocking(fd, False)
        try:
            remaining = memoryview(self.frame)
            while remaining:
                self._wait(fd, select.POLLOUT)
                # Check the waiting image and original ownership after each
                # wait, even when the previous write made partial progress.
                first = self._sample(True)
                self._pipes(True)
                _require(first == self._sample(True))
                revalidate()
                self._remaining()
                n = os.write(fd, remaining)
                _require(n > 0)
                remaining = remaining[n:]
            _require(self._receive(len(self.frame)) == self.frame)
        finally:
            os.set_blocking(fd, True)
        first = self._sample(True)
        self._pipes(False)
        _require(first == self._sample(True))
        poller = select.poll()
        poller.register(self.reader, select.POLLIN)
        _require(not poller.poll(0))
        self._remaining()

    def transfer(self, authorize):
        fd = self.proc.stdin.fileno()
        _require(not self.sent)
        self._remaining()
        authorize()
        self._remaining()
        self.sent = True
        _require(os.write(fd, b"Y") == 1)
        self._wait(self.reader, select.POLLHUP)
        _require(os.read(self.reader, 1) == b"")
        while True:
            self._remaining()
            _require(self.proc.poll() is None)
            try:
                if self._sample(False) == self._sample(False):
                    self._remaining()
                    return
            except (BackendLaunchError, FileNotFoundError):
                pass
            time.sleep(min(.005, self._remaining()))

    def close(self):
        failure = None
        for name in ("reader", "directory"):
            fd = getattr(self, name)
            if fd is not None:
                setattr(self, name, None)
                try:
                    os.close(fd)
                except BaseException as exc:
                    failure = failure or exc
        if failure is not None:
            raise failure
