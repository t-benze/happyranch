"""Indexed source questions; no writes, conclusions or cross-call state."""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from contextlib import closing
from runtime.workflows.sequential_history import _ReadBudget, _require

if TYPE_CHECKING:
    from runtime.workflows.sequential_source_history import _ValidatedPage


def chain_join_ids(conn: sqlite3.Connection, task: dict, budget: _ReadBudget, *, narrow: bool) -> list[str]:
    from runtime.workflows.sequential_start_metadata import _json
    chain = _json(task['active_chain'], budget)
    if narrow and 'current_child_id' in chain:
        key = chain['current_child_id']
        _require(type(key) is str and 0 < len(key.encode('utf8')) <= 128 and '\x00' not in key,
                 'initiator_dependency_missing')
        from runtime.workflows.sequential_engine import _engine_rows
        rows = _engine_rows(conn, 'tasks', budget, 'id=?', (key,), columns=('id', 'parent_task_id'))
        _require(len(rows) == 1 and rows[0]['parent_task_id'] == task['id']
            and conn.execute('SELECT 1 FROM workflow_seq_runs WHERE carrier_task_id=?', (key,)).fetchone() is None,
            'initiator_dependency_missing')
        return [key]
    # Pre-version chains and every classic-layout chain retain main's query.
    # Its history cost lasts only until that chain is next written/completed.
    return [row[0] for row in conn.execute(
        'SELECT id FROM tasks WHERE parent_task_id=? AND NOT EXISTS '
        '(SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) '
        'ORDER BY created_at DESC,rowid DESC LIMIT 1', (task['id'],))]


SOURCE_COLUMNS = ('id', 'status', 'assigned_agent', 'team', 'parent_task_id',
    'current_session_id', 'task_type', 'block_kind', 'cancelled_at', 'completed_at',
    'zombie_flagged_at', 'active_chain', 'active_fanout', 'blocked_on_job_ids',
    'created_at', 'orchestration_step_count', 'revision_count')


def source_rows(conn: sqlite3.Connection, task_id: str, budget: _ReadBudget, *, brief: bool = False) -> list[dict]:
    from runtime.workflows.sequential_engine import _engine_rows
    return _engine_rows(conn, 'tasks', budget, 'id=?', (task_id,),
        columns=(*SOURCE_COLUMNS, 'brief') if brief else SOURCE_COLUMNS)


RUN_COLUMNS = ('id', 'org_slug', 'engine_version', 'definition_id', 'settings_id',
    'source_task_id', 'source_principal', 'source_session_id', 'source_result_id',
    'start_operation_key', 'carrier_task_id', 'state', 'progress', 'cas',
    'held_event_id', 'terminal_outcome', 'active_visit_id', 'active_visit_selected', 'last_event_id')


def member_runs(conn: sqlite3.Connection, source: str, wait_id: str,
                run_ids: tuple[str, ...], budget: _ReadBudget) -> list[dict]:
    """Authenticate each addressed membership, including a finished member.

    Foreign/missing addressed IDs stay absent so the native action returns its
    original workflow_run_not_owned answer. An owned run with damaged membership
    refuses, never becomes an empty source.
    """
    # D31: this bounded membership selection owns its original finite ledger,
    # separate from the source session's delivered-page validation. Keep every
    # row/schema/type check and the caller's absolute deadline; no cached proof.
    from runtime.workflows.sequential_history import _sql_budget
    budget = _ReadBudget(deadline=budget.deadline)
    with _sql_budget(conn, budget):
        return _member_runs(conn, source, wait_id, run_ids, budget, audit=False)


def _member_runs(conn: sqlite3.Connection, source: str, wait_id: str,
                 run_ids: tuple[str, ...], budget: _ReadBudget, *, audit: bool = True) -> list[dict]:
    """Perform the original probes in the caller's already paid SQL scope."""
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_task_history import _data_types
    waits = _engine_rows(conn, 'workflow_seq_source_wait_sets', budget, 'id=?', (wait_id,))
    _require(len(waits) == 1 and waits[0]['source_task_id'] == source, 'initiator_wait_set_conflict')
    descriptors = None
    if audit and len(run_ids) > 1:
        budget.reserve(512)
        descriptors = {}
    selected = []
    for key in dict.fromkeys(run_ids):
        rows = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (key,),
                            columns=RUN_COLUMNS, descriptors=descriptors)
        if not rows or rows[0]['source_task_id'] != source:
            continue
        run = rows[0]
        members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (key,),
                               descriptors=descriptors)
        _require(len(members) == 1 and members[0]['wait_set_id'] == wait_id
            and run['engine_version'] == 2 and run['org_slug'] == waits[0]['org_slug']
            and run['source_principal'] == waits[0]['source_principal']
            and (members[0]['source_task_id'], members[0]['source_result_id'], members[0]['start_operation_key']) ==
                (source, run['source_result_id'], run['start_operation_key']), 'initiator_membership_conflict')
        _data_types({'workflow_seq_runs': rows, 'workflow_seq_source_memberships': members}, budget)
        _require(run['state'] in ('running', 'held', 'finished'), 'initiator_membership_conflict')
        selected.append(run)
    return selected


def has_unfinished(conn: sqlite3.Connection, source: str, budget: _ReadBudget) -> bool:
    """Independent indexed fact, never inferred from a displayed header page."""
    budget.step()
    row = conn.execute("SELECT EXISTS(SELECT 1 FROM workflow_seq_runs "
        "INDEXED BY workflow_seq_unfinished_source WHERE source_task_id=? "
        "AND state IN ('running','held'))", (source,)).fetchone()
    budget.reserve(64)
    return bool(row[0])


def unfinished_keys(conn: sqlite3.Connection, source: str, budget: _ReadBudget, *,
                    after: int = 0) -> tuple[tuple[str, ...], int | None]:
    """Page before membership authentication, on the source index's rowid tail.

    Rowid is the immutable insertion order, not run-id order. The existing
    source partial index carries rowid, so no source-wide sort precedes LIMIT.
    The 33rd key is only a lookahead; every displayed member is authenticated.
    """
    keys = []
    with closing(conn.execute("SELECT rowid, CASE WHEN typeof(id)='text' AND "
            "length(CAST(id AS BLOB)) BETWEEN 1 AND 128 THEN id END "
            "FROM workflow_seq_runs INDEXED BY workflow_seq_unfinished_source "
            "WHERE source_task_id=? AND state IN ('running','held') AND rowid>? "
            "ORDER BY rowid LIMIT 33", (source, after))) as cursor:
        for row in cursor:
            budget.candidate()
            _require(type(row[0]) is int and row[0] > 0 and type(row[1]) is str
                and '\x00' not in row[1], 'initiator_membership_conflict')
            budget.reserve(512 + 4 * len(row[1].encode('utf8')))
            keys.append(tuple(row))
    ids = tuple(key for _, key in keys[:32])
    return ids, keys[31][0] if len(keys) > 32 else None


def unfinished_page(conn: sqlite3.Connection, source: str, wait_id: str,
                    budget: _ReadBudget, *, after: int = 0) -> tuple[list[dict], int | None]:
    """Authenticate one existing unfinished-key page for source delivery."""
    ids, continuation = unfinished_keys(conn, source, budget, after=after)
    selected = member_runs(conn, source, wait_id, ids, budget)
    _require(ids == tuple(run['id'] for run in selected), 'initiator_membership_conflict')
    return selected, continuation


def pending_runs(conn: sqlite3.Connection, source: str, session: str | None,
                 wait_id: str, budget: _ReadBudget, metadata: dict, *,
                 after: int = 0, capture_page: bool = False, ordinary_wake: bool = False
                 ) -> tuple[list[dict], tuple[str, ...], int | None, _ValidatedPage | None]:
    """Fixed unfinished headers + page custody; run replay belongs to its writer."""
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_run_validation import _read_selected
    from runtime.workflows.sequential_source_history import pending_key, validate_session
    members = _engine_rows(conn, 'workflow_seq_source_memberships', budget,
        'wait_set_id=? AND run_id IN (SELECT run_id FROM workflow_seq_source_memberships WHERE wait_set_id=? LIMIT 1)',
        (wait_id, wait_id))
    _require(bool(members), 'initiator_membership_missing')
    unfinished, continuation = unfinished_page(conn, source, wait_id, budget, after=after)
    pending = _read_selected(conn, metadata, 'workflow_seq_pending', budget,
        'initiator_task_id=? AND notification_id IN (SELECT notification_id FROM workflow_seq_pending '
        'WHERE initiator_task_id=? ORDER BY notification_id LIMIT 32)', (source, source))
    ids = [run['id'] for run in unfinished]
    keys = [row['notification_id'] for row in pending]
    delivered_ids = set()
    page = None
    if session:
        deliveries = _engine_rows(conn, 'workflow_seq_inbox_deliveries', budget,
            'initiator_task_id=? AND session_id=?', (source, session))
        _require(len(deliveries) <= 32, 'initiator_page_bounds')
        keys.extend(row['notification_id'] for row in deliveries)
        wait = _engine_rows(conn, 'workflow_seq_source_wait_sets', budget, 'id=?', (wait_id,))[0]
        page = validate_session(conn, metadata, wait['org_slug'], source, session, budget,
                                capture_page=capture_page, ordinary_wake=ordinary_wake)
    for row in pending:
        pending_key(conn, metadata, source, row['notification_id'], budget)
    for key in dict.fromkeys(keys):
        inbox = _engine_rows(conn, 'workflow_seq_inbox', budget,
            'initiator_task_id=? AND notification_id=?', (source, key))
        _require(len(inbox) == 1, 'initiator_delivery_conflict')
        consumed = _engine_rows(conn, 'workflow_seq_consumed_notifications', budget,
            'initiator_task_id=? AND notification_id=?', (source, key))
        from runtime.workflows.sequential_task_history import _data_types, _foreign_keys
        _data_types({'workflow_seq_consumed_notifications': consumed}, budget)
        _foreign_keys(conn, 'workflow_seq_consumed_notifications', consumed, budget, schema_budget=budget)
        ids.append(inbox[0]['run_id'])
        if session and (page is None or key not in page.handled) and any(
                row['notification_id'] == key for row in deliveries):
            delivered_ids.add(inbox[0]['run_id'])
    selected = member_runs(conn, source, wait_id, tuple(ids), budget)
    _require(set(ids) == {run['id'] for run in selected}, 'initiator_membership_conflict')
    shown = {run['id'] for run in unfinished} | delivered_ids
    selected = [run for run in selected if run['id'] in shown]
    # Preserve native membership insertion order, including equal timestamps.
    from runtime.workflows.coding_authority_history import _bounded_rows
    order = {}
    for run in selected:
        row = list(_bounded_rows(conn, 'workflow_seq_source_memberships', ('rowid',), (('integer',),),
            budget, where='wait_set_id=? AND run_id=?', args=(wait_id, run['id']), maximum=1))
        _require(len(row) == 1, 'initiator_membership_conflict')
        order[run['id']] = row[0][0]
    selected.sort(key=lambda run: order[run['id']])
    return selected, tuple(row['notification_id'] for row in pending), continuation, page
