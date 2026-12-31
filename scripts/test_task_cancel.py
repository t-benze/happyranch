"""Focused no-launch founder cancel route checks; see docs/operations/local-ci.md."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import ExitStack, contextmanager
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import httpx
import pytest

from scripts.test_agent_retirement import PREFIX, fixture
from scripts.test_task_pause_resume import queued
from runtime.daemon.org_state import OrgState
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.models import BlockKind, TaskRecord, TaskStatus
from runtime.orchestrator.run_step import _enqueue_parent_if_waiting
from runtime.runtime import RuntimeDir
from runtime.workflows.recovery import WorkflowTaskOwnership, classify_task

OrgClient = tuple[OrgState, httpx.AsyncClient]


@pytest.fixture
async def org_client(tmp_path: Path) -> AsyncIterator[OrgClient]:
    initialize = RuntimeDir.init

    def final_runtime(path: Path) -> RuntimeDir:
        runtime = initialize(path)
        root = runtime.orgs_dir / "alpha"
        root.mkdir()
        db = initialize_fresh_org_database(root / "happyranch.db", expected_org_slug="alpha")
        db.close()
        return runtime

    # Reuse the ordinary no-lifespan fixture, attaching directly to final v2.
    with patch.object(RuntimeDir, "init", side_effect=final_runtime):
        async with fixture(tmp_path / "org") as value:
            org, _ = value
            from runtime.workflows.sequential_history import read_sequential_layout
            assert read_sequential_layout(org.db._conn).schema_version == 2
            assert org.db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert {tuple(row) for row in org.db.execute(
                "SELECT identity,version FROM workflow_seq_definitions")} == {
                    ("release/happyranch/coding", 2), ("release/happyranch/coding", 3)}
            assert org.db.execute("SELECT count(*) FROM workflow_seq_runs").fetchone()[0] == 0
            yield value


@pytest.mark.parametrize("case,leaf", [
    ("GuardB", False), ("D01", False), ("D02-put", False), ("D02-before", False),
    ("D01-walk", False), ("F01-walk", False), ("F01-walk", True),
    ("D02-drain", False), ("F01", False), ("F01", True), ("F02", False), ("F02", True),
])
@pytest.mark.parametrize("outer", [False, True])
async def test_ordinary_return_cancel(
    org_client: OrgClient, case: str, leaf: bool, outer: bool,
) -> None:
    from scripts.task_cancel_returns import race
    await race(*org_client, case, leaf, outer)


@pytest.mark.parametrize("case,leaf", [
    ("D01", False), ("D02-before", False),
    ("F01", False), ("F01", True), ("F02", False), ("F02", True),
    ("D01-walk", False), ("F01-walk", False), ("F01-walk", True),
])
@pytest.mark.parametrize("outer", [False, True])
async def test_ordinary_return_done(
    org_client: OrgClient, case: str, leaf: bool, outer: bool,
) -> None:
    from scripts.task_cancel_returns import race
    await race(*org_client, case, leaf, outer, wire="done")


@pytest.mark.parametrize("case", ["D01-foreign", "F01-foreign", "F01-replaced", "F01-rollback"])
async def test_ordinary_return_refusal(org_client: OrgClient, case: str) -> None:
    from scripts.task_cancel_returns import race
    await race(*org_client, case, leaf=False, outer=True)


async def test_ordinary_return_done_replaced(org_client: OrgClient) -> None:
    from scripts.task_cancel_returns import race
    await race(*org_client, "F01-replaced", leaf=False, outer=True, wire="done")


async def test_ordinary_return_after_continue(org_client: OrgClient) -> None:
    from scripts.task_cancel_returns import race
    await race(*org_client, "F01", leaf=False, outer=True, continued=True)


async def test_ordinary_return_self_block(org_client: OrgClient) -> None:
    from runtime.orchestrator import run_step
    from scripts.test_thread_supersede_dispatcher import PREDECESSOR, launch_step

    org, client = org_client
    loop = asyncio.get_running_loop()
    org.db.insert_task(TaskRecord(id=PREDECESSOR, assigned_agent="manager", team="retiring", brief="Wait"))

    def send(sid: str) -> None:
        response = asyncio.run_coroutine_threadsafe(client.post(f"{PREFIX}/tasks/{PREDECESSOR}/completion",
            json=dict(agent="manager", session_id=sid, status="blocked", confidence=0,
                      output_summary="Need input")), loop).result(5)
        assert response.status_code == 200

    with (patch.object(run_step, "_consume_completion_report", wraps=run_step._consume_completion_report) as consume,
          patch.object(run_step, "_kill_jobs_for_terminating_task"),
          patch.object(run_step, "_root_worktree_batch_impl", return_value=run_step._RootWorktreeBatchDisposition(
              "safe", "inert"))):
        sid, _ = await launch_step(org, "manager", send)
    task = org.db.get_task(PREDECESSOR)
    assert task.status == TaskStatus.FAILED and task.note == "self-blocked: Need input"
    assert task.current_session_id == sid and task.block_kind is task.cancelled_at is None
    assert consume.call_count == 1 and consume.call_args.kwargs["live_claim"] is None
    assert not queued(org) and not org.thread_queue.size


def seed(org: OrgState, *, child_status: TaskStatus = TaskStatus.PENDING,
         child_block: BlockKind | None = None) -> None:
    org.db.insert_task(TaskRecord(id="TASK-parent", brief="Synthetic waiting manager",
        assigned_agent="manager", team="retiring", status=TaskStatus.IN_PROGRESS,
        block_kind=BlockKind.DELEGATED))
    org.db.insert_task(TaskRecord(id="TASK-child", parent_task_id="TASK-parent",
        brief="Synthetic cancelled child", assigned_agent="worker", team="retiring",
        status=child_status, block_kind=child_block))


@pytest.mark.parametrize("child_status,child_block", [
    (TaskStatus.PENDING, None),
    (TaskStatus.ESCALATED, None),
    (TaskStatus.IN_PROGRESS, None),
    (TaskStatus.IN_PROGRESS, BlockKind.DELEGATED),
    (TaskStatus.IN_PROGRESS, BlockKind.BLOCKED_ON_JOB),
])
async def test_cancel_child_wakes_parent_after_commit(
    org_client: OrgClient, child_status: TaskStatus, child_block: BlockKind | None,
) -> None:
    org, client = org_client
    seed(org, child_status=child_status, child_block=child_block)
    parent = org.db.get_task("TASK-parent")
    enqueue = org.orchestrator._queue.enqueue
    publications = []

    def observe_enqueue(*args: Any, **kwargs: Any) -> None:
        assert not org.db_lock.locked()
        assert not org.db._lock._is_owned()
        assert not org.db._conn.in_transaction
        child = org.db.get_task("TASK-child")
        assert child.status == TaskStatus.CANCELLED
        assert child.cancelled_at is not None
        publications.append(args)
        enqueue(*args, **kwargs)

    with patch.object(org.orchestrator._queue, "enqueue", side_effect=observe_enqueue):
        response = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={"rationale": "stop"})
    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] == ["TASK-child"]
    assert queued(org) == [(org.slug, "TASK-parent", None)]
    assert publications == [(org.slug, "TASK-parent")]
    assert org.db.get_task("TASK-parent") == parent
    assert org.db.get_task("TASK-child").note == "cancelled by founder: stop"
    assert any(row["action"] == "task_cancelled" for row in org.db.get_audit_logs("TASK-child"))


@pytest.mark.parametrize("cascade", [True, False])
async def test_cancel_subtree_notifies_only_topmost_node(org_client: OrgClient, cascade: bool) -> None:
    org, client = org_client
    seed(org, child_status=TaskStatus.IN_PROGRESS, child_block=BlockKind.DELEGATED)
    org.db.insert_task(TaskRecord(id="TASK-grandchild", parent_task_id="TASK-child", brief="Synthetic leaf"))
    with patch("runtime.orchestrator.run_step._enqueue_parent_if_waiting",
               wraps=_enqueue_parent_if_waiting) as wake:
        response = await client.post(f"{PREFIX}/tasks/TASK-child/cancel",
                                     json={"cascade": cascade, "rationale": "synthetic stop"})
    assert response.status_code == 200, response.text
    assert set(response.json()["cancelled"]) == ({"TASK-child", "TASK-grandchild"} if cascade else {"TASK-child"})
    assert org.db.get_task("TASK-grandchild").status == (TaskStatus.CANCELLED if cascade else TaskStatus.PENDING)
    assert org.db.get_task("TASK-child").status == TaskStatus.CANCELLED
    assert org.db.get_task("TASK-child").note == "cancelled by founder: synthetic stop"
    assert any(row["action"] == "task_cancelled" for row in org.db.get_audit_logs("TASK-child"))
    assert queued(org) == [(org.slug, "TASK-parent", None)]
    wake.assert_called_once_with(org.orchestrator, "TASK-child")


@pytest.mark.parametrize("cascade", [True, False])
async def test_ordinary_cancel_walk_has_no_family_count_ceiling(org_client: OrgClient, cascade: bool) -> None:
    org, client = org_client
    seed(org)
    descendants = {f"TASK-wide-{index:03d}" for index in range(512)}
    for task_id in sorted(descendants):
        org.db.insert_task(TaskRecord(id=task_id, parent_task_id="TASK-child", brief="Synthetic wide branch"))
    parent = org.db.get_task("TASK-parent")
    expected = {"TASK-child"} | (descendants if cascade else set())
    response = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={"cascade": cascade})
    assert response.status_code == 200, response.text
    assert set(response.json()["cancelled"]) == expected
    assert org.db.get_task("TASK-parent") == parent
    for task_id in descendants | {"TASK-child"}:
        task = org.db.get_task(task_id)
        assert task.status == (TaskStatus.CANCELLED if task_id in expected else TaskStatus.PENDING)
        assert (task.cancelled_at is not None) == (task_id in expected)
        assert [row["action"] for row in org.db.get_audit_logs(task_id)] == (
            ["task_cancelled"] if task_id in expected else [])
    assert queued(org) == [(org.slug, "TASK-parent", None)]


@pytest.mark.parametrize("inside", [False, True])
async def test_ordinary_cancel_authenticates_only_walked_owners(org_client: OrgClient, inside: bool) -> None:
    org, client = org_client
    seed(org)
    org.db.insert_task(TaskRecord(id="TASK-damaged", parent_task_id="TASK-child" if inside else "TASK-parent",
                                 brief="Synthetic damaged ownership"))
    conn = org.db._conn
    conn.execute("DELETE FROM workflow_task_ownership WHERE task_id='TASK-damaged'")
    conn.commit()
    before = tuple(conn.iterdump())
    damaged = org.db.get_task("TASK-damaged")
    response = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={})
    if inside:
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == dict(code="sequential_cancellation_reconciliation_required",
                                                cause="unclassified", journal_bytes=0)
        assert tuple(conn.iterdump()) == before
        assert queued(org) == []
    else:
        assert response.status_code == 200, response.text
        assert response.json()["cancelled"] == ["TASK-child"]
        assert org.db.get_task("TASK-child").status == TaskStatus.CANCELLED
        assert org.db.get_task("TASK-parent").status == TaskStatus.IN_PROGRESS
        assert queued(org) == [], "the unselected live sibling still holds the parent"
    assert org.db.get_task("TASK-damaged") == damaged


async def test_cancel_root_never_notifies_descendant_parents(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    with patch("runtime.orchestrator.run_step._enqueue_parent_if_waiting",
               wraps=_enqueue_parent_if_waiting) as wake:
        response = await client.post(f"{PREFIX}/tasks/TASK-parent/cancel", json={})
    assert response.status_code == 200, response.text
    assert set(response.json()["cancelled"]) == {"TASK-parent", "TASK-child"}
    assert org.db.get_task("TASK-parent").status == TaskStatus.CANCELLED
    assert org.db.get_task("TASK-child").status == TaskStatus.CANCELLED
    assert queued(org) == []
    wake.assert_not_called()


async def test_live_sibling_holds_parent_until_last_cancel(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    org.db.insert_task(TaskRecord(id="TASK-sibling", parent_task_id="TASK-parent", brief="Synthetic sibling"))
    first = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={})
    assert first.status_code == 200, first.text
    assert org.db.get_task("TASK-child").status == TaskStatus.CANCELLED
    assert org.db.get_task("TASK-sibling").status == TaskStatus.PENDING
    assert queued(org) == []
    last = await client.post(f"{PREFIX}/tasks/TASK-sibling/cancel", json={})
    assert last.status_code == 200, last.text
    assert queued(org) == [(org.slug, "TASK-parent", None)]
    duplicate = await client.post(f"{PREFIX}/tasks/TASK-sibling/cancel", json={})
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"]["code"] == "task_already_terminal"
    assert queued(org) == []


async def test_cancel_losing_terminal_race_never_wakes(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    read = asyncio.Event()
    get_task = org.db.get_task

    def observe_read(task_id: str) -> TaskRecord | None:
        result = get_task(task_id)
        if task_id == "TASK-child":
            read.set()
        return result

    async with org.db_lock:
        with patch.object(org.db, "get_task", side_effect=observe_read):
            request = asyncio.create_task(client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={}))
            await asyncio.wait_for(read.wait(), timeout=5)
        org.db.update_task("TASK-child", status=TaskStatus.COMPLETED)
    response = await request
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "task_already_terminal"
    assert org.db.get_task("TASK-child").status == TaskStatus.COMPLETED
    assert queued(org) == []


@pytest.mark.parametrize("selected_member", [False, True])
async def test_mixed_delivery_selects_topmost_committed_node(
    org_client: OrgClient, selected_member: bool,
) -> None:
    org, client = org_client
    seed(org, child_status=TaskStatus.IN_PROGRESS, child_block=BlockKind.DELEGATED)
    org.db.insert_task(TaskRecord(id="TASK-grandchild", parent_task_id="TASK-child", brief="Synthetic leaf"))
    prior = {tid: org.db.get_task(tid) for tid in ("TASK-child", "TASK-grandchild")}
    seal = Mock()

    def ownership(db: Any, task_id: str, **kwargs: Any) -> WorkflowTaskOwnership:
        if selected_member and task_id == "TASK-grandchild":
            return WorkflowTaskOwnership("seq_visit")
        return classify_task(db, task_id, **kwargs)

    async def committed_delivery(*args: Any, **kwargs: Any) -> dict:
        # Isolate the owner's existing post-COMMIT delivery port. The real route,
        # topmost selection, parent helper and queue remain under observation.
        async with org.db_lock:
            with org.db._lock:
                org.db._conn.execute("BEGIN IMMEDIATE")
                try:
                    for tid in prior:
                        org.db._conn.execute("UPDATE tasks SET status='cancelled',block_kind=NULL,"
                            "cancelled_at='2026-11-14T00:00:00+00:00' WHERE id=?", (tid,))
                    org.db._conn.commit()
                except BaseException:
                    org.db._conn.rollback()
                    raise
        return dict(tasks=["TASK-grandchild", "TASK-child"],
                    prior={tid: task.status for tid, task in prior.items()},
                    block_kinds={tid: task.block_kind for tid, task in prior.items()},
                    controls=[], owners=SimpleNamespace(seal=seal))

    target = "TASK-grandchild" if selected_member else "TASK-child"
    with patch("runtime.workflows.recovery.classify_task", side_effect=ownership), \
         patch("runtime.workflows.sequential_mixed_cancel.has_sequential_descendant", return_value=True), \
         patch("runtime.workflows.sequential_mixed_cancel.cancel_mixed", side_effect=committed_delivery), \
         patch("runtime.orchestrator.run_step._enqueue_parent_if_waiting", wraps=_enqueue_parent_if_waiting) as wake:
        response = await client.post(f"{PREFIX}/tasks/{target}/cancel", json={})
    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] == ["TASK-grandchild", "TASK-child"]
    assert all(org.db.get_task(tid).status == TaskStatus.CANCELLED for tid in prior)
    assert queued(org) == [(org.slug, "TASK-parent", None)]
    wake.assert_called_once_with(org.orchestrator, "TASK-child")
    seal.assert_called_once_with(failed=False)


async def test_refused_mixed_cancel_rolls_back_without_wake(org_client: OrgClient) -> None:
    org, client = org_client
    seed(org)
    child = org.db.get_task("TASK-child")

    async def refuse(*args: Any, **kwargs: Any) -> None:
        async with org.db_lock:
            with org.db._lock:
                org.db._conn.execute("BEGIN IMMEDIATE")
                try:
                    org.db._conn.execute("UPDATE tasks SET status='cancelled' WHERE id='TASK-child'")
                    raise ValueError("synthetic owner validation refusal")
                finally:
                    org.db._conn.rollback()

    with patch("runtime.workflows.sequential_mixed_cancel.has_sequential_descendant", return_value=True), \
         patch("runtime.workflows.sequential_mixed_cancel.cancel_mixed", side_effect=refuse):
        response = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "sequential_cancellation_reconciliation_required"
    assert org.db.get_task("TASK-child") == child
    assert queued(org) == []


@pytest.mark.parametrize('boundary,kind,expected_cause,expected_bytes', [
    ('discovery', 'journal', 'root_journal_exhausted', 579),
    ('discovery', 'other_read', 'call_budget_exhausted', 123),
    ('discovery', 'unlisted', 'unclassified', 0),
    ('mixed', 'journal', 'root_journal_exhausted', 579),
    ('mixed', 'other_read', 'call_budget_exhausted', 123),
    ('mixed', 'unlisted', 'unclassified', 0),
    ('mixed', 'authority', 'authority_unavailable', 0),
    ('selected', 'journal', 'root_journal_exhausted', 579),
    ('selected', 'other_read', 'call_budget_exhausted', 123),
    ('selected', 'unlisted', 'unclassified', 0),
    ('selected', 'authority', 'authority_unavailable', 0),
    ('ancestor', 'journal', 'root_journal_exhausted', 579),
    ('ancestor', 'other_read', 'call_budget_exhausted', 123),
    ('ancestor', 'unlisted', 'unclassified', 0),
    ('definition', 'definition', 'history_invalid', 0),
])
async def test_cancel_reconciliation_logs_cause(
    org_client: OrgClient, caplog: pytest.LogCaptureFixture, boundary: str,
    kind: str, expected_cause: str, expected_bytes: int,
) -> None:
    org, client = org_client
    seed(org, child_status=TaskStatus.CANCELLED if boundary == 'selected' else TaskStatus.PENDING)
    target = 'TASK-child'
    private = 'synthetic-private-cancellation-value'
    conn = org.db._conn
    if boundary == 'definition':
        from scripts.workflow_storage_fixture import populate_sequential
        populate_sequential(org.db, org_slug=org.slug)
        target = 'visit-task'
        assert classify_task(org.db, target, org_slug=org.slug).kind == 'seq_visit'
        row = conn.execute("SELECT id,definition_bytes FROM workflow_seq_definitions WHERE id='definition'").fetchone()
        definition = json.loads(row['definition_bytes'])
        definition['unexpected_private_field'] = private
        raw = json.dumps(definition, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        triggers = conn.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' "
                                "AND tbl_name='workflow_seq_definitions'").fetchall()
        # Corrupt private input only; restore canonical guards before cancellation.
        for trigger in triggers:
            conn.execute('DROP TRIGGER "' + trigger['name'].replace('"', '""') + '"')
        conn.execute('UPDATE workflow_seq_definitions SET definition_bytes=?,definition_digest=? WHERE id=?',
                     (raw, hashlib.sha256(raw).hexdigest(), row['id']))
        for trigger in triggers:
            conn.execute(trigger['sql'])
        conn.commit()
    before = org.db.get_task(target)
    snapshot = tuple(conn.iterdump())
    error = type(private, (ValueError,), {})(private)
    if kind == 'authority':
        from runtime.workflows.authority import WorkflowAuthorityError
        error = WorkflowAuthorityError('synthetic_authority_refusal')
    elif kind in ('journal', 'other_read'):
        from runtime.workflows._read_exhaustion import ReadExhaustion
        from runtime.workflows.sequential_refusals import HistoryRefusal
        meter = SimpleNamespace(_journal_charge=kind == 'journal', _journal_bytes=123,
            _journal_start=0, consumed=456)
        error = HistoryRefusal('read_bytes_exhausted')
        error.__cause__ = ReadExhaustion(private, meter, 'bytes', 1024, 1)
        error.__cause__.__cause__ = TypeError(private)
    else:
        error.__cause__ = TypeError(private)
    targets = {
        'discovery': 'runtime.workflows.sequential_mixed_cancel.has_sequential_descendant',
        'mixed': 'runtime.workflows.sequential_mixed_cancel.cancel_mixed',
        'selected': 'runtime.workflows.sequential_cancel.cancel_selected',
        'ancestor': 'runtime.workflows.sequential_cancel.guard_ordinary_ancestor',
    }
    with ExitStack() as stack:
        if boundary == 'selected':
            stack.enter_context(patch('runtime.workflows.recovery.classify_task',
                                      return_value=WorkflowTaskOwnership('seq_visit')))
        elif boundary not in ('discovery', 'definition'):
            stack.enter_context(patch('runtime.workflows.sequential_mixed_cancel.has_sequential_descendant',
                                      return_value=boundary == 'mixed'))
        if boundary != 'definition':
            stack.enter_context(patch(targets[boundary], side_effect=error))
        stops = stack.enter_context(patch.object(org.sessions, 'iter_task_cancel_controls'))
        kills = stack.enter_context(patch('runtime.orchestrator.run_step._kill_jobs_for_terminating_task'))
        response = await client.post(f'{PREFIX}/tasks/{target}/cancel', json={})
    stops.assert_not_called()
    kills.assert_not_called()
    code = 'sequential_cancellation_reconciliation_required'
    assert response.status_code == 409 and response.json()['detail'] == {
        'code': code, 'cause': expected_cause, 'journal_bytes': expected_bytes}
    records = [record for record in caplog.records if code in record.getMessage()]
    assert len(records) == 1
    assert target in records[0].getMessage()
    assert private not in caplog.text and 'input_value=' not in caplog.text
    assert f'cause={expected_cause} journal_bytes={expected_bytes}' in records[0].getMessage()
    for category in (type(error).__name__, 'TypeError', 'SequentialContractError', 'ValidationError',
                     'HistoryRefusal', 'ReadExhaustion', 'WorkflowAuthorityError', 'synthetic_authority_refusal'):
        assert category not in caplog.text
    assert records[0].exc_info is None and records[0].stack_info is None
    assert 'Traceback' not in caplog.text
    assert org.db.get_task(target) == before
    assert tuple(conn.iterdump()) == snapshot
    assert queued(org) == []


@pytest.mark.parametrize('corruption,expected_cause,expected_bytes', [
    ('partial', 'unclassified', 0),
    ('foreign', 'unclassified', 0),
    ('layout', 'unclassified', 0),
    ('row', 'history_invalid', 0),
])
async def test_cancel_refuses_corrupt_final_storage(
    org_client: OrgClient, corruption: str, caplog: pytest.LogCaptureFixture,
    expected_cause: str, expected_bytes: int,
) -> None:
    from runtime.infrastructure.workflow_schema import _read_workflow_schema, _coding_document_exclusions

    org, client = org_client
    seed(org)
    conn = org.db._conn
    if corruption == 'partial':
        conn.execute('DROP TABLE workflow_seq_outbox')
    elif corruption == 'foreign':
        conn.execute('CREATE TABLE workflow_seq_foreign (value TEXT)')
    elif corruption == 'layout':
        conn.execute('ALTER TABLE workflow_seq_runs ADD COLUMN foreign_value TEXT')
    else:
        conn.execute('DELETE FROM workflow_seq_schema_versions')
    conn.commit()
    before = tuple(conn.iterdump())
    task = org.db.get_task('TASK-child')
    with org.db.coherent_read_view() as reader:
        if corruption == 'row':
            assert 'workflow_draft_dispatch_intents' in _coding_document_exclusions(reader)
        else:
            structural = 'layout' if corruption == 'layout' else 'object_set'
            with pytest.raises(ValueError, match='^workflow_schema_' + structural + '_mismatch$'):
                _coding_document_exclusions(reader)
    cause = 'workflow_seq_schema_marker_invalid' if corruption == 'row' else 'workflow_seq_complete_layout_mismatch'
    with pytest.raises(ValueError, match='^' + cause + '$'):
        _read_workflow_schema(conn, expected_org_slug=org.slug)
    assert tuple(conn.iterdump()) == before
    response = await client.post(f'{PREFIX}/tasks/TASK-child/cancel', json={})
    assert response.status_code == 409, response.text
    assert response.json()['detail'] == {'code': 'sequential_cancellation_reconciliation_required',
        'cause': expected_cause, 'journal_bytes': expected_bytes}
    records = [record for record in caplog.records if 'sequential_cancellation_reconciliation_required' in record.getMessage()]
    assert len(records) == 1 and records[0].exc_info is None and records[0].stack_info is None
    assert f'cause={expected_cause} journal_bytes={expected_bytes}' in records[0].getMessage()
    assert 'ValueError' not in caplog.text and 'HistoryRefusal' not in caplog.text
    assert 'authority_code=' not in caplog.text and cause not in caplog.text
    assert 'input_value=' not in caplog.text
    assert 'TASK-child' in records[0].getMessage() and 'Traceback' not in caplog.text
    assert org.db.get_task('TASK-child') == task
    assert tuple(conn.iterdump()) == before
    assert queued(org) == []


async def test_cancel_diagnostic_cli_and_openapi(org_client: OrgClient) -> None:
    """Independent transport contracts: CLI shows fields and OpenAPI declares them."""
    import argparse
    import io
    from contextlib import redirect_stdout
    from cli.commands.tasks import cmd_cancel

    _, client = org_client
    detail = dict(code='sequential_cancellation_reconciliation_required',
                  cause='root_journal_exhausted', journal_bytes=579)
    response = httpx.Response(409, json={'detail': detail})
    output = io.StringIO()
    with patch('cli.commands.tasks.OpcClient.from_env') as connect, patch(
            'cli.commands.tasks.resolve_org_slug', return_value='alpha'), patch(
            'cli.commands.tasks._shared._fetch_available_orgs', return_value=['alpha']):
        connect.return_value.post.return_value = response
        with redirect_stdout(output), pytest.raises(SystemExit) as exit_status:
            cmd_cancel(argparse.Namespace(org='alpha', task_id='TASK-child',
                rationale='Synthetic diagnostic refusal', no_cascade=False, as_agent=None))
        assert exit_status.value.code == 1
        connect.return_value.post.assert_called_once()
    assert 'root_journal_exhausted' in output.getvalue() and '579' in output.getvalue()
    schema = (await client.get('/openapi.json')).json()
    conflict = schema['paths']['/api/v1/orgs/{slug}/tasks/{task_id}/cancel']['post']['responses']['409']
    assert conflict['content']['application/json']['schema']['$ref'] == '#/components/schemas/CancelConflictResponse'
    models = schema['components']['schemas']
    assert set(models['RefusalCause']['enum']) == {
        'root_journal_exhausted', 'call_budget_exhausted', 'call_deadline_exceeded',
        'native_obligation_unsettled', 'history_allowance_exhausted', 'history_invalid', 'authority_unavailable'}
    assert 'cause' in models['CancelConflictDetail']['properties']
    assert models['CancelConflictDetail']['properties']['journal_bytes']['anyOf'][0] == {
        'minimum': 0, 'type': 'integer'}


@pytest.mark.parametrize('kind,expected', [('history', 'history_invalid'), ('unlisted', 'unclassified'),
    ('authority', 'authority_unavailable')])
async def test_control_refusal_diagnostics(
    org_client: OrgClient, caplog: pytest.LogCaptureFixture, kind: str, expected: str,
) -> None:
    from scripts.test_thread_startup_release import NativeTerminalSettlementTests
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows.sequential_refusals import HistoryRefusal

    org, client = org_client
    org.db.insert_task(TaskRecord(id='TASK-terminal', assigned_agent='manager', team='retiring', brief='Synthetic source'))
    source = TaskInvocation(org.orchestrator, org.db.get_task('TASK-terminal'), 'manager', 'control-session')
    source.prepare()
    assert source.commit()
    ids, = NativeTerminalSettlementTests().start_source(org, source)
    org.sessions.set_active(source.task.id, source.agent, source.session_id)
    run = org.db.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (ids.run_id,)).fetchone()
    command = dict(format='workflow-sequential-control@2', run_id=ids.run_id,
        operation_key='diagnostic-control', expected_cas=run['cas'], expected_held_event_id=None,
        action='cancel', reason='Synthetic refusal')
    private = 'workflow_synthetic_private_control_token'
    error = HistoryRefusal('digest_invalid') if kind == 'history' else ValueError(private)
    if kind == 'authority':
        from runtime.workflows.authority import WorkflowAuthorityError
        error = WorkflowAuthorityError('sequential_authority_denied')
    error.__cause__ = RuntimeError(private)
    before = tuple(org.db._conn.iterdump())
    with patch('runtime.workflows.sequential_control.prepare_control', side_effect=error) as seam:
        response = await client.post(f'{PREFIX}/tasks/TASK-terminal/completion', json=dict(
            agent='manager', session_id='control-session', status='completed', output_summary='Synthetic', confidence=80,
            decision=dict(action='workflow_control', workflow=command)))
    assert seam.call_count == 1, response.text
    assert response.status_code == 409, response.text
    code = {'authority': 'workflow_seq_workflow_authority_unavailable',
        'history': 'workflow_seq_digest_invalid', 'unlisted': 'workflow_callback_unavailable'}[kind]
    # Existing typed code remains as emitted by this route.
    assert response.json()['detail'] == {'code': code, 'cause': expected, 'journal_bytes': 0}
    records = [r for r in caplog.records if r.getMessage().startswith('control_refused')]
    assert len(records) == 1 and records[0].getMessage() == f'control_refused cause={expected} journal_bytes=0'
    assert private not in response.text + caplog.text and 'Traceback' not in caplog.text
    assert records[0].exc_info is None
    assert tuple(org.db._conn.iterdump()) == before and queued(org) == []
    # A projection reads process memory; a fresh process/DB object has no cache.
    from runtime.workflows.sequential_refusals import latest
    assert latest(org.db, dict(run)) == {'cause': expected, 'journal_bytes': 0}


@pytest.mark.parametrize('surface', ['terminal_source_fence', 'cancellation_tail'])
@pytest.mark.parametrize('kind,expected', [('history', 'history_invalid'), ('unlisted', 'unclassified')])
async def test_cancellation_seam_diagnostics(
    org_client: OrgClient, caplog: pytest.LogCaptureFixture, surface: str, kind: str, expected: str,
) -> None:
    from scripts.test_thread_startup_release import NativeTerminalSettlementTests
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows.sequential_refusals import HistoryRefusal, diagnostic
    from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
    from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations

    org, client = org_client
    org.db.insert_task(TaskRecord(id='TASK-terminal', assigned_agent='manager', team='retiring', brief='Synthetic source'))
    source = TaskInvocation(org.orchestrator, org.db.get_task('TASK-terminal'), 'manager', 'seam-session')
    source.prepare()
    assert source.commit()
    ids, = NativeTerminalSettlementTests().start_source(org, source)
    private = 'synthetic-private-cancellation-seam-token'
    error = HistoryRefusal('digest_invalid') if kind == 'history' else ValueError(private)
    error.__cause__ = RuntimeError(private)
    if surface == 'terminal_source_fence':
        org.db.update_task(source.task.id, status=TaskStatus.FAILED)
        path = 'runtime.workflows.sequential_mixed_cancel._cancel_captured'
        invoke = fence_terminal_source
    else:
        path = 'runtime.workflows.sequential_cancellation_tail._engine_rows'
        invoke = drain_source_cancellations
    before = tuple(org.db._conn.iterdump())
    with patch(path, side_effect=error) as seam, patch.object(org.sessions, 'iter_task_cancel_controls') as stops:
        with pytest.raises(type(error)) as caught:
            invoke(org, source.task.id)
    assert caught.value is error, 'diagnostics must not swallow or replace a propagating refusal'
    seam.assert_called_once()
    stops.assert_not_called()
    assert tuple(org.db._conn.iterdump()) == before and queued(org) == []
    records = [r for r in caplog.records if r.getMessage().startswith(surface + '_refused')]
    assert len(records) == 1 and records[0].getMessage() == f'{surface}_refused cause={expected} journal_bytes=0'
    assert private not in caplog.text and 'Traceback' not in caplog.text and records[0].exc_info is None
    row = dict(org.db.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (ids.run_id,)).fetchone())
    from runtime.workflows.sequential_refusals import latest
    assert latest(org.db, row) == {'cause': expected, 'journal_bytes': 0}
    assert (diagnostic(error) is None) == (kind == 'unlisted')
    response = await client.get(f'{PREFIX}/workflows/sequential/views/v2/runs/{ids.run_id}')
    assert response.status_code == 200, response.text
    assert response.json()['latest_refusal'] == {'cause': expected, 'journal_bytes': 0}
    # Successful original per-run writer supersedes the observed version.
    import time
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    from runtime.workflows.sequential_definition import compile_generic_definition
    pin = org.db.execute('SELECT definition_bytes,source_digest FROM workflow_seq_definitions '
        'WHERE id=?', (row['definition_id'],)).fetchone()
    compiled = compile_generic_definition(pin[0], source_digest=pin[1])
    capture = org.workflow_authority.capture_admission()
    with org.workflow_authority.admission_writer(capture) as writer:
        native_cancel_fence_uncommitted(writer, org.db, org_slug=org.slug, run_id=ids.run_id,
            compiled=compiled, authority=org.workflow_authority, capture=capture,
            origin='founder_cancel', deadline=time.monotonic() + 5, native_pending=False)
    response = await client.get(f'{PREFIX}/workflows/sequential/views/v2/runs/{ids.run_id}')
    assert response.status_code == 200, response.text
    assert response.json()['latest_refusal'] is None


@contextmanager
def deny_late_update(db: Any):
    """Deny SQLite's later UPDATE after the ownership walk, under its writer lock."""
    fired, seen = [], []
    from scripts.test_thread_supersede_dispatcher import interruption_rows
    original = db.update_task_uncommitted

    def authorize(action, table, *_):
        if action == sqlite3.SQLITE_UPDATE and table == "tasks":
            fired.append(table)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def update(tid, **fields):
        if tid != "leaf":
            return original(tid, **fields)
        assert db._lock._is_owned() and db.in_transaction
        seen.append((tid, interruption_rows(db)))
        db._conn.set_authorizer(authorize)
        try:
            return original(tid, **fields)
        finally:
            try:
                db._conn.set_authorizer(None)
            except BaseException:
                db.close()
                raise

    with patch.object(db, "update_task_uncommitted", update), pytest.raises(sqlite3.DatabaseError, match="authorized"):
        yield seen
    assert fired == ["tasks"] and not db.in_transaction


@pytest.mark.parametrize("gap", ["first", "between", "update", "last", "root", "commit"])
async def test_cancel_batch_interruption(org_client: OrgClient, gap: str) -> None:
    from scripts.test_thread_supersede_dispatcher import interrupt_write, interruption_rows, restart_queue
    from runtime.daemon.routes import tasks
    from runtime.orchestrator import run_step
    org, client = org_client
    seed(org, child_status=TaskStatus.IN_PROGRESS, child_block=BlockKind.DELEGATED)
    db = org.db
    db.insert_task(TaskRecord(id="leaf", brief="Live", assigned_agent="worker",
                              status=TaskStatus.IN_PROGRESS, parent_task_id="TASK-child"))
    db.insert_task(TaskRecord(id="wait", brief="Wait", assigned_agent="worker",
                              status=TaskStatus.IN_PROGRESS, parent_task_id="leaf",
                              block_kind=BlockKind.BLOCKED_ON_JOB))
    db.update_task("wait", blocked_on_job_ids='["JOB-9"]')
    db.insert_task(TaskRecord(id="pending", brief="Queued", parent_task_id="TASK-child"))
    db.insert_task(TaskRecord(id="terminal", brief="Done", parent_task_id="TASK-child",
                              status=TaskStatus.COMPLETED))
    for tid, parent in [("cut", "TASK-child"), ("behind", "cut"), ("unrelated", None)]:
        db.insert_task(TaskRecord(id=tid, brief="Excluded", parent_task_id=parent))
    def stop(tid: str) -> str:
        return f"{PREFIX}/tasks/{tid}/cancel"
    assert (await client.post(stop("cut"), json={"cascade": False})).status_code == 200
    target = "TASK-parent" if gap == "root" else "TASK-child"
    selected = {target, "TASK-child", "leaf", "wait", "pending"}
    excluded = [db.get_task(t) for t in ("cut", "behind", "unrelated", "terminal")]
    stopped = Mock()
    org.sessions.set_active("leaf", "worker", "sid", org_slug=org.slug)
    org.sessions.set_cancel_control("leaf", "worker", "sid", stopped)
    before = interruption_rows(db)
    data = {"actor": "  keeper  ", "rationale": "  stop now  "}
    action, boundary = "task_cancelled", "BEFORE INSERT ON audit_log"
    condition = "NEW.task_id='wait'"
    if gap == "first":
        condition = "NEW.task_id='TASK-child'"
    if gap == "between":
        boundary, condition = "AFTER INSERT ON audit_log", "NEW.task_id='TASK-child'"
    with (patch.object(tasks, "_await_root_worktree_batch") as batch,
          patch.object(run_step, "_await_terminal_task_worktree") as cleanup,
          patch.object(run_step, "_kill_jobs_for_terminating_task") as kill,
          patch.object(org.event_bus, "publish") as publish,
          patch.object(run_step, "_maybe_post_thread_followup") as post):
        fault = deny_late_update(db) if gap == "update" else interrupt_write(
            db, action, commit=gap == "commit", condition=condition, boundary=boundary)
        with fault as seen:
            await client.post(stop(target), json=data)
        assert not any(m.called for m in (batch, cleanup, kill, publish, post))
        stopped.assert_not_called()
        assert org.sessions.get_active("leaf", "worker") == "sid"
        assert seen and all(rows == before for _, rows in seen)
        assert interruption_rows(db) == before and not queued(org)

    org = restart_queue(org, client)
    db = org.db
    assert interruption_rows(db) == before
    controls = []
    def signal() -> None:
        controls.append((org.db_lock.locked(), db.in_transaction, interruption_rows(db)))
    org.sessions.set_active("leaf", "worker", "sid", org_slug=org.slug)
    org.sessions.set_cancel_control("leaf", "worker", "sid", signal)
    with (patch.object(tasks, "_await_root_worktree_batch") as batch,
          patch.object(run_step, "_await_terminal_task_worktree") as cleanup,
          patch.object(run_step, "_kill_jobs_for_terminating_task") as kill,
          patch.object(org.event_bus, "publish") as publish):
        response = await client.post(stop(target), json=data)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["task_id"] == target and sorted(body["cancelled"]) == sorted(selected)
        assert body["killed"] == [{"task_id": "leaf", "agent": "worker"}]
        assert org.sessions.get_active("leaf", "worker") is None
        assert controls == [(False, False, interruption_rows(db))]
        assert queued(org) == ([] if gap == "root" else [(org.slug, "TASK-parent", None)])
        assert batch.await_count == int(gap == "root")
        assert sorted(c.args[1] for c in cleanup.await_args_list) == ([] if gap == "root" else sorted(selected))
        assert sorted(c.args[1] for c in kill.call_args_list) == sorted(selected)
        assert sorted(c.args[0] for c in publish.await_args_list) == sorted(selected)
        for call in publish.await_args_list:
            assert call.args[1] == dict(type="task_failed", outcome="cancelled", task_id=call.args[0])
        stamp = db.get_task(target).cancelled_at
        assert stamp is not None
        for tid in selected:
            row = db.get_task(tid)
            assert row.status == TaskStatus.CANCELLED and row.block_kind is None
            assert row.completed_at == row.cancelled_at == stamp and row.updated_at >= stamp
            assert row.note == "cancelled by keeper: stop now"
            receipt, = db.get_audit_logs(tid)
            assert (receipt["agent"], receipt["action"], receipt["payload"]) == (
                "keeper", "task_cancelled", {"rationale": "stop now", "cascade": True})
        assert db.get_task("wait").blocked_on_job_ids == '["JOB-9"]'
        assert [db.get_task(row.id) for row in excluded] == excluded
        after = interruption_rows(db)
        org = restart_queue(org, client)
        repeat = await client.post(stop(target), json=data)
        assert repeat.status_code == 409 and repeat.json()["detail"]["code"] == "task_already_terminal"
        assert interruption_rows(org.db) == after and not queued(org)
        assert len(controls) == 1 and kill.call_count == len(selected)


@pytest.mark.parametrize("winner", ["target", "branch", "point"])
async def test_cancel_late_terminal(org_client: OrgClient, winner: str) -> None:
    from runtime.workflows import sequential_mixed_cancel
    org, client = org_client
    seed(org)
    db = org.db
    db.insert_task(TaskRecord(id="branch", parent_task_id="TASK-child", brief="Branch"))
    db.insert_task(TaskRecord(id="leaf", parent_task_id="branch", brief="Below"))
    original = sequential_mixed_cancel.has_sequential_descendant

    def discover(*args):
        mixed = original(*args)
        if winner != "point":
            db.update_task("branch" if winner == "branch" else "TASK-child", status=TaskStatus.COMPLETED)
        return mixed

    with patch.object(sequential_mixed_cancel, "has_sequential_descendant", discover):
        result = await client.post(f"{PREFIX}/tasks/TASK-child/cancel", json={"cascade": winner != "point"})
    if winner == "target":
        assert result.status_code == 409 and result.json()["detail"]["code"] == "task_already_terminal"
        assert not db.get_audit_logs("TASK-child") and not queued(org)
    else:
        assert result.status_code == 200 and result.json()["cancelled"] == ["TASK-child"]
        event, = db.get_audit_logs("TASK-child")
        assert event["payload"] == dict(cascade=winner != "point", rationale="")
    assert db.get_task("branch").status.value == ("completed" if winner == "branch" else "pending")
    assert db.get_task("leaf").status == TaskStatus.PENDING and not db.get_audit_logs("leaf")
