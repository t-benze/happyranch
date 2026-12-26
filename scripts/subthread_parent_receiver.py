#!/tmp/parent-source/.venv/bin/python -I
"""Deterministic CLI, only for the private parent and directed-turn test."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import select
import stat
import sys
import time
from uuid import UUID

LEDGER = Path("/tmp/ledger")


def send_event(**event: object) -> None:
    data = json.dumps(event).encode()
    assert len(data) <= 4096
    fd = os.open(LEDGER / "request", os.O_WRONLY | os.O_NONBLOCK)
    try:
        assert os.write(fd, data) == len(data)
    finally:
        os.close(fd)


def child(args: list[str]) -> None:
    """Only the simulated external server. No access to the driver's expected trace."""
    pid, cwd = os.getpid(), str(Path.cwd())
    sid, turn = f"root-{pid}", f"turn-{pid}"
    received = []
    pipes = [stat.S_ISFIFO(os.fstat(i).st_mode) for i in range(3)]
    # Independent observations only. Never send ambient values or file bodies.
    names = ("HOME PATH PWD TMPDIR HAPPYRANCH_PROJECT_ROOT HAPPYRANCH_DAEMON_HOME HAPPYRANCH_ORG_SLUG "
             "HAPPYRANCH_RUNTIME_SESSION_ID PYTHONDONTWRITEBYTECODE TEST_ONLY "
             "CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED XDG_CACHE_HOME UV_CACHE_DIR PIP_CACHE_DIR "
             "npm_config_cache NODE_COMPILE_CACHE GOCACHE PARENT_CONTEXT CHILD_OVERLAY").split()
    environment = {name: os.getenv(name) for name in names}
    files = {}
    for name in ("AGENTS.md", "CLAUDE.md", ".agents/skills/thread/SKILL.md", ".claude/skills/thread/SKILL.md",
                 "task_history.md", "memory/_index.md", "memory/MEM-001-note.md", "saved-session",
                 "sibling-history", "workspace-note", ".happyranch/cache/xdg/previous"):
        path = Path(name)
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    inputs = hashlib.sha256(json.dumps([sys.argv, cwd, environment, files], sort_keys=True).encode()).hexdigest()

    def read() -> dict:
        raw = sys.stdin.buffer.readline(1052673)
        if not raw and not received:
            if not pipes[0]:
                # /dev/null gives immediate EOF, even before binding. Stay alive
                # until the host releases its stdout reader. Send no stdout.
                poll = select.poll()
                poll.register(sys.stdout, 0)
                assert poll.poll(10000) == [(1, select.POLLERR)]
            send_event(pid=pid, trace=[], inputs=inputs, pipes=pipes)
            raise SystemExit(6)
        assert raw.endswith(b"\n")
        received.append([len(raw), hashlib.sha256(raw).hexdigest()])
        return json.loads(raw)

    def write(**frame: object) -> None:
        print(json.dumps(frame), flush=True)

    def notify(method: str, **fields: object) -> None:
        write(method=method, params=dict(threadId=sid, turnId=turn, **fields))

    assert args == ["-c", 'sandbox_mode="workspace-write"', "-c",
                    "sandbox_workspace_write.network_access=true", "app-server", "--stdio"]
    assert os.getenv("CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED") == "1"
    assert os.getenv("HAPPYRANCH_ORG_SLUG") == "alpha" and os.getenv("TEST_ONLY") == "rotated-fixture"
    assert os.getenv("HOME") == "/tmp/home" and os.getenv("PATH") == "/usr/bin:/bin"
    assert os.getenv("PWD") == cwd and os.getenv("HAPPYRANCH_DAEMON_HOME") == "/tmp/daemon"
    assert not any(k.startswith(("OPENAI_", "ANTHROPIC_", "CLAUDE_", "GH_", "GITHUB_"))
                   or "TOKEN" in k or "RESUME" in k for k in os.environ)
    assert not any(k.startswith("CODEX_") and k != "CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED"
                   for k in os.environ)
    for name in ("XDG_CACHE_HOME", "UV_CACHE_DIR", "PIP_CACHE_DIR", "npm_config_cache",
                 "NODE_COMPILE_CACHE", "GOCACHE"):
        assert Path(os.environ[name]).is_relative_to(Path(cwd) / ".happyranch/cache")
    write(id=read()["id"], result=dict(userAgent="fixture", codexHome="/empty",
                                      platformFamily="unix", platformOs="linux"))
    assert read() == {"method": "initialized"}
    thread = dict(id=sid, sessionId=sid, ephemeral=True, turns=[], preview="", source="appServer",
                  status={"type": "idle"}, cwd=cwd, modelProvider="synthetic", model="gpt-5")
    write(id=read()["id"], result=dict(thread=thread, isolatedDynamicTools=True, instructionSources=[],
          cwd=cwd, runtimeWorkspaceRoots=[cwd], model="gpt-5", modelProvider="synthetic",
          approvalPolicy="never", approvalsReviewer="user", reasoningEffort=None,
          activePermissionProfile={"id": ":workspace-write", "extends": None},
          sandbox={"type": "workspaceWrite", "networkAccess": True}))
    hooks = read()
    # Report hashes only over the private observation FIFO.
    assert pipes == [True, True, True]
    send_event(pid=pid, inputs=inputs, ambient="CHILD_OVERLAY" in os.environ,
               runtime=os.environ["HAPPYRANCH_RUNTIME_SESSION_ID"], cwd=cwd, path=sys.argv[0],
               digest=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), trace=received)
    control = LEDGER / f"control-{pid}"
    deadline = time.monotonic() + 10
    while not control.exists():
        assert time.monotonic() < deadline
        time.sleep(.01)
    mode = control.read_text()
    assert mode in ("ok", "early", "lost", "hook", "nonzero", "reconstructed")
    if mode == "lost":
        assert sys.stdin.buffer.read(1) == b""
        send_event(trace=received)
        return
    # readline may already have buffered a premature turn alongside hooks/list.
    assert not select.select([sys.stdin.buffer], [], [], .05)[0]
    os.set_blocking(sys.stdin.fileno(), False)
    try:
        assert not sys.stdin.buffer.peek(1)
    finally:
        os.set_blocking(sys.stdin.fileno(), True)
    inventory = dict(cwd=cwd, hooks=[], warnings=["unverified"] if mode == "hook" else [], errors=[])
    write(id=hooks["id"], result={"data": [inventory]})
    if mode != "hook":
        request = read()
        if mode == "early":
            send_event(trace=received)
            raise SystemExit(7)
        write(id=request["id"], result=dict(turn=dict(id=turn, status="inProgress", items=[])))
        prompt = json.loads(request["params"]["input"][0]["text"])
        namespace = {} if prompt["discussion"] == "fresh" else {"namespace": None}
        call = dict(id="page", type="dynamicToolCall", tool="history_page", arguments={}, **namespace)
        notify("item/started", item=dict(call, status="inProgress"))
        write(id=1, method="item/tool/call", params=dict(threadId=sid, turnId=turn, callId="page",
                                                       tool="history_page", arguments={}, **namespace))
        rows = json.loads(read()["result"]["contentItems"][0]["text"])["rows"]
        notify("item/completed", item=dict(call, status="completed", success=True))
        counts = dict(inputTokens=9, outputTokens=2, totalTokens=11, cachedInputTokens=0, reasoningOutputTokens=0)
        notify("thread/tokenUsage/updated", tokenUsage=dict(total=counts, last=counts))
        assert prompt["speaker"] == Path(cwd).name
        if prompt["phase"] == "opening":
            value = dict(answer=prompt["discussion"] + "|" + rows[0]["text"],
                         target=prompt["lead"], reason="check latest")
        elif prompt["phase"] == "follow_up":
            value = dict(answer=rows[0]["text"] + "|" + prompt["history"][-1]["text"], target=None, reason=None)
        else:
            assert prompt["phase"] == "summary"
            replies = prompt["replies"]
            value = dict(disposition="resolved", takeaway=" / ".join(r["text"] for r in replies),
                         unresolved=[], supporting=[r["id"] for r in replies])
        item = dict(type="agentMessage", id="final", phase="final_answer",
                    text=json.dumps(value))
        notify("item/completed", item=item, completedAtMs=1)
        write(method="turn/completed", params=dict(threadId=sid, turn=dict(
            status="completed", id=turn, items=[item], itemsView="summary", error=None)))
    assert sys.stdin.buffer.read(1) == b""
    send_event(trace=received)
    if mode == "nonzero":
        raise SystemExit(8)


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

    if args[-2:] == ["app-server", "--stdio"]:
        return child(args)

    raw = sys.stdin.buffer.read(2**21)
    assert len(raw) < 2**21
    token, = re.findall(rb"(?m)^Your invocation_token for this turn is: (\S+)$", raw)
    thread, = re.findall(rb'(?:participating in|Continuing) thread (THR-\d+):', raw)
    session = LEDGER / "session"
    resume = args[:2] == ["exec", "resume"]
    # The original run remembers its first session. A new exec is never
    # allowed to inherit that ID, even on the same logical invocation.
    sid = args[2] if resume else str(UUID(bytes=hashlib.sha256(
        token + str(os.getpid()).encode()).digest()[:16], version=4))
    if not session.exists():
        with session.open("x") as stream:
            stream.write(sid)
    # Digest the entire history block, normalizing only timestamps.
    history = raw.split(b"\n---\n", 1)[-1].split(b"\n\nYou have been invoked because:", 1)[0]
    history = re.sub(r"(?m)^(\[Message \d+ — founder) · [0-9T.+:-]+\]$", r"\1]", history.decode())
    payload = dict(pid=os.getpid(), token=token.decode(), parent=thread.decode(),
                   sid=sid, resume=resume, matches=resume and args[2] == session.read_text(),
                   full=b"Full message history follows." in raw,
                   delta=b"New activity since your last turn follows." in raw,
                   nudge=b"Your invocation_token (still valid): " + token in raw,
                   history=hashlib.sha256(history.encode()).hexdigest(),
                   ranges=re.findall(r"You are asked to respond to messages (\d+) through (\d+)",
                                     raw.decode()),
                   tail=args[3:] if resume else args[1:], exec=args[:1] == ["exec"],
                   digest=hashlib.sha256(Path(sys.argv[0]).read_bytes()).hexdigest(),
                   path=sys.argv[0], cwd=str(Path.cwd()), slug=os.getenv("HAPPYRANCH_ORG_SLUG"),
                   runtime=os.getenv("HAPPYRANCH_RUNTIME_SESSION_ID"),
                   custody=os.getenv("TEST_ONLY") == "private-canary",
                   size=len(raw), first=b"oldest" in raw, late=b"fresh-only-19" in raw,
                   final=b"parent-final-20" in raw)
    send_event(**payload)
    deadline = time.monotonic() + 15
    while not (LEDGER / f"consumed-{os.getpid()}").exists():
        if time.monotonic() >= deadline:
            raise TimeoutError
        time.sleep(.02)
    mode = (LEDGER / f"consumed-{os.getpid()}").read_text()
    if mode in ("evict", "wrong"):
        assert resume
        attempted = args[2] if mode == "evict" else "00000000-0000-4000-8000-000000000000"
        print(f"Error: thread/resume: thread/resume failed: no rollout found for thread id {attempted} "
              "(code -32600)", file=sys.stderr)
        raise SystemExit(1)
    if mode in ("fail", "bare", "limit"):
        print({"fail": "synthetic failure", "bare": "429", "limit": "rate limit"}[mode], file=sys.stderr)
        raise SystemExit(1)
    assert mode in ("", "decline", "miss")
    print(json.dumps({"type": "thread.started", "thread_id": sid}), flush=True)

    if mode:
        print(json.dumps(dict(type="turn.completed", usage=dict(
            input_tokens=13 if mode == "miss" else 17, output_tokens=2, cached_input_tokens=3))), flush=True)


if __name__ == "__main__":
    main()
