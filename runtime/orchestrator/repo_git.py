"""One manage-repo Git invocation per isolated interpreter.

Only this helper changes child disposition or consumes adopted statuses.
The daemon waits for the helper itself. A direct exit and closed pipes alone
cannot certify an unattempted publication safe to settle.
"""
from __future__ import annotations

import base64
import ctypes
import errno
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time
import uuid


class Index:
    def __init__(self, empty: bool) -> None:
        self.empty = empty
        self.pending = b""
        self.remaining = 16 * 1024 * 1024

    def feed(self, data: bytes) -> str:
        if self.empty:
            return "unexpected tracked content in private index"
        self.remaining -= len(data)
        if self.remaining < 0:
            return "private index inspection limit exceeded"
        records = (self.pending + data).split(b"\0")
        self.pending = records.pop()
        if len(self.pending) > 65536 or any(
            not record.startswith(b"H ") or len(record) <= 2 for record in records
        ):
            return "private index prevents full checkout verification"
        return ""


def _subreaper() -> bool:
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    if sys.platform != "linux":
        return False
    libc = ctypes.CDLL(None, use_errno=True)
    enabled = ctypes.c_int()
    # PR_SET_CHILD_SUBREAPER, PR_GET_CHILD_SUBREAPER. No process-wide
    # change to the daemon and no dependency on a launcher or process group.
    return (libc.prctl(36, 1, 0, 0, 0) == 0
            and libc.prctl(37, ctypes.byref(enabled), 0, 0, 0) == 0
            and enabled.value == 1
            and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL)


def _exhaust() -> list[int]:
    statuses = []
    while True:
        try:
            # Linux __WALL includes clone children with non-SIGCHLD signals.
            _, status = os.waitpid(-1, 0x40000000)
        except ChildProcessError as exc:
            if exc.errno != errno.ECHILD:
                raise
            return statuses
        statuses.append(os.waitstatus_to_exitcode(status))


def _execute(request: dict) -> dict:
    tracked = _subreaper()
    if tracked and _exhaust():
        raise RuntimeError("unexpected child before Git")
    index = Index(request["empty"]) if request["index"] else None
    output = bytearray()
    diagnostic = False
    problem = ""
    timeout = False
    deadline = time.monotonic() + request["timeout"]
    with subprocess.Popen(["git", *request["args"]], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        assert child.stdout and child.stderr
        with selectors.DefaultSelector() as streams:
            streams.register(child.stdout, selectors.EVENT_READ)
            streams.register(child.stderr, selectors.EVENT_READ)
            while streams.get_map():
                remaining = deadline - time.monotonic()
                if not timeout and not problem and remaining <= 0:
                    timeout = True
                    os.kill(child.pid, signal.SIGKILL)
                # Stop accepting output at the first refusal. Drain both
                # streams to EOF even if a descendant inherited a writer.
                ready = streams.select(None if timeout or problem else remaining)
                for stream, _ in ready:
                    data = os.read(stream.fd, 65536)
                    if not data:
                        streams.unregister(stream.fd)
                    elif stream.fileobj is child.stderr:
                        diagnostic = True
                    elif not timeout and not problem:
                        if index is not None:
                            problem = index.feed(data)
                            if problem:
                                os.kill(child.pid, signal.SIGKILL)
                        elif request["args"][0] != "clone":
                            output.extend(data)
        # Popen.wait can map missing status to zero. Consume the real status
        # ourselves, including an already exited child at the deadline.
        while child.returncode is None:
            pid, status = os.waitpid(child.pid, os.WNOHANG)
            if pid:
                child.returncode = os.waitstatus_to_exitcode(status)
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timeout = True
                os.kill(child.pid, signal.SIGKILL)
                _, status = os.waitpid(child.pid, 0)
                child.returncode = os.waitstatus_to_exitcode(status)
            else:
                time.sleep(min(remaining, .001))
    adopted = _exhaust() if tracked else []
    return dict(binding=request["binding"], tracked=tracked, adopted=adopted,
                code=child.returncode, timeout=timeout, diagnostic=diagnostic,
                output=base64.b64encode(output).decode("ascii"), problem=problem,
                truncated=bool(index and index.pending))


class GitWork:
    def __init__(self, writer: str | None) -> None:
        self.writer = writer
        self.started = 0
        self.statuses: list[int] = []
        self.adopted = 0
        self.residue = None
        self.proved = bool(writer)

    @property
    def finished(self) -> int:
        return len(self.statuses)

    def complete(self) -> bool:
        return self.proved and self.started == self.finished and self.started > 0


def run_git(argv: list[str], *, work: GitWork, timeout: int, check: bool = False,
            cwd: str | None = None, pass_fds: tuple[int, ...] = (), index: bool = False,
            empty: bool = False, env: dict | None = None, stage_fd: int | None = None) -> subprocess.CompletedProcess:
    work.started += 1
    binding = [work.writer, work.started, uuid.uuid4().hex]
    request = dict(binding=binding, args=argv[1:], timeout=timeout, index=index, empty=empty)
    # Send the private URL only to the worker's stdin. Do not expose output
    # or Git diagnostics in a launch error, log, exception or audit record.
    helper = subprocess.run(
        [sys.executable, "-I", "-S", str(Path(__file__).absolute()), argv[1]],
        input=json.dumps(request).encode(), cwd=cwd, pass_fds=pass_fds,
        capture_output=True, env=env,
    )
    if helper.returncode or helper.stderr:
        raise OSError("private Git worker failed")
    result = json.loads(helper.stdout)
    if result["binding"] != binding or type(result["code"]) is not int:
        raise OSError("private Git worker receipt mismatch")
    work.proved &= (result["tracked"] is True
                    and all(type(status) is int and status == 0 for status in result["adopted"])
                    and (result["code"] >= 0 or (result["code"] == -signal.SIGKILL
                         and (result["timeout"] is True or bool(result["problem"])))))
    work.adopted += len(result["adopted"])
    work.statuses.append(result["code"])
    if result["timeout"] and not result["problem"]:
        raise subprocess.TimeoutExpired("git", timeout)
    completed = subprocess.CompletedProcess(
        ["git"], result["code"], base64.b64decode(result["output"], validate=True),
        b"diagnostic" if result["diagnostic"] else b"",
    )
    if check:
        completed.check_returncode()
    if stage_fd is not None:
        from runtime.orchestrator.repo_inventory import inventory

        try:
            work.residue = inventory(stage_fd)
        except (ValueError, OSError, RecursionError):
            # Additional proof for private failure only. Never turn an
            # oversized inventory into a new checkout acceptance condition.
            work.residue = None
    completed.problem = result["problem"]
    completed.truncated = result["truncated"]
    return completed


if __name__ == "__main__":
    print(json.dumps(_execute(json.load(sys.stdin))))
