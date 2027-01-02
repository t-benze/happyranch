"""GH-1852 focused ASGI/SQLite checks; no lifespan, provider or live org."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import ExitStack, asynccontextmanager, closing, contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from cli.commands import tasks as cli_tasks
from runtime.daemon.__main__ import _sweep_on_startup
from runtime.daemon.org_state import OrgState
from runtime.daemon.queue import TaskQueue
from runtime.infrastructure.kb_store import KBStore
from runtime.models import (JobRecord, JobStatus, TaskRecord, TaskStatus, TokenUsage,
                            ThreadInvocationPurpose, ThreadMessageKind, ThreadRecord)
from runtime.orchestrator.active_authority_policy import ActivePolicySnapshot
from runtime.orchestrator.executors import ExecutorResult, _CodexOrigin
from runtime.orchestrator.run_step import (_maybe_post_thread_escalation,
                                          _maybe_post_thread_followup, run_step_impl)
from runtime.orchestrator.task_pause import current_invocation
from runtime.platform.session_backend import Receipt, CleanupStatus
from scripts.test_agent_retirement import PREFIX, fixture

THREAD = "THR-dispatch"
PREDECESSOR = "TASK-001"
OrgClient = tuple[OrgState, httpx.AsyncClient]


@pytest.fixture
async def org_client(tmp_path: Path) -> AsyncIterator[OrgClient]:
    async with fixture(tmp_path / "org") as (org, client):
        org.db.insert_thread(ThreadRecord(id=THREAD, subject="Synthetic continuation"))
        for agent in ("manager", "keeper"):
            org.db.add_thread_participant(THREAD, agent, added_by="founder")
        org.orchestrator.attach_thread_queue(org.thread_queue, asyncio.get_running_loop(), rediscover=False)
        yield org, client


def seed(org: OrgState, *, dispatcher: str | None = "keeper", linked: bool = True,
         revisit: bool = False) -> None:
    if revisit:
        org.db.insert_task(TaskRecord(id="TASK-original", brief="Synthetic original",
            status=TaskStatus.FAILED, dispatched_from_thread_id=THREAD))
    org.db.insert_task(TaskRecord(id=PREDECESSOR, brief="Synthetic escalation",
        team="retiring", assigned_agent="manager", status=TaskStatus.ESCALATED,
        dispatched_from_thread_id=THREAD if linked else None,
        revisit_of_task_id="TASK-original" if revisit else None))
    if dispatcher is not None:
        org.orchestrator._audit.log_thread_dispatch(THREAD,
            task_id="TASK-original" if revisit else PREDECESSOR,
            dispatcher=dispatcher, target_agent="manager", team="retiring")


def invocation(org: OrgState) -> str:
    seq = org.db.append_thread_message(thread_id=THREAD, speaker="founder",
        kind=ThreadMessageKind.MESSAGE, body_markdown="Synthetic resolution instruction")
    return org.db.mint_thread_invocation(thread_id=THREAD, agent_name="manager",
        triggering_seq=seq, purpose=ThreadInvocationPurpose.REPLY).invocation_token


async def supersede(org: OrgState, client: httpx.AsyncClient, *, task_id: str = PREDECESSOR,
                    token: str | None = None, actor: str = "founder") -> str:
    if token is not None:
        response = await client.post(f"{PREFIX}/threads/{THREAD}/resolve-escalation", json={
            "task_id": task_id, "decision": "supersede", "brief": "Synthetic successor",
            "invocation_token": token, "dispatcher": "manager", "rationale": "Synthetic fix"})
    else:
        response = await client.post(f"{PREFIX}/tasks/{task_id}/resolve-escalation", json={
            "decision": "supersede", "brief": "Synthetic successor", "actor": actor})
    assert response.status_code == 200, response.text
    assert response.json()["new_status"] == "superseded"
    return next(row["payload"]["successor_root"] for row in org.db.get_audit_logs(task_id)
                if row["action"] == "escalation_superseded")


def dispatch_rows(org: OrgState, task_id: str) -> list[dict]:
    return [row for row in org.db.get_audit_logs_by_action("thread_dispatch")
            if row["payload"]["task_id"] == task_id]


def assert_dispatch(org: OrgState, successor: str, dispatcher: str, predecessor: str = PREDECESSOR) -> None:
    rows = dispatch_rows(org, successor)
    assert len(rows) == 1
    assert rows[0]["task_id"] == THREAD and rows[0]["agent"] == dispatcher
    assert rows[0]["payload"] == {"task_id": successor, "dispatcher": dispatcher,
        "target_agent": "manager", "team": "retiring", "superseded_task_id": predecessor}
    assert org.db.get_task(successor).revisit_of_task_id is None


async def assert_event(org: OrgState, task_id: str, kind: str, status: str, dispatcher: str) -> None:
    messages = [message for message in org.db.list_thread_messages(THREAD)
                if message.system_payload and message.system_payload.get("task_id") == task_id
                and message.system_payload.get("kind_tag") == kind]
    assert len(messages) == 1
    message = messages[0]
    assert message.kind == ThreadMessageKind.SYSTEM and message.speaker == dispatcher
    assert message.system_payload["status"] == status
    assert message.system_payload["original_task_id"] == task_id
    invs = org.db.execute("SELECT * FROM thread_invocations WHERE thread_id=? AND triggering_seq=?",
                          (THREAD, message.seq)).fetchall()
    assert len(invs) == 1
    assert invs[0]["agent_name"] == dispatcher and invs[0]["purpose"] == "task_followup"
    assert invs[0]["status"] == "pending"
    # Observe delivery at the real queue boundary, without starting a provider.
    tokens = []
    while org.thread_queue.size:
        job = await org.thread_queue.get()
        tokens.append(job.invocation_token)
    assert invs[0]["invocation_token"] in tokens


@pytest.mark.parametrize("resolver", ["thread", "founder", "agent"])
async def test_successor_escalation_dispatcher(org_client: OrgClient, resolver: str) -> None:
    org, client = org_client
    seed(org)
    successor = await supersede(org, client, token=invocation(org) if resolver == "thread" else None,
                                actor="manager" if resolver == "agent" else "founder")
    dispatcher = "keeper" if resolver == "founder" else "manager"
    org.db.update_task(successor, status=TaskStatus.ESCALATED)
    await asyncio.to_thread(_maybe_post_thread_escalation, org.orchestrator, successor,
                            reason="Synthetic successor blocker")
    await assert_event(org, successor, "task_escalated", "escalated", dispatcher)
    assert_dispatch(org, successor, dispatcher)


@pytest.mark.parametrize("status", [TaskStatus.COMPLETED, TaskStatus.FAILED,
                                    TaskStatus.SUPERSEDED, TaskStatus.CANCELLED])
async def test_successor_terminal_followup(org_client: OrgClient, status: TaskStatus) -> None:
    org, client = org_client
    seed(org)
    successor = await supersede(org, client, token=invocation(org))
    org.db.update_task(successor, status=status)
    await asyncio.to_thread(_maybe_post_thread_followup, org.orchestrator, successor,
                            status=status, auto_revisit_spawned=False)
    kind = "task_failed" if status in (TaskStatus.FAILED, TaskStatus.CANCELLED) else "task_completed"
    await assert_event(org, successor, kind, status.value, "manager")


async def test_chained_supersede_and_replay(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    token = invocation(org)
    successor = await supersede(org, client, token=token)
    org.db.update_task(successor, status=TaskStatus.ESCALATED)
    latest = await supersede(org, client, task_id=successor, token=token)
    await asyncio.sleep(0)  # Deliver run_coroutine_threadsafe publications.
    await asyncio.sleep(0)
    await assert_event(org, successor, "task_completed", "superseded", "manager")
    assert_dispatch(org, latest, "manager", successor)
    before = tuple(org.db._conn.iterdump())
    assert await supersede(org, client, task_id=successor, token=token) == latest
    assert tuple(org.db._conn.iterdump()) == before
    inv = org.db.get_pending_invocation(token)
    assert inv is not None and inv.dispatched_task_id is None
    assert org.db.execute("SELECT * FROM thread_invocation_dispatches").fetchall() == []
    org.db.update_task(latest, status=TaskStatus.COMPLETED)
    await asyncio.to_thread(_maybe_post_thread_followup, org.orchestrator, latest,
                            status=TaskStatus.COMPLETED, auto_revisit_spawned=False)
    await assert_event(org, latest, "task_completed", "completed", "manager")


async def test_founder_inherits_revisit_origin(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org, revisit=True)
    successor = await supersede(org, client)
    assert_dispatch(org, successor, "keeper")


@pytest.mark.parametrize("case", ["unresolved", "founder-row", "unlinked"])
async def test_no_invented_dispatcher(org_client: OrgClient, case: str) -> None:
    org, client = org_client
    seed(org, dispatcher=None if case == "unresolved" else "founder" if case == "founder-row" else "keeper",
         linked=case != "unlinked")
    successor = await supersede(org, client, actor="manager" if case == "unlinked" else "founder")
    assert dispatch_rows(org, successor) == []


async def test_dispatch_audit_failure_rolls_back_supersession(org_client: OrgClient,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    org, client = org_client
    seed(org)
    token = invocation(org)
    before = tuple(org.db._conn.iterdump())
    insert = org.db.insert_audit_log_uncommitted

    def fail_dispatch(*args: Any, **kwargs: Any) -> int:
        if kwargs.get("action") == "thread_dispatch":
            assert org.db._conn.in_transaction
            raise RuntimeError("Synthetic dispatch audit failure")
        return insert(*args, **kwargs)

    monkeypatch.setattr(org.db, "insert_audit_log_uncommitted", fail_dispatch)
    with pytest.raises(RuntimeError, match="Synthetic dispatch audit failure"):
        await supersede(org, client, token=token)
    assert tuple(org.db._conn.iterdump()) == before


@pytest.mark.parametrize("old_status", [TaskStatus.ESCALATED, TaskStatus.COMPLETED])
async def test_no_retroactive_surfacing(org_client: OrgClient, old_status: TaskStatus) -> None:
    org, client = org_client
    seed(org)
    # An already-created continuation root from the old writer has no dispatch row.
    org.db.insert_task(TaskRecord(id="TASK-old", brief="Synthetic historical continuation",
        status=old_status, team="retiring", assigned_agent="manager",
        dispatched_from_thread_id=THREAD))
    org.db.insert_task(TaskRecord(id="TASK-old-predecessor", brief="Synthetic historical predecessor",
        status=TaskStatus.SUPERSEDED, dispatched_from_thread_id=THREAD))
    org.orchestrator._audit.log_escalation_superseded("TASK-old-predecessor", successor_root="TASK-old",
        prior_block_kind="escalated", actor="founder")
    org.orchestrator.attach_thread_queue(org.thread_queue, asyncio.get_running_loop())
    successor = await supersede(org, client, token=invocation(org))
    org.db.update_task(successor, status=TaskStatus.ESCALATED)
    await asyncio.to_thread(_maybe_post_thread_escalation, org.orchestrator, successor, reason="New event")
    await assert_event(org, successor, "task_escalated", "escalated", "manager")
    assert dispatch_rows(org, "TASK-old") == []
    assert not any(message.system_payload and message.system_payload.get("task_id") == "TASK-old"
                   for message in org.db.list_thread_messages(THREAD))


# THR-460. The client bridge runs the actual CLI in the executor thread.
# Only the transport and external launch/delivery are local to this fixture.
def escalation(zh: bool = False) -> dict:
    parts = (["TASK-102 计时检查于 03:40 失败。", "三个作业缺少数据。", "只获准重跑已证实超时的作业。",
              "将五个作业的上限提高到六个吗？", "建议在原时限内补跑一次。"] if zh else
             ["TASK-102 failed at 03:40. Timing capture stopped.", "Three jobs need timing evidence.",
              "Only proven timing misses are authorized.", "Raise the five-job limit to six?",
              "I recommend one replacement within the existing time budget."])
    details = dict(zip(("trigger", "blocked_work", "authority_gap", "decision_requested", "recommendation"), parts))
    return dict(decision=dict(action="escalate", escalation=details),
                output_summary="\n".join(parts[3:]) + "\n\n" + ("背景" if zh else "Context"))


def callback(
    client: httpx.AsyncClient, loop: asyncio.AbstractEventLoop, path: Path | None, slug: str,
    agent: str, sid: str, *, cli: bool = False, **payload: Any) -> httpx.Response:
    url = f"/api/v1/orgs/{slug}/tasks/{PREDECESSOR}/completion"
    responses = []

    def post(endpoint: str, **kwargs: Any) -> httpx.Response:
        assert endpoint == url
        response = asyncio.run_coroutine_threadsafe(client.post(endpoint, **kwargs), loop).result(timeout=10)
        responses.append(response)
        return response

    body = dict(session_id=sid, agent=agent, confidence=90, status="completed") | payload
    if not cli:
        return post(url, json=body)
    body["summary"] = body.pop("output_summary")
    assert path is not None
    path.write_text(json.dumps(dict(body, task_id=PREDECESSOR)))
    out = StringIO()
    code = 0
    with patch.object(cli_tasks.OpcClient, "from_env", return_value=SimpleNamespace(post=post)), redirect_stdout(out):
        try:
            cli_tasks.cmd_report_completion(SimpleNamespace(org=slug, from_file=str(path)))
        except SystemExit as exc:
            code = exc.code
    response, = responses
    assert code == (0 if response.is_success else 1), out.getvalue()
    if response.status_code == 400:
        assert "decision.escalation" in out.getvalue()
        if body["confidence"] == 101:
            assert "confidence" in out.getvalue()
    return response


async def launch_step(
    org: OrgState,
    agent: str, send: Callable[[str], None],
    *, rc: int | str | None = 0, metadata: dict | None = None, recover: bool = False,
    stale: bool = False, first_host_attempt: bool = False, tid: str = PREDECESSOR,
    bound: bool = False, original_job: str | None = None) -> tuple[str, list[dict]]:
    orch = org.orchestrator
    launches, notices = [], []

    def launch(
        task_id: str, owner: str, prompt: str, *, runtime_session_id: str, **kwargs: Any) -> tuple[ExecutorResult, Any]:
        invocation = current_invocation()
        assert invocation.session_id == runtime_session_id and owner == agent

        recovery = kwargs.get("recovery", False)
        invocation.codex_original = recover and not recovery

        def publish() -> bool:
            cancelled = org.sessions._set_active_locked(task_id, agent, runtime_session_id,
                                                         org_slug=org.slug, recovery=recovery)
            if recovery:
                with org.sessions._lock:
                    org.sessions._recovery_deadlines[runtime_session_id] = invocation.recovery_deadline
            return cancelled

        invocation.publish_binding = publish
        if bound:
            from runtime.orchestrator.active_authority_policy import (
                _persist_session_policy_binding_uncommitted, load_session_policy_binding)
            assert recover and agent == "manager"
            snapshot = active_policy(org)
            # Recovery reuses the invocation but admits a new SID.
            invocation.admission_effects = lambda: _persist_session_policy_binding_uncommitted(
                db=org.db, task_id=task_id, session_id=runtime_session_id, agent_name=agent,
                snapshot=snapshot, provider_id="codex", executor_kind="codex", model_id="default")
        if first_host_attempt:
            invocation.retry_attempt(boundary="host", ordinal=0, budget=0, schedule=())
        assert invocation.commit()
        if bound:
            binding = load_session_policy_binding(db=org.db, task_id=task_id, session_id=runtime_session_id,
                                                  agent_name=agent)
            assert binding["mode"] == "v2" and binding["executor_kind"] == "codex"
        if not recovery:
            with invocation.store.writer(task_id) as (_, row):
                invocation._entry(row)["context"]["cleanup"] = {"suffix_lines": []}
                invocation.store.save_journal_uncommitted(row)
            invocation.price_launch()
        invocation.started(987654)
        launches.append(runtime_session_id)
        try:
            if original_job and not recovery:
                add_job(org.db, original_job, owner=agent, task=task_id)
            if recovery:
                assert kwargs["resume_session_id"] == "provider-origin"
                assert kwargs["origin_runtime_session_id"] == launches[0]
            if not recover or recovery:
                send(runtime_session_id)
        except Exception as exc:
            pytest.fail(f"callback failed: {exc!r}")
        finally:
            invocation.host_terminal(SimpleNamespace(
                request=SimpleNamespace(org=org.slug, invocation_kind="task", logical_id=task_id,
                                        agent_id=agent, retry_attempt=0, executor_profile="synthetic", enqueued_at=None),
                receipt=Receipt("synthetic", "success", CleanupStatus.CLEAN, 0, True, 1),
                cleanup_error=None, terminal_reason=SimpleNamespace(value="exited"), attempt=1))
            org.sessions.clear_if_active_session(task_id, agent, runtime_session_id)
        code = 0 if recover and not recovery else rc
        if code == "raise":
            raise RuntimeError("provider error")
        result = ExecutorResult(success=code == 0, returncode=code, duration_seconds=1, session_id=runtime_session_id,
                                provider_launched=True, token_usage=TokenUsage(input_tokens=11, output_tokens=7))
        result.task_executor = "codex" if recover else "claude"
        if recover and not recovery:
            result.task_executor = "codex"
            result.agent_session_id = "provider-origin"
            result._codex_origin = _CodexOrigin(org.slug, task_id, agent, runtime_session_id, None)
        return result, None if stale else orch._read_completion_from_db(task_id, agent, runtime_session_id)

    with patch.object(orch, "_run_agent", launch), patch.object(orch, "notify_escalated", lambda **kw: notices.append(kw)):
        await asyncio.to_thread(run_step_impl, orch, tid, metadata)
    assert len(launches) == 1 + recover, launches
    if rc != "raise":
        usage = org.db.fetch_all_readonly("SELECT session_id, input_tokens, output_tokens FROM session_token_usage")
        assert sorted(tuple(r) for r in usage if r[0] in launches) == sorted((sid, 11, 7) for sid in launches)
    return launches[-1], notices


@pytest.mark.parametrize("agent,cli", [("worker", True), ("manager", False), ("worker", False), ("manager", True)])
async def test_root_escalation_request_only(tmp_path: Path, agent: str, cli: bool) -> None:
    slug = "alpha" if cli else "beta"
    loop = asyncio.get_running_loop()
    other_slug = "beta" if cli else "alpha"
    async with fixture(tmp_path / slug, slug=slug, second_slug=other_slug) as (org, client):
        other = client._transport.app.state.daemon.orgs[other_slug]
        org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent=agent, team="retiring", brief="Timing"))
        if cli:
            target = org.root / f"org/agents/{agent}.md"
            executor = "codex" if agent == "worker" else "opencode"
            target.write_text(target.read_text().replace("executor: claude", "executor: " + executor))
        valid = escalation(zh=agent == "worker" and not cli)
        fields = valid["decision"]["escalation"]
        question = fields["decision_requested"]
        cause = "\n".join(fields[key] for key in ("trigger", "blocked_work", "authority_gap"))

        def send(sid: str) -> None:
            def submit(**body: Any) -> httpx.Response:
                return callback(client, loop, tmp_path / "report.json", slug, agent, sid, cli=cli, **body)

            active_root(other, sid=sid, agent=agent)
            bad = submit(decision=dict(action="escalate", reason=question), output_summary=question)
            assert bad.status_code == 400, bad.text
            assert bad.json()["detail"]["code"] == "invalid_escalation"
            assert question not in bad.text
            assert org.sessions.get_active(PREDECESSOR, agent) == sid
            assert org.db.get_latest_task_result(PREDECESSOR, agent, sid) is None
            assert not audit(other, "escalation_refused")
            assert callback(client, loop, None, other_slug, agent, sid, **escalation(zh=not (agent == "worker" and not cli))).status_code == 200
            assert org.sessions.get_active(PREDECESSOR, agent) == sid
            assert submit(**valid).status_code == 200
            assert org.sessions.get_active(PREDECESSOR, agent) is None

        sid, notices = await launch_step(org, agent, send, rc=1 if cli else "raise", stale=True)
        row = org.db.get_latest_task_result(PREDECESSOR, agent, sid)
        assert row["output_summary"] == valid["output_summary"]
        decision = json.loads(row["decision_json"])
        assert decision["reason"] == cause and decision["escalation"] == fields
        assert json.loads(other.db.get_latest_task_result(PREDECESSOR, agent, sid)["decision_json"])["reason"] != cause
        logs = org.db.get_audit_logs(PREDECESSOR)
        step, = [r["payload"] for r in logs if r["action"] == "orchestration_step"]
        assert step["decision"]["escalation"] == fields
        assert [r["payload"]["reason"] for r in logs if r["action"] == "escalation"] == [cause]
        assert org.db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
        assert len(notices) == 1
        detail = await client.get(f"/api/v1/orgs/{slug}/tasks/{PREDECESSOR}")
        shown = detail.json()["escalation_reason"]
        assert shown["primary"] == cause
        assert shown["decision_requested"] == question
        assert shown["recommendation"] == fields["recommendation"]


def malformed() -> dict:
    value = escalation()
    del value["decision"]["escalation"]["authority_gap"]
    return value


def audit(org: OrgState, action: str) -> list[dict]:
    return [r for r in org.db.get_audit_logs(PREDECESSOR) if r["action"] == action]


def assert_automatic(org: OrgState, sid: str) -> None:
    task = org.db.get_task(PREDECESSOR)
    assert task.status == TaskStatus.ESCALATED and task.completed_at is None and task.block_kind is None
    assert task.current_session_id == sid
    assert not org.db.get_task_results(PREDECESSOR) and not audit(org, "completion_report")
    refusal, = audit(org, "escalation_refused")
    assert refusal["payload"] == dict(session_id=sid, step=1, fields=["decision.escalation.authority_gap"])
    event, = audit(org, "escalation")
    assert event["payload"]["refusal_audit_id"] == refusal["id"]
    assert task.note == event["payload"]["reason"]
    assert refusal["timestamp"] in task.note and "authority_gap" in task.note and "TASK-102" not in task.note
    hook, = audit(org, "authority_hook")
    assert hook["payload"]["outcome"] == "not_applicable"
    assert hook["payload"]["causal_escalation_audit_id"] == event["id"]
    assert not audit(org, "authority_policy_v2_result_stage")


@pytest.mark.parametrize("recover,rc", [(False, 0), (False, 1), (False, None), (False, "raise"),
                                        (True, 0), (True, 1), (True, None),
                                        (True, "restart"), (False, "handoff"), (False, "bound"), (False, "native"),
                                        (False, "worker-boot"), (False, "worker-live"), (False, "worker-held"),
                                        (False, "manager-live"), (False, "manager-held")])
async def test_refused_close_and_continue(tmp_path: Path, recover: bool, rc: int | str | None) -> None:
    loop = asyncio.get_running_loop()
    async with fixture(tmp_path / "org") as (org, client):
        db = org.db
        owner = org.root / "org/agents/worker.md"
        owner.write_text(owner.read_text().replace("executor: claude", "executor: codex"))
        periodic = rc in ("worker-live", "worker-held", "manager-live", "manager-held")
        bound = rc in ("bound", "native", "manager-live", "manager-held")
        host = bound or periodic or rc == "worker-boot"
        agent = "manager" if bound else "worker"
        db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent=agent, team="retiring", brief="Timing"))
        crash = host or rc in ("restart", "handoff")

        def snapshot() -> None:
            # Freeze the actual SQLite image before normal provider/journal unwind.
            with db._lock, closing(sqlite3.connect(tmp_path / "cut.db")) as destination:
                db._conn.backup(destination)

        def send(sid: str) -> None:
            if host:
                org.orchestrator._audit.log_session_start(PREDECESSOR, agent, "synthetic",
                    session_id=sid, invocation_purpose="manager_decision" if bound else "worker_execution")
            if bound:
                bind_policy(org, sid)
            def post(body: dict) -> httpx.Response:
                return callback(client, loop, tmp_path / "report.json", org.slug, agent, sid, **body)

            first = post(malformed())
            assert first.status_code == 400 and "authority_gap" in first.text
            assert org.sessions.get_active(PREDECESSOR, agent) == sid
            if rc == "restart" or host:
                db.update_task(PREDECESSOR, executor_pid=987654)
                snapshot()
            if recover:
                assert post(escalation()).status_code == 409
            else:
                for body in [malformed(), dict(decision=dict(action="done"), output_summary="switch"),
                             dict(decision=dict(action="delegate", agent="worker"), output_summary="switch"),
                             dict(output_summary="switch")]:
                    assert post(body).status_code == 400
            assert len(audit(org, "escalation_refused")) == 1

        if crash:
            from runtime.orchestrator import run_step
            original = run_step._surface_invalid_escalation

            def at_handoff(*args: Any) -> None:
                if rc == "handoff":
                    snapshot()
                original(*args)

            with patch.object(run_step, "_surface_invalid_escalation", at_handoff):
                sid, notices = await launch_step(org, agent, send, recover=recover, first_host_attempt=host)
            with db._lock, closing(sqlite3.connect(tmp_path / "cut.db")) as cut:
                journal = json.loads(cut.execute("SELECT admission_journal_json FROM task_pause_controls").fetchone()[0])
                assert not journal["entries"][0]["context"].get("producer_settled")
                cut.backup(db._conn)
            org = reopen(org, client)
            db = org.db
            store = db._task_pause_store
            with db._lock:
                entry, = store.row_uncommitted(PREDECESSOR)["journal"]["entries"]
                assert entry["session_id"] == sid
                if rc != "handoff":
                    assert not entry["context"].get("producer_settled")
            async def sweep(dead: bool) -> None:
                with patch("runtime.orchestrator.task_pause.os.kill", side_effect=ProcessLookupError if dead else None):
                    await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, org.orchestrator)

            with patch.object(org.orchestrator, "notify_escalated") as notice:
                if host:
                    assert entry["retry"]["ordinal"] == 0 and entry["retry"]["boundary"] == "host"
                    assert not audit(org, "escalation")
                if periodic:
                    from runtime.daemon.zombie_reaper import _sweep_org_zombies, FLAG_TTL_NO_FINGERPRINT_SECONDS
                    now = datetime.now(timezone.utc)
                    db.update_task(PREDECESSOR, last_heartbeat=(now-timedelta(days=1)).isoformat())

                    async def tick(seconds: int, dead: bool = True) -> None:
                        with patch("runtime.orchestrator.task_pause.os.kill", side_effect=ProcessLookupError if dead else None):
                            await asyncio.to_thread(_sweep_org_zombies, db, now=now+timedelta(seconds=seconds),
                                uptime=1000, warm_up_seconds=0, orchestrator=org.orchestrator)

                    held = rc in ("worker-held", "manager-held")
                    if held:
                        store.control(PREDECESSOR, held=True, expected_generation=0, actor="founder", sessions=org.sessions)
                    await sweep(held)
                    await tick(0, dead=held)
                    assert db.get_task(PREDECESSOR).zombie_flagged_at is None and not notice.called
                    if held:
                        store.control(PREDECESSOR, held=False, expected_generation=1, actor="founder", sessions=org.sessions)
                    # An otherwise identical later attempt cannot acquire
                    # this refusal-only death path. Restore the original cut.
                    if not held:
                        with store.writer(PREDECESSOR) as (_, control):
                            current, = control["journal"]["entries"]
                            retry = dict(current["retry"])
                            current["retry"].update(ordinal=1, budget=1, schedule=[0])
                            store.save_journal_uncommitted(control)
                        await tick(0)
                        await tick(FLAG_TTL_NO_FINGERPRINT_SECONDS)
                        assert db.get_task(PREDECESSOR).zombie_flagged_at is None and not notice.called
                        with store.writer(PREDECESSOR) as (_, control):
                            current, = control["journal"]["entries"]
                            current["retry"] = retry
                            store.save_journal_uncommitted(control)
                    await tick(1)
                    assert db.get_task(PREDECESSOR).zombie_flagged_at == now+timedelta(seconds=1)
                    await tick(FLAG_TTL_NO_FINGERPRINT_SECONDS)
                    assert not audit(org, "escalation") and not notice.called
                    await tick(FLAG_TTL_NO_FINGERPRINT_SECONDS + 1)
                    assert_automatic(org, sid)
                    await tick(2 * FLAG_TTL_NO_FINGERPRINT_SECONDS)
                elif bound:
                    await sweep(False)
                    assert not audit(org, "escalation")
                    store.control(PREDECESSOR, held=True, expected_generation=0, actor="founder", sessions=org.sessions)
                    await sweep(True)
                    assert not audit(org, "escalation")
                    store.control(PREDECESSOR, held=False, expected_generation=1, actor="founder", sessions=org.sessions)
                if rc == "native":
                    from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
                    from runtime.infrastructure.host_cleanup_store import HostCleanupRecord
                    from runtime.infrastructure.thread_admission import PreviousDaemonProof
                    template = HostCleanupRecord.parse((Path(__file__).parent / "fixtures/task-host-cleanup.json").read_bytes())
                    boundary, = audit(org, "task_native_launch_boundary")
                    native = template.owner.model_copy(update=dict(org=org.slug, database=str(Path(db.db_path).resolve()),
                        session_id=sid, agent_id=agent, preparation_id=entry["id"],
                        attempt_id=boundary["payload"]["attempt_id"]))
                    record = template.model_copy(update=dict(owner=native, remembered_processes=template.target.original_processes))
                    proof = PreviousDaemonProof(proven=True, transition_boot=False,
                        reason="earlier_lock_holders_gone", previous_pid=None)
                    publisher = TaskCleanupPublisher(org, native.runtime, proof)
                    publisher.capture_boundary()
                    assert publisher.publish(record, record.latest_observation) is False
                    assert_automatic(org, sid)
                if not periodic:
                    await sweep(True)
                    await sweep(True)
                assert_automatic(org, sid)
                assert notice.call_count == int(rc != "handoff")
            with db._lock:
                entry, = store.row_uncommitted(PREDECESSOR)["journal"]["entries"]
                assert entry["phase"] == "unknown" and entry["context"].get("producer_settled")
                assert entry["context"]["execution_unknown"]
        elif recover and rc is None:
            import runtime.infrastructure.db.tasks as task_store
            before = send
            with patch.object(task_store, "datetime", wraps=datetime) as wall:
                wall.now.side_effect = datetime.now
                def at_timeout(sid: str) -> None:
                    before(sid)
                    claim = db.get_claimed_task_completion_recovery(task_id=PREDECESSOR, agent="worker")
                    expiry = datetime.fromisoformat(claim["expires_at"])
                    assert datetime.now(timezone.utc) < expiry
                    wall.now.side_effect = lambda tz: expiry
                sid, notices = await launch_step(org, "worker", at_timeout, rc=None, recover=True)
        else:
            sid, notices = await launch_step(org, "worker", send, rc=rc, recover=recover)
        assert_automatic(org, sid)
        assert len(notices) == 1 and not notices[0]["last_summary"]
        rows = db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")
        if not recover:
            assert not rows
            if not crash:
                return
        if recover:
            receipt, = rows
            if rc is None:
                assert receipt["state"] == "expired" and receipt["settled_at"] >= receipt["expires_at"]
                await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, org.orchestrator)
                assert dict(db.fetch_one_readonly("SELECT * FROM task_completion_recoveries")) == dict(receipt)
                return
            assert receipt["state"] == ("restart_settled" if crash else "superseded") and receipt["recovery_session_id"] == sid
            assert receipt["accepted_result_id"] is None and receipt["accepted_result_session_id"] is None
            assert datetime.fromisoformat(receipt["expires_at"]) - datetime.fromisoformat(receipt["claimed_at"]) == timedelta(seconds=120)
            stale = [receipt["origin_session_id"], sid]
            for old in stale:
                assert not db.completion_recovery_callback_allowed(
                    task_id=PREDECESSOR, agent="worker", session_id=old, now=receipt["settled_at"])
        else:
            stale = [sid]
        with patch("runtime.daemon.routes.tasks.enqueue_task") as enqueue:
            resolved = await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/resolve-escalation",
                json=dict(decision="continue", actor="founder", rationale="Collect evidence"))
            assert resolved.status_code == 200, resolved.text
        assert db.get_task(PREDECESSOR).status == TaskStatus.PENDING and len(audit(org, "escalation_resolved")) == 1
        assert enqueue.call_count == 1
        org = reopen(org, client)
        db = org.db
        queue = TaskQueue()
        await asyncio.to_thread(_sweep_on_startup, db, queue, org.slug, org.orchestrator)
        slug, tid, meta = queue._queue.get_nowait()
        assert (slug, tid) == (org.slug, PREDECESSOR) and not meta and queue._queue.empty()

        def readmitted(new: str) -> None:
            task = db.get_task(PREDECESSOR)
            assert task.orchestration_step_count == 2 and task.status == TaskStatus.IN_PROGRESS
            assert task.zombie_flagged_at is None  # The prior producer's TTL cannot follow Continue.
            assert new == task.current_session_id and new not in stale
            for old in stale:
                probe = callback(client, loop, None, org.slug, agent, old, **escalation())
                assert probe.status_code == 409 and probe.json()["detail"]["code"] == "session_mismatch"
            assert org.sessions.get_active(PREDECESSOR, agent) == new
            assert not db.get_task_results(PREDECESSOR) and len(audit(org, "escalation")) == 1

        await launch_step(org, agent, readmitted, metadata=meta)


def reopen(org: OrgState, client: httpx.AsyncClient) -> OrgState:
    """Reopen only this disposable fixture. Keep the ASGI app on the new binding."""
    state = client._transport.app.state.daemon
    assert state.orgs[org.slug] is org
    org.close()
    fresh = OrgState.load(slug=org.slug, root=org.root, settings=org.orchestrator._settings)
    state.orgs[org.slug] = fresh
    fresh.bind_authority_v2_owner()
    assert fresh.authority_v2_origin_boot_id != org.authority_v2_origin_boot_id
    assert fresh.sessions.get_active(PREDECESSOR, "worker") is None
    fresh.orchestrator.attach_thread_queue(fresh.thread_queue, asyncio.get_running_loop(), rediscover=False)
    return fresh


def active_root(org: OrgState, tid: str = PREDECESSOR, sid: str = "original", agent: str = "worker", **kw: Any) -> None:
    org.db.insert_task(TaskRecord(id=tid, assigned_agent=agent, team="retiring", brief="Timing",
        current_session_id=sid, orchestration_step_count=1, status=TaskStatus.IN_PROGRESS, **kw))
    org.sessions.set_active(tid, agent, sid, org_slug=org.slug)


def claim_recovery(org: OrgState, *, expired: bool = False) -> dict:
    now = datetime.now(timezone.utc) - timedelta(seconds=120 if expired else 0)
    ids = dict(task_id=PREDECESSOR, agent="worker", origin_session_id="original", recovery_session_id="recovery")
    assert org.db.claim_task_completion_recovery(**ids, provider_session_id="provider-origin",
        claimed_at=now.isoformat(), expires_at=(now+timedelta(seconds=120)).isoformat())
    return ids


def publish_recovery(org: OrgState, ids: dict, *, deadline: float | None = None) -> None:
    assert org.sessions.publish_recovery_session(PREDECESSOR, "worker", "recovery", org_slug=org.slug,
        publish=lambda: org.db.publish_task_completion_recovery_binding(**ids),
        recovery_deadline_monotonic=time.monotonic()+119 if deadline is None else deadline)


async def submit(
    client: httpx.AsyncClient, sid: str, body: dict, tid: str = PREDECESSOR, agent: str = "worker") -> httpx.Response:
    return await client.post(f"{PREFIX}/tasks/{tid}/completion",
        json=dict(session_id=sid, agent=agent, status="completed", confidence=90) | body)


async def test_committed_claim_before_publication(org_client: OrgClient) -> None:
    org, client = org_client
    active_root(org)
    ids = claim_recovery(org)
    with closing(sqlite3.connect(org.db.db_path)) as reader:
        receipt, = reader.execute("SELECT * FROM task_completion_recoveries")
        for body in (escalation(), malformed()):
            resp = await submit(client, "original", body)
            assert resp.status_code == 409 and resp.json()["detail"]["code"] == "recovery_callback_not_admissible"
            assert org.sessions.get_active(PREDECESSOR, "worker") == "original"
            assert org.db.get_task(PREDECESSOR).current_session_id == "original"
            assert reader.execute("SELECT * FROM task_completion_recoveries").fetchall() == [receipt]
            assert not audit(org, "escalation_refused") and not org.db.get_task_results(PREDECESSOR)
    publish_recovery(org, ids)
    assert org.sessions.is_recovery_session(PREDECESSOR, "worker", "recovery")
    probe = await submit(client, "recovery", dict(output_summary="Action", decision=dict(action="delegate")))
    assert probe.status_code == 403 and probe.json()["detail"]["code"] == "recovery_purpose_forbidden"
    assert not audit(org, "escalation_refused")
    from runtime.infrastructure import database
    limit = org.sessions.recovery_deadline_monotonic(PREDECESSOR, "worker", "recovery")
    expires = datetime.fromisoformat(org.db.fetch_one_readonly("SELECT expires_at FROM task_completion_recoveries")[0])
    with patch.object(database, "_time", SimpleNamespace(monotonic=lambda: limit - 0.001)), patch.object(
            database, "_now", return_value=expires - timedelta(microseconds=1)):
        with patch.object(org.event_bus, "publish", wraps=org.event_bus.publish) as publish:
            assert (await submit(client, "recovery", escalation())).status_code == 200
            assert publish.await_count == 1
    assert org.db.fetch_one_readonly("SELECT state FROM task_completion_recoveries")[0] == "callback_accepted"
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        for _ in range(2):
            await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert notify.call_count == 1
    row, = org.db.get_task_results(PREDECESSOR)
    result = org.db.fetch_one_readonly("SELECT * FROM task_completion_recoveries")
    assert result["state"] == "callback_consumed" and result["accepted_result_id"] == row["id"]
    assert result["accepted_result_session_id"] == "recovery"
    assert len(audit(org, "completion_report")) == len(audit(org, "escalation")) == 1


@pytest.mark.parametrize("kind", ["wall", "monotonic", "restart", "zombie", "ordinary"])
async def test_refusal_recovery_boundaries(org_client: OrgClient, kind: str) -> None:
    from runtime.daemon import zombie_reaper
    org, client = org_client
    now = datetime.now(timezone.utc)
    active_root(org)
    org.db.update_task(PREDECESSOR, executor_pid=987654, last_heartbeat=(now-timedelta(days=1)).isoformat())
    sid = "original"
    if kind not in ("zombie", "ordinary"):
        ids = claim_recovery(org, expired=kind == "wall")
        publish_recovery(org, ids, deadline=time.monotonic() if kind == "monotonic" else None)
        sid = "recovery"
    if kind == "restart":
        org.db.insert_job(JobRecord(id="JOB-1", task_id=PREDECESSOR, agent_name="worker", title="Synthetic",
            rationale="Timing", script_text="true", interpreter="bash", status=JobStatus.RUNNING,
            created_at=datetime.now(timezone.utc).isoformat()))
    response = await submit(client, sid, malformed())
    if kind in ("wall", "monotonic"):
        assert response.status_code == 409 and not audit(org, "escalation_refused")
        return
    assert response.status_code == 400
    if kind == "restart":
        org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        if kind == "zombie":
            with patch.object(zombie_reaper, "_pid_is_dead", return_value=True):
                for days in (0, 1):
                    await asyncio.to_thread(zombie_reaper._sweep_org_zombies, org.db, now=now+timedelta(days=days),
                        uptime=1000, warm_up_seconds=0, orchestrator=org.orchestrator)
                    if not days:
                        assert org.db.get_task(PREDECESSOR).zombie_flagged_at and not audit(org, "escalation")
        else:
            with patch("runtime.daemon.__main__.os.kill", side_effect=ProcessLookupError):
                await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert_automatic(org, sid)
        assert notify.call_count == 1
        assert (await submit(client, sid, escalation())).status_code == 409
        if kind == "restart":
            assert org.db.fetch_one_readonly("SELECT state FROM task_completion_recoveries")[0] == "restart_settled"
            job = org.db.get_job("JOB-1")
            assert job.status == JobStatus.FAILED and job.reason == "task_ended"


@pytest.mark.parametrize("cli", [False, True])
@pytest.mark.parametrize("prior", [False, True])
async def test_escalation_confidence(org_client: OrgClient, tmp_path: Path, cli: bool, prior: bool) -> None:
    org, client = org_client
    active_root(org)
    loop = asyncio.get_running_loop()
    if prior:
        assert (await submit(client, "original", malformed())).status_code == 400
    response = await asyncio.to_thread(callback, client, loop, tmp_path / "bad.json", org.slug,
        "worker", "original", cli=cli, confidence=101, **escalation())
    assert response.status_code == 400 and "confidence" in response.json()["detail"]["fields"]
    assert len(audit(org, "escalation_refused")) == 1 and not org.db.get_task_results(PREDECESSOR)
    assert org.sessions.get_active(PREDECESSOR, "worker") == "original"
    if prior:
        for _ in range(2):
            assert (await submit(client, "original", escalation())).status_code == 200
        assert len(org.db.get_task_results(PREDECESSOR)) == 1
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert notice.call_count == 1 and len(audit(org, "escalation")) == 1
    assert org.db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
    assert bool(audit(org, "completion_report")) == prior


@pytest.mark.parametrize("path", ["startup", "consumer", "display", "recovery", "reaper"])
@pytest.mark.parametrize("column", ["confidence_score", "risks_flagged", "waiting_on_job_ids"])
async def test_unreadable_escalation(org_client: OrgClient, path: str, column: str) -> None:
    org, client = org_client

    def stored() -> dict:
        return dict(org.db.fetch_one_readonly("SELECT * FROM task_results WHERE task_id=?", (PREDECESSOR,)))

    def corrupt() -> dict:
        with org.db._lock, org.db._conn:
            org.db._conn.execute(f"UPDATE task_results SET {column}=? WHERE task_id=?",
                (101 if column == "confidence_score" else '["truncated"', PREDECESSOR))
        return stored()

    if path == "consumer":
        org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="worker", team="retiring", brief="Timing"))
        loop = asyncio.get_running_loop()
        snapshots = []

        def accepted(sid: str) -> None:
            for body, status in ((malformed(), 400), (escalation(), 200)):
                assert callback(client, loop, None, org.slug, "worker", sid, **body).status_code == status
            snapshots.append(corrupt())

        _, notices = await launch_step(org, "worker", accepted, rc="raise")
        original, = snapshots
        assert len(notices) == 1 and not notices[0]["last_summary"]
    else:
        active_root(org)
    if path == "recovery":
        publish_recovery(org, claim_recovery(org))
        assert (await submit(client, "recovery", escalation())).status_code == 200
    elif path != "consumer":
        assert (await submit(client, "original", malformed())).status_code == 400
        assert (await submit(client, "original", escalation())).status_code == 200
    if path == "display":
        with patch.object(org.orchestrator, "notify_escalated"):
            await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
    if path != "consumer":
        original = corrupt()
    receipts = [dict(r) for r in org.db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")]
    if path in ("startup", "recovery"):
        # Same ID and owner, different bytes between observation and diagnosis.
        stale = dict(original, output_summary="Earlier observation")
        assert org.db.escalate_unreadable_completion(PREDECESSOR, stale) is None
        assert org.db.get_task(PREDECESSOR).status == TaskStatus.IN_PROGRESS
        assert not audit(org, "escalation")
    if path == "reaper":
        from runtime.daemon import zombie_reaper
        now = datetime.now(timezone.utc)
        org.db.update_task(PREDECESSOR, executor_pid=987654, last_heartbeat=(now-timedelta(days=1)).isoformat())
        with patch.object(zombie_reaper, "_pid_is_dead", return_value=True), \
                patch.object(org.orchestrator, "notify_escalated") as notice:
            for days in (0, 1, 2):
                await asyncio.to_thread(zombie_reaper._sweep_org_zombies, org.db, now=now+timedelta(days=days),
                    uptime=1000, warm_up_seconds=0, orchestrator=org.orchestrator)
            assert notice.call_count == 1 and org.db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
    org = reopen(org, client)
    org.db.insert_task(TaskRecord(id="TASK-002", assigned_agent="worker", team="retiring", brief="Independent"))
    queue = TaskQueue()
    with patch.object(org.orchestrator, "notify_escalated"):
        await asyncio.to_thread(_sweep_on_startup, org.db, queue, org.slug, org.orchestrator)
    slug, independent, meta = queue._queue.get_nowait()
    assert slug == org.slug and independent == "TASK-002" and queue._queue.empty()
    loop = asyncio.get_running_loop()

    def finish(sid: str) -> None:
        body = dict(decision=dict(action="done"), output_summary="Independent result")
        assert asyncio.run_coroutine_threadsafe(submit(client, sid, body, independent), loop).result(10).status_code == 200

    await launch_step(org, "worker", finish, tid=independent, metadata=meta)
    assert org.db.get_task(independent).status == TaskStatus.COMPLETED
    assert stored() == original and len(audit(org, "escalation")) == 1
    assert [dict(r) for r in org.db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")] == receipts
    assert org.db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
    if path != "display":
        event, = audit(org, "escalation")
        assert event["payload"]["reason_code"] == "unreadable_completion"
        hook, = audit(org, "authority_hook")
        assert hook["payload"]["causal_escalation_audit_id"] == event["id"]
        assert not audit(org, "completion_report")
    if column == "confidence_score":
        expected = dict(original)
        for key in ("risks_flagged", "waiting_on_job_ids"):
            if expected[key]:
                expected[key] = json.loads(expected[key])
        assert org.db.get_task_results(PREDECESSOR) == [expected]
    if path == "recovery":
        assert org.db.get_accepted_task_completion_recovery_result(task_id=PREDECESSOR, agent="worker")["id"] == original["id"]
        conflict = await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/resolve-escalation",
            json=dict(decision="continue", rationale="Inspect result"))
        assert conflict.status_code == 409 and org.db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
        assert "automatic continuation" not in conflict.text.lower() and "cancel" in conflict.text.lower()
        assert not audit(org, "escalation_resolved")
    for suffix in ("", "/recall"):
        response = await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")
        assert response.status_code == 200
        group = response.json()["escalation_reason"]
        assert group["secondary"] and group["decision_requested"] is None
        if not suffix and column != "confidence_score":
            result, = response.json()["results"]
            assert result["id"] == original["id"] and result[column] is None


@pytest.mark.parametrize("column", ["risks_flagged", "waiting_on_job_ids"])
async def test_unreadable_terminal_receipt(org_client: OrgClient, column: str) -> None:
    from runtime.orchestrator.task_scratch_evidence import _snapshot

    org, _ = org_client
    db = org.db
    workspace = org.root / "workspaces/worker"
    for run in range(1, 4):
        tid, sid = f"TASK-{run:03}", f"cleanup-{run}"
        created = datetime(2026, 1, run, tzinfo=timezone.utc)
        db.insert_task(TaskRecord(id=tid, assigned_agent="worker", team="retiring",
            brief="HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)",
            status=TaskStatus.COMPLETED if run < 3 else TaskStatus.IN_PROGRESS,
            current_session_id=sid, orchestration_step_count=1, created_at=created,
            completed_at=created + timedelta(minutes=1) if run < 3 else None))
        db.insert_audit_log(tid, "worker", "workspace_cleanup_triggered",
            dict(run_number=run, brief_kind="cleanup" if run == 3 else "report"))
        if run < 3:
            db.insert_task_result(tid, "worker", sid, "Finished", 90, risks_flagged=["recorded"])

    def observe(target: str) -> tuple:
        reasons: set[str] = set()
        with db._lock:
            db._conn.execute("PRAGMA query_only=ON").close()
            try:
                selection = db.select_workspace_cleanup_reclamation_candidates(
                    owner_task_id="TASK-003", agent="worker", stale_orchestration_step_count=0,
                    claimed_next_step_count=1, canonical_workspace=workspace, authoritative_workspace=workspace)
                snapshot = _snapshot(db, target, reasons, time.monotonic_ns() + 1_000_000_000)
            finally:
                db._conn.execute("PRAGMA query_only=OFF").close()
        assert snapshot is not None
        return selection, reasons, [entry[3] for entry in snapshot if entry[0] == "result"]

    for index, target in enumerate((PREDECESSOR, "TASK-002")):
        selection, reasons, results = observe(target)
        assert [candidate.task_id for candidate in selection.candidates] == [PREDECESSOR, "TASK-002"]
        assert not reasons and results == [selection.candidates[index].result]
        assert results[0]["status"] == "completed" and results[0]["risks_flagged"] == ["recorded"]
    with db._lock, db._conn:
        db._conn.execute(f"UPDATE task_results SET {column}=? WHERE task_id=?",
                         ('["truncated"', PREDECESSOR)).close()
    before = db.fetch_all_readonly("SELECT * FROM task_results ORDER BY id")
    assert before[0][column] == '["truncated"'
    selection, reasons, results = observe(PREDECESSOR)
    assert db.fetch_all_readonly("SELECT * FROM task_results ORDER BY id") == before
    assert (selection is None, reasons, results) == (True, {"recovery_fingerprint_unavailable"}, [])


async def test_closed_fields_and_no_bypass(org_client: OrgClient) -> None:
    org, client = org_client
    active_root(org)
    invalid = malformed()
    for independent, code in [
        ({"manager_self_evaluation": {}}, "manager_self_evaluation_not_available"),
        ({"waiting_on_job_ids": []}, "empty_waiting_on_job_ids"),
        ({"local_ci": {"command": "scripts/local_ci.sh all", "exit_code": False}}, "local_ci_invalid"),
    ]:
        response = await submit(client, "original", invalid | independent)
        assert response.status_code == 400 and response.json()["detail"]["code"] == code
        assert not audit(org, "escalation_refused")
    for jid, owner in (("JOB-1", PREDECESSOR), ("JOB-foreign", "TASK-foreign")):
        if owner != PREDECESSOR:
            active_root(org, owner, "foreign")
        org.db.insert_job(JobRecord(id=jid, task_id=owner, agent_name="worker", title="Synthetic",
            rationale="Timing", script_text="true", interpreter="bash", status=JobStatus.RUNNING,
            created_at=datetime.now(timezone.utc).isoformat()))
    for body, status, code in [
            (dict(waiting_on_job_ids=["JOB-1"]), 400, "waiting_on_job_ids_requires_blocked"),
            (dict(status="blocked", waiting_on_job_ids=["JOB-foreign"]), 400, "job_not_owned_by_task"),
            (dict(status="blocked", waiting_on_job_ids=["JOB-gone"]), 404, "job_not_found")]:
        response = await submit(client, "original", invalid | body)
        assert response.status_code == status and response.json()["detail"]["code"] == code
        assert not audit(org, "escalation_refused")
    valid = escalation()
    cases = [dict(output_summary="　" + json.dumps(valid["decision"]) + "　")]
    cases += [dict(output_summary=json.dumps(valid["decision"]), decision=value)
             for value in (None, {"action": "done", "then": None})]
    cases += [dict(output_summary=text, decision=dict(valid["decision"], then=None))
              for text in (valid["output_summary"], '{"action":"done"}', '{"action":"delegate","agent":"worker"}')]
    cases.extend([valid | dict(status="blocked"), valid | dict(status="blocked", waiting_on_job_ids=["JOB-1"]),
                  valid | dict(output_summary="wrong"),
                  valid | dict(decision=dict(valid["decision"], reason="conflict")),
                  valid | dict(decision=dict(valid["decision"], summary="conflict"))])
    fields = valid["decision"]["escalation"]
    def with_parts(value: Any) -> dict:
        return valid | dict(decision=dict(action="escalate", escalation=value))
    cases.extend([with_parts([]), with_parts(dict(fields, extra="extra"))])
    for key in fields:
        cases.append(with_parts({k: v for k, v in fields.items() if k != key}))
        for value in (None, "　 ", False, 12, {}, [], *[v.replace(" ", "  ") for k, v in fields.items() if k != key]):
            cases.append(with_parts(fields | {key: value}))
    for index, body in enumerate(cases):
        # An earlier refusal must not hide a missed fresh-intent branch.
        tid = f"TASK-case-{index}"
        if body.get("waiting_on_job_ids"):
            tid = PREDECESSOR
            sid = "original"
        else:
            sid = f"case-{index}"
            active_root(org, tid, sid)
        response = await submit(client, sid, body, tid)
        assert response.status_code == 400, body
        assert response.json()["detail"]["code"] == "invalid_escalation"
        assert not org.db.get_task_results(tid)
        assert org.sessions.get_active(tid, "worker") == sid
    assert len(audit(org, "escalation_refused")) == 1 and not org.db.get_task_results(PREDECESSOR)
    assert org.sessions.get_active(PREDECESSOR, "worker") == "original"
    wait = dict(status="blocked", output_summary="Job running", waiting_on_job_ids=["JOB-1"])
    assert (await submit(client, "original", wait)).status_code == 400
    assert org.db.get_job_status("JOB-1") == "running"
    assert (await submit(client, "original", valid)).status_code == 200
    assert (await submit(client, "original", invalid)).status_code == 200
    assert len(org.db.get_task_results(PREDECESSOR)) == 1


def active_policy(org: OrgState) -> ActivePolicySnapshot:
    from runtime.orchestrator.active_authority_policy import resolve_active_team_policy_snapshot
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    db = org.db
    org.bind_authority_v2_owner()
    selector = db.get_authority_selector("retiring")
    if not selector.v2_activation_id:
        db.create_and_activate_authority_policy_v2(dict(
            team="retiring", policy_id="scratch", title="Scratch policy", create_request_id="scratch-create",
            activation_request_id="scratch-activate", based_on_selector_id=selector.selector_id,
            expected_selector_id=selector.selector_id, action="bootstrap",
            what_to_escalate="Uncertain authority", what_not_to_escalate="Ordinary work"))
    return resolve_active_team_policy_snapshot(root=org.root, store=AuthorityPolicyStore(db),
        teams=org.teams, agent_name="manager", team="retiring", eligible=True)


def bind_policy(org: OrgState, sid: str) -> dict:
    from runtime.orchestrator.active_authority_policy import persist_session_policy_binding, load_session_policy_binding
    db = org.db
    snapshot = active_policy(org)
    identity = dict(db=db, task_id=PREDECESSOR, session_id=sid, agent_name="manager")
    persist_session_policy_binding(**identity, snapshot=snapshot, provider_id="claude", executor_kind="claude",
                                   model_id="default")
    binding = load_session_policy_binding(**identity)
    return dict({key: binding[key] for key in ("activation_id", "contract_digest", "contract_id", "contract_version",
        "executor_kind", "model_id", "policy_digest", "policy_version", "provider_id", "release_id")},
        root_task_id=PREDECESSOR, manager_session_id=sid, activation_epoch=binding["selector_epoch"],
        what_to_escalate=dict(applicability="does_not_apply", confidence=100, uncertainty_codes=[]),
        what_not_to_escalate=dict(applicability="applies", confidence=100, uncertainty_codes=[]))


async def startup_delivery(org: OrgState) -> None:
    from runtime.daemon.thread_queue import ThreadJob
    orch = org.orchestrator
    orch._thread_queue = orch._main_loop = None
    old = org.db.mint_thread_invocation(thread_id=THREAD, agent_name="keeper",
        triggering_seq=0, purpose=ThreadInvocationPurpose.TASK_FOLLOWUP)
    stale = org.db.mint_thread_invocation(thread_id=THREAD, agent_name="manager",
        triggering_seq=0, purpose=ThreadInvocationPurpose.BOOTSTRAP)
    tokens = await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, orch)
    assert org.db.get_invocation_any_status(stale.invocation_token).decline_reason == "daemon_restart"
    assert org.db.get_invocation_any_status(old.invocation_token).decline_reason == "daemon_restart"
    assert not org.thread_queue.size
    pending = org.db.list_pending_thread_invocations()
    assert len(pending) == 1 and tokens == [pending[0].invocation_token]
    orch.attach_thread_queue(org.thread_queue, asyncio.get_running_loop(), rediscover=False)
    for token in tokens:
        await org.thread_queue.put(ThreadJob(org.slug, token))
    again = await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, orch)
    for token in again:
        await org.thread_queue.put(ThreadJob(org.slug, token))
    assert org.thread_queue.size == 1
    await assert_event(org, PREDECESSOR, "task_escalated", "escalated", "keeper")


async def assert_fenced_resolution(org: OrgState, client: httpx.AsyncClient) -> None:
    db = org.db
    classify = db.classify_authority_policy_v2_root_dispatch_for_enqueue
    assert classify(PREDECESSOR).kind == "admitted"
    task = db.get_task(PREDECESSOR)
    response = await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/resolve-escalation",
        json=dict(decision="continue", actor="founder", rationale="Collect evidence"))
    assert response.status_code == 409 and "supersede" in response.json()["detail"]["remedy"]
    assert db.get_task(PREDECESSOR) == task and not audit(org, "escalation_resolved")
    assert "automatic continuation" not in response.text.lower()
    assert classify(PREDECESSOR).kind == "admitted"
    assert db.fetch_one_readonly("SELECT spending_result_id FROM authority_policy_v2_continue_envelopes")[0] is None
    queue = TaskQueue()
    await asyncio.to_thread(_sweep_on_startup, db, queue, org.slug, org.orchestrator)
    assert queue._queue.empty() and db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED


def cli_details(org_client: OrgClient, loop: asyncio.AbstractEventLoop, as_json: bool) -> str:
    org, client = org_client

    def get(path: str, **kwargs: Any) -> httpx.Response:
        return asyncio.run_coroutine_threadsafe(client.get(path, **kwargs), loop).result(10)

    output = StringIO()
    with patch.object(cli_tasks.OpcClient, "from_env", return_value=SimpleNamespace(get=get)), redirect_stdout(output):
        cli_tasks.cmd_details(SimpleNamespace(org=org.slug, task_id=PREDECESSOR, json=as_json))
    return output.getvalue()


@pytest.mark.parametrize("expected", ["policy_no_continue", "identity_mismatch", "continue", "invalid", "fenced"])
async def test_bound_escalation(
    org_client: OrgClient, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, expected: str) -> None:
    org, client = org_client
    loop = asyncio.get_running_loop()
    org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="manager", team="retiring",
                                 brief="Timing", dispatched_from_thread_id=THREAD))
    org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR,
                                              dispatcher="keeper", target_agent="manager", team="retiring")
    queue = TaskQueue()
    org.orchestrator._queue = queue

    def send(sid: str) -> None:
        assessment = bind_policy(org, sid)
        if expected == "identity_mismatch":
            assessment["manager_session_id"] = "other"
        if expected == "policy_no_continue":
            assessment["what_to_escalate"]["applicability"] = "applies"
        def post(body: dict) -> httpx.Response:
            return callback(client, loop, tmp_path / "bound.json", org.slug, "manager", sid,
                            manager_self_evaluation=assessment, **body)
        assert post(dict(output_summary="Raise the cap?", decision=dict(action="escalate", reason="Raise the cap?"))).status_code == 400
        assert not audit(org, "authority_policy_v2_result_stage")
        assert post(escalation()).status_code == 200
        assert post(escalation()).status_code == 200
        changed = escalation()
        changed["output_summary"] += " changed"
        assert post(changed).status_code == 409

    from runtime.orchestrator import escalation_reason
    with patch.object(escalation_reason, "escalation_result", wraps=escalation_reason.escalation_result) as proofs:
        sid, notices = await launch_step(org, "manager", send)
        if expected == "policy_no_continue":
            assert proofs.call_count == 1
    result, = org.db.get_task_results(PREDECESSOR)
    attempt = org.db.get_authority_policy_v2_attempt_for_result(result["id"])
    assert attempt.manager_session_id == sid
    task = org.db.get_task(PREDECESSOR)
    if expected in {"continue", "invalid", "fenced"}:
        assert task.status == TaskStatus.PENDING, (task.note, attempt)
        assert not notices and not audit(org, "escalation")
        assert attempt.finalization_state == "continued"
        assert queue._queue.qsize() == 1
        slug, task_id, meta = queue._queue.get_nowait()
        assert (slug, task_id) == (org.slug, PREDECESSOR) and meta["authority_v2_generation"]
        assert not org.db.list_thread_messages(THREAD)

        class Interruption(BaseException):
            pass

        def interrupt(second_sid: str) -> None:
            assert second_sid != sid
            assert org.db.get_task(PREDECESSOR).orchestration_step_count == 2
            assessment = bind_policy(org, second_sid)
            second = callback(client, loop, None, org.slug, "manager", second_sid,
                              manager_self_evaluation=assessment,
                              **(malformed() if expected == "invalid" else escalation(zh=True)))
            if expected == "invalid":
                assert second.status_code == 400
                return
            assert second.status_code == 200, second.text
            raise Interruption

        if expected == "invalid":
            await launch_step(org, "manager", interrupt, metadata=meta)
            assert len(org.db.get_task_results(PREDECESSOR)) == 1
            assert audit(org, "escalation")[0]["payload"]["reason_code"] == "invalid_escalation"
            await assert_fenced_resolution(org, client)
            return
        with pytest.raises(Interruption):
            await launch_step(org, "manager", interrupt, metadata=meta)
        assert len(audit(org, "orchestration_step")) == 1
        assert not audit(org, "escalation")
        second = org.db.get_task_results(PREDECESSOR)[-1]
        assert second["id"] != result["id"]
        org = reopen(org, client)
        with patch.object(org.orchestrator, "notify_escalated") as notify:
            if expected == "continue":
                await startup_delivery(org)
            else:
                await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
            assert len(audit(org, "escalation")) == 1
            assert notify.call_count == 1
            assert notify.call_args.kwargs["last_summary"] == second["output_summary"]
        response = await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")
        shown = response.json()["escalation_reason"]
        assert shown["refusal_code"] == "interrupted_pre_final"
        assert shown["decision_requested"] == escalation(True)["decision"]["escalation"]["decision_requested"]
        message, = org.db.list_thread_messages(THREAD)
        assert message.system_payload["causal_terminal_result"]["result_id"] == second["id"]
        assert message.system_payload["escalation_reason"] == shown
        await assert_fenced_resolution(org, client)
        if expected == "fenced":
            cancel = await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/cancel",
                json=dict(rationale="End the investigation"))
            assert cancel.status_code == 200 and org.db.get_task(PREDECESSOR).status == TaskStatus.CANCELLED
            return
        org.db.insert_task_result(PREDECESSOR, "manager", "later", "Unrelated", 80)
        assert (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()["escalation_reason"] == shown
        with patch.object(org.db, "get_authority_policy_v2_attempt_for_result", return_value=None):
            missing = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()["escalation_reason"]
            assert missing["primary"] is missing["decision_requested"] is missing["recommendation"] is None
            assert missing["secondary"] == shown["secondary"]
        return
    assert task.note == "authority_v2_refusal:" + expected, (task.note, attempt)
    event, = audit(org, "escalation")
    assert event["payload"] == dict(reason="authority_v2_refusal", refusal_code=expected, attempt_id=attempt.attempt_id)
    assert len(notices) == 1 and notices[0]["last_summary"] == result["output_summary"]
    await assert_event(org, PREDECESSOR, "task_escalated", "escalated", "keeper")
    message, = org.db.list_thread_messages(THREAD)
    assert message.system_payload["causal_terminal_result"]["result_id"] == result["id"]
    assert message.system_payload["causal_escalation_audit_id"] == event["id"]
    from cli.thread_forward import build_forward_body_from_thread
    from runtime.infrastructure.thread_store import render_transcript_body
    for preview in (render_transcript_body([message]),
                    build_forward_body_from_thread(source_id=THREAD, subject="Timing", messages=[message])):
        assert "Decision requested: Raise the five-job limit to six?" in preview
        assert "Recommendation: I recommend" in preview and "Automatic escalation:" in preview
    projected = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}/recall")).json()["escalation_reason"]
    assert projected == message.system_payload["escalation_reason"]
    assert projected["decision_requested"] == "Raise the five-job limit to six?" and projected["secondary"]
    assert (await client.get(f"{PREFIX}/dashboard/summary")).status_code == 503
    assert await org.dashboard_projection.warm(org.db, KBStore(org.root / "kb"), org.teams)
    dashboard = (await client.get(f"{PREFIX}/dashboard/summary")).json()
    assert dashboard["escalations"][0]["escalation_reason"] == projected
    assert org.dashboard_projection.load_from_disk().payload["escalations"][0]["escalation_reason"] == projected

    assert json.loads(await asyncio.to_thread(cli_details, org_client, loop, True))["escalation_reason"] == projected
    text = await asyncio.to_thread(cli_details, org_client, loop, False)
    for label, key in [("Escalation reason", "primary"), ("Decision requested", "decision_requested"),
                       ("Recommendation", "recommendation"), ("Automatic escalation", "secondary")]:
        assert f"{label}: {projected[key]}" in text
    if expected == "policy_no_continue":
        # Actual synthetic responses for the private browser replay. No
        # credentials, invocation records or transport headers are exported.
        views = {"dashboard": dashboard}
        for key, route in (("task", f"tasks/{PREDECESSOR}"), ("recall", f"tasks/{PREDECESSOR}/recall?tree=true"),
                           ("thread", f"threads/{THREAD}"), ("messages", f"threads/{THREAD}/messages")):
            result = await client.get(f"{PREFIX}/{route}")
            assert result.status_code == 200
            views[key] = result.json()
        views["task"].pop("audit_log", None)
        views["task"].pop("results", None)
        (tmp_path_factory.mktemp("escalation") / "display.json").write_text(json.dumps(views))

        db = org.db
        admission, = [r for r in audit(org, "authority_policy_v2_result_stage") if r["payload"]["stage"] == "admitted"]
        with db._lock, db._conn:
            for _ in range(1024):
                db.insert_audit_log_uncommitted(PREDECESSOR, "manager", "progress", {"note": "x" * 4096})
        with patch.object(db, "get_audit_logs", wraps=db.get_audit_logs) as history:
            for suffix, budget in (("", 1), ("/recall", 0)):
                history.reset_mock()
                data = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")).json()
                assert data["escalation_reason"] == projected
                assert history.call_count <= budget
        count = len(audit(org, admission["action"]))
        with db._lock, db._conn:
            for _ in range(256 - count):
                db.insert_audit_log_uncommitted(PREDECESSOR, "manager", admission["action"], {"stage": "later"})
        assert (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}/recall")).json()["escalation_reason"] == projected
        db.insert_audit_log(PREDECESSOR, "manager", admission["action"], {"stage": "later"})
        limited = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}/recall")).json()["escalation_reason"]
        assert limited["primary"] is None and limited["secondary"]
        db.execute("DELETE FROM audit_log WHERE task_id=? AND action=? AND json_extract(payload,'$.stage')='later'",
                   (PREDECESSOR, admission["action"]))
        db.insert_audit_log(PREDECESSOR, "manager", admission["action"], admission["payload"])
        for suffix in ("", "/recall"):
            data = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")).json()
            group = data["escalation_reason"]
            assert group["primary"] is group["decision_requested"] is None and group["secondary"]


async def test_owner_examples(org_client: OrgClient, tmp_path: Path) -> None:
    from runtime.orchestrator.capabilities import build_capabilities_prompt
    org, client = org_client
    prompts = [build_capabilities_prompt([], 1, self_only=flag) for flag in (True, False)]
    prompts.append(Path("runtime/skills/bundled/start-task/SKILL.md").read_text())
    for idx, text in enumerate(prompts):
        example, = [json.loads(line.strip()) for line in text.splitlines()
                    if line.lstrip().startswith("{") and '"decision": {"action": "escalate"' in line]
        assert "invalid_escalation" in text
        tid, sid = f"TASK-{idx + 300}", f"example-{idx}"
        agent = "manager" if idx == 1 else "worker"
        active_root(org, tid, sid, agent)
        path = tmp_path / "example.json"
        path.write_text(json.dumps(dict(example, task_id=tid, session_id=sid, agent=agent)))
        task_id, body = cli_tasks._completion_payload_from_file(str(path))
        response = await client.post(f"{PREFIX}/tasks/{task_id}/completion", json=body)
        assert response.status_code == 200, response.text
        row, = org.db.get_task_results(tid)
        assert row["output_summary"] == example["summary"]


async def test_v1_whole_reason_and_old_results(org_client: OrgClient, tmp_path: Path) -> None:
    from runtime.orchestrator.authority import StrictFakeAuthorityEvaluator
    from runtime.infrastructure.database import Database
    from runtime.infrastructure.workflow_schema import initialize_complete_org_schema
    from runtime.infrastructure.workflow_task_ownership import install_task_ownership
    from runtime.infrastructure.thread_file_operations import install_thread_file_schema
    from runtime.infrastructure.thread_message_operations import install_send_schema
    from runtime.infrastructure.team_move_store import install_team_move_schema
    from runtime.orchestrator.orchestrator import Orchestrator
    source, client = org_client
    # Historical v1 grants require a legacy release schema. Fresh sequential
    # extensions independently trigger the v1 protected-surface gate.
    with closing(Database(tmp_path / "legacy.db")) as db:
        initialize_complete_org_schema(db, expected_org_slug=source.slug, layout="J")
        install_task_ownership(db, org_slug=source.slug)
        install_team_move_schema(db, org_slug=source.slug)
        install_thread_file_schema(db)
        install_send_schema(db)
        orch = Orchestrator(db, source.orchestrator._settings, source.orchestrator._paths,
                            source.slug, source.teams, StrictFakeAuthorityEvaluator())
        orch.attach_queue(TaskQueue())
        org = SimpleNamespace(db=db, teams=source.teams, root=source.root, slug=source.slug, db_lock=asyncio.Lock(),
                              sessions=source.sessions, event_bus=source.event_bus)
        await exercise_v1(org, orch)

        # This is the exact historical grant above. Run B through admission,
        # refusal and provider return, with no B decision to spend the envelope.
        from runtime.infrastructure.task_pause_controls import install_pause_schema, TaskPauseStore
        install_pause_schema(db, org_slug=source.slug)
        db._task_pause_store = TaskPauseStore(db, source.slug)
        tid = "TASK-400"
        envelope = dict(db.get_active_authority_continue_envelope(tid))
        loop = asyncio.get_running_loop()

        def invalid(sid: str) -> None:
            response = asyncio.run_coroutine_threadsafe(submit(client, sid, malformed(), tid, "keeper"), loop).result(10)
            assert response.status_code == 400 and "invalid_escalation" in response.text

        with patch.object(source, "db", db), patch.object(source, "orchestrator", orch):
            sid, notices = await launch_step(source, "keeper", invalid, tid=tid)
            task = db.get_task(tid)
            assert task.status == TaskStatus.ESCALATED and task.current_session_id == sid
            assert len(notices) == 1 and db.get_latest_task_result(tid, "keeper", sid) is None
            before = db.get_audit_logs(tid)
            assert before[-2]["payload"]["reason_code"] == "invalid_escalation"
            with patch("runtime.daemon.routes.tasks.enqueue_task") as enqueue:
                response = await client.post(f"{PREFIX}/tasks/{tid}/resolve-escalation",
                    json=dict(decision="continue", rationale="Collect evidence"))
                assert response.status_code == 409 and "supersede" in response.json()["detail"]["remedy"]
                enqueue.assert_not_called()
            assert db.get_task(tid) == task and db.get_audit_logs(tid) == before
            assert dict(db.get_active_authority_continue_envelope(tid)) == envelope
            cancel = await client.post(f"{PREFIX}/tasks/{tid}/cancel", json=dict(rationale="Stop"))
            assert cancel.status_code == 200 and db.get_task(tid).status == TaskStatus.CANCELLED


async def exercise_v1(org: SimpleNamespace, orch: Any) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.daemon.routes.tasks import submit_completion, CompletionBody
    routine = "routine same-root follow-through of the already-completed slice"
    for idx, reason in enumerate((routine, routine + " ", None)):
        tid, sid = f"TASK-{idx + 400}", f"history-{idx}"
        org.db.insert_task(TaskRecord(id=tid, assigned_agent="keeper", team="engineering", brief="Review",
            current_session_id=sid, status=TaskStatus.IN_PROGRESS, orchestration_step_count=1))
        org.sessions.set_active(tid, "keeper", sid, org_slug=org.slug)
        if reason is not None:
            raw = json.dumps({"action": "escalate", "reason": reason, "escalation": "historical extra"})
            org.db.insert_task_result(tid, "keeper", sid, "Old summary", 90, decision_json=raw)
        else:
            body = escalation()
            body["decision"]["escalation"]["trigger"] = routine
            request = CompletionBody(session_id=sid, agent="keeper", status="completed", confidence=90, **body)
            assert (await submit_completion(tid, request, org)) == {"ok": True}
        row, = org.db.get_task_results(tid)
        report = completion_report_from_result_row(tid, row)
        if reason is not None:
            assert "escalation" not in report.decision.model_dump()
        await asyncio.to_thread(_consume_completion_report, orch, tid, report, result_row_id=row["id"])
        assert org.db.get_task_results(tid) == [row]
        logs = org.db.get_audit_logs(tid)
        outcomes = [r["payload"] for r in logs if r["action"] == "authority_hook"]
        expected = TaskStatus.PENDING if idx == 0 else TaskStatus.ESCALATED
        assert org.db.get_task(tid).status == expected, outcomes
        assert len(outcomes) == 1 and outcomes[0]["outcome"] not in ("capture_failure", "ineligible"), outcomes


def assert_recovery_attempt(org: OrgState, sid: str, bound: bool) -> None:
    row, = org.db.get_task_results(PREDECESSOR)
    attempt = org.db.get_authority_policy_v2_attempt_for_result(row["id"])
    if bound:
        assert (attempt.stage, attempt.root_task_id, attempt.manager_agent, attempt.manager_session_id,
                attempt.result_id) == ("admitted", PREDECESSOR, "manager", sid, row["id"])
    else:
        assert attempt is None


def assert_recovery_park(org: OrgState, agent: str, sid: str, summary: str, bound: bool) -> None:
    db = org.db
    row, = db.get_task_results(PREDECESSOR)
    assert row["session_id"] == sid and db.get_job_status("A") == "running"
    ledger, = db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")
    assert (ledger["state"], ledger["accepted_result_id"], ledger["accepted_result_session_id"]) == (
        "callback_consumed", row["id"], sid)
    task = db.get_task(PREDECESSOR)
    assert (task.status, task.block_kind.value, json.loads(task.blocked_on_job_ids), task.note) == (
        TaskStatus.IN_PROGRESS, "blocked_on_job", ["A"], summary)
    expected = dict(task_id=PREDECESSOR, agent=agent, status="blocked", confidence=90,
                    output_summary=summary, waiting_on_job_ids=["A"], decision=None, verdict=None,
                    manager_self_evaluation=None, risks_flagged=[], dependencies=[],
                    suggested_reviewer_focus=[], output_dir=None, local_ci=None)
    if bound:
        assert json.loads(row["decision_json"])["_manager_self_evaluation"] == {"_error_code": "missing_assessment"}
        expected.update(_result_row_id=row["id"], _result_session_id=sid,
                        manager_self_evaluation={"_error_code": "missing_assessment"})
    completion, = audit(org, "completion_report")
    park, = audit(org, "task_blocked_on_jobs")
    assert completion["agent"] == park["agent"] == agent and completion["payload"] == expected
    assert park["payload"] == dict(agent=agent, blocking_job_ids=["A"], output_summary_excerpt=summary)
    assert not audit(org, "task_resumed_from_jobs") and org.orchestrator._queue._queue.empty()


@contextmanager
def fail_wait_selection(org: OrgState) -> Iterator[None]:
    """Fail one classification. A second reader would really see no finalized lineage."""
    from runtime.orchestrator import run_step

    db, orch = org.db, org.orchestrator
    classify = db.authority_policy_v2_completion_dispatch_context
    reads = []

    def transient(**kwargs: Any) -> Any:
        if kwargs["result_row_id"] is None:  # Admission's omission check precedes the result.
            return classify(**kwargs)
        reads.append(kwargs)
        if len(reads) == 1:
            raise sqlite3.OperationalError("interrupted selection")
        return classify(**kwargs)

    with (patch.object(db, "authority_policy_v2_completion_dispatch_context", transient),
          patch.object(orch, "_reconcile_completion", wraps=orch._reconcile_completion) as observer,
          patch.object(run_step, "_maybe_resume_blocked_task", wraps=run_step._maybe_resume_blocked_task) as wake):
        yield
    row, = db.get_task_results(PREDECESSOR)
    accepted = db.get_accepted_task_completion_recovery_result(task_id=PREDECESSOR, agent="manager")
    assert accepted is not None and accepted["id"] == row["id"]
    assert db.get_job_status("A") == "running"
    assert (len(audit(org, "completion_report")), len(audit(org, "task_blocked_on_jobs")),
            observer.call_count, wake.call_count) == (0, 0, 0, 0)
    assert reads == [dict(root_task_id=PREDECESSOR, result_row_id=row["id"])]
    task = db.get_task(PREDECESSOR)
    assert task.status == TaskStatus.IN_PROGRESS and task.block_kind is task.blocked_on_job_ids is None
    assert not audit(org, "task_resumed_from_jobs") and orch._queue._queue.empty()


def wait_report_rows(db: Any) -> list[tuple]:
    return [tuple(r) for r in db.fetch_all_readonly(
        "SELECT * FROM audit_log WHERE task_id=? AND action='completion_report' ORDER BY id", (PREDECESSOR,))]


def previous_wait_report(org: OrgState) -> tuple:
    # The old inline producer committed this independently, before entering the park writer.
    db, orch = org.db, org.orchestrator
    row, = db.get_task_results(PREDECESSOR)
    sid = row["session_id"]
    assert_recovery_attempt(org, sid, True)
    report = orch._read_completion_from_db(PREDECESSOR, "manager", sid)
    orch._log_step_result(PREDECESSOR, ExecutorResult(True, 1, sid), report, result_row_id=row["id"])
    event, = audit(org, "completion_report")
    assert event["payload"] == dict(report.model_dump(), _result_row_id=row["id"], _result_session_id=sid)
    assert db.get_accepted_task_completion_recovery_result(task_id=PREDECESSOR, agent="manager")["id"] == row["id"]
    assert db.get_job_status("A") == "running" and not audit(org, "task_blocked_on_jobs")
    prefix, = wait_report_rows(db)
    return prefix


@pytest.mark.parametrize("kind,agent,bound", [
    *(pytest.param(k, "worker", False, id=k) for k in
      ("structured", "diagnostic", "park", "diagnostic_abort", "park_abort")),
    *((k, "manager", bound) for k in ("park_inline", "park", "park_abort") for bound in (False, True)),
    ("park_read", "manager", False), ("park_read", "manager", True), ("park_prefix_abort", "manager", True),
    ("park_ambiguous_abort", "manager", True),
])
async def test_recovery_callback_after_error(org_client: OrgClient, kind: str, agent: str, bound: bool) -> None:
    from runtime.orchestrator.run_step import _consume_accepted_completion_recovery

    org, client = org_client
    loop = asyncio.get_running_loop()
    owner = org.root / f"org/agents/{agent}.md"
    owner.write_text(owner.read_text().replace("executor: claude", "executor: codex"))
    org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent=agent, team="retiring", brief="Timing"))
    park = kind.startswith("park")
    action = "task_blocked_on_jobs" if park else "escalation"
    body = escalation() if kind == "structured" else dict(output_summary="Current recovery diagnostic")
    if park:
        if agent == "worker":
            add_job(org.db, "A")
        body.update(status="blocked", waiting_on_job_ids=["A"])
    original_job = "A" if agent == "manager" else None
    accepted = []

    def send(sid: str) -> None:
        assert callback(client, loop, None, org.slug, agent, sid, **body).status_code == 200
        assert_recovery_attempt(org, sid, bound)
        accepted.append(sid)

    prefix = None
    interrupted = kind.endswith("_abort") or kind == "park_read"
    if kind == "park_read":
        with fail_wait_selection(org):
            await launch_step(org, agent, send, recover=True, bound=bound, original_job=original_job)
    elif kind.endswith("_abort"):
        with interrupt_write(org.db, action):
            await launch_step(org, agent, send, recover=True, bound=bound, original_job=original_job)
        if kind in ("park_prefix_abort", "park_ambiguous_abort"):
            prefix = previous_wait_report(org)
    else:
        inline = kind == "park_inline"
        sid, notices = await launch_step(org, agent, send, rc=0 if inline else 1, recover=True, stale=not inline,
                                         bound=bound, original_job=original_job)
        assert accepted == [sid] and len(notices) == int(not park)
    sid, = accepted
    assert org.orchestrator._queue._queue.empty()
    if park and not interrupted:
        assert_recovery_park(org, agent, sid, body["output_summary"], bound)
    org = restart_queue(org, client)
    row, = org.db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, agent, sid)

    def consume() -> None:
        _consume_accepted_completion_recovery(org.orchestrator, PREDECESSOR, report, agent=agent,
                                              session_id=sid, result_row_id=row["id"])

    async def startup() -> None:
        await asyncio.to_thread(_sweep_on_startup, org.db, org.orchestrator._queue, org.slug, org.orchestrator)

    if interrupted:
        assert org.db.execute("SELECT state FROM task_completion_recoveries").fetchone()[0] == "callback_accepted"
        task = org.db.get_task(PREDECESSOR)
        assert task.status == TaskStatus.IN_PROGRESS and task.block_kind is task.blocked_on_job_ids is None
        assert not audit(org, action)
        if prefix:
            assert wait_report_rows(org.db) == [prefix]
            if kind == "park_ambiguous_abort":
                org.orchestrator._log_step_result(PREDECESSOR, ExecutorResult(True, 1, sid), report,
                                                   result_row_id=row["id"])
                assert len(wait_report_rows(org.db)) == 2
                before = interruption_rows(org.db)
                await startup()
                assert interruption_rows(org.db) == before and org.orchestrator._queue._queue.empty()
                return
            before = interruption_rows(org.db)
            with interrupt_write(org.db, action):
                await startup()
            assert interruption_rows(org.db) == before and org.orchestrator._queue._queue.empty()
        else:
            assert not audit(org, "completion_report")
        if kind == "park_read":
            with fail_wait_selection(org):
                await startup()
            assert org.db.get_task_results(PREDECESSOR) == [row]
        with patch.object(org.orchestrator, "notify_escalated") as notify:
            if agent == "manager":
                await startup()
            else:
                await asyncio.to_thread(consume)
            assert notify.call_count == int(not park)
        org = restart_queue(org, client)
    ledger = org.db.fetch_one_readonly("SELECT * FROM task_completion_recoveries")
    assert ledger["state"] == "callback_consumed"
    assert ledger["accepted_result_id"] == row["id"] and ledger["accepted_result_session_id"] == sid
    if prefix:
        assert wait_report_rows(org.db) == [prefix]
    assert len(audit(org, action)) == len(audit(org, "completion_report")) == 1
    task = org.db.get_task(PREDECESSOR)
    if park:
        assert org.db.get_task_results(PREDECESSOR) == [row]
        assert_recovery_park(org, agent, sid, body["output_summary"], bound)
    else:
        assert task.status == TaskStatus.ESCALATED and task.note == audit(org, action)[0]["payload"]["reason"]
    before = interruption_rows(org.db)
    with patch.object(org.orchestrator, "notify_escalated") as replay:
        await asyncio.to_thread(consume)
        if agent == "manager":
            await startup()
    assert not replay.called and org.orchestrator._queue._queue.empty()
    assert interruption_rows(org.db) == before


@pytest.mark.parametrize("failure", ["receipt", "escalation", "authority_hook", "authored"])
async def test_escalation_rollback(org_client: OrgClient, failure: str) -> None:
    from runtime.orchestrator.run_step import _close_invalid_escalation, _consume_completion_report
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    db, orch = org_client[0].db, org_client[0].orchestrator
    org, client = org_client
    active_root(org)
    if failure == "authored":
        assert (await submit(client, "original", escalation())).status_code == 200
        result, = db.get_task_results(PREDECESSOR)
        report = completion_report_from_result_row(PREDECESSOR, result)
        def close() -> None:
            _consume_completion_report(orch, PREDECESSOR, report, result_row_id=result["id"])
    else:
        publish_recovery(org, claim_recovery(org))
        assert (await submit(client, "recovery", malformed())).status_code == 400
        def close() -> None:
            _close_invalid_escalation(orch, db.get_task(PREDECESSOR))

    old = db.insert_audit_log_uncommitted
    def append(*args: Any, **kwargs: Any) -> int:
        action = args[2] if args else kwargs["action"]
        if action == ("escalation" if failure == "authored" else failure):
            raise sqlite3.OperationalError("synthetic fault")
        return old(*args, **kwargs)

    with patch.object(orch, "notify_escalated") as notify:
        with db._lock, patch.object(db, "insert_audit_log_uncommitted", side_effect=append):
            if failure == "receipt":
                db._conn.set_authorizer(lambda action, table, *_:
                    sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_UPDATE
                    and table == "task_completion_recoveries" else sqlite3.SQLITE_OK)
            try:
                with pytest.raises(sqlite3.DatabaseError):
                    close()
            finally:
                if failure == "receipt":
                    db._conn.set_authorizer(None)
        with closing(sqlite3.connect(db.db_path)) as reader:
            assert reader.execute("SELECT status FROM tasks").fetchall() == [("in_progress",)]
            assert reader.execute("SELECT 1 FROM audit_log WHERE action='escalation'").fetchone() is None
            if failure != "authored":
                assert reader.execute("SELECT state FROM task_completion_recoveries").fetchall() == [("claimed",)]
                assert not audit(org, "authority_hook")
        assert not notify.called
    org = reopen(org, client)
    db, orch = org.db, org.orchestrator
    with patch.object(orch, "notify_escalated") as notify:
        for _ in range(2):
            await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, orch)
        assert notify.call_count == 1
        if failure == "authored":
            assert len(audit(org, "escalation")) == len(audit(org, "orchestration_step")) == 1
        else:
            assert_automatic(org, "recovery")


async def test_v2_no_grant_housekeeping_pending(org_client: OrgClient) -> None:
    org, client = org_client
    loop = asyncio.get_running_loop()
    db = org.db
    db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="manager", team="retiring", brief="Timing"))

    def send(sid: str) -> None:
        bind_policy(org, sid)
        assert callback(client, loop, None, org.slug, "manager", sid, **escalation()).status_code == 200

    old = db.insert_audit_log_uncommitted
    def fault(*args: Any, **kwargs: Any) -> int:
        if (args[2] if args else kwargs["action"]) == "escalation":
            raise sqlite3.OperationalError("synthetic refusal fault")
        return old(*args, **kwargs)

    with patch.object(db, "insert_audit_log_uncommitted", side_effect=fault):
        sid, notices = await launch_step(org, "manager", send)
    result, = db.get_task_results(PREDECESSOR)
    attempt = db.get_authority_policy_v2_attempt_for_result(result["id"])
    assert attempt.manager_session_id == sid and attempt.finalization_state == "unfinalized"
    assert db.get_task(PREDECESSOR).status == TaskStatus.IN_PROGRESS
    assert not notices and not audit(org, "escalation")
    org = reopen(org, client)
    db = org.db
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, org.orchestrator)
        assert notify.call_count == 1
    assert db.get_task(PREDECESSOR).note == "authority_v2_refusal:final_commit_failed"


async def test_refusal_owner_race(org_client: OrgClient) -> None:
    from runtime.orchestrator.run_step import _close_invalid_escalation
    org, client = org_client
    for priority in ("correct", "close", "cancel", "replace"):
        tid = "TASK-" + priority
        active_root(org, tid, tid)
        assert (await submit(client, tid, malformed(), tid)).status_code == 400
        owner = org.db.get_task(tid)
        now = datetime.now(timezone.utc)
        assert not org.db.claim_task_completion_recovery(
            task_id=tid, agent="worker", origin_session_id=tid, recovery_session_id="unused",
            provider_session_id="provider", claimed_at=now.isoformat(), expires_at=(now + timedelta(seconds=120)).isoformat())
        if priority == "correct":
            assert (await submit(client, tid, escalation(), tid)).status_code == 200
        elif priority == "cancel":
            org.db.update_task(tid, status=TaskStatus.CANCELLED, cancelled_at=datetime.now(timezone.utc).isoformat())
        elif priority == "replace":
            org.db.update_task(tid, current_session_id="replacement")
            org.sessions.set_active(tid, "worker", "replacement", org_slug=org.slug)
        with patch.object(org.orchestrator, "notify_escalated") as notify:
            assert _close_invalid_escalation(org.orchestrator, owner) == (priority == "close")
            assert notify.call_count == int(priority == "close")
        if priority != "correct":
            assert (await submit(client, tid, escalation(), tid)).status_code == 409
            assert not org.db.get_task_results(tid)
        if priority == "replace":
            assert org.sessions.get_active(tid, "worker") == "replacement"


async def test_real_wait_then_ordinary_resume(org_client: OrgClient) -> None:
    from runtime.orchestrator.run_step import _maybe_resume_blocked_task
    org, client = org_client
    queue = TaskQueue()
    org.orchestrator.attach_queue(queue)
    org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="worker", team="retiring", brief="Wait"))
    loop = asyncio.get_running_loop()
    jobs = ["JOB-1", "JOB-2"]
    for jid in jobs:
        org.db.insert_job(JobRecord(id=jid, task_id=PREDECESSOR, agent_name="worker", title="Synthetic",
            rationale="Wait", script_text="true", interpreter="bash", status=JobStatus.RUNNING,
            created_at=datetime.now(timezone.utc).isoformat()))

    def send(sid: str) -> None:
        reply = callback(client, loop, None, org.slug, "worker", sid, output_summary="Waiting",
                         status="blocked", waiting_on_job_ids=["JOB-2", "JOB-1", "JOB-2"])
        assert reply.status_code == 200, reply.text

    _, notices = await launch_step(org, "worker", send)
    parked = org.db.get_task(PREDECESSOR)
    assert parked.block_kind == "blocked_on_job" and json.loads(parked.blocked_on_job_ids) == jobs
    assert not notices and not audit(org, "escalation_refused")
    for jid in jobs:
        org.db.transition_job_to_terminal(jid, status=JobStatus.COMPLETED, exit_code=0,
            finished_at=datetime.now(timezone.utc).isoformat(), duration_ms=1, stdout_head=None, stderr_head=None)
        _maybe_resume_blocked_task(org.orchestrator, PREDECESSOR, trigger="job_terminal", triggering_job_id=jid)
        assert queue._queue.empty() == (jid == "JOB-1")
    _, _, meta = queue._queue.get_nowait()

    def finish(sid: str) -> None:
        task = org.db.get_task(PREDECESSOR)
        assert task.block_kind is None and task.blocked_on_job_ids is None
        assert org.db.execute("SELECT block_kind IS NULL AND blocked_on_job_ids IS NULL FROM tasks WHERE id=?",
                              (PREDECESSOR,)).fetchone()[0] == 1
        response = callback(client, loop, None, org.slug, "worker", sid,
                            output_summary="Finished", decision=dict(action="done", summary="Finished"))
        assert response.status_code == 200

    await launch_step(org, "worker", finish, metadata=meta)
    await asyncio.to_thread(run_step_impl, org.orchestrator, PREDECESSOR, meta)
    assert len(audit(org, "task_resumed_from_jobs")) == 1
    assert org.db.get_task(PREDECESSOR).status == TaskStatus.COMPLETED


async def test_diagnostic_and_nonroot_controls(org_client: OrgClient) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    queue = TaskQueue()
    org.orchestrator.attach_queue(queue)
    for index, (body, diagnostic) in enumerate([
            ({"output_summary": "No decision"}, "omitted"),
            ({"output_summary": "[]"}, "non-object"),
            ({"output_summary": "{}", "decision": {"action": "bogus"}}, "Malformed"),
            ({"output_summary": '{"action":"escalate"}', "decision": {"action": "done"}}, None)]):
        tid = f"TASK-{index+601}"
        active_root(org, tid, tid)
        assert (await submit(client, tid, body, tid)).status_code == 200
        report = org.orchestrator._read_completion_from_db(tid, "worker", tid)
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, tid, report,
                                result_row_id=org.db.get_task_results(tid)[0]["id"])
        task = org.db.get_task(tid)
        if diagnostic:
            assert task.status == TaskStatus.ESCALATED and diagnostic in task.note
            projection = (await client.get(f"{PREFIX}/tasks/{tid}")).json()["escalation_reason"]
            assert projection["decision_requested"] is projection["recommendation"] is None
        else:
            assert task.status == TaskStatus.COMPLETED
    for index, (task_type, body) in enumerate([
            ("task", {"output_summary": "Ask", "decision": {"action": "escalate", "reason": "Ask"}}),
            ("task", escalation()), ("subtask", {"output_summary": "Blocked", "status": "blocked"})]):
        parent, child = f"TASK-{700+index}", f"TASK-{800+index}"
        active_root(org, parent, parent, block_kind="delegated")
        active_root(org, child, child, parent_task_id=parent, task_type=task_type)
        assert (await submit(client, child, body, child)).status_code == 200
        report = org.orchestrator._read_completion_from_db(child, "worker", child)
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, child, report,
                                result_row_id=org.db.get_task_results(child)[0]["id"])
        assert org.db.get_task(child).status == TaskStatus.FAILED
        assert not any(row["action"] == "escalation" for row in org.db.get_audit_logs(child))
        assert queue._queue.get_nowait()[:2] == (org.slug, parent)


@pytest.mark.parametrize("wire", ["summary", "explicit", "missing", "contradictory", "other"])
async def test_legacy_refusal_projection(org_client: OrgClient, wire: str) -> None:
    from runtime.daemon.routes.tasks import CompletionBody, _completion_v2_evidence
    from runtime.orchestrator.active_authority_policy import load_session_policy_binding
    org, client = org_client
    db, sid = org.db, "original"
    active_root(org, agent="manager", dispatched_from_thread_id=THREAD)
    org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR,
        dispatcher="keeper", target_agent="manager", team="retiring")
    with db._task_pause_store.writer(PREDECESSOR):
        db._task_pause_store.ensure_uncommitted(PREDECESSOR)
    assessment = bind_policy(org, sid)
    old = dict(action="escalate", reason="Exact legacy cause")
    decision = old if wire == "explicit" else None
    summary = json.dumps(dict(action="done") if wire == "other" else old)
    binding = load_session_policy_binding(db=db, task_id=PREDECESSOR, agent_name="manager", session_id=sid)
    body = CompletionBody(session_id=sid, agent="manager", status="completed", confidence=90,
                          output_summary=summary, decision=decision, manager_self_evaluation=assessment)
    carrier, evidence = _completion_v2_evidence(org=org, body=body, binding=binding, task_id=PREDECESSOR)
    raw = json.dumps(dict(decision or {}, _manager_self_evaluation=carrier))
    assert db.admit_task_completion_callback(task_id=PREDECESSOR, agent="manager", session_id=sid,
        output_summary=summary, confidence_score=90, risks_flagged=[], decision_json=raw, v2_admission=evidence)
    if wire != "missing":
        org.orchestrator._audit.log_orchestration_step(PREDECESSOR, 1,
            dict(old, reason="Contradiction") if wire == "contradictory" else old)
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
    if wire == "other":
        assert not audit(org, "escalation") and not notice.called
        return
    expected = old["reason"] if wire in ("explicit", "summary") else None
    assert notice.call_count == 1
    assert notice.call_args.kwargs["last_summary"] == (summary if expected else "")
    for suffix in ("", "/recall"):
        group = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")).json()["escalation_reason"]
        assert group["primary"] == expected and group["secondary"]
        assert group["decision_requested"] is group["recommendation"] is None


@pytest.mark.parametrize("damage", ["none", "wrong-type", "extra-null", "missing", "duplicate"])
async def test_historical_v2_ordinary_evidence(org_client: OrgClient, damage: str) -> None:
    """Preserve the pre-THR-460 wire, including absence of ignored NextStep extras."""
    from runtime.daemon.routes.tasks import CompletionBody, _completion_v2_evidence
    from runtime.orchestrator.active_authority_policy import load_session_policy_binding
    from runtime.orchestrator.authority import reconcile_authority_policy_v2_post_final, POST_FINAL_RECONCILED

    org, client = org_client
    db, sid = org.db, "original"
    active_root(org, agent="manager")
    with db._task_pause_store.writer(PREDECESSOR):
        db._task_pause_store.ensure_uncommitted(PREDECESSOR)
    assessment = bind_policy(org, sid)
    old = dict(action="escalate", reason="Prior ordinary assessment")
    binding = load_session_policy_binding(db=db, task_id=PREDECESSOR, agent_name="manager", session_id=sid)
    body = CompletionBody(session_id=sid, agent="manager", status="completed", confidence=90,
                          output_summary="Prior summary", decision=old, manager_self_evaluation=assessment)
    carrier, evidence = _completion_v2_evidence(org=org, body=body, binding=binding, task_id=PREDECESSOR)
    raw = json.dumps(dict(old, _manager_self_evaluation=carrier))
    # Original accepted state, prior to any new callback. Use real v2 stage
    # writers, then stop before post-final receipt settlement and publication.
    assert db.admit_task_completion_callback(task_id=PREDECESSOR, agent="manager", session_id=sid,
        output_summary="Prior summary", confidence_score=90, risks_flagged=[], decision_json=raw, v2_admission=evidence)
    result, = db.get_task_results(PREDECESSOR)
    attempt = db.get_authority_policy_v2_attempt_for_result(result["id"])
    replay = dict(decision=old, output_summary="Prior summary", manager_self_evaluation=assessment)
    for _ in range(2):
        assert (await submit(client, sid, replay, agent="manager")).status_code == 200
    assert db.get_task_results(PREDECESSOR) == [result]
    identity = dict(root_task_id=PREDECESSOR, manager_agent="manager", manager_session_id=sid, result_id=result["id"])
    decision = dict(old, agent=None, prompt=None, expect_verdict=None, then=[], children=[], width_cap_ack=None,
                    revisit_of_task_id=None, attachments=None, join_summary=None, summary=None, successor_brief=None,
                    rationale=None, attestation=None)
    historical = dict(task_id=PREDECESSOR, agent="manager", status="completed", confidence=90,
        output_summary="Prior summary", verdict=None, decision=decision, manager_self_evaluation=carrier,
        risks_flagged=[], dependencies=[], suggested_reviewer_focus=[], output_dir=None, waiting_on_job_ids=[],
        local_ci=None, _result_row_id=result["id"], _result_session_id=sid)
    if damage == "wrong-type":
        historical["confidence"] = 90.0
    if damage == "extra-null":
        decision["escalation"] = None
    if damage == "none":
        report = org.orchestrator._read_completion_from_db(PREDECESSOR, "manager", sid)
        org.orchestrator._log_step_result(PREDECESSOR, ExecutorResult(True, 1, sid), report, result_row_id=result["id"])
        event, = audit(org, "completion_report")
        # Compare to the frozen wire independently of the current NextStep model.
        assert json.dumps(event["payload"], sort_keys=True) == json.dumps(historical, sort_keys=True)
    else:
        for _ in range({"duplicate": 2, "missing": 0}.get(damage, 1)):
            db.insert_audit_log(PREDECESSOR, "manager", "completion_report", historical)
    before = [tuple(r) for r in db.fetch_all_readonly("SELECT id,payload FROM audit_log WHERE action='completion_report'")]
    for step, expected in (("claim_authority_policy_v2_candidate", "claimed"),
                           ("audit_authority_policy_v2_candidate_claim", "claim_audited"),
                           ("evaluate_authority_policy_v2_candidate", "evaluated"),
                           ("audit_authority_policy_v2_candidate_evaluation", "evaluation_audited"),
                           ("consume_authority_policy_v2_candidate", "consumed"),
                           ("audit_authority_policy_v2_candidate_consumption", "consumed_audited"),
                           ("finalize_authority_policy_v2_continuation", "continued")):
        outcome = getattr(db, step)(**identity, origin_boot_id=attempt.origin_boot_id,
                                    owner_attempt_id=attempt.owner_attempt_id)
        assert outcome.status == expected, outcome
    org = reopen(org, client)
    db = org.db
    queue = TaskQueue()
    org.orchestrator.attach_queue(queue)
    settled = reconcile_authority_policy_v2_post_final(org.orchestrator, root_task_id=PREDECESSOR)
    assert (settled == POST_FINAL_RECONCILED) == (damage == "none"), settled
    assert queue._queue.qsize() == int(damage == "none")
    assert [tuple(r) for r in db.fetch_all_readonly("SELECT id,payload FROM audit_log WHERE action='completion_report'")] == before
    assert db.get_task_results(PREDECESSOR) == [result] and result["decision_json"] == raw
    assert not db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")


@pytest.mark.parametrize("bound", [False, True])
async def test_duplicate_escalation_post_lease(org_client: OrgClient, bound: bool) -> None:
    """Both callbacks saw the live SID. One clears it before the second writer."""
    org, client = org_client
    agent = "manager" if bound else "worker"
    active_root(org, agent=agent)
    body = escalation()
    if bound:
        body["manager_self_evaluation"] = bind_policy(org, "original")
    observed = asyncio.Event()
    get = org.sessions.get_active
    seen = []

    def read(*args: Any) -> str | None:
        current = get(*args)
        seen.append(current)
        if len(seen) == 2:
            observed.set()
        return current

    def post() -> Any:
        return submit(client, "original", body, agent=agent)

    with patch.object(org.event_bus, "publish", wraps=org.event_bus.publish) as publish:
        async with org.db_lock:
            with patch.object(org.sessions, "get_active", side_effect=read):
                posts = [asyncio.create_task(post()) for _ in range(2)]
                await asyncio.wait_for(observed.wait(), 5)
                assert seen == ["original", "original"]
        winner, loser = sorted(await asyncio.gather(*posts), key=lambda r: r.status_code)
        assert winner.status_code == 200 and loser.status_code == 409
        assert loser.json()["detail"]["code"] == "unknown_session"
        assert publish.await_count == 1 and publish.call_args.args[1]["type"] == "completion_reported"
        first, = org.db.get_task_results(PREDECESSOR)
        assert (await post()).status_code == 200 and publish.await_count == 1
        if bound:
            for change in ({"confidence": 91}, {"output_summary": "Other"}, {"decision": {"action": "done"}},
                           {"manager_self_evaluation": None}):
                conflict = await submit(client, "original", body | change, agent=agent)
                assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "v2_attempt_payload_mismatch"
        org.sessions.set_active(PREDECESSOR, agent, "original", org_slug=org.slug)
        assert (await post()).status_code == 200 and publish.await_count == 2
        assert org.sessions.get_active(PREDECESSOR, agent) is None
        assert org.db.get_task_results(PREDECESSOR) == [first]
        assert len(org.db.fetch_all_readonly("SELECT * FROM authority_policy_v2_attempts")) == int(bound)


@pytest.mark.parametrize("winner", ["close", "correction"])
async def test_overlapping_close_and_correction(org_client: OrgClient, winner: str) -> None:
    from runtime.orchestrator.run_step import _close_invalid_escalation
    from runtime.daemon.routes import tasks
    from threading import Barrier, Event
    org, client = org_client
    active_root(org)
    assert (await submit(client, "original", malformed())).status_code == 400
    captured = org.db.get_task(PREDECESSOR)
    ready, released = Barrier(2, timeout=5), Event()
    original = tasks.completion_content

    def content(*args: Any, **kwargs: Any) -> None:
        original(*args, **kwargs)
        ready.wait()
        if winner == "close":
            assert released.wait(5)

    def close() -> bool:
        ready.wait()
        if winner == "correction":
            assert released.wait(5)
        result = _close_invalid_escalation(org.orchestrator, captured)
        released.set()
        return result

    with patch.object(tasks, "completion_content", content), patch.object(org.orchestrator, "notify_escalated") as notice:
        closing_task = asyncio.create_task(asyncio.to_thread(close))
        response = await submit(client, "original", escalation())
        released.set()
        assert await closing_task == (winner == "close")
        assert response.status_code == (200 if winner == "correction" else 409)
        assert notice.call_count == int(winner == "close")
    if winner == "close":
        assert_automatic(org, "original")
    else:
        assert not audit(org, "escalation")
        assert len(org.db.get_task_results(PREDECESSOR)) == 1


async def test_proven_dead_root_preserves_refusal(org_client: OrgClient) -> None:
    from runtime.daemon.task_cleanup_recovery import fail_dead_session
    from runtime.orchestrator.run_step import _RootWorktreeTransitions
    org, client = org_client
    active_root(org)
    assert (await submit(client, "original", malformed())).status_code == 400
    task = org.db.get_task(PREDECESSOR)
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        for proof in (False, True):
            fail_dead_session(org.db, org.orchestrator, task, "dead", None, _RootWorktreeTransitions(),
                              proof=lambda: proof)
            assert notice.call_count == int(proof)
    assert_automatic(org, "original")


async def test_other_owner_actions_and_budget(org_client: OrgClient) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    queue = TaskQueue()
    org.orchestrator.attach_queue(queue)
    (org.root / "org/config.yaml").write_text("reviewer_agents: [other]\nmax_revise_rounds: 1\n")
    leg = dict(agent="worker", prompt="Collect data")
    attestation = dict(recovery_reason="Replace plan", policy_product_intent_unchanged=True,
        no_budget_or_external_commitment=True, no_permission_or_cross_team_change=True,
        no_schema_auth_security_privacy_or_data_access_change=True, no_unresolved_founder_gate=True)
    for case, owner, decision, status, size in [
            ("self", "worker", dict(action="delegate", **leg), "in_progress", 1),
            ("peer", "worker", dict(action="delegate", agent="other", prompt="Outside team"), "pending", 0),
            ("fanout", "manager", dict(action="fanout", children=[leg, leg], width_cap_ack=2), "in_progress", 2),
            ("parallel", "manager", dict(action="parallel", children=[leg, leg], width_cap_ack=2), "in_progress", 2),
            ("budget", "manager", dict(action="delegate", **leg), "escalated", 1),
            ("successor", "manager", dict(action="supersede", successor_brief="New plan",
                                          rationale="Split work", attestation=attestation), "superseded", 0)]:
        tid = "TASK-" + case
        active_root(org, tid, tid, owner, revision_count=int(case == "budget"))
        if case == "budget":
            org.db.insert_task(TaskRecord(id="TASK-worker", parent_task_id=tid, status=TaskStatus.COMPLETED,
                                          assigned_agent="worker", brief="Prior work", task_type="subtask"))
        response = await submit(client, tid, dict(output_summary="Action", decision=decision), tid, owner)
        assert response.status_code == 200, response.text
        result, = org.db.get_task_results(tid)
        report = org.orchestrator._read_completion_from_db(tid, owner, tid)
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, tid, report, result_row_id=result["id"])
        task = org.db.get_task(tid)
        assert task.status.value == status and len(org.db.get_children(tid)) == size, (case, task.note)
        rows = org.db.get_audit_logs(tid)
        assert not any(r["action"] == "escalation_refused" for r in rows)
        if case == "budget":
            event, = [r for r in rows if r["action"] == "escalation"]
            hook, = [r["payload"] for r in rows if r["action"] == "authority_hook"]
            assert "iteration_budget_exhausted" in task.note and hook["outcome"] == "not_applicable"
            assert hook["causal_escalation_audit_id"] == event["id"]
        if case == "peer":
            assert len(org.db.get_task_results(tid)) == 2
        if case == "successor":
            assert len(org.db.fetch_all_readonly("SELECT * FROM manager_supersessions")) == 1


@pytest.mark.parametrize("kind", ["null", "malformed", "interrupted", "identity_pending"])
async def test_v2_assessment_controls(org_client: OrgClient, kind: str) -> None:
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    active_root(org, agent="manager")
    with org.db._task_pause_store.writer(PREDECESSOR):
        org.db._task_pause_store.ensure_uncommitted(PREDECESSOR)
    evaluation = bind_policy(org, "original")
    evaluation["manager_session_id"] = "wrong"
    body = escalation()
    body["decision"]["_manager_self_evaluation"] = evaluation
    body["decision"]["_authority_v2_admission"] = {"forged": True}
    if kind != "interrupted":
        body["manager_self_evaluation"] = {"null": None, "malformed": False}.get(kind, evaluation)
    assert (await submit(client, "original", body, agent="manager")).status_code == 200
    row, = org.db.get_task_results(PREDECESSOR)
    raw = json.loads(row["decision_json"])
    assert "forged" not in row["decision_json"] and raw["_manager_self_evaluation"] != evaluation
    attempt = org.db.get_authority_policy_v2_attempt_for_result(row["id"])
    assert attempt and attempt.assessment_digest
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "manager", "original")

    async def consume() -> None:
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, PREDECESSOR, report, result_row_id=row["id"])

    with patch.object(org.orchestrator, "notify_escalated") as notify:
        if kind == "interrupted":
            class PowerLoss(BaseException):
                pass
            with patch.object(AuthorityPolicyStore, "finalize_v2_attempt_refusal", side_effect=PowerLoss):
                with pytest.raises(PowerLoss):
                    await consume()
            assert not notify.called and not audit(org, "escalation")
            assert org.db.get_authority_policy_v2_attempt_for_result(row["id"]).stage == "consumed_audited"
        elif kind == "identity_pending":
            with patch.object(AuthorityPolicyStore, "finalize_v2_attempt_refusal", side_effect=sqlite3.OperationalError):
                await consume()
            assert notify.call_count == 1
            assert audit(org, "escalation")[0]["payload"]["result_id"] == row["id"]
        else:
            await consume()
            assert notify.call_count == 1
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert notify.call_count == int(kind == "interrupted")
    current = org.db.get_task(PREDECESSOR)
    assert current.status == TaskStatus.ESCALATED and len(audit(org, "escalation")) == 1
    if kind != "identity_pending":
        assert current.note == "authority_v2_refusal:policy_no_continue"


@pytest.mark.parametrize("cut", ["before_commit", "before_delivery", "after_delivery"])
async def test_authored_interruption(org_client: OrgClient, cut: str) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    org, client = org_client
    active_root(org, dispatched_from_thread_id=THREAD)
    org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR, dispatcher="keeper",
                                               target_agent="worker", team="retiring")
    assert (await submit(client, "original", escalation())).status_code == 200
    row, = org.db.get_task_results(PREDECESSOR)
    report = completion_report_from_result_row(PREDECESSOR, row)
    org.orchestrator._log_step_result(PREDECESSOR, ExecutorResult(True, 1, "original"), report, result_row_id=row["id"])

    class PowerLoss(BaseException):
        pass

    async def consume() -> None:
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, PREDECESSOR, report, result_row_id=row["id"])

    if cut == "before_commit":
        with patch.object(org.db, "try_escalate", side_effect=PowerLoss), pytest.raises(PowerLoss):
            await consume()
    elif cut == "before_delivery":
        with patch.object(org.orchestrator, "notify_escalated", side_effect=PowerLoss), pytest.raises(PowerLoss):
            await consume()
    else:
        with patch.object(org.orchestrator, "notify_escalated") as notice:
            await asyncio.gather(consume(), consume())
            assert notice.call_count == 1
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        if cut == "before_commit":
            await startup_delivery(org)
        else:
            for _ in range(2):
                await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert notice.call_count == int(cut == "before_commit")
    assert len(org.db.list_thread_messages(THREAD)) == int(cut != "before_delivery")
    event, = audit(org, "escalation")
    assert event["payload"]["result_id"] == row["id"]
    assert len(audit(org, "completion_report")) == len(audit(org, "orchestration_step")) == 1


async def test_refusal_write_fault(org_client: OrgClient) -> None:
    org, client = org_client
    active_root(org)
    with patch.object(org.db, "insert_audit_log_uncommitted", side_effect=sqlite3.OperationalError("receipt")):
        with pytest.raises(sqlite3.OperationalError):
            await submit(client, "original", malformed())
    assert not audit(org, "escalation_refused") and not org.db.get_task_results(PREDECESSOR)
    assert not org.db.in_transaction and org.sessions.get_active(PREDECESSOR, "worker") == "original"
    assert (await submit(client, "original", escalation())).status_code == 200


async def test_omission_and_pause_controls(org_client: OrgClient) -> None:
    from runtime.infrastructure.task_pause_controls import PauseControlError
    org, client = org_client
    active_root(org)
    response = await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/pause", json=dict(expected_generation=0))
    assert response.status_code == 200
    with pytest.raises(PauseControlError):
        claim_recovery(org)
    assert not org.db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")
    assert not audit(org, "escalation_refused")
    for index, legacy in enumerate((False, True)):
        tid = f"TASK-old-{index}"
        active_root(org, tid, tid)
        if legacy:
            org.db.insert_task_result(tid, "worker", tid, json.dumps(dict(action="escalate", reason="Old wording")), 90)
    org = reopen(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        await asyncio.to_thread(_sweep_on_startup, org.db, TaskQueue(), org.slug, org.orchestrator)
        assert notify.call_count == 1
    assert org.db.get_task("TASK-old-0").status == TaskStatus.FAILED
    assert org.db.get_task("TASK-old-1").note == "Old wording"


@pytest.mark.parametrize("rc,recovery", [(0, False), (1, False), (None, False), (0, True), (1, True)])
async def test_real_omission_without_escalation(org_client: OrgClient, rc: int | str | None, recovery: Any) -> None:
    org, _ = org_client
    owner = org.root / "org/agents/worker.md"
    owner.write_text(owner.read_text().replace("executor: claude", "executor: codex"))
    org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="worker", team="retiring", brief="Timing"))
    _, notices = await launch_step(org, "worker", lambda sid: None, rc=rc, recover=recovery)
    assert org.db.get_task(PREDECESSOR).status == TaskStatus.FAILED
    assert not notices and not audit(org, "escalation") and not audit(org, "escalation_refused")
    assert len(org.db.fetch_all_readonly("SELECT * FROM task_completion_recoveries")) == int(recovery)


@pytest.mark.parametrize("size", ["escaped", "history", "supported", "note", "audit"])
async def test_escalation_projection_bytes(org_client: OrgClient, size: str) -> None:
    org, client = org_client
    db = org.db
    loop = asyncio.get_running_loop()
    if size == "audit":
        active_root(org, dispatched_from_thread_id=THREAD)
        org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR,
            dispatcher="keeper", target_agent="worker", team="retiring")
    else:
        active_root(org)
    large = "A" * (270 * 1024)
    if size == "history":
        with db._lock, db._conn:
            for i in range(86):
                prior = dict(escalation()["decision"]["escalation"], trigger=large, decision_requested="Old ask")
                db.insert_audit_log_uncommitted(PREDECESSOR, "orchestrator", "orchestration_step",
                    dict(step_number=i, decision=dict(action="escalate", escalation=prior, reason=large)))
                db.insert_audit_log_uncommitted(PREDECESSOR, "worker", "escalation", dict(reason=large))
                db.insert_task_result(PREDECESSOR, "worker", f"past-{i}", "Old ask", 90,
                    decision_json=json.dumps(dict(action="escalate", escalation=prior, reason=large)))
    body = escalation()
    parts = body["decision"]["escalation"]
    if size == "note":
        # A note that cannot fit even by itself would hide the whole task.
        parts["trigger"] = "N" * (4 * 1024**2)
        refused = await submit(client, "original", body)
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "invalid_escalation"
        assert "shorten" in refused.text.lower() and "NNNN" not in refused.text
        assert not db.get_task_results(PREDECESSOR)
        assert org.sessions.get_active(PREDECESSOR, "worker") == "original"
        with patch.object(org.orchestrator, "notify_escalated") as notice:
            await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, org.orchestrator)
        assert notice.call_count == 1 and len(audit(org, "escalation_refused")) == 1
        for suffix in ("", "/recall"):
            group = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")).json()["escalation_reason"]
            assert group["decision_requested"] is None and "invalid escalation" in group["secondary"]
        return
    if size == "supported":
        before = json.loads(await asyncio.to_thread(cli_details, org_client, loop, True))
        assert before["audit_log"] == [] and not before.get("history_truncated")
        assert before["work_status"]["reason"] == "no_session_start"
        assert "No substantive update recorded" in await asyncio.to_thread(cli_details, org_client, loop, False)
    org.orchestrator._audit.log_session_start(PREDECESSOR, "worker", "synthetic", session_id="original")
    if size != "history":
        parts["trigger"] = large if size == "supported" else "\n".join(["记录"] * (330_000 if size == "audit" else 165_000))
    response = await submit(client, "original", body)
    assert response.status_code == 200
    original = db.get_latest_task_result(PREDECESSOR, "worker", "original")
    assert (len(original["decision_json"].encode()) > 4 * 1024**2) == (size in ("escaped", "audit"))
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        await asyncio.to_thread(_sweep_on_startup, db, TaskQueue(), org.slug, org.orchestrator)
    assert notice.call_count == 1 and db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
    views = [await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}") for suffix in ("", "/recall")]
    assert [r.status_code for r in views] == [200, 200]
    detail, recall = (r.json() for r in views)
    assert detail["work_status"]["reason"] == "escalated"
    group = detail["escalation_reason"]
    assert group == recall["escalation_reason"] and "Old ask" not in str(group)
    if size == "audit":
        message, = db.list_thread_messages(THREAD)
        assert "causal_terminal_result" not in message.system_payload
        assert message.system_payload["reason"] == group["secondary"]
    if size in ("escaped", "audit"):
        assert group["primary"] is group["decision_requested"] is group["recommendation"] is None
        assert PREDECESSOR in group["secondary"] and "inspect" in group["secondary"].lower()
    else:
        assert group["primary"] == "\n".join(list(parts.values())[:3])
        assert group["decision_requested"] == parts["decision_requested"]
        assert group["recommendation"] == parts["recommendation"]
    if size == "supported":
        assert detail["results"] == [original] and detail["audit_log"] == db.get_audit_logs(PREDECESSOR)
    else:
        assert detail["history_truncated"] is True
        assert detail["results"] is None and not detail["audit_log"]
    assert db.get_latest_task_result(PREDECESSOR, "worker", "original") == original

    url = f"{PREFIX}/tasks/{PREDECESSOR}"
    # Retain every original row, including historical pairs, across resolution and B.
    saved = {table: db.fetch_all_readonly(f"SELECT * FROM {table} WHERE task_id=? ORDER BY id", (PREDECESSOR,))
             for table in ("task_results", "audit_log")}

    async def read_after(status: str) -> tuple[dict, dict]:
        responses = [await client.get(url + suffix) for suffix in ("", "/recall")]
        assert [r.status_code for r in responses] == [200, 200]
        current, recalled = (r.json() for r in responses)
        assert current["task"]["status"] == recalled["status"] == status
        if status != "in_progress":
            work = current["work_status"]
            assert not work["applicable"] and work["state"] == "not_applicable"
            assert work["reason"] == ("terminal" if status == "cancelled" else status)
        for table, rows in saved.items():
            assert db.fetch_all_readonly(f"SELECT * FROM {table} WHERE task_id=? AND id<=? ORDER BY id",
                                         (PREDECESSOR, rows[-1]["id"])) == rows
        if size == "supported":
            assert not current.get("history_truncated")
            assert current["results"] == db.get_task_results(PREDECESSOR)
            assert current["audit_log"] == db.get_audit_logs(PREDECESSOR)
        else:
            assert current["history_truncated"] is True
            assert current["results"] is None and current["audit_log"] == []
        return current, recalled

    cancel = size == "audit"
    if cancel:
        resolution = await client.post(url + "/cancel", json=dict(rationale="Stop"))
    else:
        resolution = await client.post(url + "/resolve-escalation",
            json=dict(decision="continue", rationale="Collect evidence"))
    assert resolution.status_code == 200
    resolved = await read_after("cancelled" if cancel else "pending")
    assert all(view.get("escalation_reason") is None for view in resolved)
    if cancel:
        return

    second = escalation(zh=True)

    def submit_second(sid: str) -> None:
        # Inspect the admitted turn before the callback makes work status inapplicable.
        heartbeat = datetime.now(timezone.utc).isoformat()
        db.update_task(PREDECESSOR, last_heartbeat=heartbeat)
        org.orchestrator._audit.log_session_start(PREDECESSOR, "worker", "synthetic",
                                                  session_id=sid, executor="claude", model="current-model")
        if size == "supported":
            started = json.loads(cli_details(org_client, loop, True))
            assert started["work_status"]["state"] == "newly_started"
            assert started["work_status"]["latest_progress"] is None
            assert "No substantive update recorded" in cli_details(org_client, loop, False)

        milestone = "Recorded current milestone"
        org.orchestrator._audit.log_progress(PREDECESSOR, "worker", milestone)
        starts = audit(org, "session_start")
        assert [(r["agent"], r["payload"]["session_id"]) for r in starts] == [("worker", "original"), ("worker", sid)]
        receipt, = audit(org, "progress")
        assert receipt["id"] > starts[-1]["id"] and receipt["agent"] == "worker"
        assert receipt["payload"]["message"] == milestone
        live, recalled = asyncio.run_coroutine_threadsafe(read_after("in_progress"), loop).result(15)
        assert live["escalation_reason"] is None and recalled.get("escalation_reason") is None
        work = live["work_status"]
        assert work["applicable"] and work["heartbeat"] == {"timestamp": heartbeat, "freshness": "fresh"}
        machine = json.loads(cli_details(org_client, loop, True))
        assert machine["work_status"] == work and machine.get("history_truncated") == live.get("history_truncated")
        text = cli_details(org_client, loop, False)
        assert "Heartbeat:" in text and "(fresh)" in text
        if size == "supported":
            assert work["state"] == "recent_progress" and work["reason"] is None
            assert work["session_start_ts"] == starts[-1]["timestamp"]
            assert work["latest_progress"] == dict(timestamp=receipt["timestamp"], agent="worker", message=milestone)
            assert "Start:" in text and f'— "{milestone}"' in text
        else:
            assert work["state"] == "unavailable" and work["reason"] == "history_truncated"
            assert work["session_start_ts"] is work["latest_progress"] is None
            assert "Update unavailable" in text and "Start:" not in text and milestone not in text
        assert "No substantive update recorded" not in text
        assert callback(client, loop, None, org.slug, "worker", sid, **second).status_code == 200

    await launch_step(org, "worker", submit_second)
    request = second["decision"]["escalation"]
    for view in await read_after("escalated"):
        current = view["escalation_reason"]
        assert current["primary"] == "\n".join(list(request.values())[:3])
        assert current["decision_requested"] == request["decision_requested"]
        assert current["recommendation"] == request["recommendation"]
        assert parts["decision_requested"] not in str(current) and "Old ask" not in str(current)


async def test_historical_projection_limits(org_client: OrgClient) -> None:
    org, client = org_client
    db = org.db
    active_root(org)
    db.update_task(PREDECESSOR, status=TaskStatus.ESCALATED)
    step = {"decision": dict(action="escalate", reason="Prior request")}
    refusal = dict(reason="authority_v2_refusal", refusal_code="future_code")
    db.insert_audit_log(PREDECESSOR, "orchestrator", "orchestration_step", step)
    db.insert_audit_log(PREDECESSOR, "worker", "escalation", refusal)

    async def read() -> dict | None:
        return (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()["escalation_reason"]

    first = await read()
    assert first["primary"] == "Prior request" and first["secondary"] == "future_code"
    for other in ("config:" + PREDECESSOR, "TASK-other"):
        db.insert_audit_log(other, "orchestrator", "orchestration_step", step)
    db.insert_audit_log(PREDECESSOR, "orchestrator", "orchestration_step", {"decision": {"action": "done"}})
    db.insert_audit_log(PREDECESSOR, "worker", "escalation", refusal)
    assert (await read())["primary"] is None
    with db._lock, db._conn:
        db.insert_audit_log_uncommitted(PREDECESSOR, "orchestrator", "orchestration_step", step)
        for _ in range(254):
            db.insert_audit_log_uncommitted(PREDECESSOR, "orchestrator", "orchestration_step", {})
        db.insert_audit_log_uncommitted(PREDECESSOR, "worker", "escalation", refusal)
    assert (await read())["primary"] == "Prior request"
    db.insert_audit_log(PREDECESSOR, "orchestrator", "orchestration_step", {})
    rows = db.get_escalation_episode_audit_tail(PREDECESSOR)
    assert len(rows) == 256 and rows[0]["id"] > rows[-1]["id"]
    assert (await read())["primary"] is None
    db.update_task(PREDECESSOR, status=TaskStatus.PENDING)
    assert await read() is None


@pytest.mark.parametrize("kind,agent,bound", [
    *(pytest.param(k, "worker", False, id=k) for k in
      ("absent", "accepted", "structured", "diagnostic", "park", "mismatch", "missing_result", "stale", "late")),
    ("park", "manager", False), ("park", "manager", True), ("late", "manager", True),
    ("park_read", "manager", False), ("park_read", "manager", True), ("park_prefix", "manager", True),
])
async def test_zombie_recovery_arbitration(
    org_client: OrgClient, continue_api: ContinueAPI, kind: str, agent: str, bound: bool,
) -> None:
    from runtime.daemon import zombie_reaper
    org, client = org_client
    db = org.db
    now = datetime.now(timezone.utc)
    park = kind in ("park", "stale", "late", "park_read", "park_prefix")
    action = "task_blocked_on_jobs" if park else "escalation"
    body = escalation() if kind in ("accepted", "structured") else dict(output_summary="Current recovery diagnostic")
    if kind in ("absent", "accepted"):
        active_root(org)
        db.update_task(PREDECESSOR, executor_pid=987654, last_heartbeat=(now-timedelta(days=1)).isoformat())
        if kind == "accepted":
            publish_recovery(org, claim_recovery(org))
            assert (await submit(client, "recovery", body)).status_code == 200
    else:
        loop = asyncio.get_running_loop()
        owner = org.root / f"org/agents/{agent}.md"
        owner.write_text(owner.read_text().replace("executor: claude", "executor: codex"))
        db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent=agent, team="retiring", brief="Timing"))
        if park:
            if agent == "worker":
                add_job(db, "A")
            body.update(status="blocked", waiting_on_job_ids=["A"])

        def send(sid: str) -> None:
            assert db.set_task_executor_pid_if_current(task_id=PREDECESSOR, agent=agent, session_id=sid, pid=987654)
            db.update_task(PREDECESSOR, last_heartbeat=now.isoformat())
            assert callback(client, loop, None, org.slug, agent, sid, **body).status_code == 200
            assert_recovery_attempt(org, sid, bound)

        with interrupt_write(db, action):
            await launch_step(org, agent, send, recover=True, bound=bound,
                              original_job="A" if agent == "manager" else None)

    def unconsumed() -> None:
        task = db.get_task(PREDECESSOR)
        assert task.status == TaskStatus.IN_PROGRESS and task.block_kind is task.blocked_on_job_ids is None
        assert not audit(org, action) and not audit(org, "completion_report")
        assert org.orchestrator._queue._queue.empty()
        if kind != "absent":
            assert db.fetch_one_readonly("SELECT state FROM task_completion_recoveries")[0] == "callback_accepted"

    async def sweep(minutes: int, dead: bool = True) -> None:
        with patch.object(zombie_reaper, "_pid_is_dead", return_value=dead):
            await asyncio.to_thread(zombie_reaper._sweep_org_zombies, db, now=now+timedelta(minutes=minutes),
                                    uptime=1000, warm_up_seconds=0, orchestrator=org.orchestrator)

    unconsumed()
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        await sweep(6, dead=False)
        unconsumed()
        assert db.get_task(PREDECESSOR).zombie_flagged_at is None
        await sweep(6)
        unconsumed()
        assert len(audit(org, "zombie_flagged")) == 1 and not notice.called
        if kind == "absent":
            await sweep(1440)
            await sweep(2880)
            assert db.get_task(PREDECESSOR).status == TaskStatus.CANCELLED and not notice.called
            return
        row, = db.get_task_results(PREDECESSOR)
        sid = row["session_id"]
        if kind == "mismatch":
            db.insert_task_result(PREDECESSOR, "worker", sid, "Unrelated later diagnostic", 90)
            assert db.get_callback_result_id(PREDECESSOR, "worker", sid) != row["id"]
        if kind == "missing_result":
            with db.task_transition_transaction():
                db.execute("UPDATE task_completion_recoveries SET accepted_result_id=?", (row["id"] + 1,))
        if kind in ("mismatch", "missing_result", "stale", "late"):
            # Lose ownership either before selection or at the real park writer.
            target, method = ((db, "consume_accepted_blocked_task_completion_recovery") if kind == "late"
                              else (zombie_reaper, "_consume_zombie_fingerprint"))
            consume = getattr(target, method)
            before = []

            def race(*args: Any, **kwargs: Any) -> object:
                if kind in ("stale", "late"):
                    db.update_task(PREDECESSOR, current_session_id="replacement", zombie_flagged_at=OLD.isoformat())
                before.append(interruption_rows(db))
                return consume(*args, **kwargs)

            with patch.object(target, method, race):
                await sweep(7)
            unconsumed()
            assert before == [interruption_rows(db)] and not notice.called
            return
        prefix = None
        if kind == "park_read":
            before = interruption_rows(db)
            with fail_wait_selection(org):
                await sweep(7)
            assert interruption_rows(db) == before
        if kind == "park_prefix":
            prefix = previous_wait_report(org)
            before = interruption_rows(db)
            with interrupt_write(db, action):
                await sweep(7)
            assert interruption_rows(db) == before and org.orchestrator._queue._queue.empty()
        await sweep(7)
        if prefix:
            assert wait_report_rows(db) == [prefix]
        if park:
            assert_recovery_park(org, agent, sid, body["output_summary"], bound)
        await sweep(8)
        assert notice.call_count == int(not park)
    ledger = db.fetch_one_readonly("SELECT * FROM task_completion_recoveries")
    assert (ledger["state"], ledger["accepted_result_id"], ledger["accepted_result_session_id"]) == (
        "callback_consumed", row["id"], sid)
    task = db.get_task(PREDECESSOR)
    if bound:
        assert task.zombie_flagged_at is not None and not audit(org, "zombie_cleared")
    else:
        assert task.zombie_flagged_at is None and len(audit(org, "zombie_cleared")) == 1
    completion, = audit(org, "completion_report")
    assert completion["agent"] == agent and completion["payload"]["output_summary"] == body["output_summary"]
    assert org.orchestrator._queue._queue.empty()
    event, = audit(org, action)
    if park:
        assert task.status == TaskStatus.IN_PROGRESS and task.block_kind.value == "blocked_on_job"
        assert json.loads(task.blocked_on_job_ids) == ["A"] and task.note == body["output_summary"]
        assert event["payload"] == dict(agent=agent, blocking_job_ids=["A"], output_summary_excerpt=task.note)
    else:
        assert task.status == TaskStatus.ESCALATED and task.block_kind is None
        if kind == "diagnostic":
            reason = ("Task owner omitted the `decision` field and its `output_summary` is not JSON. "
                      "The completion payload must include a `decision` object (delegate/done/escalate/fanout). "
                      "Preview: 'Current recovery diagnostic'")
            assert event["payload"] == dict(reason=reason)
        else:
            fields = body["decision"]["escalation"]
            reason = "\n".join(fields[key] for key in ("trigger", "blocked_work", "authority_gap"))
            assert event["payload"] == dict(reason=reason, result_id=row["id"], session_id=sid)
        assert task.note == reason
        notice.assert_called_once_with(task_id=PREDECESSOR, agent="worker", reason=reason,
                                       last_summary=body["output_summary"])
    org = restart_queue(org, client)
    with patch.object(org.orchestrator, "notify_escalated") as replay:
        await asyncio.to_thread(_sweep_on_startup, org.db, org.orchestrator._queue, org.slug, org.orchestrator)
    assert not replay.called and org.orchestrator._queue._queue.empty()
    assert org.db.get_task(PREDECESSOR) == task and audit(org, action) == [event]
    if prefix:
        assert wait_report_rows(org.db) == [prefix]
    if park:
        assert org.db.get_task_results(PREDECESSOR) == [row]
    assert audit(org, "completion_report") == [completion]
    assert org.db.fetch_one_readonly("SELECT * FROM task_completion_recoveries") == ledger
    if not park:
        continue_api.attach(org)
        await continue_api.win("Retry")


# THR-461. Real request admission and writer, no lifespan or queue workers.
RESOLVE = f"{PREFIX}/tasks/{PREDECESSOR}/resolve-escalation"
OLD = datetime(2024, 1, 1, tzinfo=timezone.utc)
STALE = {"code": "task_not_escalated"}
CHILDREN = {"code": "cannot_continue_live_children",
            "remedy": "Use supersede to mint a successor task instead."}
FENCED = {"code": "cannot_continue_generation_fenced",
          "remedy": "A prior turn remains unresolved. Inspect its record, then supersede or cancel this task."}


def continued(rationale: str) -> dict:
    return dict(decision="continue", rationale=rationale)


def resolution(rationale: str, decision: str = "continue") -> tuple:
    return ("founder", "escalation_resolved",
            dict(decision=decision, rationale=rationale, resolution_path="manual_break_glass"))


def persisted(org: OrgState) -> tuple[dict, list]:
    # Independent even while the route owns SQLite. Keep raw timestamps and links.
    with closing(sqlite3.connect(org.db.path, timeout=2)) as reader:
        reader.row_factory = sqlite3.Row
        reader.execute("BEGIN").close()
        tasks = {row["id"]: dict(row) for row in reader.execute("SELECT * FROM tasks")}
        events = [dict(row) for row in reader.execute("SELECT * FROM audit_log ORDER BY id")]
        return tasks, events


def receipts(events: list) -> list:
    return [(r["agent"], r["action"], json.loads(r["payload"])) for r in events
            if r["task_id"] == PREDECESSOR and r["action"] in
            ("escalation_resolved", "escalation_superseded", "task_cancelled")]


class ContinueAPI:
    def __init__(self, org: OrgState, client: httpx.AsyncClient):
        self.client = client
        self.attempts = []
        self.mutex = threading.Lock()
        self.attach(org)

    def attach(self, org: OrgState) -> None:
        self.org = org
        self.queue = TaskQueue()
        self.queue.bind_loop(asyncio.get_running_loop())
        self.client._transport.app.state.daemon.queue = self.queue
        org.orchestrator.attach_queue(self.queue)

    def seed(self, *, legacy=False, **fields) -> None:
        self.org.db.insert_task(TaskRecord(id=PREDECESSOR, brief="Timing", team="retiring",
            status=TaskStatus.ESCALATED, assigned_agent="worker", orchestration_step_count=3,
            current_session_id="original", note="Same reason", created_at=OLD, updated_at=OLD,
            zombie_flagged_at=OLD, **fields))
        if not legacy:
            self.org.orchestrator._audit.log_escalation(PREDECESSOR, "worker", "Same reason")

    def effects(self) -> tuple:
        db = self.org.db
        with self.mutex:
            attempts = list(self.attempts)
        # Include the evidence a rejected request must not spend or consume.
        tables = ("task_results", "task_completion_recoveries", "task_pause_controls",
                  "workflow_task_ownership", "authority_continue_envelopes",
                  "authority_policy_v2_root_dispatch", "authority_policy_v2_continue_envelopes")
        evidence = [[tuple(r) for r in db.execute(f"SELECT * FROM {table}")] for table in tables]
        return (persisted(self.org), evidence, attempts, list(self.queue._queue._queue),
                self.org.thread_queue.size, self.org.db.list_thread_messages(THREAD))

    async def rejected(self, detail: dict, request=None, *, status=409, before=None) -> None:
        if before is None:
            before = self.effects()
        if request is None:
            request = self.client.post(RESOLVE, json=continued("Retry"))
        response = await asyncio.wait_for(request, 10)
        assert response.status_code == status, response.text
        assert response.json() == {"detail": detail}
        assert self.effects() == before

    async def win(self, rationale: str, request=None, *, before=None) -> None:
        if before is None:
            before = self.effects()
        (tasks, events), _, attempts, items, *_ = before
        calls = len(attempts)
        if request is None:
            request = self.client.post(RESOLVE, json=continued(rationale))
        response = await asyncio.wait_for(request, 10)
        assert response.status_code == 200, response.text
        assert response.json() == dict(ok=True, task_id=PREDECESSOR, new_status="pending")
        after, logs = persisted(self.org)
        updated = after[PREDECESSOR]["updated_at"]
        assert datetime.fromisoformat(updated) > datetime.fromisoformat(tasks[PREDECESSOR]["updated_at"])
        note = "founder continued" + (": " + rationale.strip() if rationale.strip() else "")
        tasks[PREDECESSOR].update(status="pending", updated_at=updated, block_kind=None,
                                  zombie_flagged_at=None, note=note)
        assert after == tasks
        assert logs[:-1] == events and receipts(logs[-1:]) == [resolution(rationale)]
        assert self.attempts[calls:] == [(PREDECESSOR, (after, logs))]
        assert list(self.queue._queue._queue) == items + [(self.org.slug, PREDECESSOR, None)]
        await self.rejected(STALE | {"current_status": "pending"})


@pytest.fixture
async def continue_api(org_client: OrgClient, monkeypatch) -> ContinueAPI:
    from runtime.daemon.routes import tasks
    api = ContinueAPI(*org_client)
    publish = tasks.enqueue_task

    def observe(state, slug, task_id, **kw):
        org = api.org
        assert not org.db_lock.locked()
        # Probe actual availability from the publisher thread. _is_owned alone
        # here couldn't distinguish a free lock from a blocked route thread.
        for lock in (org.db._task_pause_store.gate(PREDECESSOR), org.orchestrator._team_moves.gate,
                     org.db._lock):
            assert not lock._is_owned() and lock.acquire(blocking=False)
            lock.release()
        assert not org.db.in_transaction and slug == org.slug
        with api.mutex:
            api.attempts.append((task_id, persisted(org)))
        publish(state, slug, task_id, **kw)

    monkeypatch.setattr(tasks, "enqueue_task", observe)
    return api


@asynccontextmanager
async def waiting_continue(api: ContinueAPI, *, late=False):
    """Stop A only, either in admission or at the async writer wait."""
    from runtime.daemon.routes import tasks
    org = api.org
    entered, resume = asyncio.Event(), asyncio.Event()
    admit, acquire = tasks.admit_async, org.db_lock.acquire

    async def admission(root, *content):
        if content[0] == "A":
            assert not org.db_lock.locked() and not org.db.in_transaction
            assert not org.db._lock._is_owned() and not org.db._task_pause_store.gate(PREDECESSOR)._is_owned()
            entered.set()
            await asyncio.wait_for(resume.wait(), 15)
        return await admit(root, *content)

    async def acquiring():
        entered.set()
        return await acquire()

    if late:
        await acquire()
    hook = patch.object(org.db_lock, "acquire", acquiring) if late else patch.object(tasks, "admit_async", admission)
    with hook:
        request = asyncio.create_task(api.client.post(RESOLVE, json=continued("A")))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert not request.done() and not org.db.in_transaction
            yield request
        finally:
            if late:
                org.db_lock.release()
            else:
                resume.set()
            # B has settled. Observe any extra tail, wake or launch by A.
            from runtime.orchestrator import run_step
            with ExitStack() as stack:
                calls = [stack.enter_context(patch.object(obj, name, wraps=getattr(obj, name)))
                         for obj, name in ((run_step, "_kill_jobs_for_terminating_task"),
                                           (run_step, "_enqueue_parent_if_waiting"),
                                           (tasks, "_await_root_worktree_batch"),
                                           (org.sessions, "iter_task_cancel_controls"),
                                           (org.orchestrator, "_run_agent"),
                                           (org.orchestrator, "notify_escalated"))]
                await asyncio.wait_for(asyncio.shield(request), 10)
                for call in calls:
                    call.assert_not_called()


@pytest.mark.parametrize("rationale,legacy", [("  retry  ", False), ("   ", True)])
async def test_continue_c01(continue_api: ContinueAPI, rationale, legacy):
    api = continue_api
    api.seed(legacy=legacy)
    if legacy:
        api.org.db.insert_task(TaskRecord(id="TASK-child", brief="Done", parent_task_id=PREDECESSOR,
                                          status=TaskStatus.COMPLETED, completed_at=OLD))
    await api.win(rationale)


@pytest.mark.parametrize("winner", ["cancel", "supersede", "continue"])
async def test_continue_c02(continue_api: ContinueAPI, winner):
    api = continue_api
    api.seed()
    org = api.org
    async with waiting_continue(api) as request:
        if winner == "continue":
            await api.win("B")
        elif winner == "cancel":
            response = await api.client.post(f"{PREFIX}/tasks/{PREDECESSOR}/cancel", json={"rationale": "  stop  "})
            assert response.status_code == 200 and response.json() == dict(
                ok=True, task_id=PREDECESSOR, cancelled=[PREDECESSOR], killed=[])
            rows, logs = persisted(org)
            row = rows[PREDECESSOR]
            assert row["status"] == "cancelled" and row["note"] == "cancelled by founder: stop"
            assert row["cancelled_at"] and row["cancelled_at"] == row["completed_at"]
            assert receipts(logs) == [("founder", "task_cancelled", dict(rationale="stop", cascade=True))]
            assert not api.attempts and api.queue._queue.empty()
        else:
            response = await api.client.post(RESOLVE, json=dict(decision="supersede", rationale="B", brief="New"))
            assert response.status_code == 200 and response.json() == dict(
                ok=True, task_id=PREDECESSOR, new_status="superseded")
            rows, logs = persisted(org)
            successor, = rows.keys() - {PREDECESSOR}
            row = rows[PREDECESSOR]
            assert row["status"] == "superseded" and row["completed_at"] and row["cancelled_at"] is None
            suffix = "resolved by founder — B"
            assert row["note"] == f"Resolved: superseded by continuation {successor} — {suffix}"
            assert rows[successor]["status"] == "pending" and rows[successor]["parent_task_id"] is None
            assert receipts(logs) == [("founder", "escalation_superseded", dict(successor_root=successor,
                prior_block_kind="escalated", actor="founder", founder_note=suffix, thread_id=None)),
                resolution("B", "supersede")]
            assert [tid for tid, _ in api.attempts] == [successor]
            assert list(api.queue._queue._queue) == [(org.slug, successor, None)]
        before = api.effects()
    await api.rejected(STALE, request, before=before)


@pytest.mark.parametrize("variant", ["same-row", "missing", "unrelated", "real-same", "real-changed"])
async def test_continue_c03(continue_api: ContinueAPI, variant):
    api = continue_api
    org, client = api.org, api.client
    loop = asyncio.get_running_loop()

    async def escalate_again(changed=False):
        def send(sid):
            assert callback(client, loop, None, org.slug, "worker", sid, **escalation(changed)).status_code == 200
        sid, notices = await launch_step(org, "worker", send)
        assert len(notices) == 1
        return sid

    real = variant.startswith("real")
    if real:
        org.db.insert_task(TaskRecord(id=PREDECESSOR, brief="Timing", assigned_agent="worker", team="retiring"))
        original = await escalate_again()
    else:
        with patch("runtime.infrastructure.db.audit.datetime") as clock:
            clock.now.return_value = OLD
            api.seed(legacy=variant == "missing")
    rows, events = persisted(org)
    initial = org.db.get_task(PREDECESSOR)
    assert initial.status == TaskStatus.ESCALATED
    async with waiting_continue(api) as request:
        if real:
            await api.win("B")
            assert api.queue._queue.get_nowait() == (org.slug, PREDECESSOR, None)
            sid = await escalate_again(variant == "real-changed")
            current = org.db.get_task(PREDECESSOR)
            assert sid != original and current.orchestration_step_count == initial.orchestration_step_count + 1
            assert (current.note == initial.note) == (variant == "real-same")
        elif variant == "unrelated":
            org.orchestrator._audit.log_progress(PREDECESSOR, "worker", "Info")
            org.orchestrator._audit.log_escalation("TASK-other", "worker", "Same reason")
        else:
            if variant == "same-row":
                org.orchestrator._audit.log_escalation_resolved(PREDECESSOR, "continue", "B")
            with patch("runtime.infrastructure.db.audit.datetime") as clock:
                clock.now.return_value = OLD
                org.orchestrator._audit.log_escalation(PREDECESSOR, "worker", "Same reason")
            assert persisted(org)[0] == rows and org.db.get_task(PREDECESSOR) == initial
        before = api.effects()
        if variant != "unrelated":
            after, logs = before[0]
            assert after[PREDECESSOR]["status"] == "escalated" and logs[:len(events)] == events
            episodes = [r for r in logs if r["action"] == "escalation" and r["task_id"] == PREDECESSOR]
            if variant == "missing":
                assert len(episodes) == 1 and not receipts(logs)
            else:
                first, second = episodes
                if variant == "same-row":
                    assert first["timestamp"] == second["timestamp"] and first["payload"] == second["payload"]
                resolved, = [r for r in logs if r["action"] == "escalation_resolved"]
                assert first["id"] < resolved["id"] < second["id"] and receipts(logs) == [resolution("B")]
    if variant == "unrelated":
        await api.win("A", request, before=before)
    else:
        await api.rejected(STALE, request, before=before)
        await api.win("fresh")


async def test_continue_c03_snapshot(continue_api: ContinueAPI):
    """A second WAL writer commits E2 between the two initial reads."""
    api = continue_api
    api.seed()
    org = api.org
    get_task = org.db.get_task
    initial = persisted(org)
    after = []

    def interleave(tid):
        task = get_task(tid)
        if tid == PREDECESSOR and not after:
            with closing(sqlite3.connect(org.db.path, timeout=2)) as other, other:
                other.execute("""INSERT INTO audit_log (task_id, agent, action, payload, timestamp)
                    SELECT task_id, agent, action, payload, timestamp FROM audit_log
                    WHERE task_id=? AND action='escalation'""", (tid,)).close()
            after.append(api.effects())
        return task

    with patch.object(org.db, "get_task", interleave):
        response = await api.client.post(RESOLVE, json=continued("A"))
    before, = after
    rows, logs = before[0]
    assert rows == initial[0] and logs[:-1] == initial[1] and logs[-1]["id"] > logs[-2]["id"]
    assert response.status_code == 409 and response.json() == {"detail": STALE}
    assert api.effects() == before


@pytest.mark.parametrize("variant", ["prior", "late", "historical"])
async def test_continue_c04(continue_api: ContinueAPI, variant):
    api = continue_api
    api.seed()

    def stamp():
        status = "failed" if variant == "historical" else "escalated"
        with closing(sqlite3.connect(api.org.db.path)) as conn, conn:
            conn.execute("UPDATE tasks SET cancelled_at=?, status=?", (OLD.isoformat(), status)).close()
        assert persisted(api.org)[0][PREDECESSOR]["cancelled_at"] == OLD.isoformat()

    if variant == "late":
        async with waiting_continue(api, late=True) as request:
            stamp()
            before = api.effects()
        await api.rejected(STALE, request, before=before)
    else:
        stamp()
        await api.rejected(STALE | ({"current_status": "failed"} if variant == "historical" else {}))


@pytest.mark.parametrize("inherited", [False, True])
async def test_continue_c05(continue_api: ContinueAPI, inherited):
    api = continue_api
    org, client = api.org, api.client
    root = "TASK-parent" if inherited else PREDECESSOR
    loop = asyncio.get_running_loop()

    async def control(verb, generation):
        response = await client.post(f"{PREFIX}/tasks/{root}/{verb}", json={"expected_generation": generation})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["changed"] and body["pause"]["generation"] == generation + 1
        assert body["pause"]["root_task_id"] == root and body["pause"]["held"] == (verb == "pause")

    held = dict(code="root_paused", root_task_id=root, generation=1)
    if inherited:
        org.db.insert_task(TaskRecord(id=root, brief="Parent", status=TaskStatus.IN_PROGRESS))
        api.seed(parent_task_id=root)
        async with waiting_continue(api) as request:
            await control("pause", 0)
            before = api.effects()
        await api.rejected(held, request, before=before)
    else:
        org.db.insert_task(TaskRecord(id=root, brief="Timing", team="retiring", assigned_agent="worker"))

        def settle(sid):
            asyncio.run_coroutine_threadsafe(control("pause", 0), loop).result(10)
            assert callback(client, loop, None, org.slug, "worker", sid, **escalation()).status_code == 200

        await launch_step(org, "worker", settle)
        assert org.db.get_task(root).status == TaskStatus.ESCALATED
        await api.rejected(held)
    tasks, logs = persisted(org)
    await control("resume", 1)
    assert persisted(org)[0] == tasks and receipts(persisted(org)[1]) == receipts(logs) == []
    if not inherited:
        await api.rejected(dict(code="task_not_in_progress", root_task_id=root),
            client.post(f"{PREFIX}/tasks/{root}/pause", json={"expected_generation": 2}))
        await api.win("after resume")


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("child", ["pending", "in_progress", "blocked_on_job", "delegated", "escalated", "landed"])
async def test_continue_c06(continue_api: ContinueAPI, child, late):
    api = continue_api
    api.seed()
    org = api.org
    root = persisted(org)[0][PREDECESSOR]
    tid = "TASK-child"

    def insert():
        status = child if child in ("pending", "escalated") else "in_progress"
        block = child if child in ("blocked_on_job", "delegated") else None
        org.db.insert_task(TaskRecord(id=tid, brief="Child", parent_task_id=PREDECESSOR, status=status,
            block_kind=block, current_session_id="child", assigned_agent="worker", team="retiring"))
        if child == "blocked_on_job":
            org.db.update_task(tid, blocked_on_job_ids='["JOB-001"]')
            assert org.db.get_task(tid).blocked_on_job_ids == '["JOB-001"]'
        if child == "landed":
            org.db.insert_task_result(tid, "worker", "child", "Done", 95)
            assert org.db.get_task_results(tid)[0]["session_id"] == "child"
        rows, _ = persisted(org)
        assert rows[PREDECESSOR] == root
        assert (rows[tid]["status"], rows[tid]["block_kind"]) == (status, block)

    if late:
        async with waiting_continue(api, late=True) as request:
            insert()
            before = api.effects()
        await api.rejected(CHILDREN, request, before=before)
    else:
        insert()
        await api.rejected(CHILDREN)
    org.db.update_task(tid, status=TaskStatus.COMPLETED, block_kind=None, blocked_on_job_ids=None,
                       completed_at=OLD.isoformat())
    await api.win("terminal")


def add_v1_window(org: OrgState):
    # Only the legacy candidate and active window are needed. Issuance on a
    # historical layout is covered by test_v1_whole_reason_and_old_results.
    with org.db.thread_continuation_transaction():
        org.db.execute("""INSERT INTO authority_candidates
            (id, claim_key, root_task_id, team, manager_agent, manager_session_id,
             causal_event_id, causal_event_digest, policy_id, policy_version, policy_digest,
             prompt_id, prompt_version, prompt_digest, model_id, model_version, model_digest,
             snapshot_digest, created_at, updated_at)
            VALUES ('c','claim',?,'retiring','worker','original','event','digest','p','1','d',
                    'prompt','1','d','model','1','d','snapshot',?,?)""",
            (PREDECESSOR, OLD.isoformat(), OLD.isoformat()))
        org.db.execute("""INSERT INTO authority_continue_envelopes
            (id,candidate_id,root_task_id,team,manager_agent,manager_session_id,
             causal_event_id,causal_event_digest,policy_id,policy_version,policy_digest,clause_id,
             action,created_at,updated_at)
            SELECT 'window',id,root_task_id,team,manager_agent,manager_session_id,
                   causal_event_id,causal_event_digest,policy_id,policy_version,policy_digest,
                   'clause','continue_same_root',created_at,updated_at FROM authority_candidates""")
    assert org.db.get_active_authority_continue_envelope(PREDECESSOR)["id"] == "window"


@pytest.mark.parametrize("kind", ["v1", "accepted", "consumed", "other-sid", "owner"])
@pytest.mark.parametrize("late", [False, True])
async def test_continue_c07_ownership(continue_api: ContinueAPI, kind, late):
    api = continue_api
    api.seed()
    org, db = api.org, api.org.db
    root = persisted(org)[0]
    allowed = kind in ("consumed", "other-sid")

    def fence():
        if kind == "v1":
            add_v1_window(org)
        elif kind == "owner":
            with db.thread_continuation_transaction():
                db.execute("UPDATE workflow_task_ownership SET kind='draft', owner_id='protected' WHERE task_id=?",
                           (PREDECESSOR,))
        else:
            sid = "other" if kind == "other-sid" else "original"
            db.insert_task_result(PREDECESSOR, "worker", sid, "Recovered", 90)
            row, = db.get_task_results(PREDECESSOR)
            with db.thread_continuation_transaction():
                db.execute("""INSERT INTO task_completion_recoveries
                    (task_id,agent,origin_session_id,recovery_session_id,provider_session_id,
                     claimed_at,expires_at,state,accepted_result_id,accepted_result_session_id)
                    VALUES (?,'worker','old',?,'provider',?,?,?,?,?)""",
                    (PREDECESSOR, sid, OLD.isoformat(), OLD.isoformat(),
                     "callback_consumed" if kind == "consumed" else "callback_accepted", row["id"], sid))
            accepted = db.get_accepted_task_completion_recovery_result(task_id=PREDECESSOR, agent="worker")
            assert accepted == (None if allowed else row)
        assert persisted(org)[0] == root

    if kind == "owner":
        with pytest.raises(ValueError, match="workflow_task_ownership_mutation_refused"):
            if late:
                async with waiting_continue(api, late=True):
                    fence()
                    before = api.effects()
            else:
                fence()
                before = api.effects()
                await api.client.post(RESOLVE, json=continued("A"))
        assert api.effects() == before and not db.in_transaction
        return
    if late:
        async with waiting_continue(api, late=True) as request:
            fence()
            before = api.effects()
    else:
        fence()
        before, request = api.effects(), None
    if allowed:
        await api.win("A", request, before=before)
        return
    await api.rejected(FENCED, request, before=before)
    api.attach(reopen(org, api.client))
    assert api.effects() == before
    await api.rejected(FENCED)


@pytest.mark.parametrize("kind", ["pending", "admitted", "malformed", "retired", "late-damage"])
async def test_continue_c07_dispatch(continue_api: ContinueAPI, kind):
    api = continue_api
    org, db = api.org, api.org.db
    loop = asyncio.get_running_loop()
    db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="manager", team="retiring", brief="Timing"))

    def authorize(sid):
        assessment = bind_policy(org, sid)
        response = callback(api.client, loop, None, org.slug, "manager", sid,
                            manager_self_evaluation=assessment, **escalation())
        assert response.status_code == 200

    await launch_step(org, "manager", authorize)
    assert api.queue._queue.get_nowait()[2]["authority_v2_generation"]
    dispatch = db.get_authority_policy_v2_root_dispatch(PREDECESSOR)
    assert dispatch.state == "pending"
    # Isolate a stranded pointer from all other eligibility checks.
    db.update_task(PREDECESSOR, status=TaskStatus.ESCALATED, note="Same reason")
    org.orchestrator._audit.log_escalation(PREDECESSOR, "manager", "Same reason")
    if kind != "pending":
        state = {"malformed": "admitted", "late-damage": "retired"}.get(kind, kind)
        payload = dispatch.model_copy(update={"state": state}).model_dump_json()
        with db.thread_continuation_transaction():
            db.execute("UPDATE authority_policy_v2_root_dispatch SET state=?, canonical_payload_json=?",
                       (state, "{" if kind == "malformed" else payload))
    request = None
    if kind == "late-damage":
        assert db.classify_authority_policy_v2_root_dispatch_for_enqueue(PREDECESSOR).kind == "retired"
        rows = persisted(org)[0]
        async with waiting_continue(api, late=True) as request:
            with db.thread_continuation_transaction():
                db.execute("UPDATE authority_policy_v2_root_dispatch SET canonical_payload_json='{}'")
            assert persisted(org)[0] == rows
            before = api.effects()
        assert db.classify_authority_policy_v2_root_dispatch_for_enqueue(PREDECESSOR).kind == "malformed"
    else:
        assert db.classify_authority_policy_v2_root_dispatch_for_enqueue(PREDECESSOR).kind == kind
        before = api.effects()
    if kind == "retired":
        await api.win("retired")
        return
    await api.rejected(FENCED, request, before=before)
    api.attach(reopen(org, api.client))
    assert api.effects() == before
    await api.rejected(FENCED)


@contextmanager
def resolution_fault(org: OrgState, fault: str):
    """Install only inside the synchronous origin gate, restore before unlocking."""
    from runtime.daemon.routes import tasks
    db, original = org.db, tasks.origin_guard
    fired, statements = [], []
    visible = []

    def authorize(action, name, *_):
        if fault == "unreadable" and action == sqlite3.SQLITE_READ and name == "authority_policy_v2_root_dispatch":
            fired.append("read")
            return sqlite3.SQLITE_DENY
        if fault == "commit" and action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT" and "insert" in statements:
            fired.append("commit")
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def trace(sql):
        if sql.lstrip().upper().startswith("UPDATE TASKS SET"):
            statements.append("update")
        if "INSERT INTO audit_log" in sql and "escalation_resolved" in sql and "insert" not in statements:
            statements.append("insert")
            visible.append(persisted(org))

    @contextmanager
    def guarded(*args):
        with original(*args), org.orchestrator._team_moves.gate, db._lock:
            if fault == "insert":
                db.execute("""CREATE TEMP TRIGGER fail_resolution BEFORE INSERT ON audit_log
                    WHEN NEW.action='escalation_resolved' AND
                         (SELECT status FROM tasks WHERE id=NEW.task_id)='pending'
                    BEGIN SELECT RAISE(ABORT,'resolution insert fault'); END""")
            db._conn.set_authorizer(authorize)
            try:
                with db.observe_trace(trace) as observation:
                    yield
            finally:
                try:
                    db._conn.set_authorizer(None)
                    if fault == "insert":
                        db.execute("DROP TRIGGER fail_resolution")
                except BaseException:
                    db.close()
                    raise
                assert not observation.failed

    with patch.object(tasks, "origin_guard", guarded):
        yield fired, statements, visible


async def test_continue_c07_unreadable(continue_api: ContinueAPI):
    api = continue_api
    api.seed()
    with resolution_fault(api.org, "unreadable") as (fired, statements, _):
        async with waiting_continue(api, late=True) as request:
            before = api.effects()
        await api.rejected(FENCED, request, before=before)
    assert fired == ["read"] and not statements
    api.attach(reopen(api.org, api.client))
    assert api.effects() == before
    await api.win("readable")


@pytest.mark.parametrize("fault", ["insert", "commit"])
async def test_continue_c08_rollback(continue_api: ContinueAPI, fault):
    api = continue_api
    api.seed()
    before = api.effects()
    with resolution_fault(api.org, fault) as (fired, statements, visible):
        with pytest.raises(sqlite3.DatabaseError, match="resolution insert fault" if fault == "insert" else "authorized"):
            await api.client.post(RESOLVE, json=continued("fault"))
    assert fired == (["commit"] if fault == "commit" else [])
    assert statements == ["update", "insert"]
    durable = persisted(api.org)
    assert (visible[0][0][PREDECESSOR]["status"], durable[0][PREDECESSOR]["status"],
            receipts(durable[1]), api.org.db.in_transaction) == ("escalated", "escalated", [], False)
    assert visible == [before[0]] and api.effects() == before
    api.attach(reopen(api.org, api.client))
    assert api.effects() == before
    await api.win("retry")


async def test_continue_c08_publication_cut(continue_api: ContinueAPI, tmp_path: Path):
    from runtime.daemon.routes import tasks
    api = continue_api
    api.seed()
    original = tasks.joined_thread
    cuts = []

    async def interrupt(operation, *args, **kw):
        if operation is tasks.enqueue_task:
            assert not api.org.db_lock.locked() and not api.org.db.in_transaction
            cuts.append(persisted(api.org))
            with closing(sqlite3.connect(api.org.db.path, timeout=2)) as reader, closing(
                    sqlite3.connect(tmp_path / "committed.db")) as backup:
                reader.backup(backup)
            raise RuntimeError("publication interrupted")
        return await original(operation, *args, **kw)

    with patch.object(tasks, "joined_thread", interrupt), pytest.raises(RuntimeError, match="publication interrupted"):
        await api.client.post(RESOLVE, json=continued("cut"))
    assert not api.attempts and api.queue._queue.empty()
    api.attach(reopen(api.org, api.client))
    org, queue = api.org, api.queue
    assert cuts == [persisted(org)]
    with closing(sqlite3.connect(tmp_path / "committed.db")) as backup:
        backup.row_factory = sqlite3.Row
        assert {r["id"]: dict(r) for r in backup.execute("SELECT * FROM tasks")} == cuts[0][0]
        assert [dict(r) for r in backup.execute("SELECT * FROM audit_log ORDER BY id")] == cuts[0][1]
    rows, events = cuts[0]
    assert rows[PREDECESSOR]["status"] == "pending" and receipts(events) == [resolution("cut")]
    await asyncio.to_thread(_sweep_on_startup, org.db, queue, org.slug, org.orchestrator)
    assert list(queue._queue._queue) == [(org.slug, PREDECESSOR, None)]
    queue.enqueue(org.slug, PREDECESSOR)
    loop = asyncio.get_running_loop()

    def send(sid):
        claimed = org.db.get_task(PREDECESSOR)
        assert claimed.status == TaskStatus.IN_PROGRESS and claimed.orchestration_step_count == 4
        assert sid != "original" and claimed.current_session_id == sid
        assert callback(api.client, loop, None, org.slug, "worker", sid, **escalation()).status_code == 200

    assert queue._queue.get_nowait() == (org.slug, PREDECESSOR, None)
    sid, _ = await launch_step(org, "worker", send)
    before = persisted(org)
    assert queue._queue.get_nowait() == (org.slug, PREDECESSOR, None)
    with patch.object(org.orchestrator, "_run_agent") as launch:
        await asyncio.to_thread(run_step_impl, org.orchestrator, PREDECESSOR, None)
        launch.assert_not_called()
    assert before == persisted(org) and queue._queue.empty()
    result, = org.db.get_task_results(PREDECESSOR)
    assert result["session_id"] == sid and receipts(before[1]) == [resolution("cut")]


async def test_continue_c08_ingress(continue_api: ContinueAPI):
    from runtime.daemon.routes import tasks
    from runtime.org_secrets.content import REFUSAL_MESSAGE
    from runtime.org_secrets.matching import Snapshot
    api = continue_api
    org, client = api.org, api.client
    seed(org)
    token = invocation(org)
    pending = org.db.get_pending_invocation(token)
    retired = dict(code="retired_autonomous_continuation")
    thread_url = f"{PREFIX}/threads/{THREAD}/resolve-escalation"
    body = dict(task_id=PREDECESSOR, decision="continue", invocation_token=token, dispatcher="manager")
    with patch.object(tasks, "origin_guard", wraps=tasks.origin_guard) as writer:
        with patch("runtime.org_secrets.content.snapshot_for", return_value=Snapshot(1, "available", (b"synthetic-marker",))):
            await api.rejected(dict(code="org_secret_content_refused", message=REFUSAL_MESSAGE),
                client.post(RESOLVE, json=continued("synthetic-marker")))
        await api.rejected(retired, client.post(RESOLVE, json=continued("legacy") | {"policy_id": None}), status=410)
        await api.rejected(retired, client.post(thread_url, json=body), status=410)
        writer.assert_not_called()
    assert pending is not None and org.db.get_pending_invocation(token) == pending
    for replayed in (False, True):
        response = await client.post(thread_url, json=body | {"decision": "supersede", "brief": "Replacement"})
        assert response.status_code == 200, response.text
        assert response.json() == dict(ok=True, task_id=PREDECESSOR, new_status="superseded", replayed=replayed)
        if not replayed:
            winner = persisted(org)
    assert persisted(org) == winner
    successor, = winner[0].keys() - {PREDECESSOR}
    assert [tid for tid, _ in api.attempts] == [successor]
    assert list(api.queue._queue._queue) == [(org.slug, successor, None)]
    assert org.db.get_pending_invocation(token) is not None


def interruption_rows(db: Any) -> dict:
    """Another connection sees only complete ordinary actions."""
    with closing(sqlite3.connect(db.path, timeout=2)) as conn:
        conn.execute("BEGIN").close()
        return {name: conn.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall()
                for name in ("tasks", "task_results", "audit_log", "workflow_task_ownership",
                             "task_completion_recoveries", "jobs", "task_pause_controls",
                             "workflow_seq_inbox_deliveries")
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone()}


@contextmanager
def interrupt_write(db: Any, action: str, *, commit: bool = False, condition: str = "1",
                    boundary: str = "BEFORE INSERT ON audit_log"):
    """Use a real abort or a deferred FK violation checked only by COMMIT."""
    visible = []
    original = db.insert_audit_log_uncommitted

    def observe(task_id, agent, action, payload=None, **kwargs):
        visible.append((action, interruption_rows(db)))
        return original(task_id, agent, action, payload, **kwargs)

    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    db.execute("CREATE TEMP TABLE absent(id INTEGER PRIMARY KEY)")
    db.execute("CREATE TEMP TABLE denial(id REFERENCES absent(id) DEFERRABLE INITIALLY DEFERRED)")
    fail = "INSERT INTO denial VALUES (1)" if commit else "SELECT RAISE(ABORT,'interrupt action')"
    predicate = f"NEW.action='{action}' AND ({condition})" if action else condition
    db.execute(f"CREATE TEMP TRIGGER interrupt {boundary} WHEN {predicate} BEGIN {fail}; END")
    try:
        with patch.object(db, "insert_audit_log_uncommitted", observe):
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY" if commit else "interrupt action"):
                yield visible
        assert not db.in_transaction
    finally:
        if not db.in_transaction:
            db.execute("DROP TRIGGER interrupt")
            db.execute("DROP TABLE denial")
            db.execute("DROP TABLE absent")


def restart_queue(org: OrgState, client: httpx.AsyncClient) -> OrgState:
    fresh = reopen(org, client)
    ContinueAPI(fresh, client)
    return fresh



def add_job(db: Any, jid: str, owner: str = "worker", task: str = PREDECESSOR) -> None:
    db.insert_job(JobRecord(id=jid, task_id=task, agent_name=owner, title="Synthetic",
        rationale="Wait", script_text="true", interpreter="bash", status=JobStatus.RUNNING,
        created_at=datetime.now(timezone.utc).isoformat()))


def terminate_job(db: Any, jid: str, status: JobStatus = JobStatus.COMPLETED) -> None:
    db.transition_job_to_terminal(jid, status=status, exit_code=0 if status == JobStatus.COMPLETED else 1,
        finished_at=datetime.now(timezone.utc).isoformat(), duration_ms=1, stdout_head=None, stderr_head=None)


@pytest.mark.parametrize("kind", ["ordinary", "recovery", "commit", "replaced", "cancel", "ledger"])
async def test_park_atomic(org_client: OrgClient, kind: str) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report, _consume_accepted_completion_recovery
    org, client = org_client
    active_root(org)
    db = org.db
    ids = ["JOB-1", "JOB-2"]
    for jid in ids:
        add_job(db, jid)
    db.insert_task(TaskRecord(id="other", brief="Other", status="completed"))
    add_job(db, "foreign", task="other")
    recovery = kind in ("recovery", "ledger")
    if recovery:
        publish_recovery(org, claim_recovery(org))
    sid = "recovery" if recovery else "original"
    summary = "Wait " * 52
    body = dict(status="blocked", output_summary=summary)
    for waits, status in [([], 400), (["foreign"], 400), (["absent"], 404), (ids[::-1]+ids[1:], 200)]:
        result = await submit(client, sid, dict(body, waiting_on_job_ids=waits))
        assert result.status_code == status, result.text
    row, = db.get_task_results(PREDECESSOR)
    assert row["waiting_on_job_ids"] == ids
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", sid)

    def consume() -> None:
        args = org.orchestrator, PREDECESSOR, report
        if recovery:
            _consume_accepted_completion_recovery(*args, agent="worker", session_id=sid, result_row_id=row["id"])
        else:
            _consume_completion_report(*args, result_row_id=row["id"])

    if kind in ("replaced", "cancel"):
        original = db.try_park_on_jobs
        def race(*args, **kw):
            db.update_task(PREDECESSOR, **({"current_session_id": "replacement"} if kind == "replaced"
                else {"status": "cancelled", "cancelled_at": OLD.isoformat()}))
            return original(*args, **kw)
        with patch.object(db, "try_park_on_jobs", race):
            consume()
        assert not db.get_task(PREDECESSOR).blocked_on_job_ids and not audit(org, "task_blocked_on_jobs")
        return
    before = interruption_rows(db)
    with interrupt_write(db, "" if kind == "ledger" else "task_blocked_on_jobs",
                         boundary="BEFORE UPDATE ON task_completion_recoveries" if kind == "ledger"
                         else "BEFORE INSERT ON audit_log", commit=kind == "commit") as seen:
        consume()
    assert interruption_rows(db) == before and seen and all(state == before for _, state in seen)
    assert org.orchestrator._queue._queue.empty()
    org = restart_queue(org, client)
    db = org.db
    assert interruption_rows(db) == before
    consume()
    parked = db.get_task(PREDECESSOR)
    assert (parked.status.value, parked.block_kind.value, parked.blocked_on_job_ids, parked.note) == (
        "in_progress", "blocked_on_job", json.dumps(ids), summary)
    event, = audit(org, "task_blocked_on_jobs")
    assert (event["agent"], event["payload"]) == ("worker", dict(agent="worker", blocking_job_ids=ids,
                                                               output_summary_excerpt=summary[:200]))
    recall = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}/recall")).json()
    detail = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()
    assert recall["blocked_on_job_ids"] == ids
    assert [(j["job_id"], j["status"]) for j in detail["blocked_on_jobs"]] == [(j, "running") for j in ids]
    if recovery:
        assert db.execute("SELECT state FROM task_completion_recoveries").fetchone()[0] == "callback_consumed"
        consume()
        assert len(audit(org, "completion_report")) == len(audit(org, "task_blocked_on_jobs")) == 1
        from runtime.daemon.jobs_runner import fire_resume_check_for_job
        from runtime.orchestrator.run_step import _blocked_jobs_resume_header_if_applicable
        loop = asyncio.get_running_loop()
        queue = TaskQueue()
        queue.bind_loop(loop)
        org.orchestrator.attach_queue(queue)
        for jid in ids:
            assert queue._queue.empty()
            terminate_job(db, jid)
            fire_resume_check_for_job(org, jid)
        slug, task_id, metadata = queue._queue.get_nowait()
        assert (slug, task_id) == (org.slug, PREDECESSOR) and queue._queue.empty()
        assert metadata == dict(trigger="job_terminal", triggering_job_id=ids[-1])
        assert db.get_task(task_id) == parked and not audit(org, "task_resumed_from_jobs")

        def finish(current: str) -> None:
            assert current not in ("original", sid) and current_invocation().owner == "ordinary"
            assert not org.sessions.is_recovery_session(task_id, "worker", current)
            task = db.get_task(task_id)
            assert task.current_session_id == current and task.block_kind is task.blocked_on_job_ids is None
            assert task.orchestration_step_count == parked.orchestration_step_count + 1
            resume, = audit(org, "task_resumed_from_jobs")
            assert resume["payload"] == dict(**metadata, blocking_job_ids=ids,
                                             job_outcomes={job: "completed" for job in ids})
            with closing(sqlite3.connect(db.path)) as reader:
                claim, = reader.execute("SELECT recovery_session_id,accepted_result_id,state FROM task_completion_recoveries")
                assert claim == (sid, row["id"], "callback_consumed")
                journal, = reader.execute("SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?",
                                          (task_id,))
                entry, = [e for e in json.loads(journal[0])["entries"] if e["session_id"] == current]
                assert entry["context"]["audit_ids"] == [resume["id"]]
            header = _blocked_jobs_resume_header_if_applicable(org.orchestrator, task_id)
            assert header.count("BLOCKED-JOBS-RESULTS") == 1 and all(job in header for job in ids)
            assert callback(client, loop, None, org.slug, "worker", current, decision={"action": "done"},
                            output_summary="Jobs finished").status_code == 200

        await launch_step(org, "worker", finish, metadata=metadata)
        assert db.get_task(task_id).status == TaskStatus.COMPLETED
        assert len(audit(org, "task_resumed_from_jobs")) == 1


@pytest.mark.parametrize("kind", ["audit", "commit", "duplicate", "wrong", "sid", "cancel"])
async def test_current_diagnostic(org_client: OrgClient, kind: str) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    db = org.db
    active_root(org)
    assert (await submit(client, "original", escalation())).status_code == 200
    first, = db.get_task_results(PREDECESSOR)
    _consume_completion_report(org.orchestrator, PREDECESSOR,
        org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "original"), result_row_id=first["id"])
    assert (await client.post(RESOLVE, json=continued("New evidence"))).status_code == 200
    summary = "  B omitted\n" + "evidence " * 28
    preview = summary.strip().replace("\n", " ")[:200]
    reason = ("Task owner omitted the `decision` field and its `output_summary` is not JSON. "
              "The completion payload must include a `decision` object (delegate/done/escalate/fanout). "
              f"Preview: {preview!r}")
    loop = asyncio.get_running_loop()

    def send(sid: str) -> None:
        response = callback(client, loop, None, org.slug, "worker", sid, output_summary=summary)
        assert response.status_code == 200

    with patch("runtime.orchestrator.run_step._consume_completion_report") as pending:
        sid, notices = await launch_step(org, "worker", send)
    assert pending.called and not notices
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", sid)
    _, row = db.get_task_results(PREDECESSOR)

    def consume() -> None:
        _consume_completion_report(org.orchestrator, PREDECESSOR, report,
                                   result_row_id=first["id"] if kind == "wrong" else row["id"])
    if kind in ("wrong", "sid", "cancel"):
        if kind == "sid":
            db.update_task(PREDECESSOR, current_session_id="fresh")
        elif kind == "cancel":
            assert (await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/cancel", json={})).status_code == 200
        before = db.get_task(PREDECESSOR)
        with patch.object(org.orchestrator, "notify_escalated") as notify:
            consume()
        assert not notify.called and db.get_task(PREDECESSOR) == before and len(audit(org, "escalation")) == 1
        return
    before = db.get_task(PREDECESSOR)
    if kind in ("audit", "commit"):
        with patch.object(org.orchestrator, "notify_escalated") as notify:
            with interrupt_write(db, "escalation", commit=kind == "commit") as seen:
                consume()
        assert not notify.called and db.get_task(PREDECESSOR) == before
        assert seen and seen[-1][1]["tasks"] == interruption_rows(db)["tasks"]
        org = restart_queue(org, client)
        db = org.db
        assert db.get_task(PREDECESSOR) == before and db.get_task_results(PREDECESSOR) == [first, row]
        assert len(audit(org, "escalation")) == 1
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        consume()
        current = db.get_task(PREDECESSOR)
        consume()
        assert db.get_task(PREDECESSOR) == current
        notify.assert_called_once_with(task_id=PREDECESSOR, agent="worker", reason=reason, last_summary=summary)
    assert current.status == TaskStatus.ESCALATED and current.note == reason and current.block_kind is None
    assert current.updated_at > before.updated_at
    old, latest = audit(org, "escalation")
    assert latest["id"] > old["id"] and latest["agent"] == "worker" and latest["payload"] == {"reason": reason}
    for suffix in ("", "/recall"):
        view = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}")).json()
        assert (view if suffix else view["task"])["status"] == "escalated"
        projection = view["escalation_reason"]
        assert projection["primary"] == reason
        assert projection["decision_requested"] is projection["recommendation"] is None
    fresh = restart_queue(org, client)
    await asyncio.to_thread(_sweep_on_startup, fresh.db, fresh.orchestrator._queue, fresh.slug, fresh.orchestrator)
    assert fresh.db.get_task(PREDECESSOR) == current and len(audit(fresh, "escalation")) == 2


@contextmanager
def ordinary_claim_fixture(org: OrgState, tmp_path: Path, installed: bool):
    from runtime.infrastructure.database import Database
    from runtime.infrastructure.workflow_schema import initialize_complete_org_schema
    from runtime.infrastructure.workflow_task_ownership import install_task_ownership
    from runtime.infrastructure.thread_file_operations import install_thread_file_schema
    from runtime.infrastructure.thread_message_operations import install_send_schema
    from runtime.infrastructure.team_move_store import install_team_move_schema
    from runtime.orchestrator.orchestrator import Orchestrator
    if installed:
        yield org.orchestrator
        return
    with closing(Database(tmp_path / "direct.db")) as db:
        initialize_complete_org_schema(db, expected_org_slug=org.slug, layout="J")
        install_task_ownership(db, org_slug=org.slug)
        install_team_move_schema(db, org_slug=org.slug)
        install_thread_file_schema(db)
        install_send_schema(db)
        assert getattr(db, "_task_pause_store", None) is None
        orch = Orchestrator(db, org.orchestrator._settings, org.orchestrator._paths, org.slug, org.teams)
        orch.attach_queue(TaskQueue())
        orch.attach_sessions(org.sessions)
        with patch.object(org, "db", db), patch.object(org, "orchestrator", orch):
            yield orch


@pytest.mark.parametrize("installed", [False, True], ids=["direct", "pause"])
@pytest.mark.parametrize("gap", ["audit", "commit", "identity", "finish"])
async def test_resume_claim(org_client: OrgClient, tmp_path: Path, installed: bool, gap: str) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation, DeferredRootPause, release_live
    from runtime.orchestrator.team_move import DeferredTeamMove
    from runtime.orchestrator.run_step import _blocked_jobs_resume_header_if_applicable
    org, client = org_client
    with ordinary_claim_fixture(org, tmp_path, installed) as orch:
        db = org.db
        ids = ["JOB-1", "JOB-2"]
        active_root(org)
        for jid in ids:
            add_job(db, jid)
        assert (await submit(client, "original", dict(status="blocked", output_summary="Hold",
                                                     waiting_on_job_ids=[ids[1], ids[0], ids[1]]))).status_code == 200
        from runtime.daemon.jobs_runner import fire_resume_check_for_job
        from runtime.orchestrator.run_step import _consume_completion_report
        queue = TaskQueue()
        queue.bind_loop(asyncio.get_running_loop())
        orch.attach_queue(queue)
        _consume_completion_report(orch, PREDECESSOR, orch._read_completion_from_db(PREDECESSOR, "worker", "original"),
                                    result_row_id=db.get_task_results(PREDECESSOR)[0]["id"])
        terminate_job(db, ids[0])
        fire_resume_check_for_job(org, ids[0])
        assert queue._queue.empty()
        parked = db.get_task(PREDECESSOR)
        assert json.loads(parked.blocked_on_job_ids) == ids
        with patch.object(orch, "_run_agent") as early:
            await asyncio.to_thread(run_step_impl, orch, PREDECESSOR)
        assert not early.called and db.get_task(PREDECESSOR) == parked
        terminate_job(db, ids[1], JobStatus.FAILED)
        metadata = {"trigger": "job_terminal", "triggering_job_id": ids[1]}
        if gap == "finish":
            barrier = threading.Barrier(2, timeout=10)

            def publish() -> None:
                barrier.wait()
                fire_resume_check_for_job(org, ids[1])

            await asyncio.gather(asyncio.to_thread(publish), asyncio.to_thread(publish))
            first, second = queue._queue.get_nowait(), queue._queue.get_nowait()
            assert first == second == (org.slug, PREDECESSOR, metadata) and queue._queue.empty()
            metadata = first[2]
            duplicate = second[2]
        else:
            duplicate = metadata
        if gap == "identity":
            db.insert_task(TaskRecord(id="other", brief="Other", status="completed"))
            add_job(db, "foreign", task="other")
            terminate_job(db, "foreign")
            for raw in (None, "[", '["missing"]', '["foreign"]', '["JOB-1", "JOB-1"]', json.dumps(ids[::-1])):
                db.update_task(PREDECESSOR, blocked_on_job_ids=raw)
                damaged = db.get_task(PREDECESSOR)
                with patch.object(orch, "_run_agent") as launch:
                    await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, metadata)
                assert not launch.called and db.get_task(PREDECESSOR) == damaged
                assert not audit(org, "task_resumed_from_jobs")
            db.update_task(PREDECESSOR, blocked_on_job_ids=parked.blocked_on_job_ids)
            current = db.get_task(PREDECESSOR)
            for mismatch in (dict(team="engineering"), dict(parent_task_id="other"), dict(task_type="subtask"),
                             dict(blocked_on_job_ids=json.dumps(ids, indent=1))):
                snapshot = interruption_rows(db)
                assert not db.try_claim_for_step(PREDECESSOR, current.status, current.block_kind, 2,
                    expected=current.model_copy(update=mismatch), metadata=metadata)
                assert interruption_rows(db) == snapshot

            # Vary only the job after readiness. Ownership drift preserves
            # terminal status and must reach the ordinary writer itself.
            for column, bad, original in (("agent_name", "keeper", "worker"),
                                          ("task_id", "other", PREDECESSOR), ("status", "running", "failed")):
                assert db.ordinary_wait_outcomes(current) == {ids[0]: "completed", ids[1]: "failed"}
                contender = TaskInvocation(orch, current, "worker", f"stale-{column}", metadata=metadata)
                if installed:
                    contender.prepare()
                try:
                    with closing(sqlite3.connect(db.path)) as other, other:
                        assert other.execute(f"UPDATE jobs SET {column}=? WHERE id=?", (bad, ids[1])).rowcount == 1
                    snapshot = interruption_rows(db)
                    with patch.object(db, "ordinary_wait_outcomes", wraps=db.ordinary_wait_outcomes) as check:
                        if installed:
                            message = "preparation owner changed" if column == "status" else "ordinary claim refused"
                            with pytest.raises(DeferredRootPause, match=message):
                                contender.commit()
                            assert not contender.admitted
                        else:
                            assert not db.try_claim_for_step(PREDECESSOR, current.status, current.block_kind, 2,
                                                             expected=current, metadata=metadata)
                        if installed and column == "status":
                            check.assert_not_called()  # Eligibility failed before claim.
                        else:
                            check.assert_called_once_with(current)
                    assert interruption_rows(db) == snapshot
                finally:
                    with closing(sqlite3.connect(db.path)) as other, other:
                        assert other.execute(f"UPDATE jobs SET {column}=? WHERE id=?", (original, ids[1])).rowcount == 1
                    if installed:
                        release_live(contender)
            for changes in [dict(orchestration_step_count=8), dict(current_session_id="later"),
                            dict(assigned_agent="manager"), dict(cancelled_at=OLD.isoformat()),
                            dict(blocked_on_job_ids='["JOB-3"]')]:
                before = db.get_task(PREDECESSOR)
                if installed:
                    contender = TaskInvocation(orch, before, "worker", "loser", metadata=metadata)
                    contender.prepare()
                    try:
                        db.update_task(PREDECESSOR, **changes)
                        with pytest.raises((DeferredRootPause, DeferredTeamMove)):
                            contender.commit()
                        assert not contender.admitted
                    finally:
                        release_live(contender)
                else:
                    claim = db.try_claim_for_step
                    def late(*args, **kw):
                        db.update_task(PREDECESSOR, **changes)
                        return claim(*args, **kw)
                    with (patch.object(db, "try_claim_for_step", late),
                          patch.object(orch, "_run_agent", side_effect=AssertionError("stale launch")) as stale):
                        await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, metadata)
                    assert not stale.called
                assert not audit(org, "task_resumed_from_jobs")
                assert db.get_task(PREDECESSOR).block_kind == "blocked_on_job"
                db.update_task(PREDECESSOR, **{k: getattr(before, k) for k in changes})
        if installed and gap == "commit":
            abort = TaskInvocation(orch, parked, "worker", "aborted", metadata=metadata)
            abort.prepare()
            try:
                prepared = interruption_rows(db)

                def after_bind() -> None:
                    assert db.get_task(PREDECESSOR).current_session_id == abort.session_id
                    assert len(audit(org, "task_resumed_from_jobs")) == 1
                    assert interruption_rows(db) == prepared
                    raise RuntimeError("abort after resume binding")

                abort.admission_effects = after_bind
                with pytest.raises(RuntimeError, match="abort after resume binding"):
                    abort.commit()
                assert not abort.admitted and interruption_rows(db) == prepared
                assert org.sessions.get_active(PREDECESSOR, "worker") is None
            finally:
                release_live(abort)
        if gap in ("audit", "commit"):
            if installed:
                invocation = TaskInvocation(orch, parked, "worker", "winner", metadata=metadata)
                invocation.prepare()
            try:
                before = interruption_rows(db)
                with interrupt_write(db, "task_resumed_from_jobs", commit=gap == "commit") as seen:
                    if installed:
                        invocation.commit()
                    else:
                        await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, metadata)
                assert seen and all(rows == before for _, rows in seen)
                assert interruption_rows(db) == before and db.get_task(PREDECESSOR) == parked
            finally:
                if installed:
                    release_live(invocation)

        loop = asyncio.get_running_loop()
        launched = []
        def done(sid: str) -> None:
            current = db.get_task(PREDECESSOR)
            assert current.block_kind is current.blocked_on_job_ids is current.note is None
            assert current.orchestration_step_count == 2 and current.current_session_id == sid
            assert org.sessions.get_active(PREDECESSOR, "worker") == sid
            header = _blocked_jobs_resume_header_if_applicable(orch, PREDECESSOR)
            assert header.count("BLOCKED-JOBS-RESULTS") == 1 and all(j in header for j in ids)
            assert "completed" in header and "failed" in header
            event, = audit(org, "task_resumed_from_jobs")
            assert event["agent"] == "orchestrator" and event["payload"] == dict(
                blocking_job_ids=ids, job_outcomes={"JOB-1": "completed", "JOB-2": "failed"}, **metadata)
            with ExitStack() as readers:
                if not installed:
                    # Detail requires installed Pause. Read the committed direct
                    # claim on a separate upgraded copy, never detach a store.
                    from runtime.infrastructure.database import Database
                    from runtime.infrastructure.task_pause_controls import install_pause_schema, TaskPauseStore
                    path = tmp_path / "readers.db"
                    with closing(sqlite3.connect(db.path)) as source, closing(sqlite3.connect(path)) as copy:
                        source.backup(copy)
                    reader = readers.enter_context(closing(Database(path)))
                    install_pause_schema(reader, org_slug=org.slug)
                    reader._task_pause_store = TaskPauseStore(reader, org.slug)
                    readers.enter_context(patch.object(org, "db", reader))
                for key, suffix in [("blocked_on_jobs", ""), ("blocked_on_job_ids", "/recall")]:
                    response = asyncio.run_coroutine_threadsafe(
                        client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}"), loop).result(10)
                    assert response.json()[key] is None
            assert callback(client, loop, None, org.slug, "worker", sid, decision={"action": "done"},
                            output_summary="Done").status_code == 200
            launched.append(sid)

        def direct(task_id, agent, prompt, *, runtime_session_id):
            assert prompt.count("BLOCKED-JOBS-RESULTS") == 1
            assert db.get_task(task_id).current_session_id is None
            db.update_task(task_id, current_session_id=runtime_session_id)
            org.sessions.set_active(task_id, agent, runtime_session_id, org_slug=org.slug)
            done(runtime_session_id)
            return (ExecutorResult(success=True, returncode=0, duration_seconds=1, session_id=runtime_session_id),
                    orch._read_completion_from_db(task_id, agent, runtime_session_id))
        if installed:
            bind = TaskInvocation._claim_and_bind_uncommitted
            committed = []

            def observe(inv: TaskInvocation, entry: dict, audit_ids: list[int]) -> float | None:
                assert not audit_ids
                with patch.object(db, "_try_claim_for_step_uncommitted",
                                  wraps=db._try_claim_for_step_uncommitted) as writer:
                    deadline = bind(inv, entry, audit_ids)
                writer.assert_called_once()
                passed = writer.call_args.kwargs
                assert passed["audit_ids"] is audit_ids and passed["expected"] is inv.task
                assert passed["metadata"] is inv.metadata
                receipt, = audit(org, "task_resumed_from_jobs")
                assert type(receipt["id"]) is int and audit_ids == [receipt["id"]]
                committed.append((entry, audit_ids))
                return deadline

            with patch.object(TaskInvocation, "_claim_and_bind_uncommitted", observe):
                sid, _ = await launch_step(org, "worker", done, metadata=metadata)
            (entry, audit_ids), = committed
            assert entry["context"]["audit_ids"] is audit_ids and entry["session_id"] == sid
            assert audit_ids == [audit(org, "task_resumed_from_jobs")[0]["id"]]
        else:
            with patch.object(orch, "_run_agent", direct):
                await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, metadata)
        assert db.get_task(PREDECESSOR).status == TaskStatus.COMPLETED
        await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, duplicate)
        assert len(launched) == len(audit(org, "task_resumed_from_jobs")) == 1
        assert len(db.get_task_results(PREDECESSOR)) == 2
        assert _blocked_jobs_resume_header_if_applicable(orch, PREDECESSOR) is None


@pytest.mark.parametrize("late", [False, True])
async def test_v1_job_veto(org_client: OrgClient, tmp_path: Path, late: bool) -> None:
    from runtime.orchestrator.authority import _eligible_fences, StrictFakeAuthorityEvaluator
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.orchestrator.run_step import _consume_completion_report
    org, _ = org_client
    with ordinary_claim_fixture(org, tmp_path, False) as orch:
        db = org.db
        orch._authority_evaluator = StrictFakeAuthorityEvaluator()
        db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="keeper", team="engineering", brief="Review",
            current_session_id="original", status=TaskStatus.IN_PROGRESS, orchestration_step_count=1))
        org.sessions.set_active(PREDECESSOR, "keeper", "original", org_slug=org.slug)
        task = db.get_task(PREDECESSOR)
        reason = "routine same-root follow-through of the already-completed slice"
        db.insert_task_result(PREDECESSOR, "keeper", "original", "Summary", 90,
                              decision_json=json.dumps(dict(action="escalate", reason=reason, escalation="historical extra")))
        row, = db.get_task_results(PREDECESSOR)
        report = completion_report_from_result_row(PREDECESSOR, row)
        assert _eligible_fences(orch, task, "keeper")["active_work"].passed
        for field in ("active_chain", "active_fanout", "blocked_on_job_ids"):
            control = task.model_copy(update={field: '["JOB-1"]'})
            assert not _eligible_fences(orch, control, "keeper")["active_work"].passed
        if not late:
            add_job(db, "JOB-1", "keeper")
            assert not _eligible_fences(orch, task, "keeper")["active_work"].passed
            terminate_job(db, "JOB-1")
            orch._audit.log_task_resumed_from_jobs(PREDECESSOR, ["JOB-1"], "unknown", None, {"JOB-1": "completed"})
            assert not _eligible_fences(orch, task, "keeper")["active_work"].passed
        writer = db.commit_authority_continue_same_root
        def arrive(**kwargs):
            add_job(db, "JOB-2", "keeper")
            return writer(**kwargs)
        with patch.object(db, "commit_authority_continue_same_root", side_effect=arrive) as final:
            await asyncio.to_thread(_consume_completion_report, orch, PREDECESSOR, report, result_row_id=row["id"])
        assert final.call_count == int(late), audit(org, "authority_hook")
        assert db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
        assert db.get_active_authority_continue_envelope(PREDECESSOR) is None


def discover_source(org: OrgState, sid: str) -> dict:
    from runtime.workflows.sequential_start_discovery import read_start_source_v2
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        return read_start_source_v2(conn, org, task_id=PREDECESSOR, principal="manager",
                                    session_id=sid, budget=budget)


def job_custody(db: Any) -> bool:
    with db.coherent_read_view():
        task = db.execute("SELECT * FROM tasks WHERE id=?", (PREDECESSOR,)).fetchone()
        return db._retained_v2_mechanical_eligibility_uncommitted(task, max_revise_rounds=1) is None


async def preflight_job(org: OrgState, client: httpx.AsyncClient, index: int) -> str:
    """Remove only the private cwd between authentic submission and automatic preflight."""
    from runtime.daemon.routes import jobs
    from runtime.orchestrator.producer_move import ProducerPreparation
    cwd = org.root / "workspaces" / "manager" / f"empty-{index}"
    cwd.mkdir()
    run = jobs._run_job_core
    finish = ProducerPreparation.finish
    split = []

    async def missing(*args, **kw):
        cwd.rename(cwd.with_suffix(".moved"))
        return await run(*args, **kw)

    def settling(owner, **kw):
        split.append(job_custody(org.db))
        return finish(owner, **kw)

    with patch.object(jobs, "_run_job_core", missing), patch.object(ProducerPreparation, "finish", settling):
        response = await client.post(f"{PREFIX}/jobs/submit", json=dict(task_id=PREDECESSOR,
            session_id="original", title="Synthetic", script="true", interpreter="bash", cwd_hint=cwd.name))
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "cwd_missing" and detail["status"] == "failed"
    assert split == [False] and job_custody(org.db)
    return detail["job_id"]


@pytest.mark.parametrize("historical", [False, True])
async def test_spent_wait_and_supersession(org_client: OrgClient, historical: bool) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report, _blocked_jobs_resume_header_if_applicable
    from runtime.workflows.sequential_views import ProjectionRefusal
    from runtime.orchestrator.authority import _eligible_fences
    from scripts.test_task_pause_resume import queued
    org, client = org_client
    active_root(org, agent="manager")
    db, orch = org.db, org.orchestrator
    orch._audit.log_session_start(PREDECESSOR, "manager", str(org.root / "workspaces/manager"),
                                  session_id="original", invocation_purpose="manager_decision")
    ids = [await preflight_job(org, client, index) for index in (1, 2)]
    result = await submit(client, "original", dict(output_summary="Waiting", status="blocked",
                                                   waiting_on_job_ids=ids), agent="manager")
    assert result.status_code == 200, result.text
    report = orch._read_completion_from_db(PREDECESSOR, "manager", "original")
    _consume_completion_report(orch, PREDECESSOR, report, result_row_id=db.get_task_results(PREDECESSOR)[0]["id"])
    item, = queued(org)
    assert item[2] == {"trigger": "block_submit", "triggering_job_id": None}
    loop = asyncio.get_running_loop()
    if historical:
        def diagnostic(sid: str) -> None:
            orch._audit.log_session_start(PREDECESSOR, "manager", str(org.root / "workspaces/manager"),
                                          session_id=sid, invocation_purpose="manager_decision")
            # Restore only the old writer's retained bytes on this synthetic history.
            db.update_task(PREDECESSOR, blocked_on_job_ids=json.dumps(ids))
            assert callback(client, loop, None, org.slug, "manager", sid, output_summary="No action").is_success
        resumed, _ = await launch_step(org, "manager", diagnostic, metadata=item[2])
        assert db.get_task(PREDECESSOR).current_session_id == resumed
        assert (await client.post(RESOLVE, json=continued("Retry"))).status_code == 200
        queued(org)
        for _ in range(2):
            await asyncio.to_thread(_sweep_on_startup, db, org.orchestrator._queue, org.slug, orch)
            assert db.get_task(PREDECESSOR).blocked_on_job_ids == json.dumps(ids)
            queued(org)
        check_uncertain_waits(org, ids)
        from runtime.orchestrator.task_pause import TaskInvocation, release_live
        contender = TaskInvocation(orch, db.get_task(PREDECESSOR), "manager", "abort")
        contender.prepare()
        try:
            before = interruption_rows(db)
            with interrupt_write(db, "", commit=True, boundary="AFTER UPDATE ON tasks",
                                 condition="NEW.blocked_on_job_ids IS NULL AND OLD.blocked_on_job_ids IS NOT NULL"):
                contender.commit()
            assert not contender.admitted and interruption_rows(db) == before
        finally:
            release_live(contender)
    old_jobs = interruption_rows(db)["jobs"]
    def supersede_manager(sid: str) -> None:
        task = db.get_task(PREDECESSOR)
        assert task.blocked_on_job_ids is None and task.block_kind is None
        for suffix, field in (("/recall", "blocked_on_job_ids"), ("", "blocked_on_jobs")):
            view = asyncio.run_coroutine_threadsafe(client.get(f"{PREFIX}/tasks/{PREDECESSOR}{suffix}"), loop).result(10)
            assert view.is_success and view.json()[field] is None
        assert not _eligible_fences(orch, task, "manager")["active_work"].passed
        assert job_custody(db)
        assert (_blocked_jobs_resume_header_if_applicable(orch, PREDECESSOR) is None) == historical
        assert discover_source(org, sid)["id"] == PREDECESSOR
        with pytest.raises(ProjectionRefusal) as denied:
            discover_source(org, "original")
        assert (denied.value.status, denied.value.code) == (403, "sequential_task_session_required")
        attestation = dict(recovery_reason="New evidence", policy_product_intent_unchanged=True,
            no_budget_or_external_commitment=True, no_permission_or_cross_team_change=True,
            no_schema_auth_security_privacy_or_data_access_change=True, no_unresolved_founder_gate=True)
        reply = callback(client, loop, None, org.slug, "manager", sid, output_summary="Replacement",
            decision=dict(action="supersede", successor_brief="New plan", rationale="Split", attestation=attestation))
        assert reply.status_code == 200, reply.text

    sid, _ = await launch_step(org, "manager", supersede_manager, metadata=None if historical else item[2])
    successor, = db.execute("SELECT * FROM manager_supersessions").fetchall()
    new = successor["successor_task_id"]
    assert db.get_task(PREDECESSOR).status == TaskStatus.SUPERSEDED
    assert db.get_task(new).status == TaskStatus.PENDING and db.get_task(new).assigned_agent == "manager"
    assert successor["original_root_task_id"] == successor["predecessor_task_id"] == PREDECESSOR
    assert (successor["actor_agent"], successor["actor_session_id"]) == ("manager", sid)
    for owner, other in ((PREDECESSOR, new), (new, PREDECESSOR)):
        event, = [r for r in db.get_audit_logs(owner) if r["action"] == "manager_supersession"]
        assert event["agent"] == "manager" and event["payload"]["counterpart_task_id"] == other
        assert event["payload"]["actor_session_id"] == sid
    assert len(audit(org, "task_resumed_from_jobs")) == 1 and interruption_rows(db)["jobs"] == old_jobs
    assert queued(org) == [(org.slug, new, None)]
    row = db.get_task_results(PREDECESSOR)[-1]
    _consume_completion_report(orch, PREDECESSOR, orch._read_completion_from_db(PREDECESSOR, "manager", sid),
                               result_row_id=row["id"])
    assert not queued(org) and len(audit(org, "manager_supersession")) == 1
    assert db.execute("SELECT count(*) FROM workflow_seq_runs").fetchone()[0] == 0


def check_uncertain_waits(org: OrgState, ids: list[str]) -> None:
    from runtime.workflows.sequential_views import ProjectionRefusal
    db = org.db
    original = interruption_rows(db)
    # Supply inconsistent historical evidence only inside a rolled-back savepoint.
    # Every example admits the ordinary step with the bytes still present.
    cases = {
        "wrong blocked session": "UPDATE task_results SET session_id='earlier' WHERE status='blocked'",
        "wrong resumed session": "UPDATE task_results SET session_id='other' WHERE status='completed'",
        "owner": "UPDATE audit_log SET agent='worker' WHERE action='task_blocked_on_jobs'",
        "actor": "UPDATE audit_log SET agent='worker' WHERE action='task_resumed_from_jobs'",
        "missing": "DELETE FROM audit_log WHERE action='task_resumed_from_jobs'",
        "excerpt": "UPDATE task_results SET output_summary='other' WHERE status='blocked'",
        "outcomes": """UPDATE audit_log SET payload=json_set(payload,'$.job_outcomes',json('{}'))
                      WHERE action='task_resumed_from_jobs'""",
        "replay": """INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                     SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE action='task_resumed_from_jobs'""",
        "new wait": """INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                      SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE action='task_blocked_on_jobs'""",
        "missing native finish": """DELETE FROM audit_log WHERE action='producer_move_lifecycle'
                                  AND json_extract(payload,'$.producer_settled')=1""",
        "wrong origin": """UPDATE audit_log SET payload=json_set(payload,'$.submit_session_id','replaced')
                           WHERE action='job_submitted'""",
        "foreign": "UPDATE jobs SET agent_name='worker'",
        "live": "UPDATE jobs SET status='running'",
        "different result": """UPDATE task_results SET waiting_on_job_ids='["JOB-3"]' WHERE status='blocked'""",
    }
    with db.thread_continuation_transaction():
        from runtime.infrastructure.producer_admission import ProducerAdmissionStore
        from runtime.infrastructure.thread_admission import ThreadAttempt
        store = ProducerAdmissionStore(db, org.slug)
        key = ("job", ids[0], ids[0])
        db.execute("SAVEPOINT attempts")
        state = store.history_uncommitted()[key]
        earlier = ThreadAttempt(attempt_id="old", boundary=state.boundary, phase="initial", ordinal=0,
                                possible_launch=True, launched=True, settled=True, quiescent=False)
        newer = earlier.model_copy(update={"attempt_id": "fresh", "quiescent": True})
        for attempts in ((earlier,), (earlier, newer)):
            store.save_uncommitted(state.model_copy(update={"attempts": attempts, "retry_initialized": True}))
        assert store.history_uncommitted()[key].attempts == (earlier, newer)
        assert not job_custody(db)
        db.update_task_uncommitted(PREDECESSOR, blocked_on_job_ids=None)
        assert not job_custody(db)
        db.execute("ROLLBACK TO attempts")
        db.execute("RELEASE attempts")
        assert job_custody(db)
        bad = ["[", "[]", json.dumps(ids[::-1]), json.dumps(ids * 2), json.dumps(ids, separators=(",", ":"))]
        for label, sql in [*cases.items(), *((raw, "") for raw in bad)]:
            db.execute("SAVEPOINT damage")
            if sql:
                db.execute(sql)
            else:
                db.update_task_uncommitted(PREDECESSOR, blocked_on_job_ids=label)
            task = db.get_task(PREDECESSOR)
            assert db._try_claim_for_step_uncommitted(PREDECESSOR, task.status, task.block_kind,
                task.orchestration_step_count + 1, expected=task, metadata=None)
            claimed = db.get_task(PREDECESSOR)
            assert claimed.blocked_on_job_ids == task.blocked_on_job_ids, label
            with pytest.raises(ProjectionRefusal):
                discover_source(org, claimed.current_session_id)
            if label in {"missing native finish", "wrong origin", "live"}:
                db.update_task_uncommitted(PREDECESSOR, blocked_on_job_ids=None)
                assert not job_custody(db), label
            db.execute("ROLLBACK TO damage")
            db.execute("RELEASE damage")
    assert interruption_rows(db) == original


@pytest.mark.parametrize("boundary", [
    "claim_v2_candidate", "audit_v2_candidate_claim", "evaluate_v2_candidate",
    "audit_v2_candidate_evaluation", "consume_v2_candidate", "audit_v2_candidate_consumption",
    "get_authenticated_v2_consumed_evaluation", "finalize_v2_continuation", "settled",
])
async def test_v2_omitted_job_at_boundary(org_client: OrgClient, boundary: str) -> None:
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    db = org.db
    active_root(org, agent="manager")
    jid = await preflight_job(org, client, 0)
    body = dict(escalation(), manager_self_evaluation=bind_policy(org, "original"))
    assert (await submit(client, "original", body, agent="manager")).status_code == 200
    result, = db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "manager", "original")
    db.log_escalation_completion_once(report, result["id"])
    assert db.get_task(PREDECESSOR).blocked_on_job_ids is None and job_custody(db)
    if boundary == "settled":
        for generation, held in enumerate((True, False)):
            assert db._task_pause_store.control(PREDECESSOR, held=held, expected_generation=generation,
                                                actor="founder", sessions=org.sessions)
            assert job_custody(db) is (not held)
    reached = []
    with ExitStack() as stack:
        if boundary != "settled":
            stage = getattr(AuthorityPolicyStore, boundary)
            def arrival(store, **kw):
                reached.append(boundary)
                assert not db.in_transaction
                add_job(db, "JOB-omitted", "manager")
                return stage(store, **kw)
            stack.enter_context(patch.object(AuthorityPolicyStore, boundary, arrival))
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, PREDECESSOR,
                                report, result_row_id=result["id"])
    attempt = db.get_authority_policy_v2_attempt_for_result(result["id"])
    assert db.get_job(jid).reason == "spawn_failed"
    if boundary == "settled":
        assert attempt.finalization_state == "continued" and db.get_task(PREDECESSOR).status == TaskStatus.PENDING
        assert org.orchestrator._queue._queue.get_nowait()[2]["authority_v2_generation"]
    else:
        assert reached == [boundary] and attempt.finalization_state != "continued"
        assert db.get_task(PREDECESSOR).status != TaskStatus.PENDING
        assert not db.execute("SELECT 1 FROM authority_policy_v2_root_dispatch").fetchall()
        assert org.orchestrator._queue._queue.empty() and not job_custody(db)


@pytest.mark.parametrize("installed", [True, False], ids=["pause", "direct"])
async def test_second_wait_wins(org_client: OrgClient, tmp_path: Path, installed: bool) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report, _blocked_jobs_resume_header_if_applicable
    from runtime.orchestrator.task_pause import TaskInvocation, DeferredRootPause, release_live
    from runtime.orchestrator.team_move import DeferredTeamMove
    org, client = org_client
    loop = asyncio.get_running_loop()
    with ordinary_claim_fixture(org, tmp_path, installed) as orch:
        db = org.db
        active_root(org)
        for job in ("A", "B", "C"):
            add_job(db, job)
        assert (await submit(client, "original", dict(status="blocked", output_summary="A and B",
                                                     waiting_on_job_ids=["A", "B"]))).is_success
        _consume_completion_report(orch, PREDECESSOR, orch._read_completion_from_db(PREDECESSOR, "worker", "original"),
                                   result_row_id=db.get_task_results(PREDECESSOR)[0]["id"])
        terminate_job(db, "A")
        terminate_job(db, "B", JobStatus.FAILED)
        old = db.get_task(PREDECESSOR)
        stale = TaskInvocation(orch, old, "worker", "loser")
        launches = []
        def send(sid: str) -> None:
            current = db.get_task(PREDECESSOR)
            assert current.blocked_on_job_ids is current.block_kind is None
            header = _blocked_jobs_resume_header_if_applicable(orch, PREDECESSOR)
            if not launches:
                assert "on A, B." in header and "on C." not in header
                body = dict(status="blocked", output_summary="Now C", waiting_on_job_ids=["C"])
            else:
                assert "on C." in header and "on A, B." not in header
                body = dict(output_summary="Finished", decision=dict(action="done"))
            launches.append(sid)
            assert callback(client, loop, None, org.slug, "worker", sid, **body).is_success

        def direct(tid, agent, prompt, *, runtime_session_id):
            assert prompt.count("BLOCKED-JOBS-RESULTS") == 1
            db.update_task(tid, current_session_id=runtime_session_id)
            org.sessions.set_active(tid, agent, runtime_session_id, org_slug=org.slug)
            send(runtime_session_id)
            return (ExecutorResult(success=True, returncode=0, duration_seconds=1, session_id=runtime_session_id),
                    orch._read_completion_from_db(tid, agent, runtime_session_id))

        async def advance(meta):
            if installed:
                await launch_step(org, "worker", send, metadata=meta)
            else:
                with patch.object(orch, "_run_agent", direct):
                    await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, meta)
        # Loser holds only its candidate, no writer or preparation reservation.
        meta = {"trigger": "job_terminal", "triggering_job_id": "B"}
        await advance(meta)
        newer = db.get_task(PREDECESSOR)
        assert newer.current_session_id == launches[0] and newer.blocked_on_job_ids == '["C"]'
        if installed:
            stale.prepare()
            try:
                with pytest.raises((DeferredRootPause, DeferredTeamMove)):
                    stale.commit()
            finally:
                release_live(stale)
        else:
            assert not db.try_claim_for_step(PREDECESSOR, old.status, old.block_kind, 2,
                                             expected=old, metadata=meta)
        with patch.object(orch, "_run_agent") as early:
            await asyncio.to_thread(run_step_impl, orch, PREDECESSOR, meta)
        assert not early.called and db.get_task(PREDECESSOR) == newer
        assert len(audit(org, "task_resumed_from_jobs")) == 1
        assert (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}/recall")).json()["blocked_on_job_ids"] == ["C"]
        if installed:
            detail = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()
            assert detail["blocked_on_jobs"] == [dict(job_id="C", status="running")]
        terminate_job(db, "C")
        await advance(None)
        assert db.get_task(PREDECESSOR).status == TaskStatus.COMPLETED
        assert len(set(launches)) == 2 and len(db.get_task_results(PREDECESSOR)) == 3
        _, last = audit(org, "task_resumed_from_jobs")
        assert last["payload"] == dict(blocking_job_ids=["C"], job_outcomes={"C": "completed"},
                                      trigger="unknown", triggering_job_id=None)


@pytest.mark.parametrize("after_commit", ["unchanged", "new_episode", "other_result", "unlinked", "closed"])
async def test_diagnostic_thread_identity(org_client: OrgClient, after_commit: str, tmp_path: Path) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    org, client = org_client
    active_root(org, dispatched_from_thread_id=THREAD)
    db = org.db
    if after_commit != "unlinked":
        org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR,
                                                   dispatcher="keeper", target_agent="worker", team="retiring")
    assert (await submit(client, "original", dict(output_summary="Current trigger B"))).is_success
    row, = db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "original")
    notices = []

    def notify(**kw):
        assert not db.in_transaction and not db._lock._is_owned()
        assert interruption_rows(db)["audit_log"][-1][3] == "escalation"
        if after_commit == "unchanged":
            with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(tmp_path / "before.db")) as dst:
                src.backup(dst)
        if after_commit == "closed":
            from runtime.models import ThreadStatus
            db.set_thread_status(THREAD, status=ThreadStatus.ARCHIVED)
        notices.append(kw)
        if after_commit == "other_result":
            db.insert_task_result(PREDECESSOR, "worker", "other", "Unrelated result", 90)
        if after_commit == "new_episode":
            db.update_task(PREDECESSOR, current_session_id="new", note="New episode")
            org.orchestrator._audit.log_escalation(PREDECESSOR, "worker", "New episode")

    with patch.object(org.orchestrator, "notify_escalated", notify):
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, PREDECESSOR,
                                report, result_row_id=row["id"])
    assert len(notices) == 1
    posts = [m.system_payload for m in db.list_thread_messages(THREAD)
             if m.system_payload and m.system_payload.get("kind_tag") == "task_escalated"]
    if after_commit in {"new_episode", "unlinked", "closed"}:
        assert not posts
    else:
        post, = posts
        assert post["causal_escalation_audit_id"] == audit(org, "escalation")[0]["id"]
        assert post["causal_terminal_result"] == dict(task_id=PREDECESSOR, result_id=row["id"],
            terminal_status="completed", verdict=None, output_summary="Current trigger B", created_at=row["created_at"])
        await assert_event(org, PREDECESSOR, "task_escalated", "escalated", "keeper")
    if after_commit == "unchanged":
        episode = db.get_task(PREDECESSOR), audit(org, "escalation")
        with db._lock, closing(sqlite3.connect(tmp_path / "before.db")) as cut:
            cut.backup(db._conn)
        fresh = restart_queue(org, client)
        assert (fresh.db.get_task(PREDECESSOR), audit(fresh, "escalation")) == episode
        with patch.object(fresh.orchestrator, "notify_escalated") as replay:
            await asyncio.to_thread(_sweep_on_startup, fresh.db, fresh.orchestrator._queue, fresh.slug, fresh.orchestrator)
            await asyncio.to_thread(_consume_completion_report, fresh.orchestrator, PREDECESSOR,
                                    report, result_row_id=row["id"])
        assert not replay.called and fresh.orchestrator._queue._queue.empty()
        assert (fresh.db.get_task(PREDECESSOR), audit(fresh, "escalation")) == episode
        assert not fresh.db.list_thread_messages(THREAD)


@pytest.mark.parametrize("cut", ["continue", "episode", "owner", "dispatch", "archive", "abort", "commit", "winner"])
async def test_diagnostic_local_publication(org_client: OrgClient, cut: str) -> None:
    from runtime.models import ThreadStatus
    from runtime.orchestrator import run_step

    org, client = org_client
    db, orch = org.db, org.orchestrator
    api = ContinueAPI(org, client)
    active_root(org, dispatched_from_thread_id=THREAD)
    orch._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR, dispatcher="keeper",
                                    target_agent="worker", team="retiring")
    invocation(org)  # One pending reply fills the cap before a possible followup.
    db.set_thread_turn_cap(THREAD, new_cap=1)
    assert (await submit(client, "original", dict(output_summary="Current trigger B"))).status_code == 200
    row, = db.get_task_results(PREDECESSOR)
    report = orch._read_completion_from_db(PREDECESSOR, "worker", "original")
    loop = asyncio.get_running_loop()
    append = run_step._append_followup_system_and_reinvoke
    put = org.thread_queue.put
    deliveries = []

    def before_append(*args: Any, **kwargs: Any) -> None:
        # The last outside snapshot has returned. Let a competitor commit
        # before entering the real local message writer on this worker.
        assert not db.in_transaction and not db._lock._is_owned()
        assert db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
        if cut == "continue":
            response = asyncio.run_coroutine_threadsafe(
                client.post(RESOLVE, json=continued("try again")), loop).result(8)
            assert response.status_code == 200, response.text
        elif cut == "episode":
            # Same agent, session, status and reason. Only the audit ID changed.
            orch._audit.log_escalation(PREDECESSOR, "worker", db.get_task(PREDECESSOR).note)
        elif cut == "owner":
            db.update_task(PREDECESSOR, current_session_id="replacement")
        elif cut == "dispatch":
            orch._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR, dispatcher="manager",
                                            target_agent="worker", team="retiring")
        elif cut == "archive":
            db.set_thread_status(THREAD, status=ThreadStatus.ARCHIVED)
        append(*args, **kwargs)

    def publish(job: Any) -> Any:
        assert not db.in_transaction and not db._lock._is_owned()
        with closing(sqlite3.connect(db.path)) as reader:
            assert reader.execute("SELECT COUNT(*) FROM audit_log WHERE action='thread_task_followup_enqueued'"
                                  ).fetchone()[0] == 1
        deliveries.append(job.invocation_token)
        return put(job)

    with (patch.object(run_step, "_append_followup_system_and_reinvoke", side_effect=before_append) as reached,
          patch.object(orch, "notify_escalated") as notice, patch.object(org.thread_queue, "put", publish),
          ExitStack() as faults):
        if cut in {"abort", "commit"}:
            faults.enter_context(interrupt_write(db, "thread_task_followup_enqueued", commit=cut == "commit"))
        await asyncio.to_thread(run_step._consume_completion_report, orch, PREDECESSOR,
                                report, result_row_id=row["id"])
    assert reached.call_count == notice.call_count == 1
    assert api.queue._queue.qsize() == int(cut == "continue")
    assert len(deliveries) == org.thread_queue.size == int(cut == "winner")
    if cut == "winner":
        await assert_event(org, PREDECESSOR, "task_escalated", "escalated", "keeper")
    org = restart_queue(org, client)
    db = org.db
    assert len(audit(org, "escalation")) == (2 if cut == "episode" else 1)
    if cut == "continue":
        assert db.get_task(PREDECESSOR).status == TaskStatus.PENDING and len(audit(org, "escalation_resolved")) == 1
    else:
        assert db.get_task(PREDECESSOR).status == TaskStatus.ESCALATED
    won = int(cut == "winner")
    assert db.get_thread(THREAD).turn_cap == 1 + won
    assert len(audit(org, "thread_turn_cap_auto_extended")) == len(audit(org, "thread_task_followup_enqueued")) == won
    assert len(db.list_thread_messages(THREAD)) == 1 + won
    tokens = db.execute("SELECT invocation_token FROM thread_invocations WHERE purpose='task_followup'").fetchall()
    assert [item[0] for item in tokens] == deliveries


@pytest.mark.parametrize("live", [False, True])
async def test_cancel_followup_owner(org_client: OrgClient, live: bool, tmp_path: Path) -> None:
    from runtime.models import BlockKind
    org, client = org_client
    db = org.db
    db.insert_task(TaskRecord(id=PREDECESSOR, team="retiring", assigned_agent="worker", brief="Stop",
        status=TaskStatus.PENDING if live else TaskStatus.IN_PROGRESS,
        block_kind=None if live else BlockKind.BLOCKED_ON_JOB, dispatched_from_thread_id=THREAD))
    org.orchestrator._audit.log_thread_dispatch(THREAD, task_id=PREDECESSOR,
        dispatcher="keeper", target_agent="worker", team="retiring")
    url = f"{PREFIX}/tasks/{PREDECESSOR}/cancel"
    loop = asyncio.get_running_loop()
    stopped = threading.Event()

    def stop(sid: str) -> None:
        org.sessions.set_cancel_control(PREDECESSOR, "worker", sid, stopped.set)
        response = asyncio.run_coroutine_threadsafe(client.post(url, json={}), loop).result(10)
        assert response.status_code == 200 and stopped.is_set()
        assert not db.list_thread_messages(THREAD)

    def deliver(*args, **kwargs):
        assert not org.db_lock.locked() and not db.in_transaction
        with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(tmp_path / "stop.db")) as dst:
            src.backup(dst)
        return _maybe_post_thread_followup(*args, **kwargs)

    with patch("runtime.orchestrator.run_step._maybe_post_thread_followup", side_effect=deliver) as post:
        if live:
            await launch_step(org, "worker", stop, rc=-15)
        else:
            add_job(db, "A")
            db.update_task(PREDECESSOR, blocked_on_job_ids='["A"]')
            db._task_pause_store.control(PREDECESSOR, held=True, expected_generation=0,
                                         actor="founder", sessions=org.sessions)
            with patch("runtime.orchestrator.run_step._kill_jobs_for_terminating_task"):
                assert (await client.post(url, json={})).status_code == 200
            assert db.get_task(PREDECESSOR).blocked_on_job_ids == '["A"]'
        post.assert_called_once()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await assert_event(org, PREDECESSOR, "task_failed", "cancelled", "keeper")
    receipt, = audit(org, "task_cancelled")
    with db._lock, closing(sqlite3.connect(tmp_path / "stop.db")) as cut:
        cut.backup(db._conn)
    fresh = restart_queue(org, client)
    assert fresh.db.get_task(PREDECESSOR).status == TaskStatus.CANCELLED
    assert audit(fresh, "task_cancelled") == [receipt]
    await asyncio.to_thread(_sweep_on_startup, fresh.db, fresh.orchestrator._queue, fresh.slug, fresh.orchestrator)
    assert (await client.post(url, json={})).status_code == 409
    assert not fresh.db.list_thread_messages(THREAD) and fresh.orchestrator._queue._queue.empty()
    assert audit(fresh, "task_cancelled") == [receipt]


@pytest.mark.parametrize("gap", ["escalation", "ledger", "commit"])
async def test_recovery_child_reason(org_client: OrgClient, gap: str) -> None:
    from runtime.orchestrator.run_step import _consume_accepted_completion_recovery
    org, client = org_client
    active_root(org)
    db = org.db
    for tid, verdict, stamp in [("TASK-101", "FAIL", OLD), ("TASK-102", "REQUEST_CHANGES", OLD + timedelta(days=1))]:
        db.insert_task(TaskRecord(id=tid, parent_task_id=PREDECESSOR, brief="Review", task_type="subtask",
            assigned_agent="other", status=TaskStatus.COMPLETED, completed_at=stamp))
        db.insert_task_result(tid, "other", tid, "Review evidence", 90, verdict=verdict)
    publish_recovery(org, claim_recovery(org))
    child = db.get_task("TASK-102")
    reason = f"{child.id} returned REQUEST_CHANGES at {child.completed_at.isoformat()}"
    body = escalation()
    body["decision"]["escalation"]["trigger"] = reason
    response = await submit(client, "recovery", body)
    assert response.status_code == 200, response.text
    row, = db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "recovery")

    async def consume() -> None:
        await asyncio.to_thread(_consume_accepted_completion_recovery, org.orchestrator, PREDECESSOR, report,
                                agent="worker", session_id="recovery", result_row_id=row["id"])
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        with interrupt_write(db, "" if gap == "ledger" else "escalation", commit=gap == "commit",
                boundary="BEFORE UPDATE ON task_completion_recoveries" if gap == "ledger"
                else "BEFORE INSERT ON audit_log"):
            await consume()
        assert not notice.called
    org = restart_queue(org, client)
    db = org.db
    assert not audit(org, "escalation") and not audit(org, "completion_report")
    assert db.execute("SELECT state FROM task_completion_recoveries").fetchone()[0] == "callback_accepted"
    with patch.object(org.orchestrator, "notify_escalated") as notice:
        await consume()
        await consume()
        assert notice.call_count == 1 and reason in notice.call_args.kwargs["reason"]
    event, = audit(org, "escalation")
    assert event["payload"]["result_id"] == row["id"] and event["payload"]["session_id"] == "recovery"
    assert reason in event["payload"]["reason"] and "TASK-101" not in event["payload"]["reason"]
    assert len(audit(org, "completion_report")) == 1
    assert db.execute("SELECT state FROM task_completion_recoveries").fetchone()[0] == "callback_consumed"
    projection = (await client.get(f"{PREFIX}/tasks/{PREDECESSOR}")).json()["escalation_reason"]
    assert projection["decision_requested"] == body["decision"]["escalation"]["decision_requested"]
    assert projection["recommendation"] == body["decision"]["escalation"]["recommendation"]


@pytest.mark.parametrize("cut", ["pause", "unbound", "bound", "result"])
async def test_resume_prelaunch_cut(org_client: OrgClient, tmp_path: Path, cut: str) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report
    from runtime.orchestrator.task_pause import TaskInvocation, release_live
    from runtime.infrastructure.database import Database
    from runtime.orchestrator.orchestrator import Orchestrator
    org, client = org_client
    installed = cut == "pause"
    with ordinary_claim_fixture(org, tmp_path, installed) as orch:
        db = org.db
        active_root(org)
        add_job(db, "job")
        assert (await submit(client, "original", dict(status="blocked", output_summary="Wait",
                                                       waiting_on_job_ids=["job"]))).is_success
        _consume_completion_report(orch, PREDECESSOR, orch._read_completion_from_db(PREDECESSOR, "worker", "original"),
                                   result_row_id=db.get_task_results(PREDECESSOR)[0]["id"])
        terminate_job(db, "job")
        task = db.get_task(PREDECESSOR)
        if installed:
            invocation = TaskInvocation(orch, task, "worker", "next")
            invocation.prepare()
            assert invocation.commit()
        else:
            assert db.try_claim_for_step(PREDECESSOR, task.status, task.block_kind, 2, expected=task)
            if cut != "unbound":
                db.update_task(PREDECESSOR, current_session_id="next")
            if cut == "result":
                org.sessions.set_active(PREDECESSOR, "worker", "next", org_slug=org.slug)
                assert (await submit(client, "next", dict(output_summary="Done", decision=dict(action="done")))).is_success
        resume, = audit(org, "task_resumed_from_jobs")
        assert type(resume["id"]) is int
        unrelated = db.insert_audit_log("other", "keeper", "progress", {"message": "unrelated"})
        assert unrelated > resume["id"]
        path = tmp_path / "committed.db"
        with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
        if installed:
            invocation.direct_terminal()
            release_live(invocation)
        with closing(Database(path)) as saved:
            from runtime.infrastructure.workflow_task_ownership import install_task_ownership
            install_task_ownership(saved, org_slug=org.slug)
            if installed:
                from runtime.infrastructure.task_pause_controls import TaskPauseStore
                saved._task_pause_store = TaskPauseStore(saved, org.slug)

            def check_receipt(phase: str) -> None:
                event, = (row for row in saved.get_audit_logs(PREDECESSOR)
                          if row["action"] == "task_resumed_from_jobs")
                assert type(event["id"]) is int and event == resume
                assert saved.get_audit_logs("other")[-1]["id"] == unrelated
                if installed:
                    with saved.coherent_read_view():
                        entry, = saved._task_pause_store.row_uncommitted(PREDECESSOR)["journal"]["entries"]
                    assert entry["session_id"] == "next" and entry["phase"] == phase
                    assert entry["context"]["audit_ids"] == [event["id"]]

            check_receipt("possible_launch")
            fresh = Orchestrator(saved, orch._settings, orch._paths, org.slug, org.teams)
            queue = TaskQueue()
            fresh.attach_queue(queue)
            claimed = saved.get_task(PREDECESSOR)
            assert claimed.status == TaskStatus.IN_PROGRESS and claimed.orchestration_step_count == 2
            assert claimed.block_kind is claimed.blocked_on_job_ids is None
            assert claimed.current_session_id == (None if cut == "unbound" else "next")
            with patch.object(fresh, "_run_agent") as launch:
                for _ in range(2):
                    await asyncio.to_thread(_sweep_on_startup, saved, queue, org.slug, fresh)
                    # The startup sweep retains the uncertain launch, never a new grant.
                    check_receipt("unknown")
            assert not launch.called and queue._queue.empty()
            current = saved.get_task(PREDECESSOR)
            assert current.status == {"pause": TaskStatus.IN_PROGRESS, "result": TaskStatus.COMPLETED}.get(
                cut, TaskStatus.FAILED)
            assert current.block_kind is current.blocked_on_job_ids is None and current.orchestration_step_count == 2
            events = [e["action"] for e in saved.get_audit_logs(PREDECESSOR)]
            assert events.count("task_resumed_from_jobs") == events.count("task_blocked_on_jobs") == 1
            assert events.count("orchestration_step") == int(cut == "result")


@pytest.mark.parametrize("held", [True, False])
async def test_resume_offline(org_client: OrgClient, held: bool, tmp_path: Path) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report, _maybe_resume_blocked_task
    from scripts.test_task_pause_resume import queued
    org, client = org_client
    active_root(org)
    db = org.db
    add_job(db, "A")
    db.insert_job(JobRecord(id="B", task_id=PREDECESSOR, agent_name="worker", title="Late",
                            rationale="Historical", script_text="true", interpreter="bash",
                            status=JobStatus.PENDING, created_at=datetime.now(timezone.utc).isoformat()))
    assert (await submit(client, "original", dict(status="blocked", output_summary="A and B",
                                                   waiting_on_job_ids=["B", "A"]))).is_success
    def snapshot(*args, **kwargs):
        assert not db.in_transaction and not db._lock._is_owned()
        with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(tmp_path / "park.db")) as dst:
            src.backup(dst)
        return _maybe_resume_blocked_task(*args, **kwargs)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "original")
    result_id = db.get_task_results(PREDECESSOR)[0]["id"]
    with patch("runtime.orchestrator.run_step._maybe_resume_blocked_task", side_effect=snapshot) as wake:
        _consume_completion_report(org.orchestrator, PREDECESSOR, report, result_row_id=result_id)
        wake.assert_called_once()
    parked = db.get_task(PREDECESSOR)
    before = interruption_rows(db)
    with db._lock, closing(sqlite3.connect(tmp_path / "park.db")) as cut:
        cut.backup(db._conn)
    org = restart_queue(org, client)
    db = org.db
    assert interruption_rows(db) == before
    _consume_completion_report(org.orchestrator, PREDECESSOR, report, result_row_id=result_id)
    assert interruption_rows(db) == before and not queued(org)
    terminate_job(db, "A")
    async def sweep():
        await asyncio.to_thread(_sweep_on_startup, org.db, org.orchestrator._queue, org.slug, org.orchestrator)
    org = restart_queue(org, client)
    await sweep()
    assert org.db.get_task(PREDECESSOR) == parked and not queued(org)
    if held:
        assert (await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/pause", json={"expected_generation": 0})).is_success
    org.db.transition_job_to_rejected("B", reviewer="founder", reason="Stop",
                                      reviewed_at=datetime.now(timezone.utc).isoformat())
    org = restart_queue(org, client)
    if held:
        with patch.object(org.orchestrator, "_run_agent") as early:
            await asyncio.to_thread(run_step_impl, org.orchestrator, PREDECESSOR)
        assert not early.called and org.db.get_task(PREDECESSOR) == parked
        assert not audit(org, "task_resumed_from_jobs")
        assert (await client.post(f"{PREFIX}/tasks/{PREDECESSOR}/resume", json={"expected_generation": 1})).is_success
    else:
        await sweep()
        await sweep()
    item, = queued(org)
    if not held:
        assert item == (org.slug, PREDECESSOR, None)
    loop = asyncio.get_running_loop()
    def finish(sid: str):
        current = org.db.get_task(PREDECESSOR)
        assert current.blocked_on_job_ids is current.block_kind is None
        assert callback(client, loop, None, org.slug, "worker", sid,
                        decision=dict(action="done"), output_summary="Done").is_success
    await launch_step(org, "worker", finish, metadata=item[2])
    event, = audit(org, "task_resumed_from_jobs")
    assert event["payload"] == dict(blocking_job_ids=["A", "B"], job_outcomes={"A": "completed", "B": "rejected"},
        trigger=(item[2] or {}).get("trigger", "unknown"), triggering_job_id=None)
    assert org.db.get_task(PREDECESSOR).status == TaskStatus.COMPLETED


@pytest.mark.parametrize("park", [False, True], ids=["diagnostic", "park"])
@pytest.mark.parametrize("summary", [None, ""], ids=["null", "empty"])
async def test_stored_summary_sweeps(org_client: OrgClient, park: bool, summary: str | None) -> None:
    from runtime.orchestrator.run_step import _consume_completion_report

    org, client = org_client
    active_root(org)
    if park:
        add_job(org.db, "A")
    org.db.insert_task_result(PREDECESSOR, "worker", "original", summary, 90,
                              status="blocked" if park else "completed", waiting_on_job_ids=["A"] if park else None)
    row, = org.db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "original")
    assert report.output_summary == ""
    before = interruption_rows(org.db)
    for identity, text in [(row["id"], "different"), (row["id"] + 1, "")]:
        await asyncio.to_thread(_consume_completion_report, org.orchestrator, PREDECESSOR,
                                report.model_copy(update={"output_summary": text}), result_row_id=identity)
        assert interruption_rows(org.db) == before
    action = "task_blocked_on_jobs" if park else "escalation"
    for _ in range(2):
        org = restart_queue(org, client)
        with patch.object(org.orchestrator, "notify_escalated"):
            await asyncio.to_thread(_sweep_on_startup, org.db, org.orchestrator._queue, org.slug, org.orchestrator)
        assert org.orchestrator._queue._queue.empty()
    org = restart_queue(org, client)
    assert interruption_rows(org.db)["task_results"] == before["task_results"]
    assert (len(audit(org, "completion_report")), len(audit(org, action))) == (1, 1)
    task = org.db.get_task(PREDECESSOR)
    assert (task.assigned_agent, task.current_session_id) == ("worker", "original")
    if park:
        assert task.status == TaskStatus.IN_PROGRESS and task.block_kind.value == "blocked_on_job"
        assert json.loads(task.blocked_on_job_ids) == ["A"] and task.note == ""
    else:
        assert task.status == TaskStatus.ESCALATED and task.note == audit(org, action)[0]["payload"]["reason"]


async def test_recovery_omission_receipt(org_client: OrgClient) -> None:
    from runtime.orchestrator.run_step import _consume_accepted_completion_recovery
    org, client = org_client
    active_root(org)
    publish_recovery(org, claim_recovery(org))
    response = await submit(client, "recovery", dict(output_summary="Current recovery diagnostic"))
    assert response.is_success, response.text
    row, = org.db.get_task_results(PREDECESSOR)
    report = org.orchestrator._read_completion_from_db(PREDECESSOR, "worker", "recovery")
    def consume() -> None:
        _consume_accepted_completion_recovery(org.orchestrator, PREDECESSOR, report, agent="worker",
                                              session_id="recovery", result_row_id=row["id"])
    with interrupt_write(org.db, "escalation"):
        consume()
    org = restart_queue(org, client)
    assert audit(org, "completion_report") == audit(org, "escalation") == []
    with patch.object(org.orchestrator, "notify_escalated") as notify:
        consume()
        consume()
        assert notify.call_count == 1
    assert len(audit(org, "completion_report")) == 1
    event, = audit(org, "escalation")
    assert set(event["payload"]) == {"reason"} and "Current recovery diagnostic" in event["payload"]["reason"]
    assert org.db.execute("SELECT state FROM task_completion_recoveries").fetchone()[0] == "callback_consumed"
