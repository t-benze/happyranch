#!/tmp/parent-source/.venv/bin/python -I
"""Deterministic CLI, only for the private ordinary parent test."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from uuid import UUID

LEDGER = Path("/tmp/ledger")


def main() -> None:
    if Path(__file__) != Path("/tmp/parent-source/scripts/subthread_parent_receiver.py") or not __debug__:
        raise SystemExit(2)
    args = sys.argv[1:]
    kind = "version" if args == ["--version"] else "entry"
    with (LEDGER / "entries").open("a") as stream:
        stream.write(f"{kind} {os.getpid()}\n")
    if kind == "version":
        print("codex-cli 0.179.0")
        return

    raw = sys.stdin.buffer.read(2**21)
    assert len(raw) < 2**21
    token, = re.findall(rb"(?m)^Your invocation_token for this turn is: (\S+)$", raw)
    thread, = re.findall(rb'(?:participating in|Continuing) thread (THR-\d+):', raw)
    session = LEDGER / "session"
    resume = args[:2] == ["exec", "resume"]
    if session.exists():
        sid = session.read_text()
    else:
        sid = str(UUID(bytes=hashlib.sha256(token).digest()[:16], version=4))
        with session.open("x") as stream:
            stream.write(sid)
    payload = dict(pid=os.getpid(), token=token.decode(), parent=thread.decode(),
                   sid=sid, resume=resume, matches=resume and args[2] == sid,
                   tail=args[3:] if resume else args[1:], exec=args[:1] == ["exec"],
                   digest=hashlib.sha256(Path(sys.argv[0]).read_bytes()).hexdigest(),
                   path=sys.argv[0], cwd=str(Path.cwd()), slug=os.getenv("HAPPYRANCH_ORG_SLUG"),
                   runtime=os.getenv("HAPPYRANCH_RUNTIME_SESSION_ID"),
                   custody=os.getenv("TEST_ONLY") == "private-canary",
                   size=len(raw), first=b"oldest" in raw, late=b"fresh-only-19" in raw,
                   final=b"parent-final-20" in raw)
    wire = json.dumps(payload).encode()
    assert len(wire) <= 4096
    fd = os.open(LEDGER / "request", os.O_WRONLY | os.O_NONBLOCK)
    try:
        written = os.write(fd, wire)
        assert written == len(wire)
    finally:
        os.close(fd)
    deadline = time.monotonic() + 15
    while not (LEDGER / f"consumed-{os.getpid()}").exists():
        if time.monotonic() >= deadline:
            raise TimeoutError
        time.sleep(.02)
    print(json.dumps({"type": "thread.started", "thread_id": sid}), flush=True)


if __name__ == "__main__":
    main()
