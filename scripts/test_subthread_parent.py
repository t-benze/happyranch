"""Ordinary parent via subthread_parent_linux.py only."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
import yaml

from runtime.config import Settings
from runtime.daemon import paths, thread_runner
from runtime.daemon.app import create_app
from runtime.daemon.state import DaemonState
from runtime.infrastructure.subthread_history import Pager, SubthreadHistory
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.orchestrator import executor_binary_registry as registry
from runtime.orchestrator.executors import ExecutorBinaryBlocked, _resolve_binary
from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.runtime import RuntimeDir
from scripts.org_fence_test_support import guardian_test_scope
from scripts.qa.runtime_copy import command, require
from scripts.test_agent_retirement import HEADERS
from scripts.test_subthread_input import (
    LATE, LEAD, compose, post, read_all, rights, state, through_eighteen, verify_private_reads,
)

LEDGER = Path("/tmp/ledger")
BINARY = Path("/tmp/parent-source/scripts/subthread_parent_receiver.py")


def fixture(digest: str) -> RuntimeDir:
    home = paths.ensure_daemon_home()
    assert home == Path("/tmp/daemon")
    paths.token_file().write_text("synthetic-founder-token")
    assert not registry.load_registry()
    with pytest.raises(ExecutorBinaryBlocked, match="not registered"):
        _resolve_binary("codex")
    assert not (LEDGER / "entries").exists()
    assert BINARY.resolve(strict=True) == BINARY and os.access(BINARY, os.X_OK)
    assert hashlib.sha256(BINARY.read_bytes()).hexdigest() == digest
    registry.set_binary("codex", str(BINARY))
    assert _resolve_binary("codex") == str(BINARY)
    runtime = RuntimeDir.init(Path("/tmp/runtime"))
    for slug in ("alpha", "beta"):
        root = runtime.orgs_dir / slug
        agents = root / "org/agents"
        agents.mkdir(parents=True)
        (agents.parent / "teams.yaml").write_text(yaml.safe_dump({
            "default_team": "default", "task_default_team": "engineering",
            "teams": {"default": {"manager": {"kind": "human", "principal": "founder"}, "workers": []},
                      "engineering": {"manager": "keeper", "workers": ["other"]},
                      "parent": {"manager": "manager", "workers": [LEAD]}}}))
        (agents.parent / "config.yaml").write_text("reviewer_agents: [other]\n")
        for name, team, role in (("keeper", "engineering", "manager"), ("other", "engineering", "worker"),
                                 ("manager", "parent", "manager"), (LEAD, "parent", "worker")):
            (agents / f"{name}.md").write_text(
                f"---\nname: {name}\nteam: {team}\nrole: {role}\nexecutor: codex\n"
                "model: gpt-5\nreasoning_effort: medium\n---\nSynthetic role.\n")
            workspace = root / "workspaces" / name
            for folder in ("memory", ".claude/skills", ".agents/skills"):
                (workspace / folder).mkdir(parents=True)
            (workspace / "memory/_index.md").write_text("Synthetic index.\n")
            (workspace / "task_history.md").write_text("Synthetic history.\n")
            write_canonical_instruction_pair(workspace, "Synthetic role.\n")
        initialize_fresh_org_database(root / "happyranch.db", expected_org_slug=slug).close()
    return runtime


def entries() -> tuple[list[int], int]:
    path = LEDGER / "entries"
    lines = path.read_text().splitlines() if path.exists() else []
    pids = [int(line.split()[1]) for line in lines if line.startswith("entry ")]
    versions = sum(line.startswith("version ") for line in lines)
    assert len(lines) == len(pids) + versions
    return pids, versions


def live_scope(host: Any, pid: int) -> tuple[Any, Path, str]:
    owner, = host._admission.ownerships_snapshot()
    handle = owner.running()
    assert handle.root_pid == handle.process.pid == pid and handle.process.poll() is None
    assert handle.executor_profile == "codex" and handle.invocation_kind == "thread"
    proc = Path(f"/proc/{pid}")
    assert (proc / "stat").read_text().rsplit(")", 1)[1].split()[19] == handle.start_identity
    binding = host._backend._launched[handle.token]
    assert (proc / "cgroup").read_text().strip() == "0::" + binding.cgroup
    group = Path("/sys/fs/cgroup") / binding.cgroup.lstrip("/")
    assert group.name == handle.token and (group / "cgroup.procs").read_text().split() == [str(pid)]
    generation = command(["systemctl", "--user", "show", "--value", "-p", "InvocationID", handle.token], 3)
    assert generation.returncode == 0 and generation.stdout.strip() == binding.invocation_id != ""
    assert [int((group / f).read_text()) for f in ("memory.high", "memory.max", "pids.max")] == [
        2 * 2**30, 4 * 2**30, 1024]
    return handle, group, binding.invocation_id


async def receive(fd: int, runner: asyncio.Task) -> dict:
    async with asyncio.timeout(30):
        while True:
            try:
                return json.loads(os.read(fd, 4096))
            except BlockingIOError:
                if runner.done():
                    await runner
                    raise AssertionError("missing receiver")
                await asyncio.sleep(.02)


def settled(daemon: DaemonState, tokens: list[str]) -> int:
    """Check actual thread custody even when a callback or runner failed."""
    org = daemon.orgs["alpha"]
    db, host = org.db, daemon.host_supervisor
    with db._lock:
        threads = db._team_move_coordinator.threads
        require(not threads.live and not threads.controls, "thread_owner_retained")
        rows = db.execute("SELECT invocation_token FROM thread_invocations ORDER BY id")
        require([row[0] for row in rows] == tokens, "unexpected_dispatch")
        events = db.execute("SELECT action FROM audit_log WHERE action IN "
                            "('thread_reply_wake_claimed', 'thread_reply_wake_settled') ORDER BY id")
        assert [row[0] for row in events] == ["thread_reply_wake_claimed", "thread_reply_wake_settled"] * len(tokens)
        for token in tokens:
            inv = db.get_invocation_any_status(token)
            lifecycle = threads.store.read_uncommitted(inv)
            require(lifecycle is not None and lifecycle.producer_settled and not lifecycle.unknown
                    and not lifecycle.deferred and len(lifecycle.attempts) == 1, "producer_unsettled")
            attempt, = lifecycle.attempts
            require(attempt.possible_launch and attempt.launched and attempt.settled and attempt.quiescent,
                    "attempt_unsettled")
            require(inv.started_at and inv.consumed_at and inv.status != "pending", "invocation_unsettled")
            delivery = db.get_reply_delivery_state(inv.thread_id, inv.agent_name)
            require(delivery.queued_invocation_token is delivery.running_invocation_token is None, "claim_retained")
    assert not org.thread_queue.size and not org.thread_queue._published_once_tokens
    org._assert_runners_idle()
    assert host.active_count() == 0 and not host.team_move_census("alpha", (LEAD,))
    admission = host.health_snapshot()["admission"]
    assert admission["released_total"] == admission["admitted_total"] == len(tokens)
    assert admission["queue_depth"] == 0 and not any(Path("/tmp/daemon/host-cleanup").iterdir())
    assert not host._backend._launched
    receipts = daemon.host_session_store.snapshot()
    assert receipts["published_total"] == receipts["quiescent_count"] == len(tokens)
    assert receipts["by_cleanup_status"] == {"clean": len(tokens)}
    assert receipts["by_invocation_kind"] == {"thread": len(tokens)}
    return receipts["quiescent_count"]


async def ordinary(daemon: DaemonState, client: httpx.AsyncClient, fd: int, digest: str) -> dict:
    org = daemon.orgs["alpha"]
    db, host = org.db, daemon.host_supervisor
    workspace = org.root / "workspaces" / LEAD
    store_for(org.root).mutate("create", "TEST_ONLY", "private-canary", str(uuid4()))
    assert entries()[0] == []
    parent = await compose(client, "oldest")
    turns: list[dict] = []
    generations: set[str] = set()
    pids: list[int] = []
    tokens: list[str] = []

    def drained(seq: int) -> None:
        assert settled(daemon, tokens) == len(turns)
        assert entries()[0] == pids
        assert db.get_thread_session(parent, LEAD) == ((LEDGER / "session").read_text(), seq)
        assert db.get_thread_max_message_seq(parent) == max(2, seq)
        delivery = db.get_reply_delivery_state(parent, LEAD)
        assert delivery.acknowledged_through_seq == seq
        assert delivery.queued_invocation_token is delivery.running_invocation_token is None
        receipts = daemon.host_session_store.snapshot()
        assert receipts["by_terminal_reason"] == {"success": len(turns)}
        rows = list(db.execute("SELECT status, started_at, consumed_at FROM thread_invocations ORDER BY id"))
        assert len(rows) == len(turns)
        assert [s for s, start, end in rows if start and end] == [t["callback"] for t in turns]

    async def turn(seq: int) -> None:
        assert org.thread_queue.size == 1 and _resolve_binary("codex") == str(BINARY)
        job = await asyncio.wait_for(org.thread_queue.get(), 2)
        token = job.invocation_token
        tokens.append(token)
        handle = None
        runner = asyncio.create_task(thread_runner.run_invocation(
            org_state=org, invocation_token=token, settings=daemon.settings, host_supervisor=host))
        try:
            event = await receive(fd, runner)
            pids.append(event["pid"])
            handle, group, generation = live_scope(host, event["pid"])
            assert generation not in generations
            generations.add(generation)
            assert entries()[0] == pids and event["token"] == token and event["parent"] == parent
            assert event["path"] == str(BINARY) and event["digest"] == digest
            assert event["cwd"] == str(workspace) and event["custody"] and event["slug"] == "alpha"
            inv = db.get_invocation_any_status(token)
            assert inv.agent_name == LEAD and inv.started_at and inv.session_id == event["runtime"]
            assert inv.executor == "codex" and inv.model == "gpt-5"
            with db._lock:
                threads = db._team_move_coordinator.threads
                owner = threads.live[inv.id]
                assert owner.owner_live and owner.claimed and owner.inv.invocation_token == token
                assert threads.controls == {inv.id: owner.abort_control} and len(threads.live) == 1
            delivery = db.get_reply_delivery_state(parent, LEAD)
            assert delivery.running_invocation_token == token and delivery.running_through_seq == seq
            assert (workspace / "CLAUDE.md").readlink() == Path("AGENTS.md")
            for folder in (".agents", ".claude"):
                assert (workspace / folder / "skills/thread/SKILL.md").is_file()
            assert event["exec"] and event["size"] > 0
            require(event["resume"] == event["matches"] == (seq != 1), "resume_identity")
            if seq != 1:
                assert db.get_thread_session(parent, LEAD)[0] == event["sid"]
            sandbox = ["--sandbox", "workspace-write"] if seq == 1 else ["-c", 'sandbox_mode="workspace-write"']
            assert event["tail"] == ["-m", "gpt-5", "-c", 'model_reasoning_effort="medium"', *sandbox,
                                     "-c", "sandbox_workspace_write.network_access=true",
                                     "--skip-git-repo-check", "--json", "-"]
            if seq == 1:
                assert event["first"]
            assert event["late"] == (seq == 19) and event["final"] == (seq == 20)
            action, status = ("reply", "consumed") if seq == 1 else ("decline", "declined")
            response = await post(client, f"/{parent}/{action}", thread_id=event["parent"], speaker=LEAD,
                                  invocation_token=event["token"], in_response_to_seq=seq,
                                  **({"body_markdown": "internal"} if seq == 1 else {}))
            if seq != 1:
                assert response["status"] == "declined"
            assert db.get_invocation_any_status(token).status == status and handle.process.poll() is None
            (LEDGER / f"consumed-{handle.root_pid}").touch(exist_ok=False)
        finally:
            try:
                await asyncio.wait_for(runner, 45)
            except BaseException:
                org.thread_queue.release_once(job)
                raise
            else:
                org.thread_queue.acknowledge_once(job)
            finally:
                if handle is not None:
                    assert handle.process.returncode is not None and not group.exists()
                    units = command(["systemctl", "--user", "list-units", "--all", "--plain",
                                     "--no-legend", handle.token], 3)
                    assert units.returncode == 0 and not units.stdout.strip()
        assert handle.process.returncode == 0
        turns.append(dict(seq=seq, resume=event["resume"], bytes=event["size"], late=event["late"], callback=status))
        drained(seq)

    try:
        await turn(1)
        expected = await through_eighteen(org, client, parent, 12)
        assert len(expected) == 17 and expected[0] == (1, "founder", "oldest")
        old = SubthreadHistory(org, lambda: rights(parent))
        assert old.cutoff == 18 and read_all(old) == expected
        assert entries()[0] == pids
        await post(client, f"/{parent}/send", body_markdown=LATE)
        await turn(19)
        before = state(org), entries(), db.get_thread_session(parent, LEAD)
        frozen = read_all(Pager(old))
        assert frozen == expected
        fresh_count = verify_private_reads(org, parent, expected, old, before[2][0])
        assert before == (state(org), entries(), db.get_thread_session(parent, LEAD))
        drained(19)
        await post(client, f"/{parent}/send", body_markdown="parent-final-20")
        await turn(20)
    finally:
        try:
            await daemon._drain_thread_releases()
        finally:
            count = settled(daemon, tokens)
            assert entries()[0] == pids and len(pids) == count
    drained(20)
    return dict(turns=turns, generations=len(generations), entries=len(pids), versions=entries()[1],
                frozen=len(frozen), fresh=fresh_count, settled=count)


async def schedule(digest: str) -> dict:
    daemon = DaemonState.from_runtime(fixture(digest), Settings())
    try:
        assert set(daemon.orgs) == {"alpha", "beta"}
        host = daemon.host_supervisor
        require(type(host._backend) is LinuxSystemdBackend and host.probe().healthy, "native_backend_required")
        # No lifespan here. Advance real cleanup discovery before the first
        # claim so admission sees a verified empty private inventory.
        for _ in range(4):
            await asyncio.to_thread(daemon.host_cleanup_recovery.turn)
            if not host.team_move_census("alpha", (LEAD,)):
                break
        require(not host.team_move_census("alpha", (LEAD,)), "admission_blocked")
        daemon.orgs["alpha"].workflow_authority.verify_admission_ready()
        os.mkfifo(LEDGER / "request", 0o600)
        fd = os.open(LEDGER / "request", os.O_RDWR | os.O_NONBLOCK)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(daemon)),
                                         base_url="http://synthetic.test", headers=HEADERS) as client:
                facts = await ordinary(daemon, client, fd, digest)
                snapshot = entries()
        finally:
            os.close(fd)
    finally:
        await daemon.close_all()
    assert entries() == snapshot and not daemon.host_supervisor.active_count()
    return facts


def exercise(digest: str) -> dict:
    require(__debug__ and Path("/proc/1/comm").read_text().strip() == "bwrap"
            and Path(__file__).resolve().parent == BINARY.parent and Path.home() == Path("/tmp/home")
            and os.environ.get("HAPPYRANCH_DAEMON_HOME") == "/tmp/daemon", "private_only")
    LEDGER.mkdir(mode=0o700)
    with guardian_test_scope(), patch.object(OSKeyring, "read", return_value=b"s" * 32):
        return asyncio.run(schedule(digest))
