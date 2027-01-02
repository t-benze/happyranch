"""Standalone no-provider regressions for #395 and #219; see docs/operations/local-ci.md."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
from types import SimpleNamespace
import uuid
from typing import Any, NoReturn
from unittest.mock import patch

import pytest

from runtime.config import Settings
from runtime.daemon import thread_runner as runner
from runtime.daemon.org_state import OrgState
from runtime.models import ThreadInvocationPurpose, ThreadInvocationStatus, ThreadMessageKind, TokenUsage, ThreadReplySettlement
from runtime.infrastructure.database import Database
from runtime.infrastructure.db import sessions
from runtime.orchestrator import executor_registry, executors, runtime_executor_store, throttle
from runtime.orchestrator.host_supervisor import CancellationToken, build_default_host_supervisor
from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.platform.macos_process_group import MacOSProcessGroupBackend
from runtime.platform.passthrough_backend import PassthroughBackend
from runtime.skills import usage
from scripts.test_agent_retirement import fixture
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.usage_normalization import normalize_usage
from runtime.orchestrator.usage_read_model import read_efficiency, read_workload
from runtime.orchestrator.team_move import DeferredTeamMove
from runtime.orchestrator.thread_move import ThreadPreparation, current_thread_preparation
from scripts.test_thread_prompt_size import BOUND, drive, org as org, seed


class CallbackExecutor:
    """Replace provider execution only; callbacks and session/delivery writes are real."""

    def __init__(self, org: OrgState, token: str, outcomes: list[str]) -> None:
        self.org, self.token, self.outcomes = org, token, outcomes
        self.calls: list[dict[str, Any]] = []
        self.sessions: list[tuple[str | None, int]] = []
        self.acknowledged: list[int] = []

    def run(self, **kwargs: Any) -> ExecutorResult:
        self.calls.append(kwargs)
        self.sessions.append(self.org.db.get_thread_session("THR-size", "worker"))
        self.acknowledged.append(
            self.org.db.get_reply_delivery_state("THR-size", "worker").acknowledged_through_seq)
        owner = current_thread_preparation()
        assert owner is not None
        owner.retry_schedule("provider", ())
        owner.before_selflaunch()
        kwargs["on_started"](424242)  # synthetic start observation; no process
        outcome = self.outcomes[len(self.calls) - 1]
        if outcome == "reply":
            self.org.db.reply_conversational(
                thread_id="THR-size", speaker="worker", body_markdown="Synthetic answer",
                attachments=None, token=self.token, token_purpose=ThreadInvocationPurpose.REPLY)
        elif outcome == "decline":
            self.org.db.settle_conversational_reply(token=self.token, outcome="decline")
        else:
            assert outcome == "pending"
        return ExecutorResult(success=True, duration_seconds=0, session_id="synthetic-runtime",
            returncode=0, agent_session_id=f"provider-{len(self.calls)}", provider_launched=True)


@pytest.mark.parametrize("resume", [False, True], ids=["fresh", "stored"])
async def test_pending_first_pass_preserves_session_and_watermarks(org: OrgState, resume: bool) -> None:
    token = seed(org, history=["DELIVERED"], required=["CLAIM-A", "CLAIM-B"], resume=resume)
    executor = CallbackExecutor(org, token, ["pending", "decline"])
    await drive(org, token, executor)
    assert len(executor.calls) == 2
    expected = ("synthetic-sid", 1) if resume else (None, 0)
    assert executor.sessions == [expected, expected]
    assert executor.acknowledged == [1, 1]


async def test_nudge_is_fresh_full_context_and_bounded(org: OrgState) -> None:
    token = seed(org, history=["OLD-HUGE" + "x" * BOUND, "RECENT-HISTORY"],
                 required=["CLAIM-A", "CLAIM-B"], resume=True)
    executor = CallbackExecutor(org, token, ["pending", "decline"])
    await drive(org, token, executor)
    assert len(executor.calls) == 2
    assert executor.calls[0]["resume_session_id"] == "synthetic-sid"
    nudge = executor.calls[1]
    assert not nudge.get("resume_session_id")
    prompt = nudge["prompt"]
    assert len((executors._SESSION_LIFETIME_PREAMBLE + prompt).encode("utf-8")) <= BOUND
    for text in ("Synthetic bounded thread", "RECENT-HISTORY", "CLAIM-A", "CLAIM-B", token,
                 "messages 3 through 4", "you ended without posting", "Earlier optional thread history omitted"):
        assert text in prompt
    assert "OLD-HUGE" not in prompt


async def test_oversize_nudge_preserves_session_and_delivery(
    org: OrgState, monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = seed(org, history=["DELIVERED"], required=["CLAIM-A"], resume=True)
    original = runner.build_thread_prompt

    def oversize_full(**kwargs: Any) -> str:
        return original(**kwargs) + "mandatory instructions" * BOUND

    monkeypatch.setattr(runner, "build_thread_prompt", oversize_full)
    executor = CallbackExecutor(org, token, ["pending", "decline"])
    await drive(org, token, executor)
    assert len(executor.calls) == 1
    assert org.db.get_thread_session("THR-size", "worker") == ("synthetic-sid", 1)
    inv = org.db.get_invocation_any_status(token)
    assert inv.status == ThreadInvocationStatus.FAILED
    assert inv.decline_reason.startswith("prompt_too_large:")
    delivery = org.db.get_reply_delivery_state("THR-size", "worker")
    assert (delivery.acknowledged_through_seq, delivery.required_through_seq) == (1, 2)
    assert org.db.get_thread_reply_breaker("THR-size", "worker", "claude:default:3:900") is None
    assert len(org.db.list_thread_invocations("THR-size")) == 1


@pytest.mark.parametrize("resume", [False, True], ids=["fresh", "stored"])
async def test_no_callback_after_reprompt_clears_session_without_advancing(org: OrgState, resume: bool) -> None:
    token = seed(org, history=["DELIVERED"], required=["CLAIM-A", "CLAIM-B"], resume=resume)
    executor = CallbackExecutor(org, token, ["pending", "pending"])
    await drive(org, token, executor)
    assert len(executor.calls) == 2
    assert org.db.get_thread_session("THR-size", "worker") == (None, 1 if resume else 0)
    inv = org.db.get_invocation_any_status(token)
    assert inv.status == ThreadInvocationStatus.FAILED
    assert inv.decline_reason.startswith("no_callback_after_reprompt: rc=0")
    delivery = org.db.get_reply_delivery_state("THR-size", "worker")
    assert (delivery.acknowledged_through_seq, delivery.required_through_seq) == (1, 3)
    assert delivery.running_invocation_token is None and delivery.queued_invocation_token is None
    breaker = org.db.get_thread_reply_breaker("THR-size", "worker", "claude:default:3:900")
    assert breaker is not None and breaker.consecutive_failures == 1
    assert breaker.last_failure_category == "post_launch_contract"
    assert len(org.db.list_thread_invocations("THR-size")) == 1


@pytest.mark.parametrize("callback", ["reply", "decline"])
@pytest.mark.parametrize("nudge", [False, True], ids=["initial", "nudge"])
async def test_successful_callback_saves_session_and_advances(
    org: OrgState, callback: str, nudge: bool,
) -> None:
    token = seed(org, history=["DELIVERED"], required=["CLAIM-A", "CLAIM-B"], resume=True)
    executor = CallbackExecutor(org, token, ["pending", callback] if nudge else [callback])
    await drive(org, token, executor)
    assert len(executor.calls) == (2 if nudge else 1)
    assert org.db.get_thread_session("THR-size", "worker") == (f"provider-{len(executor.calls)}", 3)
    expected = ThreadInvocationStatus.CONSUMED if callback == "reply" else ThreadInvocationStatus.DECLINED
    assert org.db.get_invocation_any_status(token).status == expected
    assert org.db.get_reply_delivery_state("THR-size", "worker").acknowledged_through_seq == 3
    assert org.db.get_thread_reply_breaker("THR-size", "worker", "claude:default:3:900") is None


async def test_reentered_nudge_clears_session_without_another_retry(org: OrgState) -> None:
    token = seed(org, history=["DELIVERED"], required=["CLAIM-A"], resume=True)
    executor = CallbackExecutor(org, token, ["pending"])

    async def defer_after_phase(**kwargs: Any) -> None:
        # Seed a durable nudge phase through its real writer before any launch.
        # Direct fake launches retain unknown containment, so they cannot be
        # used to claim native cleanup/recovery proof or admit a second owner.
        kwargs["move_owner"].start_phase("nudge")
        raise DeferredTeamMove("synthetic-defer-after-phase")

    with patch.object(runner, "_run_invocation_owned", defer_after_phase), pytest.raises(DeferredTeamMove):
        await drive(org, token, executor)
    assert not executor.calls
    await drive(org, token, executor)
    assert len(executor.calls) == 1
    assert not executor.calls[0].get("resume_session_id")
    assert "CLAIM-A" in executor.calls[0]["prompt"]
    assert org.db.get_thread_session("THR-size", "worker") == (None, 1)
    inv = org.db.get_invocation_any_status(token)
    assert inv.status == ThreadInvocationStatus.FAILED
    assert inv.decline_reason.startswith("no_callback_after_reprompt:")
    assert org.db.get_reply_delivery_state("THR-size", "worker").acknowledged_through_seq == 1
    assert org.db.get_thread_reply_breaker(
        "THR-size", "worker", "claude:default:3:900").consecutive_failures == 1


def test_pi_raw_usage_preserves_stdout_tail() -> None:
    usage_line = json.dumps({"type": "diagnostic", "usage": {"input": 123, "output": 45}})
    stdout = "prefix-only" * 300 + "\n" + usage_line + "\n"
    usage = executors._parse_pi_usage(stdout)
    assert usage is not None and usage.input_tokens is None
    assert usage.usage_raw_json == stdout[-2000:]
    assert usage_line in usage.usage_raw_json and not usage.usage_raw_json.startswith("prefix-only")


def test_pi_terminal_usage_beyond_stdout_prefix() -> None:
    stdout = "x" * 3000 + "\n" + json.dumps({"type": "turn_end", "model": "synthetic-pi",
        "message": {"usage": {"input": 123, "output": 45, "cacheRead": 7, "cacheWrite": 2}}})
    usage = executors._parse_pi_usage(stdout)
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens,
            usage.cache_creation_tokens, usage.model) == (123, 45, 7, 2, "synthetic-pi")


_PIPE_CHILD = [
    sys.executable, "-I", "-S", "-c",
    "import os, sys\n"
    "assert b'SYNTH_NAME' in sys.stdin.buffer.read()\n"
    "sys.stdout.buffer.write(bytes.fromhex(os.environ['OUTPUT']))\n"
    "sys.stderr.buffer.write(b'Warning: deprecated configuration\\r\\n')\n"
    "sys.exit(1)",
]


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[None]:
    """Fence existing cases too, before the shared fixture constructs DaemonState."""
    home = tmp_path / "private"
    home.mkdir()
    provider = home / "provider"
    provider.mkdir()
    env = dict(HOME=str(home), CODEX_HOME=str(provider), CLAUDE_CONFIG_DIR=str(home / "claude"),
               HAPPYRANCH_DAEMON_HOME=str(home / "daemon"), PATH="/usr/bin:/bin", TMPDIR=str(tmp_path))
    forbidden, loads = [], []
    original_path = runtime_executor_store._store_path
    guardian = subprocess.Popen

    def deny(kind: str) -> NoReturn:
        forbidden.append(kind)
        raise AssertionError(kind)

    def private_path() -> Path:
        path = original_path()
        if not path.resolve().is_relative_to(tmp_path) or path.exists():
            deny("unexpected profile store")
        loads.append(path)
        return path

    def guardian_only(argv: Any, *args: Any, **kwargs: Any) -> subprocess.Popen:
        if argv == _PIPE_CHILD and request.node.originalname == "test_codex_failure_pipe":
            return guardian(argv, *args, **kwargs)
        if (list(argv[:2]) != ["/bin/sh", "-c"] or len(argv) != 3
                or not argv[2].startswith("printf 'org-access-ready\\n'; ")
                or not kwargs.get("start_new_session")):
            deny("unexpected process")
        return guardian(argv, *args, **kwargs)

    guardian_only._test_guardian_launcher = True
    assert getattr(guardian, "_test_guardian_launcher", False)
    with patch.dict(os.environ, env, clear=True):
        monkeypatch.setattr(subprocess, "Popen", guardian_only)
        for backend in (LinuxSystemdBackend, MacOSProcessGroupBackend):
            monkeypatch.setattr(backend, "probe", lambda *a, **kw: deny("native probe"))
        for method in ("connect", "connect_ex", "bind", "listen"):
            monkeypatch.setattr(socket.socket, method, lambda *a, **kw: deny("network"))
        monkeypatch.setattr("runtime.platform.backend_factory.select_session_backend", PassthroughBackend)
        monkeypatch.setattr(runtime_executor_store, "_store_path", private_path)
        registry = executor_registry.ExecutorRegistry()
        monkeypatch.setattr(executor_registry, "_registry", registry)
        monkeypatch.setattr(OSKeyring, "read", lambda *a, **kw: b"x" * 32)
        assert runtime_executor_store.load_runtime_profiles() == {}
        try:
            yield
        finally:
            if {"org", "conversation"}.intersection(request.fixturenames):
                assert len(loads) >= 2
            else:
                assert len(loads) == 1
            assert registry.list_profile_names() == ["claude", "codex", "opencode", "pi"]
            assert not forbidden


THREAD, WORKER, PROVIDER = "THR-size", "worker", "synthetic-sid"
Vector = tuple[int | None, ...]
Conversation = tuple[OrgState, Any]
FIELDS = ("input_tokens", "cache_read_tokens", "cache_creation_tokens", "output_tokens", "reasoning_tokens")
UNKNOWN = (None,) * 5
HISTORY = (335, 185, 0, 61, 11)
LOCAL = (35, 85, 0, 16, 3)


def stream(counts: Vector = HISTORY, provider: str = PROVIDER, model: str | None = "reported") -> str:
    net, read, write, output, reasoning = counts
    terminal = dict(type="turn.completed", model=model, usage=dict(
        input_tokens=net + read, cached_input_tokens=read, cache_write_input_tokens=write,
        output_tokens=output, reasoning_output_tokens=reasoning))
    terminal["private-value"] = ["private-value", 77]
    return json.dumps(dict(type="thread.started", thread_id=provider)) + "\n" + json.dumps(terminal)


def read_rows(db: Database, query: str, *args: Any) -> list[dict]:
    with closing(sqlite3.connect(db.db_path, timeout=2)) as conn:
        conn.row_factory = sqlite3.Row
        with closing(conn.execute(query, args)) as cursor:
            return [dict(row) for row in cursor]


def usage_rows(db: Database) -> list[dict]:
    return read_rows(db, "SELECT * FROM session_token_usage ORDER BY id")


def settle(db: Database, token: str, outcome: str, body: str = "answer") -> ThreadReplySettlement:
    args = dict(thread_id=THREAD, speaker=WORKER, token=token, resolve=False)
    if outcome == "reply":
        seq, settlement, arrivals = db.reply_conversational(
            **args, body_markdown=body, attachments=None, token_purpose=ThreadInvocationPurpose.REPLY)
        assert seq == db.get_thread_max_message_seq(THREAD)
    else:
        assert outcome == "decline"
        settlement, arrivals = db.settle_conversational_reply_with_exchange(
            **args, outcome=outcome, decline_reason="already answered")
    assert settlement and (settlement.thread_id, settlement.agent_name, settlement.outcome) == (
        THREAD, WORKER, outcome)
    assert not arrivals and not settlement.exchange_held and not settlement.retry_required
    return settlement


@pytest.fixture
async def conversation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Conversation]:
    async with fixture(tmp_path / "org") as (state, client):
        path = state.root / "org/agents/worker.md"
        path.write_text(path.read_text().replace("executor: claude", "executor: codex"))
        workspace = state.root / "workspaces" / WORKER
        write_canonical_instruction_pair(workspace, "Synthetic initialized prompt.\n")
        store_for(state.root).mutate("create", "SYNTH_NAME", "private-value", str(uuid.uuid4()))
        monkeypatch.setattr(runner, "materialize_workspace_skills", lambda *a, **k: [])
        monkeypatch.setattr(runner, "validate_workspace_skills_integrity", lambda *a, **k: None)
        monkeypatch.setattr(runner, "refresh_workspace_repos", lambda *a, **k: {})
        monkeypatch.setattr(runner, "resolve_managed_skills_index", lambda **k: "")
        monkeypatch.setattr(runner, "render_current_time_line", lambda *a: "2026-11-14T00:00Z")
        monkeypatch.setattr(executors, "_resolve_binary", lambda name: str(tmp_path / name))
        yield state, client


async def invoke(
    state: OrgState, token: str, mode: str, responses: list[tuple], *,
    defer: str | None = None, fault: str | None = None,
    after_write: Callable | None = None, interrupt: str | None = None,
    before_counts: Callable[[list, list[TokenUsage]], Awaitable[None]] | None = None,
) -> tuple[list, list, list[TokenUsage], list]:
    """Only the process and containment are synthetic. Retain each real writer call."""
    db = state.db
    launches, observations, writes, masks, observers, errors, receipts = [], [], [], [], [], [], []
    insert, mask, observe, start = (db.insert_session_token_usage, sessions.mask_usage,
                                    usage.observe_skill_use, threading.Thread.start)

    committed, handles, producers = [], [], []

    def process(
        argv: Any, *, cwd: str | Path, env: Any, stdin: Any, stdout: Any, stderr: Any, **kwargs: Any,
    ) -> SimpleNamespace:
        owner = current_thread_preparation()
        index = len(launches)
        if index >= len(responses):
            errors.append(AssertionError("unexpected launch"))
            raise errors[-1]
        output, error, rc, callback = responses[index]
        attempt = owner.state.attempts[-1]
        launch = SimpleNamespace(argv=list(argv), cwd=Path(cwd), env=env, attempt=attempt,
                                 pipes=(stdin, stdout, stderr), owner=owner)
        launches.append(launch)

        def communicate(*, input: str | bytes | None = None, timeout: float | None) -> tuple:
            if input is None:
                launch.drain_timeout = timeout
                return "", ""
            launch.input = input.decode() if isinstance(input, bytes) else input
            launch.home = os.environ["CODEX_HOME"]
            try:
                assert timeout > 0 and owner.attempt_open and owner.state.attempts[-1].launched
                assert admissions == ["codex"] * len(launches)
                assert not provider._spacing_lock_for("codex").locked()
                if supervisor:
                    assert supervisor.active_count() == 1
                inv = db.get_invocation_any_status(token)
                assert inv.id == owner.state.invocation_id and inv.session_id == owner.session_id
                assert inv.executor == "codex" and inv.started_at and inv.status == "pending"
                if isinstance(output, bytes):
                    with subprocess.Popen(_PIPE_CHILD, cwd=cwd, env={"OUTPUT": output.hex()},
                                          stdin=stdin, stdout=stdout, stderr=stderr, text=kwargs["text"]) as child:
                        streams = child.communicate(input=input, timeout=10)
                        assert child.returncode == rc
                        return streams
                if callback:
                    callback(owner)
                if index == len(responses) - 1:
                    if interrupt == "shutdown":
                        supervisor.shutdown()
                    elif interrupt == "cancelled":
                        owner.abort_control.token.cancel()
                    elif interrupt == "signal":
                        owner.abort_control.signal()
            except BaseException as exc:
                errors.append(exc)
                raise
            if isinstance(output, Exception):
                raise output
            if not kwargs["text"]:
                return output.encode(), error.encode()
            return output, error

        def kill() -> None:
            launch.killed = True

        return SimpleNamespace(pid=40500 + index, returncode=rc, communicate=communicate, kill=kill,
                               text_mode=kwargs["text"])

    class Passthrough(PassthroughBackend):
        def launch(self, pending: Any, spec: Any) -> Any:
            handle = super().launch(pending, spec)
            handles.append(handle)
            assert handle.process is None
            return handle

    class Backend(Passthrough):
        def probe(self) -> Any:
            return replace(super().probe(), backend="synthetic")

        def launch(self, pending: Any, spec: Any) -> Any:
            if interrupt == "spawn":
                from runtime.platform.session_backend import BackendLaunchError
                raise BackendLaunchError("synthetic")
            handle = super().launch(pending, spec)
            if interrupt == "bind":
                supervisor.shutdown()
                return handle
            proc = process(spec.argv, cwd=spec.cwd, env=spec.env, stdin=spec.stdin,
                           stdout=spec.stdout, stderr=spec.stderr, text=spec.text)
            return replace(handle, root_pid=proc.pid, process=proc)

        def finish(self, *args: Any, **kwargs: Any) -> Any:
            receipt = replace(super().finish(*args, **kwargs), backend="synthetic")
            receipts.append(receipt)
            return receipt

    def observed(db: Database, result: ExecutorResult, **kwargs: Any) -> None:
        producers.append(launches[-1])
        observations.append((result, result.token_usage.model_copy() if result.token_usage else None))
        observe(db, result, **kwargs)
        if result.skill_use_capture and "item-read" in result.skill_use_capture.stdout:
            # This observer is best effort and takes a zero-wait write lock.
            # Give it an uncontended turn before the session insert.
            for observer in observers:
                observer.join(5)
                assert not observer.is_alive()

    def inserted(**kwargs: Any) -> None:
        # Snapshot the attempt before forwarding the original to the real writer.
        writes.append((len(observations), dict(kwargs, token_usage=kwargs["token_usage"].model_copy())))
        if fault == "before" and len(writes) == 1:
            raise RuntimeError("synthetic pre-insert failure")
        insert(**kwargs)
        committed.append(usage_rows(db))
        if fault == "after" and len(writes) == 1:
            raise RuntimeError("synthetic post-commit failure")
        if after_write:
            try:
                after_write(launches[-1].owner)
            except BaseException as exc:
                errors.append(exc)
                raise

    def masked(*args: Any) -> str:
        masks.append(mask(*args))
        return masks[-1]

    def started(thread: threading.Thread) -> None:
        if thread.name == "skill-use-observer" or thread.name.startswith("thread-abort-"):
            observers.append(thread)
        return start(thread)

    provider = throttle.ProviderThrottle(ceiling_default=2, backoff_seconds=(0,))
    admissions = []
    gate = provider._spacing_gate

    def observe_spacing(key: str) -> None:
        gate(key)
        admissions.append(key)

    supervisor = None if mode == "direct" else build_default_host_supervisor(
        backend=Backend() if mode == "contained" else Passthrough(),
        max_retry_attempts=1, backoff_seconds=(0,))
    if interrupt == "drain":
        supervisor._admission.shutdown()

    wait = CancellationToken.wait
    backoffs = []

    def observe_wait(control: CancellationToken, timeout: float | None = None) -> bool:
        owner = current_thread_preparation()
        if owner and control is owner.abort_control.token and owner.state.ordinal == 1:
            backoffs.append((provider._spacing_lock_for("codex").locked(),
                             supervisor.active_count() if supervisor else 0,
                             supervisor._admission.released_total() if supervisor else 0))
        return wait(control, timeout)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CancellationToken, "wait", observe_wait)
        mp.setattr(executors, "detect_platform_isolation", lambda: SimpleNamespace(launch_executor=process))
        mp.setattr(throttle, "get_throttle", lambda: provider)
        mp.setattr(provider, "_spacing_gate", observe_spacing)
        mp.setattr(threading.Thread, "start", started)
        mp.setattr(usage, "observe_skill_use", observed)
        mp.setattr(db, "insert_session_token_usage", inserted)
        mp.setattr(sessions, "mask_usage", masked)
        try:
            try:
                await runner.run_invocation(org_state=state, invocation_token=token,
                                            settings=Settings(), host_supervisor=supervisor)
            except DeferredTeamMove as exc:
                assert exc.code == defer
            else:
                assert defer is None
        finally:
            if supervisor:
                supervisor.shutdown()
                assert supervisor.active_count() == 0
                assert supervisor._admission.admitted_total() == supervisor._admission.released_total()
            for thread in observers:
                thread.join(5)
                assert not thread.is_alive()
            if errors:
                raise errors[0]
    assert len(launches) == len(responses)
    limited = [i for i, (_, error, rc, _) in enumerate(responses, 1) if rc and "HTTP 429" in error]
    # Only the first failed 429 can spend the single retry.
    assert backoffs == ([(False, 0, limited[0] if supervisor else 0)] if limited else [])
    if launches:
        assert launches[-1].owner.state.attempts[-1].settled
        assert len({item.owner.state.preparation_id for item in launches}) == 1
    assert len({id(handle) for handle in handles}) == (
        0 if mode == "direct" else len(launches) + int(interrupt in ("bind", "self-refusal")))
    if committed:
        assert all(snapshot == committed[0] for snapshot in committed) and usage_rows(db) == committed[0]
    assert len(receipts) == (len(responses) + int(interrupt == "bind") if mode == "contained" else 0)
    if interrupt in ("shutdown", "cancelled") and receipts:
        assert receipts[-1].terminal_reason == interrupt
    assert len({item.attempt.attempt_id for item in launches}) == len(launches)
    assert all(r.quiescent and not r.survivors and r.cleanup_status.value != "incomplete" for r in receipts)
    for item in launches:
        assert item.attempt.boundary == ("provider" if mode == "direct" else "host")
        assert item.pipes == (subprocess.PIPE,) * 3
        assert item.argv[-5:] == ["-c", "sandbox_workspace_write.network_access=true",
                                  "--skip-git-repo-check", "--json", "-"]
        if item.argv[2] == "resume":
            assert item.argv[3] == PROVIDER and item.argv[-7:-5] == ["-c", 'sandbox_mode="workspace-write"']
        else:
            assert item.argv[-7:-5] == ["--sandbox", "workspace-write"]
        assert item.cwd == state.root / "workspaces" / WORKER
        assert item.env["HAPPYRANCH_RUNTIME_SESSION_ID"] == item.owner.session_id
        assert item.env["HAPPYRANCH_ORG_SLUG"] == state.slug
        assert item.env["CODEX_HOME"] == item.home
        assert "SYNTH_NAME" in item.input and token in item.input and item.argv[-2:] == ["--json", "-"]
        owner = item.owner
        assert not owner.owner_live and owner.state.producer_settled
        assert not owner.attempt_open and all(a.settled for a in owner.state.attempts)
        assert owner.abort_control.failure is None
        assert not owner.abort_control.dispatch_future or owner.abort_control.dispatch_future.done()
        assert item.attempt.executor == "codex" and owner.state.thread_id == THREAD
        assert owner.state.agent_id == WORKER and owner.state.org_slug == state.slug
        assert len(item.input.encode()) <= 524288
    assert all(result.token_usage == original for result, original in observations)
    assert [i for i, _ in writes] == [i for i, (_, u) in enumerate(observations, 1) if u]
    vectors = []
    for i, call in writes:
        result, original = observations[i - 1]
        launch = producers[i - 1]
        assert launch.owner.session_id == result.session_id
        resumed = launch.argv[1:3] == ["exec", "resume"]
        if resumed:
            assert launch.argv[3] == PROVIDER
        else:
            assert launch.argv[1:3] == ["exec", "--sandbox"]
        suppress = resumed and call["invocation_purpose"] == "reply"
        vectors.append((counts(call["token_usage"]), UNKNOWN if suppress else counts(original)))
    if not responses:
        assert not writes and not observations
    forwarded = writes[1:] if fault == "before" else writes
    for (i, call), masked_raw in zip(forwarded, masks, strict=True):
        result, original = observations[i - 1]
        assert (call["session_id"], call["scope_type"], call["scope_id"], call["thread_id"],
                call["invocation_purpose"], call["agent"], call["task_id"], call["executor"]) == (
                    result.session_id, "thread", THREAD, THREAD, db.get_invocation_any_status(token).purpose.value, WORKER, None, "codex")
        assert call["token_usage"].model == original.model
        assert call["token_usage"].usage_raw_json == original.usage_raw_json
        assert "private-value" not in masked_raw
    attempted = [call["token_usage"] for _, call in writes]
    if before_counts is not None:
        await before_counts(launches, attempted)
    for actual, expected in vectors:
        assert actual == expected
    return launches, observations, attempted, masks


@pytest.mark.parametrize("mode", ["direct", "contained", "passthrough"])
@pytest.mark.parametrize("outcome", ["reply", "decline"])
async def test_resumed_usage(conversation: Conversation, mode: str, outcome: str) -> None:
    state, _ = conversation
    db = state.db
    token = seed(state, history=["OLD"], required=["first", "second"], resume=True)

    def callback(owner: ThreadPreparation) -> None:
        assert owner.claimed and not usage_rows(db)
        moves = owner.admission
        check, closure = moves.callback_uncommitted, db._evaluate_exchange_closure
        statements = []

        def trace(sql: str) -> None:
            if sql in ("BEGIN IMMEDIATE", "COMMIT", "ROLLBACK"):
                statements.append(sql)

        with db.observe_trace(trace) as observed, patch.object(
            moves, "callback_uncommitted", wraps=check
        ) as admitted, patch.object(moves, "settlement_uncommitted", wraps=moves.settlement_uncommitted
        ) as accepted, patch.object(db, "_evaluate_exchange_closure", wraps=closure) as closed:
            settled = settle(db, token, outcome)
        assert not observed.failed and statements == ["BEGIN IMMEDIATE", "COMMIT"]
        assert admitted.call_count == accepted.call_count == closed.call_count == 1
        assert_terminal(db, token, outcome, 4, 3)
        assert settled.acknowledged_through_seq == settled.required_through_seq == 3
        assert not settled.follow_on_token and not usage_rows(db)

    launches, observations, writes, masks = await invoke(state, token, mode, [(stream(), "", 0, callback)])
    launch, = launches
    assert launch.argv[1:4] == ["exec", "resume", PROVIDER]
    assert launch.attempt.phase == "initial" and launch.attempt.ordinal == 0
    assert "messages 2 through 3" in launch.input
    inv = db.get_invocation_any_status(token)
    assert inv.session_id not in (PROVIDER, token, None)
    assert inv.status == ("consumed" if outcome == "reply" else "declined")
    assert inv.reply_message_seq == (4 if outcome == "reply" else None)
    assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 3)
    (result, original), = observations
    assert result.agent_session_id == PROVIDER and result.session_id == inv.session_id
    assert tuple(getattr(original, k) for k in FIELDS) == HISTORY
    row, = usage_rows(db)
    assert row["session_id"] == inv.session_id and row["model"] == "reported"
    assert row["usage_raw_json"] == masks[0]
    assert json.loads(masks[0])["usage"] == json.loads(stream().splitlines()[-1])["usage"]
    assert json.loads(masks[0])["[REDACTED_ORG_SECRET]"] == ["[REDACTED_ORG_SECRET]", 77]
    assert datetime.fromisoformat(row["created_at"]).tzinfo == timezone.utc
    assert tuple(row[k] for k in FIELDS) == UNKNOWN
    assert tuple(getattr(writes[0], k) for k in FIELDS) == UNKNOWN
    assert actions(db).count("agent_session_reused") == 1
    check_readers(db, [outcome], [UNKNOWN])


EVICT = f"Error: thread/resume: thread/resume failed: no rollout found for thread id {PROVIDER} (code -32600)"
LIMIT = (stream(), "HTTP 429 rate limit", 1, None)


def pending(state: OrgState, resume: bool = True) -> str:
    return seed(state, history=["OLD"], required=["first", "second"], resume=resume)


def counts(value: TokenUsage) -> Vector:
    return tuple(getattr(value, k) for k in FIELDS)


@pytest.mark.parametrize("phase,resume,spent,prior", [
    ("initial", True, True, False), ("initial", False, True, False),
    ("fallback", True, False, False), ("fallback", True, True, False),
    ("nudge", True, False, True), ("nudge", True, False, False),
    ("nudge", True, True, True), ("nudge", True, True, False),
])
async def test_deferred_usage(
    conversation: Conversation, phase: str, resume: bool, spent: bool, prior: bool,
) -> None:
    """Bounded observation of the current claim-restore limitation, not a relaunch."""
    state, _ = conversation
    db = state.db
    token = pending(state, resume)
    responses = []
    if phase == "fallback":
        responses.append(("", EVICT, 1, None))
    if phase == "nudge":
        responses.append((stream() if prior else "", "", 0, None))
    if spent:
        responses.append(LIMIT)
    before = ThreadPreparation.before_fifo
    selected = []

    def stale(owner: ThreadPreparation) -> None:
        if (owner.state.phase, owner.state.ordinal) == (phase, int(spent)):
            selected.append(owner)
            owner.selection_stale = True
        before(owner)

    async def check_resubmission(launches: list, writes: list[TokenUsage]) -> None:
        first, = selected
        admission = first.admission
        inv = db.get_invocation_any_status(token)
        saved = first.state.model_copy(deep=True)
        journal = "SELECT id, task_id, agent, payload FROM audit_log WHERE action='thread_move_lifecycle' ORDER BY id"
        history = read_rows(db, journal)
        settled = saved.model_dump(mode="json")
        assert json.loads(history[-1]["payload"]) == settled
        assert first.claimed and first.claim.invocation_token == token
        assert first.session_id == saved.session_id and inv.id == saved.invocation_id
        assert launches[0].argv[2] == ("resume" if resume else "--sandbox")
        assert [item.attempt.phase for item in launches] == ["initial"] + (
            [phase] if spent and phase != "initial" else [])
        rows = usage_rows(db)
        pair = db.get_thread_session(THREAD, WORKER)
        running = db.get_reply_delivery_state(THREAD, WORKER)
        assert pair == ((None, 1) if phase == "fallback" else (PROVIDER, 1) if resume else (None, 0))
        assert (saved.boundary, saved.retry_initialized, saved.schedule) == ("host", spent, (0,) if spent else ())
        assert len(saved.attempts) == len(launches) and all(
            a.launched and a.settled and a.quiescent and a.ordinal == 0 for a in saved.attempts)
        assert saved.deferred and saved.producer_settled and not saved.unknown
        assert inv.id not in admission.live and admission.controls[inv.id] is first.abort_control
        assert admission.runnable_tokens() == (token,)
        assert inv.status == "pending" and inv.started_at and inv.session_id == first.session_id
        assert saved.ordinal == int(spent) and saved.phase == phase
        second = []

        def observe(owner: ThreadPreparation) -> None:
            assert owner.claimed and owner.claim is None and owner.abort_control is first.abort_control
            second.append(owner)
            before(owner)

        with patch.object(ThreadPreparation, "before_fifo", observe), \
                patch.object(db, "update_thread_session", wraps=db.update_thread_session) as save:
            await invoke(state, token, "contained", [], defer="team_move_thread_running_claim_changed")
        save.assert_not_called()
        owner, = second
        assert not owner.owner_live and not owner.attempt_open and owner.abort_control.failure is None
        assert owner.session_id == saved.session_id and owner.state.preparation_id == saved.preparation_id
        after = read_rows(db, journal)
        assert after[:len(history)] == history
        reserve, finish = after[len(history):]
        assert all((r["task_id"], r["agent"]) == (THREAD, WORKER) for r in (reserve, finish))
        assert json.loads(reserve["payload"]) == dict(settled, deferred=False, producer_settled=False)
        assert json.loads(finish["payload"]) == settled
        assert owner is not first and owner.claimed and owner.claim is None
        assert actions(db).count("thread_reply_wake_claimed") == 1
        assert not {"agent_session_reused", "thread_reply_wake_settled"}.intersection(actions(db))
        assert owner.abort_control is first.abort_control and owner.state == saved
        assert inv.id not in admission.live and admission.controls[inv.id] is owner.abort_control
        assert db.get_invocation_any_status(token) == inv and db.get_thread_session(THREAD, WORKER) == pair
        delivery = db.get_reply_delivery_state(THREAD, WORKER)
        claim.assert_called_once()
        assert delivery == running
        assert (delivery.acknowledged_through_seq, delivery.required_through_seq, delivery.running_from_seq,
                delivery.running_through_seq, delivery.running_invocation_token, delivery.queued_invocation_token
                ) == (1, 3, 2, 3, token, None)
        assert usage_rows(db) == rows and len(rows) == len(writes) == int(prior)
        if prior:
            assert launches[0].argv[1:4] == ["exec", "resume", PROVIDER]
            assert rows[0]["session_id"] == saved.session_id
            assert tuple(rows[0][k] for k in FIELDS) == counts(writes[0])

    # Finish the one resubmission on both revisions before reporting the vector mismatch.
    with patch.object(ThreadPreparation, "before_fifo", stale), \
            patch.object(db, "claim_conversational_reply", wraps=db.claim_conversational_reply) as claim:
        _, observations, writes, _ = await invoke(
            state, token, "contained", responses,
            defer="thread_selection_changed", before_counts=check_resubmission)
    if prior:
        assert counts(observations[0][1]) == HISTORY
        assert tuple(usage_rows(db)[0][k] for k in FIELDS) == counts(writes[0]) == UNKNOWN


def actions(db: Database) -> list[str]:
    return [r["action"] for r in read_rows(db, "SELECT action FROM audit_log ORDER BY id")]


def wake_audits(db: Database) -> tuple:
    return tuple(read_rows(db, "SELECT id,task_id,agent,action,payload FROM audit_log WHERE action IN "
                           "('thread_reply_wake_claimed','thread_reply_wake_settled') ORDER BY id"))


def assert_wake(db: Database, token: str, outcome: str, through: int, previous: tuple = ()) -> None:
    audits = wake_audits(db)
    assert audits[:len(previous)] == previous
    claim, settlement = audits[len(previous):]
    assert (claim["action"], settlement["action"]) == ("thread_reply_wake_claimed", "thread_reply_wake_settled")
    assert all((r["task_id"], r["agent"]) == (THREAD, WORKER) for r in (claim, settlement))
    claimed, settled = json.loads(claim["payload"]), json.loads(settlement["payload"])
    assert claimed["agent_name"] == settled["agent_name"] == WORKER
    assert claimed["token_prefix"] == token[:8] and settled["outcome"] == outcome
    assert claimed["from_seq"] == settled["covered_from_seq"] == (2 if through == 3 else 4)
    assert claimed["through_seq"] == settled["covered_through_seq"] == through


def assert_terminal(db: Database, token: str, outcome: str, seq: int, through: int,
                    previous: tuple = ()) -> None:
    row, = read_rows(db, "SELECT * FROM thread_invocations WHERE invocation_token=?", token)
    assert row["consumed_at"] and row["thread_id"] == THREAD and row["agent_name"] == WORKER
    assert row["status"] == ("declined" if outcome == "decline" else "consumed")
    assert row["reply_message_seq"] == (seq if outcome == "reply" else None)
    if outcome == "decline":
        assert row["decline_reason"] == "already answered"
    delivery = db.get_reply_delivery_state(THREAD, WORKER)
    assert delivery.acknowledged_through_seq == delivery.required_through_seq == through
    assert delivery.running_invocation_token is delivery.queued_invocation_token is None
    assert db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900") is None
    assert_wake(db, token, outcome, through, previous)


def check_readers(db: Database, outcomes: list[str], vectors: list[Vector], *, model: str | None = None) -> None:
    now = datetime.now(timezone.utc)
    replies, declines, total = outcomes.count("reply"), outcomes.count("decline"), len(outcomes)
    known = [v[0] is not None and v[3] is not None for v in vectors]
    for _ in range(2):
        work = read_workload(db, now=now, timezone_name="UTC")["agents"]
        current = next(a["current"] for a in work if a["agent"] == WORKER)
        assert (current["thread_wakes"], current["replies"]) == (total, replies)
        assert current["recorded_runtime"]["known"] == current["recorded_runtime"]["total"] == total
        assert current["recorded_runtime"]["seconds"] >= 0
        assert current["reply_outcome_coverage"] == dict(recorded=replies, total_consumed=replies)
        report = read_efficiency(db, now=now, timezone_name="UTC", executor="codex",
                                 model=model, model_unpinned=model is None)
        row = next(r["current"] for r in report["rows"] if r["run_type"] == "thread_reply")
        assert row["runs"] == total
        assert row["usage_coverage"] == dict(known=sum(known), total=total, ratio=sum(known) / total)
        waste = row["decline_waste"]
        assert waste["state"] == ("reported" if declines else "no_declines")
        assert (waste["declined"], waste["total"], waste["rate"]) == (declines, total, declines / total)
        assert waste["usage_known"] == sum(k for k, o in zip(known, outcomes) if o == "decline")
        for key, index in (("fresh_input", 0), ("reread", 1), ("output", 3)):
            values = [v[index] if index else v[0] + v[2] if None not in (v[0], v[2]) else None for v in vectors]
            reported = [v for v in values if v is not None]
            assert len(reported) <= 1  # At most one measured launch in these scenarios.
            partial = sum(v[0] is not None and v[2] is None for v in vectors) if index == 0 else 0
            assert row[key] == dict(value=reported[0] if reported else None, n_reported=len(reported),
                                    partial_count=partial)
            lost = [v for v, o in zip(values, outcomes) if o == "decline" and v is not None]
            assert waste[key] == dict(value=sum(lost) if lost else None, n_reported=len(lost))


ZERO = (0,) * 5
MISSING = json.dumps(dict(type="thread.started", thread_id=PROVIDER))


def arrival(db: Database) -> str:
    db.record_conversational_arrival(thread_id=THREAD, speaker="founder", kind=ThreadMessageKind.MESSAGE,
                                     body_markdown="next", recipients=[WORKER])
    return db.get_reply_delivery_state(THREAD, WORKER).queued_invocation_token


@pytest.mark.parametrize("first,second", [
    ("reply", "reply"), ("decline", "decline"), ("reply", "decline"), ("decline", "reply")])
@pytest.mark.parametrize("fresh,a,b,expected", [
    (False, stream(LOCAL), MISSING, UNKNOWN), (False, MISSING, stream(LOCAL), UNKNOWN),
    (False, stream(ZERO), stream(LOCAL), UNKNOWN), (False, stream(LOCAL), stream(ZERO), UNKNOWN),
    (True, stream(LOCAL), stream(LOCAL), LOCAL), (True, stream(ZERO), stream(ZERO), ZERO),
    (True, stream(LOCAL).replace('"cache_write_input_tokens": 0, ', ''), stream(), (35, 85, None, 16, 3)),
    (True, stream(LOCAL).replace('"output_tokens": 16, ', ''), stream(), (35, 85, 0, None, 3)),
], ids=["omitted", "omitted-first", "zero-first", "zero-last", "fresh", "zero", "partial", "no-output"])
async def test_two_wakes(
    conversation: Conversation, first: str, second: str, fresh: bool, a: str, b: str, expected: Vector,
) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, not fresh)
    tokens, sids = [], []
    through = 3
    previous = ()
    for index, (outcome, output, vector) in enumerate(((first, a, expected), (second, b, UNKNOWN))):
        tokens.append(token)
        body = f"answer {index}"
        launches, _, writes, _ = await invoke(state, token, "contained", [
            (output, "", 0, lambda owner: settle(db, token, outcome, body))])
        assert (launches[0].argv[2] == "--sandbox") == (fresh and not index)
        assert counts(writes[0]) == vector
        assert_terminal(db, token, outcome, through + 1, through, previous)
        previous = wake_audits(db)
        if outcome == "reply":
            msg = db.get_thread_message_by_seq(THREAD, through + 1)
            assert msg.speaker == WORKER and msg.body_markdown == body
        sids.append(db.get_invocation_any_status(token).session_id)
        assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, through)
        rows = usage_rows(db)
        await invoke(state, token, "contained", [])
        assert wake_audits(db) == previous
        assert usage_rows(db) == rows
        if not index:
            token = arrival(db)
            through = 5 if first == "reply" else 4
            assert token and token != tokens[0] and db.get_thread_message_by_seq(THREAD, through).speaker == "founder"
            assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 3
    assert [db.get_invocation_any_status(t).reply_message_seq for t in tokens] == [
        4 if first == "reply" else None, through + 1 if second == "reply" else None]
    assert sids[0] != sids[1] and sids == [r["session_id"] for r in rows]
    assert [tuple(r[k] for k in FIELDS) for r in rows] == [expected, UNKNOWN]
    assert normalize_usage(rows[0]).fresh_input.partial_uncached_subtotal == (35 if expected[0] == 35 and expected[2] is None else None)
    assert actions(db).count("agent_session_reused") == (1 if fresh else 2)
    check_readers(db, [first, second], [expected, UNKNOWN])


MODES = ["direct", "contained", "passthrough"]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("outcome", ["reply", "decline"])
@pytest.mark.parametrize("timing", ["late", "settled-429", "rollback", "post-callback"])
async def test_callback_order(conversation: Conversation, mode: str, outcome: str, timing: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    seen = []

    def callback(owner: ThreadPreparation) -> None:
        seen.append(owner.attempt_open)
        assert owner.attempt_open == (timing != "late")
        if timing == "rollback":
            with patch.object(db, "_evaluate_exchange_closure", side_effect=ValueError("closure")), \
                    pytest.raises(ValueError, match="closure"):
                settle(db, token, outcome)
            assert db.get_pending_invocation(token) and db.get_thread_max_message_seq(THREAD) == 3
            assert "thread_reply_wake_settled" not in actions(db)
        assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 1
        if timing == "late":
            row, = usage_rows(db)
            assert tuple(row[k] for k in FIELDS) == UNKNOWN
        else:
            assert not usage_rows(db)
        settle(db, token, outcome)
        assert_terminal(db, token, outcome, 4, 3)

    limited, late = timing == "settled-429", timing == "late"
    output = stream()
    if timing == "post-callback":
        output += "\n" + stream((428, 185, 0, 72, 11)).splitlines()[-1]
    response = (output, LIMIT[1] if limited else "", int(limited), None if late else callback)
    with patch.object(runner, "_publish_invocation_event", wraps=runner._publish_invocation_event) as events:
        launches, observations, writes, _ = await invoke(
            state, token, mode, [response], after_write=callback if late else None,
            defer="team_move_thread_invocation_changed" if limited else None)
    terminal = [(c.kwargs["seq"], c.kwargs["status"]) for c in events.await_args_list
                if c.kwargs["kind"] == "invocation_settled"]
    trigger = db.get_invocation_any_status(token).triggering_seq
    assert terminal == ([(trigger, "declined")] if outcome == "decline" and not limited else [])
    assert seen == [not late]
    assert_terminal(db, token, outcome, 4, 3)
    assert actions(db).count("agent_session_reused") == int(not limited)
    assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1 if limited else 3)
    check_readers(db, [outcome], [UNKNOWN])
    if limited:
        assert "thread_invocation_failed" not in actions(db)
        assert not observations and not writes and not usage_rows(db)
        assert launches[0].owner.state.ordinal == 1
    else:
        assert observations[0][1].input_tokens == (428 if timing == "post-callback" else 335)
        assert [counts(w) for w in writes] == [UNKNOWN]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("resume", [True, False])
@pytest.mark.parametrize("case", ["retry", "success-text", "exhausted", "cancel"])
async def test_provider_retry(
    conversation: Conversation, monkeypatch: pytest.MonkeyPatch, mode: str, resume: bool, case: str,
) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, resume)
    wait = CancellationToken.wait
    waits = []
    first_home = os.environ["CODEX_HOME"]
    retry_home = Path(first_home).with_name("retry-home")
    retry_home.mkdir()

    def backoff(self, timeout: float | None = None) -> bool:
        owner = current_thread_preparation()
        if owner and self is owner.abort_control.token and owner.state.ordinal == 1:
            waits.append(owner.state.attempts[-1])
            os.environ["CODEX_HOME"] = str(retry_home)
            if case == "cancel":
                owner.abort_control.signal()
        return wait(self, timeout)

    monkeypatch.setattr(CancellationToken, "wait", backoff)
    responses = [] if case == "success-text" else [LIMIT]
    if case == "exhausted":
        responses.append(LIMIT)
    elif case != "cancel":
        responses.append((stream(LOCAL), LIMIT[1] if case == "success-text" else "", 0,
                          lambda owner: settle(db, token, "decline")))
    launches, observations, writes, _ = await invoke(state, token, mode, responses,
        defer="thread_invocation_aborted" if case == "cancel" and mode == "direct" else None)
    assert [launch.attempt.ordinal for launch in launches] == list(range(len(responses)))
    assert all((item.argv[2] == "resume") == resume for item in launches)
    assert [item.env["CODEX_HOME"] for item in launches] == [first_home, str(retry_home)][:len(responses)]
    assert len(waits) == int(case != "success-text") and all(a.settled and a.ordinal == 0 for a in waits)
    inv = db.get_invocation_any_status(token)
    if case in ("cancel", "exhausted"):
        delivery = db.get_reply_delivery_state(THREAD, WORKER)
        assert (delivery.acknowledged_through_seq, delivery.required_through_seq) == (1, 3)
        assert db.get_thread_session(THREAD, WORKER) == ((PROVIDER, 1) if resume else (None, 0))
        assert not inv.reply_message_seq and "agent_session_reused" not in actions(db)
    if case == "cancel":
        assert inv.status == "pending" and not writes and not observations
    elif case == "exhausted":
        assert inv.status == "failed" and inv.decline_reason.startswith("no_callback: rc=1")
        breaker = db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")
        assert breaker.consecutive_failures == 1 and breaker.last_failure_category == "provider_nonzero"
        assert not writes and observations[0][0].failure_category == "provider_nonzero"
    else:
        assert_terminal(db, token, "decline", 4, 3)
        assert counts(observations[0][1]) == LOCAL
        assert [counts(w) for w in writes] == [UNKNOWN if resume else LOCAL]
    assert len(usage_rows(db)) == len(writes)


@pytest.mark.parametrize("case", ["eviction", "absent", "unknown", "before", "after", "fresh", "double"])
async def test_phase_commit(conversation: Conversation, caplog: pytest.LogCaptureFixture, case: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, case != "fresh")
    initial = ("", EVICT, 1, None) if case == "eviction" else (
        "" if case == "absent" else stream(LOCAL), "", 0, None)
    second = (93, 0, 0, 11, 0)
    final = (stream(second, "replacement", None), "", 0,
             None if case == "double" else lambda owner: settle(db, token, "reply"))
    launches, _, writes, masks = await invoke(state, token, "contained", [initial, final], fault=case)
    assert launches[1].argv[1:3] == ["exec", "--sandbox"]
    assert ("LAST chance" in launches[1].input) == (case != "eviction")
    assert "OLD" in launches[1].input and launches[1].attempt.ordinal == 0
    assert launches[1].attempt.phase == ("fallback" if case == "eviction" else "nudge")
    assert actions(db).count("agent_session_evicted_fallback") == int(case == "eviction")
    first = LOCAL if case == "fresh" else UNKNOWN
    expected = [] if case in ("absent", "eviction") else [first]
    assert [counts(w) for w in writes] == expected + [second]
    assert writes[-1].model == "codex"
    row, = usage_rows(db)
    assert row["usage_raw_json"] == masks[0]
    assert tuple(row[k] for k in FIELDS) == (second if case in ("absent", "eviction", "before") else first)
    assert sum("thread token usage persistence failed" in r.message for r in caplog.records) == int(
        case in ("before", "after"))
    assert "agent_session_reused" not in actions(db)
    assert db.get_thread_session(THREAD, WORKER) == ((None, 1) if case == "double" else ("replacement", 3))
    check_readers(db, ["failed" if case == "double" else "reply"], [tuple(row[k] for k in FIELDS)])
    if case == "double":
        assert db.get_invocation_any_status(token).decline_reason.startswith("no_callback_after_reprompt")
        breaker = db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")
        assert breaker.consecutive_failures == 1 and breaker.last_failure_category == "post_launch_contract"
    else:
        assert_terminal(db, token, "reply", 4, 3)


@pytest.mark.parametrize("mode", ["contained", "passthrough"])
@pytest.mark.parametrize("winner", ["shutdown", "cancelled"])
@pytest.mark.parametrize("outcome", ["reply", "decline", None])
@pytest.mark.parametrize("phase", ["resume", "fresh", "fallback", "nudge", "absent", "no-usage"])
async def test_interrupted_phase(
    conversation: Conversation, mode: str, winner: str, outcome: str | None, phase: str,
) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, phase != "fresh")
    replies = {"fallback": ("", EVICT, 1, None), "nudge": (stream(), "", 0, None),
               "absent": ("", "", 0, None)}
    responses = [replies[phase]] if phase in replies else []
    responses.append(("" if phase == "no-usage" else stream(LOCAL), "", 0,
                      (lambda owner: settle(db, token, outcome)) if outcome else None))
    with patch.object(runner, "_publish_invocation_event", wraps=runner._publish_invocation_event) as events:
        launches, _, writes, _ = await invoke(state, token, mode, responses, interrupt=winner)
    settled = [c.kwargs["status"] for c in events.await_args_list if c.kwargs["kind"] == "invocation_settled"]
    assert settled == (["declined"] if outcome == "decline" else [])
    resumed = phase in ("resume", "no-usage")
    assert (launches[-1].argv[2] == "resume") == resumed
    expected = [UNKNOWN] if phase == "nudge" else []
    if phase != "no-usage":
        expected.append(UNKNOWN if resumed else LOCAL)
    assert [counts(w) for w in writes] == expected
    assert [tuple(r[k] for k in FIELDS) for r in usage_rows(db)] == expected[:1]
    assert "agent_session_reused" not in actions(db)
    assert db.get_thread_session(THREAD, WORKER) == (
        (None, 0) if phase == "fresh" else (None, 1) if phase == "fallback" else (PROVIDER, 1))
    if outcome:
        assert_terminal(db, token, outcome, 4, 3)
    else:
        assert db.get_pending_invocation(token)
        assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 1


@pytest.mark.parametrize("reset", [False, True])
@pytest.mark.parametrize("supplied", [False, True])
@pytest.mark.parametrize("outcome", ["reply", "decline"])
async def test_replacement_usage(conversation: Conversation, reset: bool, supplied: bool, outcome: str) -> None:
    state, client = conversation
    db = state.db
    token = pending(state)
    await invoke(state, token, "contained", [(stream() if supplied else "", "", 0, None)], interrupt="shutdown")
    old_rows = usage_rows(db)
    previous = wake_audits(db)
    retired, = previous
    assert retired["action"] == "thread_reply_wake_claimed"
    assert (retired["task_id"], retired["agent"]) == (THREAD, WORKER)
    payload = json.loads(retired["payload"])
    assert (payload["agent_name"], payload["token_prefix"], payload["from_seq"], payload["through_seq"]) == (
        WORKER, token[:8], 2, 3)
    replacement, = db.recover_reply_delivery_state()
    delivery = db.get_reply_delivery_state(THREAD, WORKER)
    assert (delivery.acknowledged_through_seq, delivery.required_through_seq,
            delivery.running_invocation_token, delivery.queued_invocation_token) == (
                1, 3, None, replacement.invocation_token)
    retained, = db.recover_reply_delivery_state()
    assert (replacement.kind, retained.kind) == ("replacement_queued", "retained_queued")
    new = replacement.invocation_token
    assert token != new == retained.invocation_token
    old = db.get_invocation_any_status(token)
    assert old.status == "failed" and old.decline_reason == "daemon_restart" and not old.reply_message_seq
    assert settle_old(db, token) is None
    await invoke(state, token, "contained", [])
    assert wake_audits(db) == previous
    assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1)
    if reset:
        db.reset_thread_session(THREAD, WORKER)
        assert db.get_thread_session(THREAD, WORKER) == (None, 0)
    echo = "replacement" if reset else PROVIDER
    launches, _, writes, _ = await invoke(state, new, "contained", [
        (stream(LOCAL, echo), "", 0, lambda owner: settle(db, new, outcome))])
    assert (launches[0].argv[2] == "resume") != reset
    assert_terminal(db, new, outcome, 4, 3, previous)
    completed = wake_audits(db)
    assert db.get_invocation_any_status(new).session_id != old.session_id
    assert db.get_thread_session(THREAD, WORKER) == (echo, 3)
    assert actions(db).count("agent_session_reused") == int(not reset)
    rows = usage_rows(db)
    assert len(rows) == 1 + supplied and rows[:-1] == old_rows
    assert counts(writes[0]) == (LOCAL if reset else UNKNOWN)
    assert tuple(rows[-1][k] for k in FIELDS) == counts(writes[0])
    if supplied:
        assert tuple(old_rows[0][k] for k in FIELDS) == UNKNOWN
    await invoke(state, new, "contained", [])
    assert wake_audits(db) == completed
    for expired in (token, new):
        replay = await client.post(f"/api/v1/orgs/alpha/threads/{THREAD}/decline", json=dict(
            thread_id=THREAD, speaker=WORKER, invocation_token=expired, in_response_to_seq=old.triggering_seq,
            reason="already answered"))
        assert replay.status_code == 409
        assert wake_audits(db) == completed
    assert usage_rows(db) == rows
    check_readers(db, ["failed", outcome], [UNKNOWN, LOCAL if reset else UNKNOWN])


def settle_old(db: Database, token: str) -> ThreadReplySettlement | None:
    settlement, arrivals = db.settle_conversational_reply_with_exchange(
        token=token, thread_id=THREAD, speaker=WORKER, outcome="decline", decline_reason="already answered")
    assert not arrivals
    return settlement


@pytest.mark.parametrize("outcome", ["reply", "decline"])
@pytest.mark.parametrize("case", ["normal", "arrival", "limited", "abort", "settled-abort"])
async def test_callback_routes(conversation: Conversation, outcome: str, case: str) -> None:
    from runtime.daemon.routes import threads

    state, client = conversation
    db = state.db
    token = pending(state)
    loop = asyncio.get_running_loop()
    path = f"/api/v1/orgs/alpha/threads/{THREAD}"
    inv = db.get_pending_invocation(token)
    body = dict(thread_id=THREAD, speaker=WORKER, invocation_token=token, in_response_to_seq=inv.triggering_seq)
    body.update(dict(reason="already answered") if outcome == "decline" else dict(body_markdown="answer"))

    async def post() -> None:
        if case == "arrival":
            arrival(db)
        if case != "abort":
            response = await client.post(f"{path}/{outcome}", json=body)
            assert response.status_code == 200
            assert response.json() == (dict(thread_id=THREAD, seq=5 if case == "arrival" else 4, kind="message")
                                       if outcome == "reply" else dict(thread_id=THREAD, status="declined"))
            assert_wake(db, token, outcome, 3)
            completed = wake_audits(db)
            assert (await client.post(f"{path}/{outcome}", json=body)).status_code == 409
            assert wake_audits(db) == completed
        if "abort" in case:
            response = await client.post(path + "/abort-replies")
            assert response.status_code == 200 and response.json()["aborted_count"] == int(case == "abort")

    def callback(owner: ThreadPreparation) -> None:
        future = asyncio.run_coroutine_threadsafe(post(), loop)
        try:
            future.result(timeout=5)
        finally:
            if not future.done():
                future.cancel()
        assert owner.abort_control.token.cancelled == (case == "abort")

    limited = case == "limited"
    response = (stream(), LIMIT[1] if limited else "", int(limited), callback)
    with patch.object(threads, "_publish_thread_event", wraps=threads._publish_thread_event) as event, \
            patch.object(runner, "_publish_invocation_event", wraps=runner._publish_invocation_event) as lifecycle:
        launches, _, writes, _ = await invoke(state, token, "contained", [response],
            defer="team_move_thread_invocation_changed" if limited else None)
    settled = [(c.kwargs["seq"], c.kwargs["status"]) for c in lifecycle.await_args_list
               if c.kwargs["kind"] == "invocation_settled"]
    inv = db.get_invocation_any_status(token)
    assert [counts(w) for w in writes] == ([] if limited else [UNKNOWN])
    if case == "abort":
        assert inv.status == "failed" and inv.decline_reason == "founder_aborted"
        assert not event.await_count and settled == [(inv.triggering_seq, "failed")]
        assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 3
        return
    assert_wake(db, token, outcome, 3)
    event.assert_awaited_once()
    assert event.await_args.kwargs["kind"] == ("message" if outcome == "reply" else "decline_status")
    assert event.await_args.kwargs["seq"] == inv.reply_message_seq
    assert db.get_thread(THREAD).turns_used == int(outcome == "reply")
    assert actions(db).count("thread_message_sent" if outcome == "reply" else "thread_decline_consumed") == 1
    assert settled == ([(inv.triggering_seq, "declined")] if outcome == "decline" and not limited else [])
    assert state.thread_queue.size == int(case == "arrival")
    if case == "arrival":
        delivery = db.get_reply_delivery_state(THREAD, WORKER)
        assert (delivery.acknowledged_through_seq, delivery.required_through_seq) == (3, 4)
        following = (await asyncio.wait_for(state.thread_queue.get(), 5)).invocation_token
        assert following == delivery.queued_invocation_token and following != token
        assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 3)
        previous = wake_audits(db)
        later, _, _, _ = await invoke(state, following, "contained", [
            (stream(), "", 0, lambda owner: settle(db, following, "decline"))])
        assert "messages 4 through 4" in later[0].input
        assert_terminal(db, following, "decline", 5, 4, previous)
        assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 5 if outcome == "reply" else 4)


@pytest.mark.parametrize("case", ["early", "late", "discard", "stale"])
async def test_signal_order(conversation: Conversation, case: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    loop, task = asyncio.get_running_loop(), asyncio.current_task()
    finished = threading.Event()

    def callback(owner: ThreadPreparation) -> None:
        settle(db, token, "decline")
        if case == "discard":
            loop.call_soon_threadsafe(task.cancel)
            assert owner.abort_control.token.wait(5)
            finished.set()

    def late(owner: ThreadPreparation) -> None:
        if case == "late":
            owner.abort_control.signal()
        if case == "stale":
            db.update_thread_session(THREAD, WORKER, agent_session_id="other", last_resumed_seq=2)

    operation = invoke(state, token, "direct", [(stream(), "", 0, callback)], after_write=late,
                       interrupt="signal" if case == "early" else None)
    if case == "discard":
        with pytest.raises(asyncio.CancelledError):
            await operation
        assert finished.is_set()
    else:
        await operation
    assert_terminal(db, token, "decline", 4, 3)
    assert len(usage_rows(db)) == int(case in ("late", "stale"))
    assert actions(db).count("thread_abort_could_not_stop") == int(case in ("early", "discard"))
    assert db.get_thread_session(THREAD, WORKER) == (("other", 2) if case == "stale" else (PROVIDER, 1))
    assert actions(db).count("agent_session_reused") == int(case in ("late", "stale"))


@pytest.mark.parametrize("nudge", [False, True])
async def test_pending_signal(conversation: Conversation, nudge: bool) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    responses = [(stream(), "", 0, None)] if nudge else []
    responses.append((stream(LOCAL), "", 0, None))
    with patch.object(runner, "_publish_invocation_event", wraps=runner._publish_invocation_event) as events:
        launches, observations, writes, _ = await invoke(state, token, "direct", responses, interrupt="signal")
    assert launches[-1].attempt.phase == ("nudge" if nudge else "initial")
    assert len(observations) == len(writes) == int(nudge)
    assert [tuple(row[k] for k in FIELDS) for row in usage_rows(db)] == ([UNKNOWN] if nudge else [])
    assert db.get_pending_invocation(token) and db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1)
    delivery = db.get_reply_delivery_state(THREAD, WORKER)
    assert (delivery.acknowledged_through_seq, delivery.required_through_seq,
            delivery.running_invocation_token) == (1, 3, token)
    assert actions(db).count("thread_abort_could_not_stop") == 1
    assert not any(c.kwargs["kind"] == "invocation_settled" for c in events.await_args_list)


@pytest.mark.parametrize("phase", ["fallback", "nudge", "drift"])
async def test_preclaim_phase(conversation: Conversation, phase: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    if phase == "drift":
        commit = ThreadPreparation.commit
        def drift(owner: ThreadPreparation, ctx: Any = None) -> bool:
            arrival(db)
            return commit(owner, ctx)
        with patch.object(ThreadPreparation, "commit", drift):
            await invoke(state, token, "contained", [], defer="team_move_thread_context_changed")
    else:
        async def defer(**kwargs: Any) -> None:
            kwargs["move_owner"].start_phase(phase)
            raise DeferredTeamMove("synthetic")
        with patch.object(runner, "_run_invocation_owned", defer):
            await invoke(state, token, "contained", [], defer="synthetic")
    assert not db.get_pending_invocation(token).started_at and not usage_rows(db)
    launches, _, writes, _ = await invoke(state, token, "contained", [
        (stream(LOCAL), "", 0, lambda owner: settle(db, token, "reply"))])
    if phase == "drift":
        assert "messages 2 through 4" in launches[0].input and counts(writes[0]) == UNKNOWN
    else:
        assert launches[0].argv[2] == "--sandbox" and counts(writes[0]) == LOCAL
        assert ("You MUST post exactly one genuine terminal" in launches[0].input) == (phase == "nudge")


@pytest.mark.parametrize("purpose", [ThreadInvocationPurpose.BOOTSTRAP, ThreadInvocationPurpose.TASK_FOLLOWUP])
async def test_other_purposes(conversation: Conversation, purpose: ThreadInvocationPurpose) -> None:
    state, _ = conversation
    db = state.db
    pending(state)
    token = db.mint_thread_invocation(thread_id=THREAD, agent_name=WORKER, triggering_seq=3,
                                      purpose=purpose).invocation_token
    launches, _, writes, _ = await invoke(state, token, "contained", [
        (stream(), "", 0, lambda owner: db.mark_invocation_declined(token, decline_reason="answered"))])
    assert launches[0].argv[1:4] == ["exec", "resume", PROVIDER]
    assert counts(writes[0]) == HISTORY
    report = read_efficiency(db, now=datetime.now(timezone.utc), timezone_name="UTC",
                             executor="codex", model_unpinned=True)
    runs = {r["run_type"]: r["current"]["runs"] for r in report["rows"]}
    assert runs["thread_reply"] == 0 and runs["thread_followup"] == int(purpose.value == "task_followup")


async def test_pre_tail_observation(conversation: Conversation) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    start, terminal = stream().splitlines()
    command = f"head -n 20 {state.root}/workspaces/worker/.agents/skills/start-task/SKILL.md"
    item = dict(id="item-read", type="command_execution", command=command, status="completed", exit_code=0)
    output = "\n".join([start, json.dumps(dict(type="item.completed", item=item)),
                         json.dumps(dict(type="padding", text="x" * 3000)), terminal])
    _, observations, writes, _ = await invoke(state, token, "direct", [
        (output, "", 0, lambda owner: settle(db, token, "decline"))])
    result, original = observations[0]
    assert len(result.stdout_tail) == 2000 and "item-read" not in result.stdout_tail
    assert counts(original) == HISTORY and counts(writes[0]) == UNKNOWN
    assert read_rows(db, "SELECT session_id,provider_session_id,signal_kind,skill_slug FROM skill_use_events") == [
        dict(session_id=result.session_id, provider_session_id=PROVIDER,
             signal_kind="opened_skill_file", skill_slug="start-task")]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("extra", [0, 1])
async def test_refreshed_stdin(
    conversation: Conversation, monkeypatch: pytest.MonkeyPatch, mode: str, extra: int,
) -> None:
    from runtime.org_secrets import session

    state, _ = conversation
    db = state.db
    token = pending(state)
    workspace = state.root / "workspaces" / WORKER
    build = runner.build_thread_delta_prompt
    preamble = executors._session_preamble(state.slug, workspace)
    note = ("\n## Delivery range (GH-688 Phase 1)\n"
            "You are asked to respond to messages 2 through 3 (inclusive), in order. "
            "Consider every message in that range; do not skip any of them.\n")
    size = 524288 + extra
    name = "SYNTH_REFRESH"

    def padded(**kwargs: Any) -> str:
        body = build(**kwargs)
        spare = size - len((preamble + body + note).encode()) - len(", " + name)
        return body + "界" * (spare // 3) + "x" * (spare % 3)

    admit = session.admit_session_values
    bindings = []

    def refreshed(*args: Any, **kwargs: Any) -> dict[str, str]:
        bindings.append(kwargs.get("selflaunch", False))
        if len(bindings) == (2 if mode == "passthrough" else 1):
            store_for(state.root).mutate("create", name, "refresh-marker", str(uuid.uuid4()))
            os.environ["CODEX_HOME"] = str(workspace)
        return admit(*args, **kwargs)

    monkeypatch.setattr(runner, "build_thread_delta_prompt", padded)
    monkeypatch.setattr(session, "admit_session_values", refreshed)
    responses = [] if extra else [(stream(), "", 0, lambda owner: settle(db, token, "reply"))]
    launches, _, writes, _ = await invoke(state, token, mode, responses,
        interrupt="self-refusal" if extra and mode == "passthrough" else None)
    assert bindings == {"contained": [False], "direct": [True], "passthrough": [False, True]}[mode]
    if extra:
        inv = db.get_invocation_any_status(token)
        # The supervisor carries the refusal code through its no-launch outcome.
        reason = ("prompt_too_large: exceeds 524288 UTF-8 bytes with mandatory context"
                  if mode == "direct" else "session failure before launch: prompt_too_large")
        assert (inv.status, inv.decline_reason) == ("failed", reason)
        assert actions(db).count("thread_reply_wake_claimed") == int(mode == "passthrough")
        assert bool(inv.started_at) == (mode == "passthrough")
        assert not writes and not usage_rows(db)
        assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1)
        assert not db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")
    else:
        launch, = launches
        assert len(launch.input.encode()) == size and "界" in launch.input and name in launch.input
        assert name in launch.env and launch.env["CODEX_HOME"] == str(workspace)
        assert counts(writes[0]) == UNKNOWN


@pytest.mark.parametrize("failure", ["spawn", "bind"])
async def test_no_payload(conversation: Conversation, failure: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    await invoke(state, token, "contained", [], interrupt=failure)
    inv = db.get_invocation_any_status(token)
    assert inv.started_at and inv.status == ("pending" if failure == "bind" else "failed")
    assert not usage_rows(db) and actions(db).count("thread_reply_wake_claimed") == 1
    assert not db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")


async def test_fifo_drain(conversation: Conversation) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    before = db.get_pending_invocation(token)
    await invoke(state, token, "contained", [], interrupt="drain", defer="thread_host_fifo_drained")
    assert not before.started_at and db.get_pending_invocation(token) == before
    delivery = db.get_reply_delivery_state(THREAD, WORKER)
    assert (delivery.acknowledged_through_seq, delivery.required_through_seq,
            delivery.queued_invocation_token, delivery.running_invocation_token) == (1, 3, token, None)
    assert "thread_reply_wake_claimed" not in actions(db) and not usage_rows(db)


@pytest.mark.parametrize("watermark", [0, 2, 4])
async def test_ineligible_resume(conversation: Conversation, watermark: int) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    messages = db.list_thread_messages(THREAD, limit=None)
    assert runner._delta_range_is_complete(messages, last_seq=1, max_seq=3)
    for incomplete in (messages[:-1], messages[::2]):
        assert not runner._delta_range_is_complete(incomplete, last_seq=1, max_seq=3)
    db.update_thread_session(THREAD, WORKER, agent_session_id=PROVIDER, last_resumed_seq=watermark)
    launches, _, writes, _ = await invoke(state, token, "direct", [
        (stream(), "", 0, lambda owner: settle(db, token, "reply"))])
    assert launches[0].argv[2] == "--sandbox" and "OLD" in launches[0].input
    assert counts(writes[0]) == HISTORY and "agent_session_reused" not in actions(db)


async def test_historical_candidate(conversation: Conversation) -> None:
    """A pre-existing invocation-token observation remains readable in its original cohort."""
    state, _ = conversation
    db = state.db
    agent = state.root / "org/agents/worker.md"
    agent.write_text(agent.read_text().replace("executor: codex", "executor: codex\nmodel: gpt-synthetic"))
    token = pending(state)
    legacy = executors._parse_codex_usage(stream())
    db.insert_session_token_usage(None, WORKER, token, "codex", legacy, scope_type="thread",
                                  scope_id=THREAD, thread_id=THREAD, invocation_purpose="reply")
    before = usage_rows(db)
    launches, _, writes, _ = await invoke(state, token, "direct", [
        ("", "", 0, lambda owner: settle(db, token, "decline"))])
    assert launches[0].argv[1:6] == ["exec", "resume", PROVIDER, "-m", "gpt-synthetic"]
    assert not writes and usage_rows(db) == before
    agent.write_text(agent.read_text().replace("gpt-synthetic", "gpt-other"))
    check_readers(db, ["decline"], [HISTORY], model="gpt-synthetic")


async def test_ambiguous_candidates(conversation: Conversation) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, False)
    _, _, writes, _ = await invoke(state, token, "direct", [
        (stream(LOCAL), "", 0, lambda owner: settle(db, token, "reply"))])
    from runtime.orchestrator.usage_read_model import _one

    row, = usage_rows(db)
    assert _one([row, dict(row)]) == row
    db.insert_session_token_usage(None, "other", token, "codex", writes[0], scope_type="thread",
                                  scope_id=THREAD, thread_id=THREAD, invocation_purpose="reply")
    check_readers(db, ["reply"], [LOCAL])
    db.insert_session_token_usage(None, WORKER, token, "codex", writes[0], scope_type="thread",
                                  scope_id=THREAD, thread_id=THREAD, invocation_purpose="reply")
    assert len(usage_rows(db)) == 3
    check_readers(db, ["reply"], [UNKNOWN])


async def test_parser_boundaries(conversation: Conversation) -> None:
    """Exercise parser field presence independently of launch and callback selection."""
    state, _ = conversation
    db = state.db
    token = pending(state)
    inv = db.get_pending_invocation(token)
    historical = [(182242, 2452096, 0, 10353, 5108), (85379, 460160, 0, 1827, 979)]
    parse = executors._parse_codex_usage
    assert [counts(parse(stream(v))) for v in historical] == historical
    assert counts(parse("\n".join(map(stream, historical)))) == historical[-1]
    assert parse("  ") is None
    variants = [MISSING, "private-value" + "x" * 2100, stream(ZERO), stream(), stream(LOCAL),
                stream() + "\n" + stream(), stream() + "\n" + stream(ZERO),
                stream() + "\n{broken\n" + stream(LOCAL, "other"), stream() + "\n{",
                stream().replace('"private-value": [', '"[REDACTED_ORG_SECRET]": 1, "private-value": [')]
    variants.extend(output for _, output, _ in counter_cases())
    for index, output in enumerate(variants):
        try:
            parsed = parse(output)
        except ValueError:
            assert "1.5" in output
            continue
        original = parsed.model_copy()
        sid = f"synthetic-{index}"
        result = ExecutorResult(success=True, duration_seconds=0, session_id=sid, token_usage=parsed)
        runner._persist_thread_token_usage(state, inv=inv, result=result, executor_name="codex",
                                           resumed=True, invocation_token=token)
        assert parsed == original
        row, = read_rows(db, "SELECT * FROM session_token_usage WHERE session_id=?", sid)
        assert tuple(row[k] for k in FIELDS) == UNKNOWN
        assert "private-value" not in row["usage_raw_json"]
        if index == 9:
            assert json.loads(row["usage_raw_json"]) == "org_secret_diagnostic_unavailable"
    maximum = 2**63 - 1
    large = parse(stream((maximum, 0, 1, 1, 0)))
    db.insert_session_token_usage("synthetic-task", WORKER, "task", "codex", large)
    assert normalize_usage(usage_rows(db)[-1]).fresh_input.value == 2**63
    assert counts(large) == (maximum, 0, 1, 1, 0)
    for value in (None, "3", True):
        changed = stream(LOCAL).replace('"cache_write_input_tokens": 0', '"cache_write_input_tokens": ' + json.dumps(value))
        assert counts(parse(changed)) == (35, 85, None, 16, 3)
    assert counts(parse(stream(LOCAL).replace('"cached_input_tokens": 85, ', ''))) == (120, None, 0, 16, 3)
    for output in (stream(), stream(LOCAL)):
        result = ExecutorResult(success=True, duration_seconds=0, session_id="", token_usage=parse(output))
        runner._persist_thread_token_usage(state, inv=inv, result=result, executor_name="codex",
                                           resumed=True, invocation_token=token)
        row, = read_rows(db, "SELECT * FROM session_token_usage WHERE session_id=?", token)
        assert tuple(row[k] for k in FIELDS) == UNKNOWN
        assert json.loads(row["usage_raw_json"])["usage"]["input_tokens"] == 520


async def test_other_parsers(conversation: Conversation) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    inv = db.get_pending_invocation(token)
    providers = {
        "pi": executors._parse_pi_usage(json.dumps(dict(type="turn_end", message=dict(
            usage=dict(input=31, output=11, cacheRead=17, cacheWrite=5))))),
        "claude": executors._parse_claude_usage(json.dumps(dict(usage=dict(
            input_tokens=31, output_tokens=11, cache_read_input_tokens=17, cache_creation_input_tokens=5)))),
        "opencode": executors._parse_opencode_usage(json.dumps(dict(type="step_finish", part=dict(
            tokens=dict(input=31, output=11, reasoning=3, cache=dict(read=17, write=5)))))),
    }
    for provider, parsed in providers.items():
        result = ExecutorResult(success=True, duration_seconds=0, session_id=provider, token_usage=parsed)
        runner._persist_thread_token_usage(state, inv=inv, result=result, executor_name=provider,
                                           resumed=True, invocation_token=token)
        row = usage_rows(db)[-1]
        assert row["executor"] == provider and tuple(row[k] for k in FIELDS) == counts(parsed)
        normalized = normalize_usage(row)
        assert (normalized.fresh_input.value, normalized.reread.value, normalized.output.value) == (
            36, 17, 14 if provider == "opencode" else 11)


def counter_cases() -> Iterator[tuple[str, str, Vector | None]]:
    # Legacy parser results before the writer applies the resumed-REPLY rule.
    values = ("omitted", None, False, "3", 1.5, -1, 2**63)
    labels = ("omit", "null", "bool", "string", "fraction", "negative", "huge")
    # Input and cache read interact. Each pair gives the net and read after parsing.
    cases = {
        "input_tokens": ((None, 85), (None, 85), (0, 85), (3, 85), None, (0, 85), (2**63 - 85, 85)),
        "cached_input_tokens": ((120, None), (120, None), (120, 0), (120, 3), None, (121, -1), (0, 2**63)),
        "cache_write_input_tokens": (None, None, None, None, None, -1, 2**63),
        "output_tokens": (None, None, 0, 3, None, -1, 2**63),
        "reasoning_output_tokens": (None, None, 0, 3, None, -1, 2**63),
    }
    start, raw = stream(LOCAL).splitlines()
    for index, (key, results) in enumerate(cases.items()):
        for label, value, result in zip(labels, values, results, strict=True):
            terminal = json.loads(raw)
            if label == "omit":
                del terminal["usage"][key]
            else:
                terminal["usage"][key] = value
            if label == "fraction" and index != 2:
                parsed = None
            elif index < 2:
                parsed = (*result, *LOCAL[2:])
            else:
                parsed = (*LOCAL[:index], result, *LOCAL[index + 1:])
            yield f"{key}-{label}", start + "\n" + json.dumps(terminal), parsed


@pytest.mark.parametrize("outcome", ["reply", "decline"])
@pytest.mark.parametrize("output,received,echo", [
    (" ", None, None), ("{broken", UNKNOWN, None), (MISSING, UNKNOWN, PROVIDER),
    (stream().replace('"output_tokens": 61', '"output_tokens": 1.5'), None, PROVIDER),
    (stream().replace('"input_tokens": 520', f'"input_tokens": {2**63 + 185}'), (2**63, 185, 0, 61, 11), PROVIDER),
    (stream(LOCAL).splitlines()[-1], LOCAL, None), (stream(LOCAL, "foreign"), LOCAL, "foreign"),
    (stream() + "\n" + stream(), HISTORY, PROVIDER), (stream() + "\n" + stream(ZERO), ZERO, PROVIDER),
    (stream(ZERO) + "\n{broken\n" + stream() + "\n{", HISTORY, PROVIDER),
    (stream().replace('"output_tokens": 61, ', ''), (335, 185, 0, None, 11), PROVIDER),
    (stream(LOCAL) + "\n" + stream(HISTORY, "other"), HISTORY, PROVIDER),
    (MISSING + '\n{"type":"turn.completed"}', UNKNOWN, PROVIDER),
    *[(output, parsed, PROVIDER) for _, output, parsed in counter_cases()],
], ids=["blank", "malformed", "no-terminal", "fraction", "oversized", "missing-echo", "foreign-echo",
        "repeat", "reset", "gap", "partial", "foreign-start", "no-report",
        *(label for label, _, _ in counter_cases())])
async def test_resume_stream(
    conversation: Conversation, output: str, received: Vector | None, echo: str | None, outcome: str,
) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    launches, observations, writes, masks = await invoke(state, token, "direct", [
        (output, "", 0, lambda owner: settle(db, token, outcome))])
    assert launches[0].argv[1:4] == ["exec", "resume", PROVIDER]
    (result, original), = observations
    assert (counts(original) if original else None) == received
    assert result.success and result.stdout_tail == output.replace("private-value", "[REDACTED]")[-2000:]
    if writes:
        row, = usage_rows(db)
        assert tuple(row[k] for k in FIELDS) == UNKNOWN
    assert len(usage_rows(db)) == len(masks) == len(writes) == int(received is not None)
    assert result.agent_session_id == echo
    assert db.get_thread_session(THREAD, WORKER) == ((echo, 3) if echo else (PROVIDER, 1))
    assert actions(db).count("agent_session_reused") == int(bool(echo))
    assert_terminal(db, token, outcome, 4, 3)
    check_readers(db, [outcome], [UNKNOWN])


@pytest.mark.parametrize("output,expected", [
    (stream((300, 100, 0, 45, 8)), (300, 100, 0, 45, 8)),
    (stream((2**63 - 1, 0, 1, 1, 0)), (2**63 - 1, 0, 1, 1, 0)),
    (stream(LOCAL).replace('"cached_input_tokens": 85, ', ''), (120, None, 0, 16, 3)),
    *[(output, parsed) for label, output, parsed in counter_cases()
      if label in ("cache_write_input_tokens-null", "cache_write_input_tokens-string",
                   "cache_write_input_tokens-bool")],
], ids=["fresh-A", "max", "no-read", "null-write", "bool-write", "string-write"])
async def test_fresh_stream(conversation: Conversation, output: str, expected: Vector) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state, False)
    launches, _, writes, _ = await invoke(state, token, "direct", [
        (output, "", 0, lambda owner: settle(db, token, "reply"))])
    assert launches[0].argv[2] == "--sandbox" and counts(writes[0]) == expected
    row, = usage_rows(db)
    assert tuple(row[k] for k in FIELDS) == expected
    assert_terminal(db, token, "reply", 4, 3)
    check_readers(db, ["reply"], [expected])


@pytest.mark.parametrize("case", [
    "warning", "before-tail", "long", "invalid", "stderr", "empty",
    "pretty", "array", "fatal", "braces",
    "mixed-array", "warning-array", "quoted-path", "section",
    "status-code", "nested-section", "path-errno", "numeric-explanation",
    "prefixed-record", "fragment", "detached",
    "labeled-field", "clipped-field", "direct-path", "direct-path-errno",
    "escaped-key", "right-clipped", "detached-cut", "clipped-literal", "quoted-path-status",
])
async def test_codex_failure_reason(conversation: Conversation, case: str) -> None:
    state, _ = conversation
    db = state.db
    pending(state)
    token = db.mint_thread_invocation(thread_id=THREAD, agent_name=WORKER, triggering_seq=3,
                                      purpose=ThreadInvocationPurpose.TASK_FOLLOWUP).invocation_token
    warning = "Warning: deprecated configuration"
    stderr = warning
    cause = "Synthetic capacity error"
    output = json.dumps({"type": "turn.failed", "error": {"message": cause}})
    if case == "before-tail":
        message = "Synthetic\r\ncapacity\tprivate-value\u2028\x00error"
        cause = "Synthetic capacity [REDACTED] error"
        output = "\n".join([
            "not json", output,
            json.dumps({"type": "turn.failed", "error": {"message": message, "extra": "hidden"},
                        "item": "unrelated"}).replace("private-", r"private\u002d"),
            json.dumps({"type": "item.completed", "text": "other" * 600}),
        ])
        stderr += "\n" + "noise" * 600 + "\nError: unrelated"
    elif case == "long":
        # The second synthetic secret straddles the unmasked display boundary.
        prefix = "Synthetic capacity ".ljust(1978, "x")
        message = prefix + "private-value private-value" + "y" * 900
        output = json.dumps({"type": "turn.failed", "error": {"message": message}})
        cause = prefix + "[REDACTED] [REDACTED]y"
    elif case in ("invalid", "stderr"):
        output = "\n".join([
            output[:-1], "embedded " + output, "prefix\u2028" + output, output + " trailing",
            json.dumps({"type": "item.completed", "item": json.loads(output)}),
            json.dumps({"type": "turn.failed.extra", "error": {"message": "lookalike"}}),
            '{"type":"other","type":"turn.failed","error":{"message":"ambiguous"}}',
            '{"type":"turn.failed","error":{"message":"bad json"},"value":NaN}',
            '{"type":"turn.failed","error":{"message":"  "}}',
            r'{"type":"turn.failed","error":{"message":"\ud800"}}',
            '{"type":"turn.failed","error":{"message":42}}',
            '{"type":"turn.failed","error":"wrong shape"}', '[]',
        ])
        stderr = ('Error: {"type":"item.completed","text":"unrelated"}\n'
                  'Error: unavailable private-value') if case == "stderr" else ""
        cause = "Error: unavailable [REDACTED]" if stderr else ""
    elif case == "empty":
        output = ""
        stderr += "\nError: missing model"
        cause = "Error: missing model"
    elif case in ("pretty", "array"):
        output = "" if case == "pretty" else output[:-1]
        item = {"type": "item.completed", "item": {"text": "unrelated"}}
        stderr = json.dumps(item, indent=2) if case == "pretty" else (
            '["item.completed", "unrelated"]\n[\n  true ,\n  null\n]'
        )
        cause = ""
    elif case == "mixed-array":
        output = ""
        stderr = '[\n  true, "item.completed", "unrelated"\n]'
        cause = ""
    elif case == "warning-array":
        output = ""
        stderr += '\n[\n  null, "unrelated"\n]'
        cause = warning
    elif case in (
        "prefixed-record", "fragment", "detached", "labeled-field", "clipped-field",
        "escaped-key", "right-clipped", "detached-cut", "clipped-literal",
    ):
        output = ""
        stderr += "\n" + {
            "prefixed-record": 'Error: response [503 unavailable]: [\n  true, "unrelated"\n]',
            "fragment": 'Error: response {"message": "unrelated"',
            "detached": 'Error: "message": "unrelated",',
            "labeled-field": 'Error: response "message": "unrelated",',
            "clipped-field": 'Error: response …"message":"unrelated"}',
            "escaped-key": r'Error: "label\":text": "unrelated",',
            "right-clipped": 'Error: "message": "unrelated"…',
            "detached-cut": 'Error: response …"message":"unrelated"…',
            "clipped-literal": 'Error: "enabled": tru',
        }[case]
        cause = warning
    elif case in (
        "fatal", "braces", "quoted-path", "section",
        "status-code", "nested-section", "path-errno", "numeric-explanation",
        "direct-path", "direct-path-errno", "quoted-path-status",
    ):
        output = ""
        cause = {
            "fatal": "fatal: invalid model",
            "braces": "Error: failed to parse config {line 4}",
            "quoted-path": 'Error: failed to read "config.toml": permission denied',
            "direct-path": 'Error: "config.toml": permission denied',
            "direct-path-errno": 'Error: "config.toml": [Errno 13] Permission denied',
            "quoted-path-status": 'Error: "config.toml": [503 Service Unavailable]',
            "section": "Error: missing [profiles.lab] in config.toml",
            "status-code": "Error: request failed [503 Service Unavailable]",
            "nested-section": "Error: missing [[skills.config]] in config.toml",
            "path-errno": 'Error: failed to read "config.toml": [Errno 13] Permission denied',
            "numeric-explanation": 'Error: invalid value for "max_output_tokens": 0 is below the minimum',
        }[case]
        stderr += "\n" + cause

    _, observations, _, _ = await invoke(state, token, "contained", [(output, stderr, 1, None)])
    (result, _), = observations
    assert (result.returncode, result.failure_category, result.rate_limited) == (1, "provider_nonzero", False)
    inv = db.get_invocation_any_status(token)
    assert inv.status == ThreadInvocationStatus.FAILED
    audit, = [row["payload"] for row in db.get_audit_logs(THREAD) if row["action"] == "thread_invocation_failed"]
    assert audit["stdout_tail"] == output.replace("private-value", "[REDACTED]")[-2000:]
    assert audit["stderr_tail"] == stderr.replace("private-value", "[REDACTED]")[-2000:]
    expected = "no_callback: rc=1" + (f" — {cause}" if cause else "")
    assert audit["reason"] == inv.decline_reason == expected


@pytest.mark.parametrize("mode,separator,accept", [
    ("direct", "\r", False), ("contained", "\r", False), ("passthrough", "\r", False),
    ("direct", "\n", True), ("contained", "\r\n", True), ("contained", "\u2028", False),
])
async def test_codex_failure_pipe(conversation: Conversation, mode: str, separator: str, accept: bool) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    output = 'progress' + separator + '{"type":"turn.failed","error":{"message":"Synthetic capacity error"}}'
    launches, observations, _, _ = await invoke(state, token, mode, [(output.encode(), "", 1, None)])
    (result, _), = observations
    assert len(launches) == 1 and result.returncode == 1
    inv = db.get_invocation_any_status(token)
    audit, = [row["payload"] for row in db.get_audit_logs(THREAD) if row["action"] == "thread_invocation_failed"]
    warning = "Warning: deprecated configuration"
    assert audit["stderr_tail"] == warning + "\n" and result.human_error == warning
    assert audit["stdout_tail"] == output.replace("\r\n", "\n").replace("\r", "\n")
    assert inv.status == ThreadInvocationStatus.FAILED
    cause = "Synthetic capacity error" if accept else warning
    assert audit["reason"] == inv.decline_reason == f"no_callback: rc=1 — {cause}"


@pytest.mark.parametrize("message,stderr,category", [
    ("Synthetic capacity error", "Warning: deprecated configuration", "no_callback"),
    ("Synthetic quota error", "Warning: deprecated configuration", "no_callback"),
    ("Synthetic capacity error", "Error: quota", "infra_fail"),
])
async def test_codex_failure_signal(conversation: Conversation, message: str, stderr: str, category: str) -> None:
    from runtime.daemon.routes.threads import _responder_entry

    state, _ = conversation
    db = state.db
    token = pending(state)
    output = json.dumps({"type": "turn.failed", "error": {"message": message}})
    launches, observations, _, _ = await invoke(state, token, "direct", [(output, stderr, -9, None)])
    (result, _), = observations
    assert len(launches) == 1 and result.returncode == -9
    inv = db.get_invocation_any_status(token)
    assert inv.status == ThreadInvocationStatus.FAILED and "rc=-9" in inv.decline_reason
    audit, = [row["payload"] for row in db.get_audit_logs(THREAD) if row["action"] == "thread_invocation_failed"]
    assert audit["reason"] == f"no_callback: rc=-9 — {message}"
    entry, = db.list_invocations_for_thread_grouped_by_seq(THREAD)[inv.triggering_seq]
    responder = _responder_entry(entry)
    delivery, = db.list_reply_delivery_projections(THREAD)
    assert responder.status == "failed" and delivery.state == "retry_required"
    assert responder.decline_reason == delivery.last_terminal_reason == inv.decline_reason
    assert (responder.category, delivery.current_failure_category) == (category, category)
    assert inv.decline_reason == f"{category}: rc=-9"


@pytest.mark.parametrize("callback", [False, True])
@pytest.mark.parametrize("failure,category", [
    ("nonzero", "provider_nonzero"), ("timeout", "provider_nonzero"),
    ("expired", "provider_timeout"), ("decoder", "post_launch_contract")])
async def test_process_failure(conversation: Conversation, callback: bool, failure: str, category: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    output = {"expired": subprocess.TimeoutExpired("synthetic", 1),
              "decoder": UnicodeDecodeError("utf8", b"\xff", 0, 1, "invalid")}.get(failure, stream())
    events = []
    publish = runner._publish_invocation_event

    async def observe(*args: Any, **kwargs: Any) -> None:
        if kwargs["kind"] == "invocation_settled":
            events.append((kwargs["status"], actions(db), db.get_invocation_any_status(token).status))
        await publish(*args, **kwargs)

    with patch.object(runner, "_publish_invocation_event", observe):
        launches, observations, writes, _ = await invoke(state, token, "direct", [
            (output, failure, 1, (lambda owner: settle(db, token, "decline")) if callback else None)])
    if failure == "expired":
        assert launches[0].killed and launches[0].drain_timeout == 5
    (result, original), = observations
    assert not original and not writes and not usage_rows(db)
    assert result.failure_category == category and result.provider_launched
    assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1)
    assert "agent_session_reused" not in actions(db)
    if callback:
        assert_terminal(db, token, "decline", 4, 3)
        assert [e[0] for e in events] == ["declined"]
    else:
        status, order, saved = events[0]
        assert len(events) == 1 and status == "failed" and saved == ("timeout" if failure == "timeout" else "failed")
        assert order.index("thread_reply_wake_settled") < order.index("thread_invocation_failed")
        breaker = db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")
        assert breaker.consecutive_failures == 1 and breaker.last_failure_category == category
        delivery = db.get_reply_delivery_state(THREAD, WORKER)
        assert (delivery.acknowledged_through_seq, delivery.required_through_seq) == (1, 3)
        assert delivery.running_invocation_token is delivery.queued_invocation_token is None


@pytest.mark.parametrize("status", ["failed", "timeout"])
async def test_external_settlement(conversation: Conversation, status: str) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)

    def close(owner: ThreadPreparation) -> None:
        assert db.settle_conversational_reply(token=token, outcome=status, decline_reason="external")
        assert not owner.abort_control.token.cancelled

    _, _, writes, _ = await invoke(state, token, "contained", [(stream(), "", 0, close)])
    inv = db.get_invocation_any_status(token)
    assert (inv.status, inv.decline_reason) == (status, "external")
    assert counts(writes[0]) == UNKNOWN and len(usage_rows(db)) == 1
    assert db.get_thread_session(THREAD, WORKER) == (PROVIDER, 1)
    assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 1


@pytest.mark.parametrize("rc", [0, 1])
async def test_pending_fallback(conversation: Conversation, rc: int) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)

    def pending_after_eviction(owner: ThreadPreparation) -> None:
        assert db.get_thread_session(THREAD, WORKER) == (None, 1)
        assert actions(db).count("agent_session_evicted_fallback") == 1
        assert not usage_rows(db)

    launches, observations, writes, _ = await invoke(state, token, "contained", [
        ("", EVICT, 1, None), (stream(LOCAL), "", rc, pending_after_eviction)])
    assert [item.attempt.phase for item in launches] == ["initial", "fallback"]
    assert len(observations) == 1 and [counts(w) for w in writes] == ([] if rc else [LOCAL])
    assert db.get_thread_session(THREAD, WORKER) == (None, 1)
    inv = db.get_invocation_any_status(token)
    assert inv.status == "failed" and inv.decline_reason.startswith(f"no_callback: rc={rc}")
    breaker = db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")
    assert (breaker.last_failure_category if breaker else None) == ("provider_nonzero" if rc else None)


def test_eviction_boundaries() -> None:
    result = ExecutorResult(success=False, duration_seconds=1, session_id="runtime", returncode=1,
                            stdout_tail=EVICT, stderr_tail=EVICT)
    assert runner._classify_session_evicted("codex", result, PROVIDER)
    for extra in (0, 1):
        text = EVICT + "\n" + "x" * (1999 - len(EVICT) + extra)
        tail = replace(result, stderr_tail=text[-2000:])
        assert runner._classify_session_evicted("codex", tail, PROVIDER) == (extra == 0)
    assert not runner._classify_session_evicted("codex", result, "other")
    assert not runner._classify_session_evicted("codex", replace(result, returncode=2), PROVIDER)
    for text in ("", "prefix" + EVICT, EVICT + "!", EVICT.replace(" id ", " id\r\n"),
                 EVICT.replace(" id ", " id\n"), "401\n" + EVICT, "quota\n" + EVICT, "dns\n" + EVICT):
        assert not runner._classify_session_evicted("codex", replace(result, stderr_tail=text), PROVIDER)


@pytest.mark.parametrize("phase", ["fresh", "fallback", "nudge"])
async def test_full_prompt_trim(conversation: Conversation, phase: str) -> None:
    state, _ = conversation
    db = state.db
    token = seed(state, history=["OLD" + "界" * 175000, "RECENT"], required=["FIRST", "SECOND"],
                 resume=phase != "fresh")
    responses = []
    if phase == "fallback":
        responses.append(("", EVICT, 1, None))
    if phase == "nudge":
        responses.append((stream(), "", 0, None))
    responses.append((stream(LOCAL), "", 0, lambda owner: settle(db, token, "reply")))
    launches, _, writes, _ = await invoke(state, token, "contained", responses)
    full = launches[-1].input
    assert "Earlier optional thread history omitted" in full and "OLD" not in full
    assert all(part in full for part in ("RECENT", "FIRST", "SECOND", "messages 3 through 4"))
    assert ("LAST chance" in full) == (phase == "nudge")
    assert [counts(w) for w in writes] == ([UNKNOWN, LOCAL] if phase == "nudge" else [LOCAL])
    assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 4


@pytest.mark.parametrize("phase", ["initial", "fallback", "nudge"])
async def test_minimum_too_large(
    conversation: Conversation, phase: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    name = "build_thread_delta_prompt" if phase == "initial" else "build_thread_prompt"
    build = getattr(runner, name)
    monkeypatch.setattr(runner, name, lambda **kw: build(**kw) + "界" * 175000)
    responses = {"initial": [], "fallback": [("", EVICT, 1, None)], "nudge": [(stream(), "", 0, None)]}
    _, _, writes, _ = await invoke(state, token, "contained", responses[phase])
    inv = db.get_invocation_any_status(token)
    assert inv.status == "failed" and inv.decline_reason.startswith("prompt_too_large")
    assert bool(inv.started_at) == (phase != "initial")
    assert len(usage_rows(db)) == len(writes) == int(phase == "nudge")
    assert db.get_thread_session(THREAD, WORKER) == (None if phase == "fallback" else PROVIDER, 1)
    assert db.get_reply_delivery_state(THREAD, WORKER).acknowledged_through_seq == 1
    assert not db.get_thread_reply_breaker(THREAD, WORKER, "codex:default:3:900")


async def test_custom_and_task_controls(conversation: Conversation) -> None:
    state, _ = conversation
    db = state.db
    token = pending(state)
    inv = db.get_pending_invocation(token)
    profile = executor_registry.ExecutorProfile(name="codex-local", kind="custom",
        workspace_adapter_id="codex", command_adapter_id="custom-adapter:synthetic")
    registry = executor_registry.get_registry()
    parsed = executors._parse_codex_usage(stream())
    registry.register_custom_profile(profile)
    try:
        assert registry.get_profile(profile.name) == profile
        assert profile.name not in runner._RESUME_CAPABLE_EXECUTORS
        result = ExecutorResult(success=True, duration_seconds=0, session_id="custom", token_usage=parsed)
        runner._persist_thread_token_usage(state, inv=inv, result=result, executor_name=profile.name,
                                           resumed=False, invocation_token=token)
    finally:
        registry.unregister_custom_profile(profile.name)
    for sid in ("ordinary", "recovery"):
        db.insert_session_token_usage("synthetic-task", WORKER, sid, "codex", parsed)
    rows = usage_rows(db)
    assert [row["scope_type"] for row in rows] == ["thread", "task", "task"]
    assert [tuple(row[k] for k in FIELDS) for row in rows] == [HISTORY] * 3


async def test_card_compaction(conversation: Conversation) -> None:
    state, _ = conversation
    pending(state)
    message = state.db.get_thread_message_by_seq(THREAD, 3)
    ref = dict(task_id="TASK-1", status="completed", href="/reference")
    card = dict(selected=ref, root=ref, summary="界" * 175000)
    plain = runner._render_message(message)
    for spare in (0, 512):
        size = 524288 - len((runner._SESSION_LIFETIME_PREAMBLE + plain).encode()) - spare
        prompt = runner._prompt_with_history("x" * size, "", [message], {message.id: card}, source="thread history")
        assert plain.split("---")[0].strip() in prompt and "summary" not in prompt
        assert ("/reference" in prompt) == bool(spare)


async def test_capacity_preserves_reply_breaker(conversation: Conversation) -> None:
    """Even with host room, only the due probe can close this reply episode."""
    from datetime import timedelta

    state, _ = conversation
    db = state.db
    token = pending(state, False)
    pair = dict(thread_id=THREAD, agent_name=WORKER, executor_key="codex:default:3:900")
    for _ in range(3):
        episode = db.record_thread_reply_breaker_failure(
            **pair, invocation_token=uuid.uuid4().hex, failure_category="provider_nonzero",
            threshold=3, cooldown_seconds=900)
    assert episode.state == "open"
    launches, *_ = await invoke(state, token, "contained", [])
    assert not launches and db.get_invocation_any_status(token).decline_reason == "breaker_open"
    delivery = db.get_reply_delivery_state(THREAD, WORKER)
    assert delivery.required_through_seq > delivery.acknowledged_through_seq
    assert not db.mint_due_thread_reply_breaker_probes()
    due = datetime.now(timezone.utc) + timedelta(seconds=901)
    probe, = db.mint_due_thread_reply_breaker_probes(now=due)
    assert db.mint_due_thread_reply_breaker_probes(now=due) == [probe]
    assert db.get_thread_reply_breaker(**pair).state == "probe"
    for index in range(2):
        token = arrival(db) if index else probe.invocation_token
        launches, *_ = await invoke(state, token, "contained", [
            (stream(), "", 0, lambda owner: settle(db, token, "decline"))])
        assert len(launches) == 1
        assert db.get_thread_reply_breaker(**pair).state == "closed"
