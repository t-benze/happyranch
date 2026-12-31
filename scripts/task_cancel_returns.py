"""Ordinary return races for the standalone founder cancellation checks."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, closing, contextmanager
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
from runtime.infrastructure.db.tasks import Committed, LostClaim
from runtime.models import BlockKind, TaskRecord, TaskStatus, ThreadRecord
from runtime.orchestrator import authority, run_step
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.orchestrator import completion_report_from_result_row
from runtime.orchestrator.task_pause import current_invocation
from runtime.platform.session_backend import CleanupStatus, Receipt
from runtime.workflows import sequential_cancel, sequential_mixed_cancel
from scripts.test_agent_retirement import PREFIX
from scripts.test_task_pause_resume import queued
from scripts.test_thread_supersede_dispatcher import reopen, THREAD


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


async def race(org: OrgState, client: httpx.AsyncClient, case: str, leaf: bool, outer: bool) -> None:
    loop = asyncio.get_running_loop()
    db, orch = org.db, org.orchestrator
    path = org.root / "happyranch.db"
    queue = orch._queue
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
    db.insert_task(TaskRecord(id=tid, assigned_agent=agent, team="retiring", brief="Return",
        parent_task_id=parent if leaf else None, dispatched_from_thread_id=None if leaf else THREAD,
        task_type="subtask" if leaf else "task", current_session_id=None if outer else "original",
        orchestration_step_count=0 if outer else 1,
        status=TaskStatus.PENDING if outer else TaskStatus.IN_PROGRESS))
    if not leaf:
        orch._audit.log_thread_dispatch(THREAD, task_id=tid, dispatcher="keeper", target_agent=agent, team="retiring")
    before_parent = db.get_task(parent)
    mode = case.partition("-")[2] if case.startswith(("D01-", "F01-")) else ""
    contest = mode == "walk"
    if mode:
        case = case.split("-")[0]
    delegate = case.startswith("D")
    won = case == "F02"
    directory = "output/L" if leaf else "output/M"
    body = dict(agent=agent, status="completed", output_summary="delegate report" if delegate else "finished")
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

    async def submit(sid: str) -> Any:
        assert org.sessions.get_active(tid, agent) == sid
        response = await client.post(target + "/completion", json=dict(body, session_id=sid, confidence=90))
        assert response.status_code == 200 and response.json() == {"ok": True}, response.text
        assert org.sessions.get_active(tid, agent) is None
        [row] = read(path, "SELECT * FROM task_results")
        assert type(row["id"]) is int and row["session_id"] == sid and row["task_id"] == tid
        assert row["confidence_score"] == 90 and row["verdict"] == body.get("verdict")
        assert row["output_dir"] == body.get("output_dir")
        assert (row["decision_json"] is None) == leaf
        assert all(row[key] == value for key, value in body.items() if key != "decision")
        if not leaf:
            assert json.loads(row["decision_json"]) == body["decision"]
        active = tasks()[tid]
        assert active["current_session_id"] == sid and active["orchestration_step_count"] == 1
        assert active["status"] == "in_progress" and active["block_kind"] is None
        results.append((row, active))
        return completion_report_from_result_row(tid, row)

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

    def consume_result(*args: Any, **kw: Any) -> Any:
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
        if won and writer == "_complete":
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

    def last_walk(item: str) -> list[str]:
        nonlocal selecting
        found = walk(item)
        if item == tid and selecting == threading.get_ident():
            selecting = None
            assert found == children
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

    async with AsyncExitStack() as stack:
        pool = ThreadPoolExecutor(max_workers=1)
        stack.push_async_callback(asyncio.to_thread, pool.shutdown)
        for obj, attr, hook in (
            (orch, "_run_agent", launch), (org.event_bus, "publish", event),
            (run_step, "_consume_completion_report", consume_result), (run_step, "_complete", finish),
            (run_step, "_is_already_terminal", active_read), (run_step, "_capture_root_worktree_transition", at_capture),
            (sequential_cancel, "guard_ordinary_ancestor", begin_walk), (db, "get_children", last_walk),
            (run_step, "_log_verdict_if_delegated", after_commit), (orch, "_update_task_history", record_history),
            (sequential_mixed_cancel, "has_sequential_descendant", before_cancel),
            (db, "try_delegate", delegate_child), (authority, "_classify_generation_enqueue", classified),
            (queue, "enqueue_if_absent", reserve_parent), (queue._queue, "put_nowait", actual_put),
            (queue, "put_nowait", raw), (queue, "_publish_on_loop", delivery),
            (run_step, "_maybe_post_thread_followup", notify), (run_step, "_enqueue_parent_if_waiting", parent_wake),
            (run_step, "_root_worktree_batch_impl", cleanup),
            (run_step, "_kill_jobs_for_terminating_task", lambda owner, task_id: effect("jobs", task_id)),
            (run_step, "_reclaim_terminal_task_worktree", lambda owner, task_id: effect("leaf", task_id)),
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
        if mode in ("replaced", "rollback"):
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
        assert starts == ([tid] if outer else [])
        expects_post = not leaf and mode != "foreign"
        assert posts == ([case.startswith("D02")] if expects_post else []), (posts, len(db.list_thread_messages(THREAD)), org.thread_queue.size)
        if not won:
            assert len(route_probes) == 1
        if won:
            assert probes == [(False, False)], probes
        retry = await cancel()
        assert retry.status_code == 409 and retry.json()["detail"]["code"] == "task_already_terminal"
        assert tasks() == final and rows == audits() and not queued(org)

    [(result, original)] = results
    assert consumed == ([] if case == "GuardB" else [result["id"]])
    assert read(path, "SELECT * FROM task_results") == [result]
    assert set(final) == {tid, *children} | ({parent} if leaf else set())
    assert db.get_task(parent) == before_parent
    if not children:
        assert not read(path, "SELECT * FROM task_attribute_admissions")
    assert [tuple(r.values()) for r in read(path, "SELECT * FROM workflow_task_ownership ORDER BY task_id")] == [
        (item, org.slug, 1, "legacy", None) for item in sorted(final)]
    assert events == [(tid, dict(type="completion_reported", agent=agent, session_id=result["session_id"],
                                 status="completed"))] + ([] if won else [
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
    relevant = [(r["task_id"], r["agent"], r["action"], json.loads(r["payload"])) for r in rows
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
        expected.append((tid, "keeper", "thread_task_followup_enqueued"))
    assert [r[:3] for r in relevant] == expected, [r[:3] for r in relevant]
    for item, actor, action, payload in relevant:
        if action == "completion_report":
            assert payload["output_summary"] == body["output_summary"] and payload["agent"] == agent
            assert payload["task_id"] == tid and payload["status"] == "completed" and payload["confidence"] == 90
            assert payload["output_dir"] == body.get("output_dir") and payload["verdict"] == body.get("verdict")
        elif action == "orchestration_step":
            assert payload == dict(step_number=1, decision=dict(body["decision"], then=[], children=[])), payload
        elif action == "task_cancelled":
            assert payload == dict(rationale="stop", cascade=True)
        elif action == "review_verdict":
            assert payload == dict(verdict="PASS", feedback="finished", reviewed_agent="worker")
    if not expects_post:
        assert not read(path, "SELECT * FROM thread_messages")
        assert not read(path, "SELECT * FROM thread_invocations")
    else:
        [message] = db.list_thread_messages(THREAD)
        assert message.speaker == "keeper" and message.kind.value == "system"
        assert message.system_payload == dict(kind_tag="task_completed" if won else "task_failed",
            task_id=tid, original_task_id=tid, root_task_id=tid, status=expected_status,
            final_output_summary=final[tid]["note"], final_output_dir=directory if won else None,
            cancelled=not won, revisit_chain_length=1, revisit_task_id=None)
        [inv] = read(path, "SELECT * FROM thread_invocations")
        assert (inv["agent_name"], inv["triggering_seq"], inv["purpose"], inv["status"]) == (
            "keeper", message.seq, "task_followup", "pending")
        job = await asyncio.wait_for(org.thread_queue.get(), 5)
        assert job.invocation_token == inv["invocation_token"] and job.org_slug == org.slug
        assert relevant[-1][-1] == dict(thread_id=THREAD, original_task_id=tid, dispatcher="keeper",
                                       invocation_token_prefix=job.invocation_token[:8])
    assert not org.thread_queue.size
    def retained() -> dict:
        return {table: read(path, f"SELECT * FROM {table} ORDER BY 1") for table in (
            "workflow_task_ownership", "task_attribute_admissions", "task_attribute_initial_values",
            "task_results", "thread_messages", "thread_invocations",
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
    # Branch 6d retires the one pre-boot pending followup. It cannot mint
    # a replacement job or change any message, task, owner, result or receipt.
    after_sweep = retained()
    if expects_post:
        [retired] = after_sweep["thread_invocations"]
        assert retired["consumed_at"]
        prior_rows["thread_invocations"] = [dict(inv, status="failed", decline_reason="daemon_restart",
                                                  consumed_at=retired["consumed_at"])]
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
