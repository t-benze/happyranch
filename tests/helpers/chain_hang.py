"""Linux-only, best-effort evidence for the chain mismatch test."""
from __future__ import annotations

import contextlib
import faulthandler
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


def destination(item: pytest.Item) -> Path | None:
    with contextlib.suppress(Exception):
        if item.nodeid == "tests/integration/test_chain_e2e.py::test_chain_aborts_on_verdict_mismatch_e2e":
            xml = Path(item.config.getoption("xmlpath") or "")
            if xml.is_absolute() and xml.name == "chain.xml":
                return xml.with_suffix("")
    return None


def register(home: Path) -> None:
    # faulthandler holds the descriptor, not a Python reference to the file.
    global _threads
    _threads = (home / "chain.threads").open("xb")
    faulthandler.register(signal.SIGUSR1, file=_threads, all_threads=True)
    (home / "chain.ready").write_text(f"{os.getpid()} {_threads.fileno()}")


def _scrub(raw: bytes) -> bytes:
    # Exclude whole sensitive lines and opaque token-like strings. No locals.
    raw = re.sub(rb"(?im)^.*(?:bearer|authorization|password|token|api[_-]?key|secret).*$",
                 b"[redacted]", raw)
    return re.sub(rb"[A-Za-z0-9_-]{40,}", b"[redacted]", raw)


def _tail(home: Path, out: Path) -> None:
    fd = os.open(home / "daemon.log", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as log:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return
        start = max(0, info.st_size - 65536)
        log.seek(start)
        data = log.read(65536)
        if start:
            data = data.partition(b"\n")[2]
        (out / "daemon.log").write_bytes(_scrub(data))


def _dump(home: Path, out: Path) -> None:
    pid, fd = map(int, (home / "chain.ready").read_text().split())
    proc = Path(f"/proc/{pid}")
    threads = home / "chain.threads"
    # The shell may outlive daemon.pid. Pin the registered Python process,
    # never uv or a reused PID, and refuse to send an unhandled signal.
    with os.fdopen(os.pidfd_open(pid), "rb", buffering=0) as handle:
        status = (proc / "status").read_text().splitlines()
        state = next(line for line in status if line.startswith("State:"))
        (out / "process.txt").write_text(f"{time.time_ns()} pid={pid} {state}\n")
        caught = next(line.split()[1] for line in status if line.startswith("SigCgt:"))
        if not int(caught, 16) & (1 << (signal.SIGUSR1 - 1)):
            raise RuntimeError("handler unavailable")
        if not (proc / "fd" / str(fd)).samefile(threads):
            raise RuntimeError("dump descriptor changed")
        offset = threads.stat().st_size
        signal.pidfd_send_signal(handle.fileno(), signal.SIGUSR1)
        # Give the C signal handler time to write even if the loop is wedged.
        time.sleep(0.2)
        with threads.open("rb") as stream:
            stream.seek(offset)
            stack = stream.read(1024 * 1024)
        (out / "threads.txt").write_bytes(_scrub(stack) or b"no frames received\n")
        result = subprocess.run([sys.executable, "-m", "asyncio", "pstree", str(pid)],
                                capture_output=True, timeout=1, check=False)
        (out / "asyncio.txt").write_bytes(
            f"exit={result.returncode}\n".encode() + _scrub((result.stdout + result.stderr)[:65536])
        )


def capture(home: Path, directory: Path, phase: str) -> None:
    out = directory / phase
    for collect in (_tail, _dump):
        try:
            out.mkdir(parents=True, exist_ok=True)
            collect(home, out)
        except Exception as exc:
            with contextlib.suppress(Exception):
                with (out / "errors.txt").open("a") as errors:
                    errors.write(f"{collect.__name__} {type(exc).__name__}\n")
