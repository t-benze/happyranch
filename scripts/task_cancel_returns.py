"""Ordinary return races for the standalone founder cancellation checks."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, closing, contextmanager
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import threading
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from runtime.daemon.__main__ import _sweep_on_startup
from runtime.daemon.org_state import OrgState
from runtime.daemon.queue import TaskQueue
from runtime.infrastructure.db.tasks import Committed, LostClaim, RetryClaim
from runtime.models import BlockKind, TaskRecord, TaskStatus, ThreadRecord
from runtime.orchestrator import authority, run_step
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.orchestrator import completion_report_from_result_row
from runtime.orchestrator.task_pause import current_invocation
from runtime.platform.session_backend import CleanupStatus, Receipt
from runtime.workflows import sequential_cancel, sequential_mixed_cancel
from scripts.test_agent_retirement import PREFIX
from scripts.test_task_pause_resume import queued
from scripts.test_thread_supersede_dispatcher import invocation, reopen, THREAD


def read(path: Path, sql: str, *args: Any) -> list[dict]:
    with closing(sqlite3.connect(path, timeout=0)) as conn:
        conn.row_factory = sqlite3.Row
        with closing(conn.execute(sql, args)) as rows:
            return [dict(row) for row in rows]


def probe(org: OrgState) -> tuple[bool, bool]:
    """Nonblocking contender on both independent serialization boundaries."""
    acquired = org.db._lock.acquire(blocking=False)
    if acquired:
        org.db._lock.release()
    with closing(sqlite3.connect(org.root / "happyranch.db", timeout=0)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE").close()
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
            return acquired, False
        conn.rollback()
    return acquired, True


async def dispatch_root(org: OrgState, client: httpx.AsyncClient) -> str:
    token = invocation(org)
    [trigger] = org.db.list_thread_messages(THREAD)
    endpoint = f"{PREFIX}/threads/{THREAD}"
    response = await client.post(endpoint + "/dispatch", json=dict(
        thread_id=THREAD, invocation_token=token, dispatcher="manager", brief="Return"))
    assert response.status_code == 200
    dispatch = response.json()
    tid = dispatch["task_id"]
    assert not dispatch["replayed"] and dispatch["assigned_agent"] == "manager"
    assert dispatch["team"] == "retiring" and dispatch["dispatched_from_thread_id"] == THREAD
    response = await client.post(endpoint + "/decline", json=dict(
        thread_id=THREAD, invocation_token=token, speaker="manager", in_response_to_seq=trigger.seq))
    assert response.status_code == 200
    origin = org.db.get_invocation_any_status(token)
    assert (origin.agent_name, origin.purpose, origin.triggering_seq, origin.status) == (
        "manager", "reply", trigger.seq, "declined")
    assert queued(org) == [(org.slug, tid, None)]
    task = org.db.get_task(tid)
    assert (task.status, task.task_type, task.parent_task_id, task.dispatched_from_thread_id,
            task.orchestration_step_count) == (TaskStatus.PENDING, "task", None, THREAD, 0)
    assert task.assigned_agent == "manager" and task.team == "retiring" and task.brief == "Return"
    assert not org.db.get_children(tid)
    assert org.db.get_active_authority_continue_envelope(tid) is None
    assert authority._classify_generation_enqueue(org.orchestrator, tid) == authority.ENQUEUE_DISPATCH_ORDINARY
    [origin] = org.db.get_audit_logs_by_action("thread_dispatch")
    assert origin["agent"] == "manager" and origin["payload"]["task_id"] == tid
    return tid


async def race(org: OrgState, client: httpx.AsyncClient, case: str, leaf: bool, outer: bool,
               *, wire: str = "completed", continued: bool = False) -> None:
    loop = asyncio.get_running_loop()
    db, orch = org.db, org.orchestrator
    path = org.root / "happyranch.db"
    queue = orch._queue
    assert queue is client._transport.app.state.daemon.queue
    queue.bind_loop(loop)
    orch.attach_thread_queue(org.thread_queue, loop, rediscover=False)
    tid, agent = ("TASK-L", "worker") if leaf else ("TASK-M", "manager")
    parent = "TASK-P"
    if leaf:
        db.insert_task(TaskRecord(id=parent, assigned_agent="manager", team="retiring", brief="Waiting",
                                  status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED))
    else:
        db.insert_thread(ThreadRecord(id=THREAD, subject="Return race"))
        for name in ("keeper", agent):
            db.add_thread_participant(THREAD, name, added_by="founder")
    step = 2 if continued else 1
    dispatcher = agent if continued else "keeper"
    if continued:
        tid = await dispatch_root(org, client)
    else:
        db.insert_task(TaskRecord(id=tid, assigned_agent=agent, team="retiring", brief="Return",
            parent_task_id=parent if leaf else None, dispatched_from_thread_id=None if leaf else THREAD,
            task_type="subtask" if leaf else "task", current_session_id=None if outer else "original",
            orchestration_step_count=0 if outer else 1,
            status=TaskStatus.PENDING if outer else TaskStatus.IN_PROGRESS))
        if not leaf:
            orch._audit.log_thread_dispatch(THREAD, task_id=tid, dispatcher="keeper", target_agent=agent, team="retiring")
    origin_messages = db.list_thread_messages(THREAD)
    admissions = read(path, "SELECT * FROM task_attribute_admissions")
    if continued:
        [admission] = admissions
        assert (admission["task_id"], admission["actor_id"], admission["actor_kind"]) == (tid, agent, "agent")
    else:
        assert not admissions
    before_parent = db.get_task(parent)
    mode = case.partition("-")[2] if case.startswith(("D01-", "F01-")) else ""
    contest = mode == "walk"
    if mode:
        case = case.split("-")[0]
    delegate = case.startswith("D")
    won = case == "F02"
    directory = "output/L" if leaf else "output/M"
    body = dict(agent=agent, status=wire, output_summary="delegate report" if delegate else "finished")
    if not delegate:
        body["output_dir"] = directory
    if leaf:
        body["verdict"] = "PASS"
    else:
        body["decision"] = (dict(action="delegate", agent="worker", prompt="inspect") if delegate else
                            dict(action="done", summary="finished"))
    ready, release, committed = threading.Event(), threading.Event(), threading.Event()
    results, consumed, children, outcomes, completions, controls = [], [], [], [], [], []
    effects, attempts, posts, handoffs, events, probes = [], [], [], [], [], []
    reserved, inserted, starts = [], [], []
    history = org.root / "workspaces" / agent / "task_history.md"
    target = f"{PREFIX}/tasks/{tid}"

    resume_tail = threading.Event()

    class AbortCapture(Exception):
        """Abort after the actual terminal projection but before commit."""

    def hold() -> None:
        assert not db._lock._is_owned()
        ready.set()
        assert release.wait(5), case
        if contest:
            # Contend on this native return thread at the route's actual
            # decision. Neither probe can wait for the route to release.
            route_probes.append(probe(org))
            probed.set()

    def tasks() -> dict[str, dict]:
        return {r["id"]: r for r in read(path, "SELECT * FROM tasks")}

    def audits() -> list[dict]:
        return read(path, "SELECT * FROM audit_log ORDER BY id")

    def effect(kind: str, task_id: str) -> None:
        assert not db._lock._is_owned() and not db.in_transaction
        effects.append((kind, task_id, tasks()[task_id], audits()))

    parts = dict(trigger="Missing mode", blocked_work="Choose input", authority_gap="Founder decides",
                 decision_requested="Use A?", recommendation="Choose A")
    reason = "Missing mode\nChoose input\nFounder decides"
    question = "Use A?\nChoose A"
    first = dict(agent=agent, status="completed", output_summary=question,
                 decision=dict(action="escalate", escalation=parts))
    decision = dict(first["decision"], reason=reason, then=[], children=[])
    launches = []

    async def submit(sid: str) -> Any:
        number = len(results) + 1
        request = first if number < step else body
        assert org.sessions.get_active(tid, agent) == sid
        response = await client.post(target + "/completion", json=dict(request, session_id=sid, confidence=90))
        assert response.status_code == 200 and response.json() == {"ok": True}, response.text
        assert org.sessions.get_active(tid, agent) is None
        rows = read(path, "SELECT * FROM task_results ORDER BY id")
        assert rows[:-1] == [r for r, _ in results]
        row = rows[-1]
        assert type(row["id"]) is int and row["session_id"] == sid and row["task_id"] == tid
        assert row["confidence_score"] == 90 and row["verdict"] == request.get("verdict")
        assert row["output_dir"] == request.get("output_dir")
        assert (row["decision_json"] is None) == leaf
        assert all(row[key] == value for key, value in request.items() if key != "decision")
        report = completion_report_from_result_row(tid, row)
        assert report.status == wire and report.agent == agent and report.task_id == tid
        if request is first:
            stored = json.loads(row["decision_json"])
            assert type(stored["_escalation_format"]) is int
            assert stored == dict(first["decision"], reason=reason, _escalation_format=1)
            assert report.decision.model_dump(exclude_none=True) == decision
        elif not leaf:
            assert json.loads(row["decision_json"]) == body["decision"]
        active = tasks()[tid]
        assert active["current_session_id"] == sid and active["orchestration_step_count"] == number
        assert active["status"] == "in_progress" and active["block_kind"] is active["cancelled_at"] is None
        if number == 2:
            assert sid != results[0][0]["session_id"] and row["id"] > results[0][0]["id"]
            assert active["note"] is None
        results.append((row, active))
        return report

    def launch(task_id: str, owner: str, prompt: str, *, runtime_session_id: str) -> tuple[ExecutorResult, Any]:
        starts.append(task_id)
        inv = current_invocation()
        assert (task_id, owner, runtime_session_id) == (tid, agent, inv.session_id)
        inv.publish_binding = lambda: org.sessions._set_active_locked(tid, agent, inv.session_id, org_slug=org.slug, recovery=False)
        assert inv.commit()
        with inv.store.writer(tid) as (_, row):
            inv._entry(row)["context"]["cleanup"] = {"suffix_lines": []}
            inv.store.save_journal_uncommitted(row)
        inv.price_launch()
        inv.started(987654)
        assert inv.owner == "ordinary" and "authority_v2_generation" not in inv.metadata
        from runtime.orchestrator.launch_refusals import _logical_owner
        launches.append((runtime_session_id, inv.identity, inv.refusal_attempt_id, _logical_owner(inv)))
        try:
            report = asyncio.run_coroutine_threadsafe(submit(runtime_session_id), loop).result(5)
        finally:
            inv.host_terminal(SimpleNamespace(
                request=SimpleNamespace(org=org.slug, invocation_kind="task", logical_id=tid,
                    agent_id=agent, retry_attempt=0, executor_profile="synthetic", enqueued_at=None),
                receipt=Receipt("synthetic", "success", CleanupStatus.CLEAN, 0, True, 1),
                cleanup_error=None, terminal_reason=SimpleNamespace(value="exited"), attempt=1))
        def control() -> None:
            effect("control", tid)
            controls.append(tid)
        inv.cancel_control = control
        if case == "GuardB":
            hold()
        return ExecutorResult(success=True, duration_seconds=1, session_id=runtime_session_id), report

    terminal, complete = run_step._is_already_terminal, run_step._complete
    consume, verdict = run_step._consume_completion_report, run_step._log_verdict_if_delegated
    classify, spawn = authority._classify_generation_enqueue, db.try_delegate
    capture, descendants = run_step._capture_root_worktree_transition, sequential_mixed_cancel.has_sequential_descendant
    ancestor, walk = sequential_cancel.guard_ordinary_ancestor, db.get_children
    selecting = None
    route_probes = []
    probed = threading.Event()
    publish, put, drain = org.event_bus.publish, queue.put_nowait, queue._publish_on_loop
    reserve, insert = queue.enqueue_if_absent, queue._queue.put_nowait
    batch, update_history = run_step._root_worktree_batch_impl, orch._update_task_history
    followup, wake = run_step._maybe_post_thread_followup, run_step._enqueue_parent_if_waiting

    get_task, lookup = db.get_task, db.get_callback_result_id
    claimed, matches, late = db.complete_claimed_task, db._retry_claim_matches, run_step._post_cancelled_return
    last_read = threading.local()
    snapshot_claim = RetryClaim.from_task
    snapshots = []
    lookups, claims, writers, losses, thread_puts = [], [], [], [], []
    thread_put = org.thread_queue.put_once

    def observe_task(item: str, *args: Any, **kw: Any) -> Any:
        row = get_task(item, *args, **kw)
        if item == tid:
            last_read.task = row
            if contest and not delegate and selecting == threading.get_ident():
                assert row.status == TaskStatus.IN_PROGRESS and row.block_kind is None
                contend_at_selection()
        return row

    def resolve(item: str, name: str, sid: str) -> Any:
        result_id = lookup(item, name, sid)
        lookups.append((item, name, sid, result_id, last_read.task))
        return result_id

    def trace_claim(task: TaskRecord, **kw: Any) -> RetryClaim:
        claim = snapshot_claim(task, **kw)
        if lookups and task is lookups[-1][-1]:
            snapshots.append(claim)
        return claim

    def complete_claim(claim: RetryClaim, **kw: Any) -> bool:
        writers.append(claim)
        return claimed(claim, **kw)

    def validate(claim: RetryClaim, **kw: Any) -> bool:
        if delegate and writers and claim is writers[-1] and not probes:
            assert db._lock._is_owned() and db.in_transaction
            probes.append(pool.submit(probe, org).result(5))
        return matches(claim, **kw)

    def on_loss(owner: Any, claim: RetryClaim | None) -> None:
        losses.append(claim)
        if continued:
            assert not posts and publications == ["task_escalated"]
            before = tasks(), audits(), db.list_thread_messages(THREAD)
            for stale in (previous, replace(claim, step=previous.step),
                          replace(claim, result_row_id=previous.result_row_id)):
                late(owner, stale)
                assert not posts and publications == ["task_escalated"] and len(thread_puts) == 1
                assert (tasks(), audits(), db.list_thread_messages(THREAD)) == before
        late(owner, claim)

    publications = []
    append = run_step._append_followup_system_and_reinvoke

    def publish_notice(owner: Any, **kw: Any) -> None:
        assert not db._lock._is_owned() and not db.in_transaction
        payload = kw["system_payload"]
        assert tasks()[tid]["status"] == payload["status"]
        publications.append(payload["kind_tag"])
        append(owner, **kw)

    async def put_once(job: Any) -> None:
        thread_puts.append(job)
        await thread_put(job)

    def check_claim() -> None:
        if case == "GuardB":
            assert not claims and not writers and not losses
            return
        row, active = results[-1]
        print("wire", wire, "step", active["orchestration_step_count"], "result", row["id"],
              "live", [c is not None for c in claims], "writer", [c is claims[-1] for c in writers],
              "loss", [c is not None for c in losses], "probes", probes)
        claim = claims[-1]
        assert len(snapshots) == len(claims) == step
        assert all(a is b for a, b in zip(snapshots, claims, strict=True))
        item, name, sid, rid, refetch = lookups[-1]
        assert (item, name, sid, rid) == (tid, agent, row["session_id"], row["id"])
        assert refetch.status == TaskStatus.IN_PROGRESS and refetch.block_kind is refetch.cancelled_at is None
        assert claim == RetryClaim(tid, agent, active["team"], sid, active["orchestration_step_count"],
                                   active["active_chain"], active["active_fanout"], active["revision_count"],
                                   active["note"], TaskStatus.IN_PROGRESS, None, None, rid)
        assert (refetch.current_session_id, refetch.orchestration_step_count) == (sid, claim.step)
        # Equality alone cannot distinguish a new fallback snapshot inside the consumer.
        assert len(writers) == 1 and writers[0] is claim
        if not won and not children and mode != "rollback":
            assert len(losses) == 1 and losses[0] is claim
        else:
            assert not losses
        if delegate or won:
            assert probes == [(False, False)], probes

    def consume_result(*args: Any, **kw: Any) -> Any:
        claims.append(kw.get("live_claim"))
        consumed.append(kw["result_row_id"])
        return consume(*args, **kw)

    def active_read(*args: Any) -> bool:
        result = terminal(*args)
        if case.startswith("F") and not result:
            hold()
        return result

    def finish(*args: Any, **kw: Any) -> bool:
        result = complete(*args, **kw)
        completions.append(result)
        return result

    @contextmanager
    def at_capture(owner: Any, item: str, writer: str, batch: Any) -> Any:
        if (won or contest) and writer == "_complete":
            assert tasks()[tid]["status"] == "in_progress"
            probes.append(pool.submit(probe, org).result(5))
            assert db._lock._is_owned() and db.in_transaction, probes
        with capture(owner, item, writer, batch):
            yield
        if mode == "rollback" and writer == "_complete":
            assert len(batch) == 1 and batch[0].after["status"] == "completed"
            raise AbortCapture

    def begin_walk(*args: Any, **kw: Any) -> Any:
        nonlocal selecting
        result = ancestor(*args, **kw)
        selecting = threading.get_ident()
        return result

    def contend_at_selection() -> None:
        nonlocal selecting
        selecting = None
        assert tasks()[tid]["status"] == "in_progress"
        protected = db._lock._is_owned()
        assert protected == db.in_transaction
        if contest:
            release.set()
            assert probed.wait(5)
            assert route_probes == [(not protected, not protected)]
            if not protected:
                # An open selection must rediscover the committed winner.
                # The native tail stops before any loop-bound publication.
                assert committed.wait(5)
                snapshot = tasks()
                print("open walk", case, tid, "outer", outer, "after rival commit",
                      [(i, r["status"], r["block_kind"]) for i, r in snapshot.items()])
                if delegate:
                    [child] = children
                    assert snapshot[tid]["block_kind"] == "delegated"
                    assert snapshot[child]["parent_task_id"] == tid and snapshot[child]["status"] == "pending"
                else:
                    assert snapshot[tid]["status"] == "completed"
        else:
            route_probes.append(pool.submit(probe, org).result(5))
            assert route_probes == [(not protected, not protected)]

    def last_walk(item: str) -> list[str]:
        found = walk(item)
        if item == tid and selecting == threading.get_ident():
            assert found == children
            contend_at_selection()
        return found

    def after_commit(*args: Any, **kw: Any) -> None:
        effect("verdict", tid)
        committed.set()
        if contest:
            assert resume_tail.wait(5)
        verdict(*args, **kw)

    snapshot: dict[str, dict] = {}

    def observe_delegate() -> None:
        nonlocal snapshot
        [child] = children
        snapshot = tasks()
        assert snapshot[tid]["block_kind"] == "delegated"
        assert snapshot[tid]["note"] == f"Delegated to worker (child={child})"
        assert snapshot[tid]["status"] == "in_progress" and snapshot[tid]["revision_count"] == 0
        assert snapshot[tid]["active_chain"] is None
        assert set(snapshot) == {tid, child}
        assert [tuple(r.values()) for r in read(path, "SELECT * FROM workflow_task_ownership ORDER BY task_id")] == [
            (item, org.slug, 1, "legacy", None) for item in sorted(snapshot)]
        assert all(snapshot[tid][k] == v for k, v in results[0][1].items()
                   if k not in {"updated_at", "note", "block_kind"})
        assert [snapshot[child][k] for k in ("parent_task_id", "assigned_agent", "team", "brief",
            "task_type", "status")] == [tid, "worker", "retiring", "inspect", "subtask", "pending"]
        assert read(path, "SELECT task_id,actor_id,actor_kind FROM task_attribute_admissions") == [
            dict(task_id=child, actor_id="manager", actor_kind="agent")]
        assert not read(path, "SELECT * FROM task_attribute_initial_values")

    def before_cancel(*args: Any, **kw: Any) -> bool:
        mixed = descendants(*args, **kw)
        if (won or case == "D02-before") and not release.is_set():
            assert not db._lock._is_owned()
            release.set()
            assert committed.wait(5)
            if won:
                winner = tasks()[tid]
                assert winner["status"] == "completed" and winner["cancelled_at"] is None
            else:
                observe_delegate()
        return mixed

    def delegate_child(*args: Any, **kw: Any) -> Any:
        claim = kw["expected_claim"]
        writers.append(claim)
        assert (claim.task_id, claim.assigned_agent, claim.current_session_id, claim.step, claim.result_row_id) == (
            tid, agent, results[0][0]["session_id"], 1, results[0][0]["id"])
        if case in ("D01", "D02-before"):
            hold()
        outcome = spawn(*args, **kw)
        outcomes.append(outcome)
        if isinstance(outcome, Committed):
            [child] = outcome.child_ids
            children.append(child)
            effect("delegate", child)
            if contest:
                committed.set()
                assert resume_tail.wait(5)
        return outcome

    def classified(owner: Any, child: str) -> str:
        result = classify(owner, child)
        if case == "D02-before" and child in children:
            assert not db._lock._is_owned() and not db.in_transaction
            committed.set()
            assert resume_tail.wait(5)
        return result

    def raw(slug: str, child: str, **kw: Any) -> None:
        effect("put", child)
        attempts.append(child)
        put(slug, child, **kw)

    def reserve_parent(slug: str, item: str, **kw: Any) -> bool:
        reserved.append((slug, item))
        return reserve(slug, item, **kw)

    def actual_put(item: tuple) -> None:
        inserted.append((item, tasks()[item[1]]["status"]))
        insert(item)

    def delivery(*args: Any, **kw: Any) -> None:
        if case == "D02-drain":
            hold()
        drain(*args, **kw)

    def notify(owner: Any, target_id: str, **kw: Any) -> None:
        if target_id == tid and not leaf:
            effect("post", tid)
            posts.append(threading.current_thread() is threading.main_thread())
        followup(owner, target_id, **kw)

    def parent_wake(owner: Any, child: str, **kw: Any) -> Any:
        # _enqueue_parent_if_waiting always checks for a parent on success.
        # Count that check separately from the actual pre-dedup admission.
        effect("wake" if tasks()[child]["parent_task_id"] else "root_check", child)
        return wake(owner, child, **kw)

    def cleanup(owner: Any, transitions: Any, **kw: Any) -> Any:
        delivery = run_step._ROOT_WORKTREE_OWNER_EVENTS.get()
        if transitions and not (delivery and delivery["active"]):
            for event in transitions:
                effect("root", event.after["id"])
                handoffs.append((event.writer, event.before["status"], event.after["status"]))
            return run_step._RootWorktreeBatchDisposition("safe", "inert")
        return batch(owner, transitions, **kw)

    def record_history(task_id: str) -> None:
        effect("history", task_id)
        update_history(task_id)

    async def event(task_id: str, data: dict) -> None:
        if data["type"] == "task_failed":
            effect("event", task_id)
        events.append((task_id, data))
        await publish(task_id, data)

    async def cancel() -> httpx.Response:
        return await client.post(target + "/cancel", json={"rationale": "  stop  "})

    async def delivery_receipt(message: Any, receipt: dict) -> dict:
        assert message.speaker == dispatcher and message.kind.value == "system"
        payload = message.system_payload
        assert all(payload[key] == tid for key in ("task_id", "original_task_id", "root_task_id"))
        [inv] = read(path, "SELECT * FROM thread_invocations WHERE thread_id=? AND triggering_seq=?",
                     THREAD, message.seq)
        assert (inv["agent_name"], inv["purpose"], inv["status"]) == (dispatcher, "task_followup", "pending")
        job = await asyncio.wait_for(org.thread_queue.get(), 5)
        assert not org.thread_queue.size and thread_puts[-1] == job
        assert job.invocation_token == inv["invocation_token"] and job.org_slug == org.slug
        assert receipt == dict(thread_id=THREAD, original_task_id=tid, dispatcher=dispatcher,
                               invocation_token_prefix=job.invocation_token[:8])
        return inv

    async def escalate_and_continue() -> RetryClaim:
        origin_audits = audits()
        with (patch.object(orch, "notify_escalated") as notice,
              patch.object(db, "try_escalate", wraps=db.try_escalate) as escalation):
            await asyncio.to_thread(run_step.run_step_impl, orch, tid)
        [(r1, _)] = results
        [claim] = claims
        assert lookups[-1][:4] == (tid, agent, r1["session_id"], r1["id"])
        assert claim.result_row_id == r1["id"] and claim.step == 1 and claim.current_session_id == r1["session_id"]
        escalation.assert_called_once_with(tid, reason=reason, escalation_claim=claim, structured=True)
        notice.assert_called_once()
        task = tasks()[tid]
        assert task["status"] == "escalated" and task["note"] == reason
        assert not queued(org) and not org.sessions.get_active(tid, agent)
        escalated_audits = audits()
        assert escalated_audits[:len(origin_audits)] == origin_audits
        [start, report, action, cause, enqueue] = [
            r for r in escalated_audits[len(origin_audits):] if r["task_id"] == tid]
        assert [(r["agent"], r["action"]) for r in (start, report, action, cause, enqueue)] == [
            (agent, "task_native_launch_boundary"), (agent, "completion_report"),
            ("orchestrator", "orchestration_step"), (agent, "escalation"),
            (agent, "thread_task_followup_enqueued")]
        assert json.loads(report["payload"])["output_summary"] == question
        assert json.loads(report["payload"])["status"] == "completed"
        assert json.loads(action["payload"]) == dict(step_number=1, decision=decision)
        assert json.loads(cause["payload"]) == dict(reason=reason, result_id=r1["id"], session_id=r1["session_id"])
        messages = db.list_thread_messages(THREAD)
        assert messages[:-1] == origin_messages
        message = messages[-1]
        payload = message.system_payload
        assert payload["kind_tag"] == "task_escalated" and payload["status"] == "escalated"
        assert payload["causal_escalation_audit_id"] == cause["id"]
        assert payload["causal_terminal_result"] == dict(task_id=tid, result_id=r1["id"], terminal_status="completed",
            verdict=None, output_summary=question, created_at=r1["created_at"])
        assert payload["escalation_reason"]["decision_requested"] == "Use A?"
        assert payload["escalation_reason"]["recommendation"] == "Choose A"
        assert payload["reason"] == payload["escalation_reason"]["primary"]
        assert publications == ["task_escalated"]
        pending.append(await delivery_receipt(message, json.loads(enqueue["payload"])))
        assert len(thread_puts) == 1
        committed_puts = []

        def after_resolution(item: tuple) -> None:
            assert not db._lock._is_owned() and not db.in_transaction
            committed_puts.append((item, tasks()[tid], audits()))
            insert(item)

        with patch.object(queue._queue, "put_nowait", after_resolution):
            response = await client.post(target + "/resolve-escalation", json=dict(decision="continue", rationale="Use A"))
        assert response.status_code == 200 and response.json()["new_status"] == "pending"
        [resolution] = [r for r in audits() if r["task_id"] == tid and r["id"] > enqueue["id"]]
        assert resolution["agent"] == "founder" and resolution["action"] == "escalation_resolved"
        assert json.loads(resolution["payload"]) == dict(decision="continue", rationale="Use A",
                                                        resolution_path="manual_break_glass")
        item = (org.slug, tid, None)
        assert committed_puts == [(item, tasks()[tid], audits())] and queued(org) == [item]
        assert audits()[:len(escalated_audits)] == escalated_audits
        assert db.list_thread_messages(THREAD) == messages
        task = tasks()[tid]
        assert (task["status"], task["current_session_id"], task["orchestration_step_count"],
                task["note"]) == ("pending", r1["session_id"], 1, "founder continued: Use A")
        assert task["block_kind"] is task["zombie_flagged_at"] is None
        return claim

    pending = []
    async with AsyncExitStack() as stack:
        pool = ThreadPoolExecutor(max_workers=1)
        stack.push_async_callback(asyncio.to_thread, pool.shutdown)
        for obj, attr, hook in (
            (RetryClaim, "from_task", staticmethod(trace_claim)),
            (db, "get_task", observe_task), (db, "get_callback_result_id", resolve),
            (db, "complete_claimed_task", complete_claim), (db, "_retry_claim_matches", validate),
            (run_step, "_post_cancelled_return", on_loss), (org.thread_queue, "put_once", put_once),
            (orch, "_run_agent", launch), (org.event_bus, "publish", event),
            (run_step, "_consume_completion_report", consume_result), (run_step, "_complete", finish),
            (run_step, "_is_already_terminal", active_read), (run_step, "_capture_root_worktree_transition", at_capture),
            (sequential_cancel, "guard_ordinary_ancestor", begin_walk), (db, "get_children", last_walk),
            (run_step, "_log_verdict_if_delegated", after_commit), (orch, "_update_task_history", record_history),
            (sequential_mixed_cancel, "has_sequential_descendant", before_cancel),
            (db, "try_delegate", delegate_child), (authority, "_classify_generation_enqueue", classified),
            (run_step, "_append_followup_system_and_reinvoke", publish_notice),
            (run_step, "_maybe_post_thread_followup", notify), (run_step, "_enqueue_parent_if_waiting", parent_wake),
            (run_step, "_root_worktree_batch_impl", cleanup),
            (run_step, "_kill_jobs_for_terminating_task", lambda owner, task_id: effect("jobs", task_id)),
            (run_step, "_reclaim_terminal_task_worktree", lambda owner, task_id: effect("leaf", task_id)),
        ):
            stack.enter_context(patch.object(obj, attr, hook))
        if continued:
            previous = await escalate_and_continue()
        prefix_rows = audits()
        prefix_messages = db.list_thread_messages(THREAD)
        for obj, attr, hook in (
            (queue, "enqueue_if_absent", reserve_parent), (queue._queue, "put_nowait", actual_put),
            (queue, "put_nowait", raw), (queue, "_publish_on_loop", delivery),
        ):
            stack.enter_context(patch.object(obj, attr, hook))
        if outer:
            call = (run_step.run_step_impl, orch, tid)
        else:
            org.sessions.set_active(tid, agent, "original", org_slug=org.slug)
            task = db.get_task(tid)
            report = await submit("original")
            call = (run_step._finish_step_return, orch, task, agent,
                    ExecutorResult(success=True, session_id="original", duration_seconds=1), report)
        if case == "GuardB" and not outer:
            response = await cancel()
        waiter = None
        worker = asyncio.create_task(asyncio.to_thread(*call))
        try:
            if case == "D02-put" or (case == "GuardB" and not outer):
                await asyncio.wait_for(asyncio.shield(worker), 5)
            else:
                waiter = asyncio.create_task(asyncio.to_thread(ready.wait, 5))
                await asyncio.wait((worker, waiter), return_when=asyncio.FIRST_COMPLETED)
                if worker.done():
                    await worker
                assert ready.is_set(), (case, [(r["agent"], r["action"]) for r in audits()])
            if case in ("D02-put", "D02-drain"):
                observe_delegate()
            if mode in ("foreign", "replaced"):
                db.update_task(tid, current_session_id="replacement")
            if mode in ("replaced", "rollback"):
                active, before = tasks(), audits()
                assert active[tid]["status"] == "in_progress"
            elif case != "GuardB" or outer:
                response = await cancel()
        finally:
            release.set()
            ready.set()
            resume_tail.set()
            if waiter is not None:
                await waiter
            if mode == "rollback":
                with pytest.raises(AbortCapture):
                    await asyncio.wait_for(asyncio.shield(worker), 5)
            else:
                await asyncio.wait_for(asyncio.shield(worker), 5)
        print("return", case, mode, "complete", completions, "delegate", [type(o).__name__ for o in outcomes],
              "row", [(r["status"], bool(r["cancelled_at"]), r["note"]) for r in tasks().values()],
              "effects", [e[:2] for e in effects])
        if mode in ("replaced", "rollback"):
            check_claim()
            assert consumed == [results[0][0]["id"]] and not db.in_transaction
            assert completions == ([] if mode == "rollback" else [False])
            assert not effects and not handoffs and not posts and not controls
            assert tasks() == active and audits() == before
            assert not history.exists() and not queued(org) and not org.thread_queue.size
            assert not db.list_thread_messages(THREAD)
            print(case, mode, "preserved claim and receipts, no tail or cleanup")
            return
        final = tasks()
        rows = audits()
        if contest:
            print("selection", case, tid, "outer", outer, route_probes, response.status_code,
                  [(i, r["status"], r["block_kind"]) for i, r in final.items()],
                  [(r["task_id"], r["action"]) for r in rows if r["task_id"] in final], attempts)
            assert route_probes == [(False, False)], "Cancel must exclude the native return at final selection"
        check_claim()
        assert response.status_code == (409 if won else 200), response.text
        if not won:
            assert response.json() == dict(ok=True, task_id=tid, cancelled=[tid, *children],
                killed=[dict(task_id=tid, agent=agent)] if outer and case != "D02-put" else [])
        else:
            assert response.json()["detail"]["code"] == "task_already_terminal"
        assert completions == ([won] if case.startswith("F") else []), (
            completions, final[tid]["status"], final[tid]["cancelled_at"], final[tid]["note"], final[tid]["final_output_dir"])
        assert len(outcomes) == int(delegate)
        if delegate:
            assert isinstance(outcomes[0], LostClaim if case == "D01" else Committed)
        assert attempts == ([parent] if leaf else [] if case == "D02-before" else children), (attempts, [(r["id"], r["status"]) for r in final.values()])
        assert reserved == ([(org.slug, parent)] if leaf else [])
        raw_items = [(org.slug, item, None) for item in attempts]
        assert queued(org) == raw_items
        insertion_status = "in_progress" if leaf else "cancelled" if case == "D02-drain" else "pending"
        assert inserted == [(item, insertion_status) for item in raw_items]
        assert starts == ([tid] * step if outer else [])
        if continued:
            print("episodes", [(r["id"], r["action"]) for r in rows if r["task_id"] == tid],
                  "notices", publications, "jobs", len(thread_puts))
            assert publications == ["task_escalated", "task_failed"]
        expects_post = not leaf and mode != "foreign"
        assert posts == ([case.startswith("D02")] if expects_post else []), (posts, len(db.list_thread_messages(THREAD)), org.thread_queue.size)
        if not won:
            assert len(route_probes) == 1
        if expects_post:
            [message] = db.list_thread_messages(THREAD)[len(prefix_messages):]
            pending.append(await delivery_receipt(message, json.loads(rows[-1]["payload"])))
            assert publications == (["task_escalated"] if continued else []) + [
                "task_completed" if won else "task_failed"]
        assert len(thread_puts) == len(publications) == len(pending)
        assert len(thread_puts) == (step if expects_post else 0)
        if continued:
            assert pending[0]["triggering_seq"] < pending[1]["triggering_seq"]
            assert pending[0]["invocation_token"] != pending[1]["invocation_token"]
            await asyncio.to_thread(late, orch, claims[-1])
            assert posts == [False] and len(publications) == len(thread_puts) == 2
        retry = await cancel()
        assert retry.status_code == 409 and retry.json()["detail"]["code"] == "task_already_terminal"
        assert tasks() == final and rows == audits() and not queued(org)

    result, original = results[-1]
    assert consumed == ([] if case == "GuardB" else [r["id"] for r, _ in results])
    assert read(path, "SELECT * FROM task_results ORDER BY id") == [r for r, _ in results]
    assert not any("enqueue_failed" in row["action"] for row in rows)
    assert not read(path, "SELECT * FROM task_completion_recoveries")
    assert not read(path, "SELECT * FROM authority_policy_v2_session_bindings")
    assert set(final) == {tid, *children} | ({parent} if leaf else set())
    assert db.get_task(parent) == before_parent
    if not children:
        assert read(path, "SELECT * FROM task_attribute_admissions") == admissions
    assert [tuple(r.values()) for r in read(path, "SELECT * FROM workflow_task_ownership ORDER BY task_id")] == [
        (item, org.slug, 1, "legacy", None) for item in sorted(final)]
    assert events == [(tid, dict(type="completion_reported", agent=agent, session_id=r["session_id"],
                                 status=wire)) for r, _ in results] + ([] if won else [
        (item, dict(type="task_failed", outcome="cancelled", task_id=item)) for item in [tid, *children]])
    expected_status = "completed" if won else "cancelled"
    for item in [tid, *children]:
        row = final[item]
        assert row["status"] == expected_status and row["block_kind"] is None
        assert row["note"] == ("finished" if won else "cancelled by founder: stop")
        assert row["final_output_dir"] == (directory if won else None)
        assert row["completed_at"] and row["completed_at"] == final[tid]["completed_at"]
        assert row["updated_at"] >= row["completed_at"]
        assert row["cancelled_at"] == (None if won else row["completed_at"])
        prior = original if item == tid else snapshot[item]
        if mode == "foreign":
            prior = dict(prior, current_session_id="replacement")
        assert row["updated_at"] > prior["updated_at"]
        changed = {"status", "updated_at", "completed_at", "note", "cancelled_at", "block_kind", "final_output_dir"}
        assert {k: v for k, v in row.items() if k not in changed} == {k: v for k, v in prior.items() if k not in changed}
    for kind, item, row, seen in effects:
        if kind in ("delegate", "put") and item in children:
            assert row["status"] == "pending"
        else:
            assert row == final[item], kind
        assert seen == rows[:len(seen)]
        if not won and item != parent and kind not in ("delegate", "put"):
            assert any(r["task_id"] == item and r["action"] == "task_cancelled" for r in seen)
    assert controls == ([tid] if outer and not won and case != "D02-put" else [])
    def ids(kind: str) -> list[str]:
        return [item for name, item, *_ in effects if name == kind]
    assert ids("jobs") == [tid, *children]
    assert ids("history") == ids("verdict") == ([tid] if won else [])
    assert ids("leaf") == ids("wake") == ([tid] if leaf else [])
    assert ids("root_check") == ([tid] if won and not leaf else [])
    assert handoffs == ([] if leaf else [("_complete" if won else "cancel_task", "in_progress", expected_status)])
    assert history.exists() == won
    if won:
        assert "Outcome: finished" in history.read_text() and directory in history.read_text()
    assert rows[:len(prefix_rows)] == prefix_rows
    assert db.list_thread_messages(THREAD)[:len(prefix_messages)] == prefix_messages
    started_rows = [json.loads(r["payload"]) for r in rows if r["action"] == "task_native_launch_boundary"]
    assert [(r["session_id"], r["invocation_id"], r["attempt_id"], r["logical_owner"])
            for r in started_rows] == launches
    assert all(r["kind"] == "started" and r["count"] == 0 and r["logical_owner"] for r in started_rows)
    assert len({r["logical_owner"] for r in started_rows}) == len(launches)
    relevant = [(r["task_id"], r["agent"], r["action"], json.loads(r["payload"])) for r in rows[len(prefix_rows):]
                if r["task_id"] in (tid, *children)]
    expected = []
    if outer:
        expected.append((tid, agent, "task_native_launch_boundary"))
        started = relevant[0][3]
        assert (started["kind"], started["count"], started["session_id"]) == ("started", 0, result["session_id"])
        assert started["attempt_id"] and started["invocation_id"] and started["logical_owner"]
    if case != "GuardB":
        expected.append((tid, agent, "completion_report"))
        if not leaf:
            expected.append((tid, "orchestrator", "orchestration_step"))
    if not won:
        expected.extend((item, "founder", "task_cancelled") for item in [tid, *children])
    elif leaf:
        expected.append((tid, "manager", "review_verdict"))
    if expects_post:
        expected.append((tid, dispatcher, "thread_task_followup_enqueued"))
    assert [r[:3] for r in relevant] == expected, [r[:3] for r in relevant]
    for item, actor, action, payload in relevant:
        if action == "completion_report":
            assert payload["output_summary"] == body["output_summary"] and payload["agent"] == agent
            assert payload["task_id"] == tid and payload["status"] == wire and payload["confidence"] == 90
            assert payload["output_dir"] == body.get("output_dir") and payload["verdict"] == body.get("verdict")
        elif action == "orchestration_step":
            assert payload == dict(step_number=step, decision=dict(body["decision"], then=[], children=[])), payload
        elif action == "task_cancelled":
            assert payload == dict(rationale="stop", cascade=True)
        elif action == "review_verdict":
            assert payload == dict(verdict="PASS", feedback="finished", reviewed_agent="worker")
    if not expects_post:
        assert not thread_puts
        assert not read(path, "SELECT * FROM thread_messages")
        assert not read(path, "SELECT * FROM thread_invocations")
    else:
        assert db.list_thread_messages(THREAD) == [*prefix_messages, message]
        assert message.system_payload == dict(kind_tag="task_completed" if won else "task_failed",
            task_id=tid, original_task_id=tid, root_task_id=tid, status=expected_status,
            final_output_summary=final[tid]["note"], final_output_dir=directory if won else None,
            cancelled=not won, revisit_chain_length=1, revisit_task_id=None)
        assert read(path, "SELECT * FROM thread_invocations WHERE purpose='task_followup' ORDER BY triggering_seq") == pending
    assert not org.thread_queue.size
    def retained() -> dict:
        return {table: read(path, f"SELECT * FROM {table} ORDER BY 1") for table in (
            "workflow_task_ownership", "task_attribute_admissions", "task_attribute_initial_values",
            "task_results", "thread_messages", "thread_invocations", "thread_invocation_dispatches",
        )}

    prior_rows = retained()
    prior_history = history.read_bytes() if won else None
    fresh = reopen(org, client)
    state = client._transport.app.state.daemon
    state.queue = TaskQueue()
    state.queue.bind_loop(loop)
    fresh.orchestrator.attach_queue(state.queue)
    assert not queued(fresh) and tasks() == final and audits() == rows
    assert retained() == prior_rows
    assert fresh.sessions.get_active(tid, agent) is None
    recovered = await asyncio.to_thread(_sweep_on_startup, fresh.db, state.queue, fresh.slug, fresh.orchestrator)
    assert recovered == []
    assert queued(fresh) == ([(org.slug, parent, None)] if leaf else [])
    assert tasks() == final and audits() == rows and not fresh.thread_queue.size
    # Branch 6d retires every pending followup, preserving the declined origin.
    after_sweep = retained()
    for inv, retired in zip(prior_rows["thread_invocations"], after_sweep["thread_invocations"], strict=True):
        if inv in pending:
            assert retired["consumed_at"]
            inv.update(status="failed", decline_reason="daemon_restart", consumed_at=retired["consumed_at"])
    assert after_sweep == prior_rows
    assert (history.read_bytes() if history.exists() else None) == prior_history
    # Prove claim behavior on a separate database, without consuming the observed parent.
    from runtime.infrastructure.database import Database
    copy = path.parent / "claim.db"
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(copy)) as replica:
        source.backup(replica)
    with closing(Database(copy)) as clone:
        from runtime.infrastructure.workflow_task_ownership import install_task_ownership
        from runtime.infrastructure.task_pause_controls import TaskPauseStore
        install_task_ownership(clone, org_slug=fresh.slug)
        clone._task_pause_store = TaskPauseStore(clone, fresh.slug)
        for item in [tid, *children]:
            assert not clone.try_claim_for_step(item, TaskStatus.PENDING, None, 1)
        if leaf:
            assert clone.try_claim_for_step(parent, TaskStatus.IN_PROGRESS, BlockKind.DELEGATED, 1)
            assert not clone.try_claim_for_step(parent, TaskStatus.IN_PROGRESS, BlockKind.DELEGATED, 1)
    print(case, mode or "normal", tid, "outer", outer, "result", result["id"], "Cancel", response.status_code,
          "attempts", attempts, "insertions", inserted, "effects", [e[:2] for e in effects],
          "completion probes", probes, "route probes", route_probes, "reopened", expected_status)
