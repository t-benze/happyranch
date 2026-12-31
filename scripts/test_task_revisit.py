"""Focused founder revisit API checks in the existing no-launch synthetic venue."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from scripts.test_agent_retirement import PREFIX, fixture
from scripts.test_task_pause_resume import queued
from runtime.daemon.org_state import OrgState
from runtime.models import BlockKind, TaskRecord, TaskStatus

OrgClient = tuple[OrgState, httpx.AsyncClient]
TERMINAL = (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.SUPERSEDED)


@pytest.fixture
async def org_client(tmp_path: Path) -> AsyncIterator[OrgClient]:
    async with fixture(tmp_path / "org") as value:
        yield value


def seed(org: OrgState, task_id: str = "TASK-001", *, status: TaskStatus = TaskStatus.COMPLETED,
         predecessor: str | None = None, block: BlockKind | None = None) -> None:
    org.db.insert_task(TaskRecord(id=task_id, brief="Synthetic revisit work", team="retiring",
                                 assigned_agent="worker", status=status, block_kind=block,
                                 revisit_of_task_id=predecessor))
    if status == TaskStatus.CANCELLED:
        org.db.execute("UPDATE tasks SET cancelled_at=? WHERE id=?",
                       (datetime.now(timezone.utc).isoformat(), task_id))
        org.db._conn.commit()


async def revisit(client: httpx.AsyncClient, task_id: str = "TASK-001") -> httpx.Response:
    return await client.post(f"{PREFIX}/tasks/{task_id}/revisit", json={})


async def refused(org: OrgState, client: httpx.AsyncClient, successor: str, status: TaskStatus) -> None:
    # Observe all persisted state, including Pause and audits, rather than just
    # checking the expected tasks table. No refusal may consume or mutate it.
    before = tuple(org.db._conn.iterdump())
    response = await revisit(client)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail == {
        "code": "revisit_successor_live",
        "reason": f"Successor {successor} of predecessor TASK-001 is still {status.value}.",
        "predecessor_root_task_id": "TASK-001",
        "existing_successor_task_id": successor,
        "existing_successor_status": status.value,
    }
    assert tuple(org.db._conn.iterdump()) == before
    assert queued(org) == []


@pytest.mark.parametrize("status", [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED])
async def test_sequential_double_revisit(org_client: OrgClient, status: TaskStatus) -> None:
    org, client = org_client
    seed(org, status=status)
    first = await revisit(client)
    assert first.status_code == 200, first.text
    successor = first.json()["new_root_task_id"]
    assert queued(org) == [(org.slug, successor, None)]
    await refused(org, client, successor, TaskStatus.PENDING)
    assert org.db.get_direct_revisits("TASK-001") == [successor]
    assert org.db.get_task("TASK-001").status == status


async def test_concurrent_double_revisit(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    # Both requests reach admission with the same terminal predecessor snapshot.
    async with org.db_lock:
        calls = [asyncio.create_task(revisit(client)) for _ in range(2)]
        await asyncio.sleep(0)
        assert not any(call.done() for call in calls)
    responses = await asyncio.gather(*calls)
    assert sorted(response.status_code for response in responses) == [200, 409]
    success = next(response for response in responses if response.status_code == 200)
    successor = success.json()["new_root_task_id"]
    failure = next(response for response in responses if response.status_code == 409)
    assert failure.json()["detail"]["existing_successor_task_id"] == successor
    assert failure.json()["detail"]["code"] == "revisit_successor_live"
    assert org.db.get_direct_revisits("TASK-001") == [successor]
    assert len(org.db.execute("SELECT id FROM tasks").fetchall()) == 2
    assert len(org.db.execute("SELECT id FROM audit_log WHERE action='revisit_of'").fetchall()) == 1
    assert queued(org) == [(org.slug, successor, None)]


@pytest.mark.parametrize("status", TERMINAL)
async def test_revisit_after_successor_terminal(org_client: OrgClient, status: TaskStatus) -> None:
    org, client = org_client
    seed(org)
    first = await revisit(client)
    assert first.status_code == 200, first.text
    successor = first.json()["new_root_task_id"]
    org.db.update_task(successor, status=status)
    second = await revisit(client)
    assert second.status_code == 200, second.text
    assert second.json()["new_root_task_id"] != successor
    assert len(org.db.get_direct_revisits("TASK-001")) == 2


@pytest.mark.parametrize(("status", "block"), [
    (TaskStatus.PENDING, None),
    (TaskStatus.IN_PROGRESS, None),
    (TaskStatus.IN_PROGRESS, BlockKind.DELEGATED),
    (TaskStatus.IN_PROGRESS, BlockKind.BLOCKED_ON_JOB),
    (TaskStatus.ESCALATED, None),
])
async def test_transitive_live_successor(org_client: OrgClient, status: TaskStatus,
                                         block: BlockKind | None) -> None:
    org, client = org_client
    seed(org)
    seed(org, "TASK-002", status=TaskStatus.FAILED, predecessor="TASK-001")
    seed(org, "TASK-003", status=status, predecessor="TASK-002", block=block)
    await refused(org, client, "TASK-003", status)


async def test_escalated_successor_can_itself_be_revisited(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    seed(org, "TASK-002", status=TaskStatus.ESCALATED, predecessor="TASK-001", block=None)
    response = await revisit(client, "TASK-002")
    assert response.status_code == 200, response.text
    successor = response.json()["new_root_task_id"]
    assert org.db.get_task("TASK-002").status == TaskStatus.SUPERSEDED
    assert queued(org) == [(org.slug, successor, None)]
    await refused(org, client, successor, TaskStatus.PENDING)


async def test_flagged_child_uses_root_successors(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    seed(org, "TASK-002", status=TaskStatus.PENDING, predecessor="TASK-001")
    org.db.insert_task(TaskRecord(id="TASK-003", brief="Synthetic flagged leaf", parent_task_id="TASK-001",
                                 status=TaskStatus.FAILED))
    response = await revisit(client, "TASK-003")
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["predecessor_root_task_id"] == "TASK-001"
    assert response.json()["detail"]["existing_successor_task_id"] == "TASK-002"


def family(org: OrgState, delegated: bool = False) -> None:
    # Deliberately simultaneous historical siblings outside P's successor tree.
    seed(org, "TASK-010", status=TaskStatus.ESCALATED)
    seed(org, status=TaskStatus.IN_PROGRESS if delegated else TaskStatus.ESCALATED,
         predecessor="TASK-010", block=BlockKind.DELEGATED if delegated else None)
    for n, status, kind in [(11, "in_progress", "delegated"), (12, "pending", None),
                            (13, "in_progress", None), (14, "completed", None),
                            (15, "in_progress", "delegated"), (16, "in_progress", "delegated")]:
        seed(org, f"TASK-0{n}", status=TaskStatus(status), predecessor="TASK-010",
             block=BlockKind(kind) if kind else None)
    for tid, parent, status in [("flag", "TASK-001", "failed"), ("done", "TASK-011", "completed"),
                                ("live", "TASK-016", "pending")]:
        org.db.insert_task(TaskRecord(id=tid, brief="Flag", parent_task_id=parent, status=status))


@pytest.mark.parametrize("gap", ["created", "of", "spawned", "close", "later", "commit"])
async def test_revisit_family_interruption(org_client: OrgClient, gap: str) -> None:
    from unittest.mock import patch
    from runtime.daemon.routes import tasks
    from scripts.test_thread_supersede_dispatcher import interrupt_write, interruption_rows, restart_queue
    org, client = org_client
    delegated = gap in ("of", "later", "commit")
    family(org, delegated)
    before = interruption_rows(org.db)
    action = {"created": "task_created", "of": "revisit_of", "spawned": "revisit_spawned"}.get(
        gap, "escalation_superseded")
    condition = ("NEW.task_id='TASK-011'" if gap in {"later", "commit"} else "1")
    flagged = "flag" if delegated else "TASK-001"
    url = f"{PREFIX}/tasks/{flagged}/revisit"
    body = {"founder_note": "Fresh attempt", "model": "sonnet", "session_timeout_seconds": 500}
    with (patch.object(tasks, "_await_root_worktree_batch") as batch,
          patch.object(tasks, "enqueue_task") as enqueue,
          patch("runtime.orchestrator.run_step._maybe_post_thread_followup") as post):
        with interrupt_write(org.db, action, commit=gap == "commit", condition=condition,
                             boundary="BEFORE INSERT ON audit_log" if gap == "close" else
                                      "AFTER INSERT ON audit_log") as seen:
            await client.post(url, json=body)
        assert not batch.called and not enqueue.called and not post.called
        assert seen and all(rows == before for _, rows in seen)
        assert interruption_rows(org.db) == before and queued(org) == []
    org = restart_queue(org, client)
    assert interruption_rows(org.db) == before
    excluded = [org.db.get_task(f"TASK-0{i}") for i in range(12, 17)]
    with (patch.object(tasks, "_await_root_worktree_batch") as batch,
          patch("runtime.orchestrator.run_step._maybe_post_thread_followup") as follow):
        response = await client.post(url, json=body)
    assert response.status_code == 200, response.text
    successor = response.json()["new_root_task_id"]
    cascade = ["TASK-001", "flag"] if delegated else ["TASK-001"]
    prior = "delegated" if delegated else "escalated"
    assert response.json() == dict(new_root_task_id=successor, predecessor_root_task_id="TASK-001",
        flagged_task_id=flagged, cascade=cascade, predecessor_status="blocked-" + prior)
    assert queued(org) == [(org.slug, successor, None)] and batch.await_count == 1
    assert sorted(c.args[1] for c in follow.call_args_list) == ["TASK-001", "TASK-010", "TASK-011"]
    db = org.db
    task = db.get_task(successor)
    assert (task.status, task.brief, task.team, task.assigned_agent, task.revisit_of_task_id,
            task.parent_task_id, task.dispatched_from_thread_id, task.session_timeout_seconds) == (
        TaskStatus.PENDING, "Synthetic revisit work", "retiring", "worker", "TASK-001", None, None, 500)
    assert db.execute("SELECT count(*) FROM workflow_task_ownership WHERE task_id=?", (successor,)).fetchone()[0] == 1
    created, link = db.get_audit_logs(successor)
    assert created["action"] == "task_created" and created["agent"] == "founder"
    assert (link["agent"], link["action"], link["payload"]) == ("founder", "revisit_of",
        dict(predecessor_root="TASK-001", flagged=flagged, cascade=cascade, prior_status="blocked-" + prior,
             founder_note=body["founder_note"], actor="cli", model_override="sonnet", override_source="founder"))
    assert [db.get_task(row.id) for row in excluded] == excluded
    for tid, kind in [("TASK-001", prior), ("TASK-010", "escalated"), ("TASK-011", "delegated")]:
        old = db.get_task(tid)
        assert old.status == TaskStatus.SUPERSEDED and old.completed_at and old.block_kind is None
        assert successor in old.note
        events = db.get_audit_logs(tid)
        if tid == "TASK-001":
            spawned = events.pop(0)
            assert (spawned["agent"], spawned["action"], spawned["payload"]) == (
                "founder", "revisit_spawned", {"new_root": successor})
        citation, = events
        assert (citation["agent"], citation["action"], citation["payload"]) == (
            "founder", "escalation_superseded", dict(successor_root=successor, actor="cli",
                prior_block_kind=kind, founder_note=body["founder_note"], thread_id=None))


@pytest.mark.parametrize("winner,shape", [
    *(pytest.param(w, "completed", id=w) for w in
      ("continue", "cancel", "child", "pause", "brief", "path", "owner", "successor", "sibling",
       "missing_mark", "legacy", "drained", "conflicting_mark", "live_dependency")),
    *((w, s) for w in ("legacy", "drained")
      for s in ("failed", "cancelled", "old_cancel", "escalated", "delegated")),
])
async def test_revisit_after_admission(org_client: OrgClient, winner: str, shape: str) -> None:
    from typing import Any
    from unittest.mock import patch
    from runtime.daemon.routes import tasks
    from runtime.workflows.recovery import classify_task
    from runtime.infrastructure.workflow_task_ownership import adopt_sequential_wait_set_uncommitted
    from runtime.orchestrator import run_step
    from runtime.workflows.sequential_engine import _identity
    from scripts.test_thread_supersede_dispatcher import active_root, interruption_rows, submit
    org, client = org_client
    db = org.db

    def mark(principal: str) -> None:
        wait_id = _identity("wait-set", org.slug, "TASK-001")
        with db.thread_continuation_transaction():
            db.execute("INSERT INTO workflow_seq_source_wait_sets VALUES (?,?,?,?)",
                       (wait_id, org.slug, "TASK-001", principal))
            adopt_sequential_wait_set_uncommitted(db, "TASK-001", wait_id)

    ownership = winner in ("missing_mark", "legacy", "drained", "conflicting_mark", "live_dependency")
    if ownership:
        if shape in ("failed", "escalated"):
            # A final native callback can leave its drained dependency mark in place.
            seed(org, "TASK-010", status=TaskStatus.ESCALATED)
            active_root(org, agent="manager", revisit_of_task_id="TASK-010")
            if winner == "drained":
                mark("manager")
            body = dict(status="blocked" if shape == "failed" else "completed", output_summary="Needs attention")
            callback = await submit(client, "original", body, agent="manager")
            assert callback.status_code == 200, callback.text
            result_row, = db.get_task_results("TASK-001")
            orch = org.orchestrator
            report = orch._read_completion_from_db("TASK-001", "manager", "original")
            with patch.object(orch, "notify_escalated"), patch.object(run_step, "_fail_terminal_tail"):
                await asyncio.to_thread(run_step._consume_completion_report, orch, "TASK-001", report,
                                        result_row_id=result_row["id"])
            assert db.get_task("TASK-001").status.value == shape
        elif shape == "delegated":
            seed(org, "TASK-010", status=TaskStatus.ESCALATED)
            seed(org, status=TaskStatus.IN_PROGRESS, block=BlockKind.DELEGATED, predecessor="TASK-010")
        else:
            seed(org, status=TaskStatus.FAILED if shape == "old_cancel" else TaskStatus(shape))
            stamp = datetime.now(timezone.utc).isoformat()
            db.update_task("TASK-001", current_session_id="finished", completed_at=stamp)
            if shape == "old_cancel":
                db.update_task("TASK-001", cancelled_at=stamp)
        db.insert_task(TaskRecord(id="flag", parent_task_id="TASK-001", brief="Flag", status="failed"))
    else:
        family(org, winner in ("pause", "child"))
    if winner == "sibling":
        seed(org, "TASK-017", status=TaskStatus.ESCALATED, predecessor="TASK-010")
    original = tasks.admit_async
    entered, resume = asyncio.Event(), asyncio.Event()
    enqueue = tasks.enqueue_task
    published = []

    def observe(state: Any, slug: str, tid: str) -> None:
        assert not org.db_lock.locked() and not db.in_transaction
        published.append((tid, interruption_rows(db)))
        enqueue(state, slug, tid)

    async def gate(*args):
        await original(*args)
        entered.set()
        await asyncio.wait_for(resume.wait(), 8)

    with patch.object(tasks, "admit_async", gate):
        pending = asyncio.create_task(revisit(client, "flag"))
        await asyncio.wait_for(entered.wait(), 5)
    try:
        assert not org.db_lock.locked() and not db.in_transaction
        if winner == "cancel":
            result = await client.post(f"{PREFIX}/tasks/TASK-001/cancel", json={"rationale": "stop"})
            assert result.status_code == 200
        elif winner in ("continue", "sibling"):
            resolved = "TASK-017" if winner == "sibling" else "TASK-001"
            result = await client.post(f"{PREFIX}/tasks/{resolved}/resolve-escalation",
                                       json={"decision": "continue", "rationale": "try"})
            assert result.status_code == 200, result.text
            if winner == "sibling":
                sibling = db.get_task(resolved), db.get_audit_logs(resolved)
                assert sibling[0].status == TaskStatus.PENDING
        elif winner == "child":
            db.insert_task(TaskRecord(id="new", parent_task_id="TASK-001", brief="Live"))
        elif winner == "pause":
            db._task_pause_store.control("TASK-001", held=True, expected_generation=0,
                                         actor="founder", sessions=org.sessions)
        elif winner == "successor":
            seed(org, "TASK-030", predecessor="TASK-001")
            seed(org, "TASK-031", status=TaskStatus.PENDING, predecessor="TASK-030")
        elif ownership:
            expected = "legacy"
            if winner == "missing_mark":
                with db.thread_continuation_transaction():
                    db.execute("DELETE FROM workflow_task_ownership WHERE task_id='TASK-001'")
                expected = "reconciliation_required"
            elif winner != "legacy":
                if shape not in ("failed", "escalated"):
                    mark("manager" if winner == "conflicting_mark" else "worker")
                expected = "reconciliation_required" if winner == "conflicting_mark" else "seq_source_wait_set"
            if winner == "live_dependency":
                db.insert_task(TaskRecord(id="live", parent_task_id="TASK-001", brief="Outstanding"))
            assert classify_task(db, "TASK-001", org_slug=org.slug).kind == expected
            waits = db.fetch_all_readonly("SELECT * FROM workflow_seq_source_wait_sets")
            history = db.get_audit_logs("TASK-001")
            predecessor = db.get_task("TASK-001")
        else:
            with db.thread_continuation_transaction():
                db.execute({"brief": "UPDATE tasks SET brief='changed' WHERE id='TASK-001'",
                            "owner": "UPDATE tasks SET assigned_agent='manager' WHERE id='TASK-001'",
                            "path": "UPDATE tasks SET parent_task_id='TASK-014' WHERE id='flag'"}[winner])
        before = interruption_rows(db)
        queued(org)
    finally:
        with (patch.object(tasks, "enqueue_task", observe),
              patch.object(tasks, "_await_root_worktree_batch") as cleanup):
            resume.set()
            result = await asyncio.wait_for(pending, 8)
    if ownership:
        assert db.fetch_all_readonly("SELECT * FROM workflow_seq_source_wait_sets") == waits
        assert not db.fetch_all_readonly("SELECT * FROM workflow_seq_source_memberships")
        assert not db.fetch_all_readonly("SELECT id FROM workflow_seq_runs")
    if winner in ("legacy", "drained"):
        assert result.status_code == 200, result.text
        assert cleanup.await_count == int(shape in ("escalated", "delegated"))
        prior = {"cancelled": "failed-cancelled", "old_cancel": "failed-cancelled",
                 "escalated": "blocked-escalated", "delegated": "blocked-delegated"}.get(shape, shape)
        new = result.json()["new_root_task_id"]
        assert result.json() == dict(new_root_task_id=new, predecessor_root_task_id="TASK-001",
            flagged_task_id="flag", cascade=["TASK-001", "flag"], predecessor_status=prior)
        after = interruption_rows(db)
        assert len(after["tasks"]) == len(before["tasks"]) + 1
        assert after["task_results"] == before["task_results"]
        assert all(row in after["audit_log"] for row in before["audit_log"])
        assert all(row in after["workflow_task_ownership"] for row in before["workflow_task_ownership"])
        assert db.get_direct_revisits("TASK-001") == [new]
        successor = db.get_task(new)
        assert (successor.status, successor.parent_task_id, successor.revisit_of_task_id, successor.assigned_agent,
                successor.team, successor.brief, successor.dispatched_from_thread_id) == (
            TaskStatus.PENDING, None, "TASK-001", predecessor.assigned_agent, predecessor.team, predecessor.brief, None)
        assert classify_task(db, new, org_slug=org.slug).kind == "legacy"
        link, = db.get_audit_logs(new)
        spawned, *closures = db.get_audit_logs("TASK-001")[len(history):]
        assert (link["agent"], link["action"], link["payload"]) == ("founder", "revisit_of",
            dict(predecessor_root="TASK-001", flagged="flag", cascade=["TASK-001", "flag"],
                 prior_status=prior, founder_note=None, actor="cli"))
        assert (spawned["agent"], spawned["action"], spawned["payload"]) == (
            "founder", "revisit_spawned", {"new_root": new})
        if shape in ("escalated", "delegated"):
            for tid, kind in (("TASK-001", shape), ("TASK-010", "escalated")):
                old = db.get_task(tid)
                assert old.status == TaskStatus.SUPERSEDED and old.completed_at and old.block_kind is None
                assert new in old.note
                citation, = closures if tid == "TASK-001" else db.get_audit_logs(tid)
                assert (citation["agent"], citation["action"], citation["payload"]) == (
                    "founder", "escalation_superseded", dict(successor_root=new, actor="cli",
                        prior_block_kind=kind, founder_note=None, thread_id=None))
        else:
            assert not closures and all(row in after["tasks"] for row in before["tasks"])
        assert published == [(new, after)] and queued(org) == [(org.slug, new, None)]
        if shape not in ("escalated", "delegated"):
            await refused(org, client, new, TaskStatus.PENDING)
    elif winner == "sibling":
        assert result.status_code == 200, result.text
        assert queued(org) == [(org.slug, result.json()["new_root_task_id"], None)]
        assert (db.get_task(resolved), db.get_audit_logs(resolved)) == sibling
        assert all(db.get_task(tid).status == TaskStatus.SUPERSEDED for tid in ("TASK-001", "TASK-010", "TASK-011"))
    elif winner == "cancel":
        assert result.status_code == 200 and result.json()["predecessor_status"] == "failed-cancelled"
        new = result.json()["new_root_task_id"]
        assert db.get_audit_logs(new)[-1]["payload"]["prior_status"] == "failed-cancelled"
        assert queued(org) == [(org.slug, new, None)]
        assert all(row in interruption_rows(db)["tasks"] for row in before["tasks"])
        await refused(org, client, new, TaskStatus.PENDING)
    else:
        assert result.status_code == 409, result.text
        assert result.json()["detail"]["code"] == {
            "pause": "root_paused", "successor": "revisit_successor_live"}.get(winner, "cannot_revisit")
        assert interruption_rows(db) == before and not queued(org) and not cleanup.called
        if ownership:
            assert not published
            assert not db.get_direct_revisits("TASK-001")
            assert db.get_task("TASK-001").status == TaskStatus.COMPLETED


@pytest.mark.parametrize("busy", [False, True], ids=["reader", "busy"])
async def test_revisit_roster_after_admission(org_client: OrgClient, busy: bool) -> None:
    import threading
    from typing import Any
    from unittest.mock import patch
    from runtime.daemon.routes import tasks
    from runtime.orchestrator import canonical_roster as roster
    from scripts.test_thread_supersede_dispatcher import interruption_rows

    org, client = org_client
    seed(org)
    before = interruption_rows(org.db)
    ready, requested, release = threading.Event(), threading.Event(), threading.Event()
    real_roster, admit = roster.canonical_roster, tasks.admit_async

    def reader() -> TaskStatus:
        with real_roster(org.root):
            ready.set()
            assert requested.wait(5)
            if busy:
                assert release.wait(5)
            return org.db.get_task("TASK-001").status

    def acquire(*args: Any, **kwargs: Any) -> Any:
        if ready.is_set():
            requested.set()  # Let the roster owner request DB at the competing acquisition.
        return real_roster(*args, **kwargs)

    async def gate(*args: Any) -> None:
        await admit(*args)
        nonlocal contender
        contender = asyncio.create_task(asyncio.to_thread(reader))
        assert await asyncio.to_thread(ready.wait, 5)

    contender = None
    try:
        with patch.object(roster, "canonical_roster", acquire), patch.object(tasks, "admit_async", gate):
            response = await asyncio.wait_for(revisit(client), 8)
    finally:
        release.set()
        if contender is not None:
            assert await asyncio.wait_for(contender, 6) == TaskStatus.COMPLETED
    assert requested.is_set()
    if busy:
        assert response.status_code == 409 and "team_move_canonical_replacement_busy" in response.text
        assert interruption_rows(org.db) == before and not queued(org)
    else:
        assert response.status_code == 200, response.text
        new = response.json()["new_root_task_id"]
        assert org.db.get_direct_revisits("TASK-001") == [new]
        assert queued(org) == [(org.slug, new, None)]


@pytest.mark.parametrize("status,choice", [("completed", {}), ("failed", {"model": None}),
    ("cancelled", {"model": "opus", "session_timeout_seconds": 60}),
    ("legacy", {"model": None, "reasoning_effort": None, "session_timeout_seconds": None})])
async def test_revisit_terminal_selection(org_client: OrgClient, status: str, choice: dict) -> None:
    from scripts.test_thread_supersede_dispatcher import interruption_rows
    org, client = org_client
    db = org.db
    stamp = datetime.now(timezone.utc)
    seed(org, "TASK-010", status=TaskStatus.ESCALATED)
    db.insert_task(TaskRecord(id="TASK-001", brief="Terminal", team="retiring", assigned_agent="worker",
        status="failed" if status == "legacy" else status, completed_at=stamp, note="original",
        dispatched_from_thread_id="THR-old", revisit_of_task_id="TASK-010", session_timeout_seconds=301,
        model_override="sonnet", reasoning_effort_override="high", override_source="manager"))
    if status in ("legacy", "cancelled"):
        db.update_task("TASK-001", cancelled_at=stamp.isoformat())
    db.insert_task(TaskRecord(id="flag", parent_task_id="TASK-001", brief="Flag", status="failed"))
    before = interruption_rows(db)
    flagged = "flag" if status in ("legacy", "failed") else "TASK-001"
    response = await client.post(f"{PREFIX}/tasks/{flagged}/revisit", json=dict(choice, founder_note="Review"))
    assert response.status_code == 200, response.text
    new = response.json()["new_root_task_id"]
    prior = "failed-cancelled" if status in ("legacy", "cancelled") else status
    assert response.json()["predecessor_status"] == prior
    assert all(row in interruption_rows(db)["tasks"] for row in before["tasks"])
    task = db.get_task(new)
    assert task.revisit_of_task_id == "TASK-001" and task.parent_task_id is task.dispatched_from_thread_id is None
    assert task.session_timeout_seconds == (choice.get("session_timeout_seconds") or 301)
    assert task.model_override == choice.get("model", "sonnet")
    assert task.reasoning_effort_override == choice.get("reasoning_effort", "high")
    assert task.override_source == (None if status == "legacy" else "founder")
    assert db.get_audit_logs(new)[-1]["payload"]["prior_status"] == prior
    assert queued(org) == [(org.slug, new, None)]


async def test_revisit_alias_cut(org_client: OrgClient, tmp_path: Path) -> None:
    from contextlib import closing
    import sqlite3
    from unittest.mock import patch
    from scripts.test_thread_supersede_dispatcher import interruption_rows, restart_queue
    from runtime.daemon.__main__ import _sweep_on_startup
    from runtime.daemon.routes import tasks
    org, client = org_client
    seed(org)
    org.db.insert_task(TaskRecord(id="flag", parent_task_id="TASK-001", brief="Flag", status="completed"))
    both = asyncio.Barrier(2)
    original = tasks.admit_async
    attempts = []
    async def admit(*args):
        await original(*args)
        await asyncio.wait_for(both.wait(), 5)
    def cut(state, slug, tid):
        assert not org.db_lock.locked() and not org.db.in_transaction
        for lock in (org.db._lock, org.orchestrator._team_moves.gate, org.db._task_pause_store.gate("TASK-001")):
            assert not lock._is_owned() and lock.acquire(blocking=False)
            lock.release()
        attempts.append(tid)
        with closing(sqlite3.connect(org.db.path)) as src, closing(sqlite3.connect(tmp_path / "cut.db")) as dst:
            src.backup(dst)
        raise RuntimeError("lost response")
    with patch.object(tasks, "admit_async", admit), patch.object(tasks, "enqueue_task", cut):
        results = await asyncio.wait_for(asyncio.gather(
            revisit(client), revisit(client, "flag"), return_exceptions=True), 12)
    winner, = attempts
    conflict, = [r for r in results if isinstance(r, httpx.Response)]
    assert conflict.status_code == 409 and conflict.json()["detail"]["existing_successor_task_id"] == winner
    assert any(isinstance(r, RuntimeError) and str(r) == "lost response" for r in results)
    assert not queued(org)
    rows = interruption_rows(org.db)
    with closing(sqlite3.connect(tmp_path / "cut.db")) as copy:
        for table, expected in rows.items():
            assert copy.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() == expected
    fresh = restart_queue(org, client)
    await refused(fresh, client, winner, TaskStatus.PENDING)
    assert interruption_rows(fresh.db) == rows
    await asyncio.to_thread(_sweep_on_startup, fresh.db, fresh.orchestrator._queue, fresh.slug, fresh.orchestrator)
    assert queued(fresh) == [(org.slug, winner, None)]
    assert fresh.db.get_direct_revisits("TASK-001") == [winner]
