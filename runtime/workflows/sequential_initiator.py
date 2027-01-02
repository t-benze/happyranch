"""Internal S5 wait sets, immutable delivery pages and result-owned consumption.

The caller owns the current-authority writer and genuine native result. Nothing
here admits a session, commits, runs a host, or mounts an orchestrator decision.
"""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.workflows.sequential_history import (
    _ReadBudget, _bytes, _decode, _hashed, _require, _result, _sql_budget,
)


TABLES = ('workflow_seq_source_wait_sets', 'workflow_seq_source_memberships',
    'workflow_seq_inbox', 'workflow_seq_inbox_deliveries',
    'workflow_seq_consumption_receipts', 'workflow_seq_consumed_notifications')


def observe_dependencies(conn: sqlite3.Connection, db: Any, task_id: str, *,
                         addressed_run_ids: tuple[str, ...] = (),
                         unfinished_after: int = 0,
                         reuse_validated_page: bool = False,
                         expected_result: tuple[str, str, int] | None = None,
                         ordinary_wake: bool = False,
                         ordinary_return: bool = False,
                         preview: bool = False, later_writer: bool = True, capture_event: bool = False) -> dict | None:
    """Read dependencies in the caller's snapshot, without installing storage.

    Selected qualification retains its existing budgets; indexed observations
    use the existing bounded reader on that deadline. Invalid owned evidence never means
    an empty wait set. Ordinary callers with genuinely absent storage retain
    their historical behavior.
    """
    from runtime.workflows.sequential_control import validate_control_write
    from runtime.workflows.sequential_start import _ordinary_dependencies
    _require(conn.in_transaction, 'initiator_requires_snapshot')
    if conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_task_ownership'").fetchone() is None:
        return None
    org_slug = getattr(db, '_task_ownership_org', None)
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        from runtime.workflows.sequential_source_history import session_mode
        from runtime.workflows.sequential_source_questions import source_rows, pending_runs, member_runs, has_unfinished, SOURCE_COLUMNS
        metadata, narrow = session_mode(conn, budget)
        owner = selected_owner(conn, task_id, org_slug, targeted=narrow)
        if owner[0] != 'seq_source_wait_set':
            return None
        if not narrow:
            validate_control_write(conn, org_slug=org_slug, deadline=budget.deadline,
                run_ids=frozenset(), source_ids=frozenset((task_id,)), later_writer=later_writer)
        tasks = source_rows(conn, task_id, budget) if narrow else _rows(conn, 'tasks', budget, 'id=?', (task_id,))
        _require(len(tasks) == 1, 'initiator_identity_conflict')
        task = tasks[0]
        if expected_result is not None:
            principal, session, _ = expected_result
            budget.work(5)
            if ((task['assigned_agent'], task['current_session_id'], task['status'])
                    != (principal, session, 'in_progress') or task['cancelled_at'] is not None
                    or task['completed_at'] is not None):
                return None
        _ordinary_dependencies(task, budget)
        if narrow:
            waits = _rows(conn, 'workflow_seq_source_wait_sets', budget, 'id=?', (owner[1],))
            _require(len(waits) == 1 and waits[0]['source_task_id'] == task_id
                and waits[0]['source_principal'] == task['assigned_agent']
                and waits[0]['org_slug'] == org_slug, 'initiator_wait_set_conflict')
            ordinary_wake = (ordinary_wake and expected_result is None and task['task_type'] == 'task'
                and task['status'] == 'in_progress' and task['block_kind'] == 'delegated'
                and task['cancelled_at'] is None and task['completed_at'] is None)
            unfinished_exists = has_unfinished(conn, task_id, budget)
            runs, unread, next_after, page = pending_runs(
                conn, task_id, task['current_session_id'], owner[1], budget, metadata,
                after=unfinished_after, capture_page=reuse_validated_page or expected_result is not None,
                ordinary_wake=ordinary_wake)
            addressed = member_runs(conn, task_id, owner[1], addressed_run_ids, budget)
        else:
            members = _rows(conn, 'workflow_seq_source_memberships', budget, 'wait_set_id=?', (owner[1],))
            _require(bool(members), 'initiator_membership_missing')
            runs = []
            for member in members:
                selected = _rows(conn, 'workflow_seq_runs', budget, 'id=?', (member['run_id'],))
                _require(len(selected) == 1 and selected[0]['source_task_id'] == task_id,
                         'initiator_membership_conflict')
                runs.extend(selected)
            addressed = runs
        if not narrow:
            inbox = _rows(conn, 'workflow_seq_inbox', budget, 'initiator_task_id=? AND NOT EXISTS '
                '(SELECT 1 FROM workflow_seq_consumed_notifications c WHERE '
                'c.initiator_task_id=workflow_seq_inbox.initiator_task_id '
                'AND c.notification_id=workflow_seq_inbox.notification_id)', (task_id,))
            unread = tuple(row['notification_id'] for row in inbox)
        pending = bool(unread)
        unfinished = [run['id'] for run in runs if run['state'] != 'finished']
        if not narrow:
            unfinished_exists = bool(unfinished)
            next_after = None
        carriers = {run['carrier_task_id'] for run in runs}
        # Native joins retain only their current members. Historical settled
        # children and structural carriers are never a lifetime veto.
        join_ids = []
        if task['active_fanout'] is not None:
            from runtime.workflows.sequential_start_metadata import _json
            # FanoutState.serialize writes native JSON, not canonical workflow
            # bytes. Keep its strict size/depth/duplicate-key and budget gates.
            join_ids = _json(task['active_fanout'], budget)['children_ids']
            _require(type(join_ids) is list and 1 <= len(join_ids) <= 8
                and all(type(key) is str and 0 < len(key.encode('utf8')) <= 128
                    and '\x00' not in key for key in join_ids), 'initiator_dependency_bounds')
        elif task['active_chain'] is not None:
            from runtime.workflows.sequential_source_questions import chain_join_ids
            join_ids = chain_join_ids(conn, task, budget, narrow=narrow)
        # Fetch bounded cells for cap+1 active rows only. Overflow is
        # unavailable until work settles, never a permanent history veto.
        placeholders = ','.join('?' for _ in join_ids) or 'NULL'
        if narrow:
            membership = ("FROM tasks INDEXED BY workflow_seq_live_children WHERE parent_task_id=? "
                "AND status NOT IN ('completed','failed','cancelled','superseded') "
                "AND NOT EXISTS (SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) LIMIT 257")
            args = (task_id,)
        else:
            membership = ("FROM tasks WHERE parent_task_id=? AND "
                "(status NOT IN ('completed','failed','cancelled','superseded') "
                f"OR id IN ({placeholders})) AND NOT EXISTS "
                "(SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) LIMIT 257")
            args = (task_id, *join_ids)
        from runtime.workflows.sequential_engine import _engine_rows
        columns = SOURCE_COLUMNS if narrow else None
        if (ordinary_return and expected_result is None and not preview and not pending
                and not unfinished_exists and task['active_chain'] is None and task['active_fanout'] is None
                and task['task_type'] == 'task' and task['status'] == 'in_progress'
                and task['block_kind'] == 'delegated' and task['cancelled_at'] is None
                and task['completed_at'] is None and _plain_delegate(conn, task, budget)):
            children = _return_children(conn, budget, membership, args, columns)
            # Allow for retained join references, deduplication, rowid ties,
            # sorting and the outstanding/returned ID lists in this view.
            width = len(children) + len(join_ids)
            budget.reserve(width * 512)
            budget.work(width * (width.bit_length() + 8 + 2 * len(join_ids)))
        elif narrow:
            children = _engine_rows(conn, 'tasks', budget, f'id IN (SELECT id {membership})',
                                    args, columns=columns)
        else:
            children = _rows(conn, 'tasks', budget, f'id IN (SELECT id {membership})', args)
        if narrow:
            for key in join_ids:
                child = source_rows(conn, key, budget)
                _require(len(child) == 1 and child[0]['parent_task_id'] == task_id
                    and conn.execute('SELECT 1 FROM workflow_seq_runs WHERE carrier_task_id=?', (key,)).fetchone() is None,
                    'initiator_dependency_missing')
                if key not in {row['id'] for row in children}:
                    children.extend(child)
            from runtime.workflows.coding_authority_history import _bounded_rows
            order = {}
            for child in children:
                row = list(_bounded_rows(conn, 'tasks', ('rowid',), (('integer',),), budget,
                    where='id=?', args=(child['id'],), maximum=1))
                _require(len(row) == 1, 'initiator_dependency_missing')
                order[child['id']] = row[0][0]
            children.sort(key=lambda child: (child['created_at'], order[child['id']]))
        _require(len(children) <= 256, 'initiator_dependency_bounds')
        _require(set(join_ids) <= {child['id'] for child in children}, 'initiator_dependency_missing')
        if not narrow:
            children.sort(key=lambda child: child['created_at'])
        terminal = {'completed', 'failed', 'cancelled', 'superseded'}
        ordinary = [child['id'] for child in children if child['id'] not in carriers
            and child['status'] not in terminal]
        # An unfinished native chain has future ordinary legs even when the
        # current leg just landed; an event wake must retain that barrier.
        if task['active_chain'] is not None:
            ordinary.append(task_id)
        final_result = None
        result_id = receipt_id = None
        preview_page = None
        clear_debt = not unfinished_exists and not ordinary
        if task['current_session_id'] and (clear_debt or (narrow and ordinary_wake) or capture_event):
            from runtime.workflows.sequential_engine import _engine_rows
            result_columns = ('id', 'decision_json', 'status') if ordinary_wake else ('id', 'decision_json')
            results = _engine_rows(conn, 'task_results', budget, 'task_id=? AND agent=? AND session_id=?',
                (task_id, task['assigned_agent'], task['current_session_id']), columns=result_columns) if narrow else _rows(
                    conn, 'task_results', budget, 'task_id=? AND agent=? AND session_id=?',
                    (task_id, task['assigned_agent'], task['current_session_id']))
            if expected_result is not None:
                budget.step()
                _require(len(results) == 1 and results[0]['id'] == expected_result[2], 'native_result_conflict')
            if narrow and ordinary_wake:
                _require(page is not None, 'initiator_delivery_conflict')
                budget.step()
                _require(len(results) <= 1, 'native_result_conflict')
                if not results:
                    _require(not page.observed_spend, 'initiator_consumption_conflict')
            if len(results) == 1:
                receipts = _engine_rows(conn, 'workflow_seq_consumption_receipts', budget, 'result_id=?',
                    (results[0]['id'],), columns=('id',)) if narrow else _rows(
                        conn, 'workflow_seq_consumption_receipts', budget, 'result_id=?', (results[0]['id'],))
                if expected_result is not None:
                    budget.step()
                    _require(len(receipts) == 1, 'initiator_receipt_conflict')
                if narrow and receipts:
                    from runtime.workflows.sequential_source_history import validate_session
                    if reuse_validated_page or expected_result is not None:
                        _require(page is not None, 'initiator_delivery_conflict')
                    validate_session(conn, metadata, org_slug, task_id, task['current_session_id'], budget,
                                     result_id=results[0]['id'], prior_page=page)
                result_id = results[0]['id']
                if receipts:
                    receipt_id = receipts[0]['id']
                decision = results[0]['decision_json']
                if narrow and ordinary_wake and not receipts:
                    _require(not page.observed_spend, 'initiator_consumption_conflict')
                    if results[0]['status'] == 'completed' and decision:
                        action = native_decision(decision.encode(), budget).get('action')
                        _require(action not in ('workflow_wait', 'workflow_control', 'workflow_start'),
                                 'initiator_receipt_conflict')
                if clear_debt and receipts and decision and native_decision(decision.encode(), budget).get('action') in ('workflow_control', 'workflow_wait'):
                    final_result = results[0]['id']
        elif narrow and expected_result is not None:
            from runtime.workflows.sequential_source_history import validate_session
            principal, session, result_id = expected_result
            _require(page is not None and page.principal == principal, 'initiator_delivery_conflict')
            validate_session(conn, metadata, org_slug, task_id, session, budget,
                             result_id=result_id, prior_page=page)
        if narrow and ordinary_wake and preview and page is not None:
            _require(all(type(value) is str and value and '\x00' not in value
                for value in (task_id, task['assigned_agent'], task['current_session_id'])),
                'initiator_identity_invalid')
            count = len(page.ordered_keys)
            budget.work(1 + count * max(1, count.bit_length()))
            budget.reserve(256 + 16 * count)
            keys = sorted(page.ordered_keys)
            preview_page = dict(notifications=[page.notifications[key] for key in keys if key not in page.handled],
                                cursor=keys[-1] if keys else None)
        state = dict(run_ids=list(dict.fromkeys(run['id'] for run in [*runs, *addressed])), unfinished_runs=unfinished,
            has_unfinished=unfinished_exists, next_unfinished_after=next_after, source_paged=narrow,
            ordinary_outstanding=ordinary, pending=pending or final_result is not None,
            ordinary_join_outstanding=task['active_chain'] is not None or any(
                child['id'] in join_ids and child['status'] not in terminal for child in children),
            continuation_result_id=final_result, carrier_task_ids=sorted(carriers),
            ordinary_task_ids=[child['id'] for child in children],
            runs=[dict(run_id=run['id'], state=run['state'], progress=run['progress'],
                cas=run['cas'], held_event_id=run['held_event_id'], terminal_outcome=run['terminal_outcome'])
                for run in runs])
        if capture_event and state['pending']:
            # Pending mail has priority even when the last decision was a
            # consumed control. Use only keys authenticated in this snapshot.
            budget.work(len(unread) + len(children))
            budget.reserve(512 + 16 * (len(unread) + len(children)))
            state['event_owner'] = (task['current_session_id'], task['orchestration_step_count'],
                result_id, receipt_id, unread, task['active_chain'], task['active_fanout'],
                tuple(state['ordinary_task_ids']))
        if preview_page is not None:
            state['preview_page'] = preview_page
        return state


def _plain_delegate(conn: sqlite3.Connection, task: dict, budget: _ReadBudget) -> bool:
    """Choose acquisition only. A consumed wait/control can still owe a final wake."""
    from runtime.workflows.sequential_engine import _engine_rows

    key = (task['id'], task['assigned_agent'], task['current_session_id'])
    results = _engine_rows(conn, 'task_results', budget,
        'task_id=? AND agent=? AND session_id=? AND NOT EXISTS '
        '(SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=task_results.id)',
        key, columns=('id', 'status', 'decision_json'))
    if len(results) != 1 or results[0]['status'] != 'completed':
        return False
    raw = results[0]['decision_json']
    if not raw:
        legacy, = _engine_rows(conn, 'task_results', budget, 'id=?', (results[0]['id'],),
                               columns=('output_summary',))
        raw = legacy['output_summary']
    if not raw:
        return False
    budget.reserve(4 * len(raw))
    decision = native_decision(raw.encode(), budget)
    return (decision.get('action') == 'delegate' and not decision.get('then')
            and decision.get('expect_verdict') is None)


def _return_children(conn: sqlite3.Connection, budget: _ReadBudget, membership: str,
                     args: tuple, columns: tuple[str, ...] | None) -> list[dict]:
    """Acquire the capped keys once in this view, then gate every payload as usual."""
    from runtime.workflows.sequential_engine import _engine_rows

    # Only intrinsic integers cross this cursor. Preserve the original rowid
    # traversal *after* LIMIT, including classic created_at ties. No sorting
    # of historical siblings or repeating the parent lookup at every point.
    budget.reserve(1024)
    keys = []
    with closing(conn.cursor()) as cursor:
        cursor.row_factory = None
        cursor.execute('SELECT rowid ' + membership, args)
        while True:
            budget.step()  # includes EOF
            row = cursor.fetchone()
            if row is None:
                break
            budget.candidate()  # including the overflow key
            budget.reserve(256)  # tuple, integer, key and sort/list references
            _require(type(row[0]) is int and len(keys) < 257, 'initiator_dependency_bounds')
            keys.append(row[0])
    count = len(keys)
    budget.work(count * (count.bit_length() + 2))
    keys.sort()
    descriptors = {}
    children = []
    for key in keys:
        budget.step()
        rows = _engine_rows(conn, 'tasks', budget, 'rowid=?', (key,),
                            columns=columns, descriptors=descriptors)
        _require(len(rows) == 1 and rows[0]['parent_task_id'] == args[0]
                 and type(rows[0]['id']) is str, 'initiator_dependency_missing')
        children.append(rows[0])
    return children


def _rows(conn: sqlite3.Connection, table: str, budget: _ReadBudget,
          where: str, args: tuple, *, descriptors: dict | None = None) -> list[dict]:
    from runtime.workflows.sequential_engine import _engine_rows
    return _engine_rows(conn, table, budget, where, args,
        omit=('estimated_cost',) if table == 'task_results' else (), descriptors=descriptors)


def _id(kind: str, *parts: str) -> str:
    from runtime.workflows.sequential_engine import _identity
    return _identity(kind, *parts)


def _audience(conn: sqlite3.Connection, task_id: str, principal: str, session_id: str,
              budget: _ReadBudget, *, current: bool, targeted: bool = False) -> dict:
    _require(conn.in_transaction and all(type(value) is str and value and '\x00' not in value
        for value in (task_id, principal, session_id)), 'initiator_identity_invalid')
    from runtime.workflows.sequential_source_questions import source_rows
    tasks = source_rows(conn, task_id, budget) if targeted else _rows(conn, 'tasks', budget, 'id=?', (task_id,))
    _require(len(tasks) == 1 and tasks[0]['assigned_agent'] == principal, 'initiator_identity_conflict')
    task = tasks[0]
    if current:
        _require(task['current_session_id'] == session_id and task['status'] == 'in_progress'
            and task['cancelled_at'] is None and task['completed_at'] is None, 'initiator_session_conflict')
    wait = _rows(conn, 'workflow_seq_source_wait_sets', budget, 'source_task_id=?', (task_id,))
    _require(len(wait) == 1 and wait[0]['source_principal'] == principal
        and selected_owner(conn, task_id, wait[0]['org_slug'], targeted=targeted) == ('seq_source_wait_set', wait[0]['id'], None),
        'initiator_wait_set_conflict')
    return wait[0]


def _page(conn: sqlite3.Connection, task_id: str, session_id: str, budget: _ReadBudget) -> dict:
    deliveries = _rows(conn, 'workflow_seq_inbox_deliveries', budget,
        'initiator_task_id=? AND session_id=?', (task_id, session_id))
    _require(len(deliveries) <= 32, 'initiator_page_bounds')
    ids = sorted(row['notification_id'] for row in deliveries)
    events = []
    for key in ids:
        rows = _rows(conn, 'workflow_seq_inbox', budget,
            'initiator_task_id=? AND notification_id=?', (task_id, key))
        _require(len(rows) == 1, 'initiator_delivery_conflict')
        events.append(_decode(_hashed(rows[0]['notification_bytes'], rows[0]['notification_digest']), budget))
    return dict(notifications=events, cursor=ids[-1] if ids else None)


def delivered_page(conn: sqlite3.Connection, initiator_task_id: str, principal: str,
                   session_id: str) -> dict:
    """Read ONLY the actual SID's stored deliveries, including an empty page."""
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        from runtime.workflows.sequential_source_history import session_mode, validate_session
        metadata, narrow = session_mode(conn, budget)
        audience = _audience(conn, initiator_task_id, principal, session_id, budget, current=True, targeted=narrow)
        if narrow:
            validate_session(conn, metadata, audience['org_slug'], initiator_task_id, session_id, budget)
        return _page(conn, initiator_task_id, session_id, budget)


def snapshot_delivery(conn: sqlite3.Connection, initiator_task_id: str, principal: str,
                      session_id: str, *, cursor: str | None = None, later_writer: bool = True) -> dict:
    """Call exactly ONCE per genuinely admitted SID, in its admission writer.

    Existing nonempty delivery rows replay without writes. Zero rows cannot
    distinguish an empty snapshot from no call: S6a's single call site owns that
    write-once contract. All later consumers MUST use delivered_page instead.
    Delivery is not consumption; unacknowledged events can reach a later SID.
    """
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        from runtime.workflows.sequential_source_history import session_mode, validate_session
        metadata, narrow = session_mode(conn, budget)
        audience = _audience(conn, initiator_task_id, principal, session_id, budget, current=True, targeted=narrow)
        _require(cursor is None or (type(cursor) is str and cursor and '\x00' not in cursor), 'initiator_cursor_invalid')
        page = _page(conn, initiator_task_id, session_id, budget)
        if page['notifications']:
            if narrow:
                validate_session(conn, metadata, audience['org_slug'], initiator_task_id, session_id, budget)
            return page
        # Indexed ascending notification order. The bounded acquisition retains
        # its original row/byte/SQL ledger; no unbounded page is fetched.
        from runtime.workflows.coding_authority_history import _bounded_rows
        if narrow:
            from runtime.workflows.sequential_run_validation import _read_selected
            pending = _read_selected(conn, metadata, 'workflow_seq_pending', budget,
                where='initiator_task_id=? AND notification_id IN (SELECT notification_id FROM workflow_seq_pending '
                    'WHERE initiator_task_id=? AND (? IS NULL OR notification_id>?) ORDER BY notification_id LIMIT 32)',
                args=(initiator_task_id, initiator_task_id, cursor, cursor))
            keys = [(row['notification_id'],) for row in pending]
            _require(len(keys) <= 32, 'initiator_page_bounds')
            from runtime.workflows.sequential_source_history import pending_key
            for (key,) in keys:
                pending_key(conn, metadata, initiator_task_id, key, budget)
        else:
            keys = list(_bounded_rows(conn, 'workflow_seq_inbox', ('notification_id',), (('text',),), budget,
                where='initiator_task_id=? AND notification_id IN (SELECT i.notification_id FROM workflow_seq_inbox i '
                    'WHERE i.initiator_task_id=? AND (? IS NULL OR i.notification_id>?) AND NOT EXISTS '
                    '(SELECT 1 FROM workflow_seq_consumed_notifications c WHERE '
                    'c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id) '
                    'ORDER BY i.notification_id LIMIT 32)', args=(initiator_task_id, initiator_task_id, cursor, cursor), maximum=32))
        for row in keys:
            conn.execute('INSERT INTO workflow_seq_inbox_deliveries VALUES (?,?,?)',
                         (initiator_task_id, session_id, row[0]))
        if narrow:
            validate_session(conn, metadata, audience['org_slug'], initiator_task_id, session_id, budget)
        else:
            _validate_write(conn, audience['org_slug'], budget, source_id=initiator_task_id,
                            later_writer=later_writer)
        return _page(conn, initiator_task_id, session_id, budget)


def _validate_write(conn: sqlite3.Connection, org_slug: str, budget: _ReadBudget,
                    *, source_id: str | None = None, batch_runs: tuple[str, ...] | None = None,
                    later_writer: bool = False) -> None:
    """Validate an eligible original publication batch or the complete fallback."""
    from runtime.workflows.sequential_control import validate_control_write
    if batch_runs is not None:
        from runtime.workflows.sequential_source_questions import member_runs
        waits = _rows(conn, 'workflow_seq_source_wait_sets', budget, 'source_task_id=?', (source_id,))
        _require(len(waits) == 1, 'initiator_wait_set_conflict')
        runs = member_runs(conn, source_id, waits[0]['id'], batch_runs, budget)
        _require({run['id'] for run in runs} == set(batch_runs), 'initiator_membership_conflict')
        from runtime.workflows.sequential_dispatch import _evidence_id
        for run in runs:
            proofs = _rows(conn, 'workflow_seq_evidence', budget, 'id=?',
                (_evidence_id(run['id'], None, 'outer'),))
            _require(len(proofs) == 1, 'initiator_source_outer_conflict')
            # Source publication owns its original proof, never visit history.
            validate_source_outer(conn, run, proofs, budget, targeted=True)
        return
    validate_control_write(conn, org_slug=org_slug, deadline=budget.deadline, reserve_cancellation=True,
        run_ids=None if source_id is None else frozenset(),
        source_ids=frozenset() if source_id is None else frozenset((source_id,)), later_writer=later_writer)


def native_decision(raw: bytes, budget: _ReadBudget) -> dict:
    """Preserve the existing native assessment carrier, including finite floats.

    Workflow command models remain integer-only. This is the retained native
    JSON/carrier decoder on the SAME caller budget, not a new parsing allowance.
    """
    from runtime.workflows.sequential_start_metadata import _carrier, _json
    value = _json(raw, budget)
    if '_manager_self_evaluation' in value:
        _carrier(value['_manager_self_evaluation'], budget)
    return value


def _decision(conn: sqlite3.Connection, task_id: str, principal: str, session_id: str,
              result_id: int, decision: bytes, budget: _ReadBudget, *, descriptors: dict | None = None,
              originals: dict[int, str] | None = None) -> dict:
    _require(type(result_id) is int and result_id > 0 and type(decision) is bytes
        and 0 < len(decision) <= 1048576, 'initiator_result_invalid')
    _result(conn, result_id, task_id, principal, session_id, budget)
    value = native_decision(decision, budget)
    _require(_bytes(value) == decision, 'initiator_decision_canonical')
    rows = _rows(conn, 'task_results', budget, 'id=?', (result_id,), descriptors=descriptors)
    _require(len(rows) == 1 and type(rows[0]['decision_json']) is str, 'initiator_decision_conflict')
    raw = rows[0]['decision_json'].encode('utf8')
    if descriptors is None:
        stored = native_decision(raw, budget)
    else:
        # Both strict parses pay for their decoded values. Only the second
        # shape check in this receipt can use the first validated assessment.
        from runtime.workflows.sequential_start_metadata import _carrier, _json, _same
        stored = _json(raw, budget)
        key = '_manager_self_evaluation'
        if key in stored and (key not in value or not _same(value[key], stored[key], budget, signed_zero=True)):
            _carrier(stored[key], budget)
    _require(_bytes(stored) == decision and rows[0]['status'] == 'completed', 'initiator_decision_conflict')
    if originals is not None:
        budget.reserve(256)  # Retain the already charged string through native comparison.
        originals[result_id] = rows[0]['decision_json']
    return value


def consume_decision_uncommitted(conn: sqlite3.Connection, *, initiator_task_id: str, principal: str,
                                 session_id: str, result_id: int, decision: bytes,
                                 apply: Callable[[], dict], later_writer: bool = False) -> bytes:
    """Authenticate deliveries, apply once, and receipt effects with the result.

    `apply` is the internal result consumer's effect writer, on this SAME
    transaction. Exact receipt replay returns saved effects without calling it.
    The caller rolls back the genuine result and effects together on any error.
    """
    _require(conn.in_transaction and conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1,
        'initiator_requires_owned_writer')
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        from runtime.workflows.sequential_source_history import session_mode, validate_session
        metadata, narrow = session_mode(conn, budget)
        value = _decision(conn, initiator_task_id, principal, session_id, result_id, decision, budget)
        prior = _rows(conn, 'workflow_seq_consumption_receipts', budget, 'result_id=?', (result_id,))
        if prior:
            row = prior[0]
            _require((row['initiator_task_id'], row['principal'], row['session_id'], row['decision_bytes']) ==
                (initiator_task_id, principal, session_id, decision), 'initiator_receipt_conflict')
            _hashed(row['decision_bytes'], row['decision_digest'])
            if narrow:
                validate_session(conn, metadata, _audience(
                    conn, initiator_task_id, principal, session_id, budget, current=False, targeted=True)['org_slug'],
                    initiator_task_id, session_id, budget, result_id=result_id)
            return _hashed(row['receipt_bytes'], row['receipt_digest'])
        audience = _audience(conn, initiator_task_id, principal, session_id, budget, current=True, targeted=narrow)
        delivered = _rows(conn, 'workflow_seq_inbox_deliveries', budget,
            'initiator_task_id=? AND session_id=?', (initiator_task_id, session_id))
        ids = sorted(row['notification_id'] for row in delivered)
        consumed = value.get('consume_notifications', ids)
        _require(type(consumed) is list and len(consumed) <= 32
            and all(type(key) is str and key in ids for key in consumed) and len(set(consumed)) == len(consumed), 'initiator_consume_not_delivered')
        for key in consumed:
            _require(not _rows(conn, 'workflow_seq_consumed_notifications', budget,
                'initiator_task_id=? AND notification_id=?', (initiator_task_id, key)), 'initiator_already_consumed')
        # Admission-time guard only: historical receipts above keep their exact
        # replay semantics. Inspect the entire effective page before any effect.
        for key in consumed:
            notices = _rows(conn, 'workflow_seq_inbox', budget,
                'initiator_task_id=? AND notification_id=?', (initiator_task_id, key))
            _require(len(notices) == 1, 'initiator_delivery_conflict')
            notice = notices[0]
            body = _decode(_hashed(notice['notification_bytes'], notice['notification_digest']), budget)
            if body['kind'] == 'held':
                runs = _rows(conn, 'workflow_seq_runs', budget, 'id=?', (notice['run_id'],))
                _require(len(runs) == 1, 'initiator_membership_conflict')
                _require(runs[0]['state'] != 'held' or (value.get('action') == 'workflow_control'
                    and value.get('workflow', {}).get('run_id') == notice['run_id']),
                    'initiator_consume_unhandled_hold')
        effects = apply()
        _require(type(effects) is dict, 'initiator_effects_invalid')
        raw = _bytes(dict(format='workflow-sequential-decision-receipt@2',
            initiator_task_id=initiator_task_id, principal=principal, session_id=session_id,
            result_id=result_id, consume_notifications=consumed, effects=effects))
        _require(len(raw) <= 49152, 'initiator_receipt_bounds')
        budget.reserve(48 * len(raw) + 512)
        key = _id('receipt', initiator_task_id, session_id, str(result_id))
        conn.execute('INSERT INTO workflow_seq_consumption_receipts VALUES (?,?,?,?,?,?,?,?,?)',
            (key, initiator_task_id, principal, session_id, result_id, decision,
             hashlib.sha256(decision).hexdigest(), raw, hashlib.sha256(raw).hexdigest()))
        for notification in consumed:
            conn.execute('INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                         (initiator_task_id, notification, session_id, key))
        if narrow:
            validate_session(conn, metadata, audience['org_slug'], initiator_task_id, session_id, budget, result_id=result_id)
        else:
            _validate_write(conn, audience['org_slug'], budget, source_id=initiator_task_id,
                            later_writer=later_writer)
        return raw


def _wake_body(run: dict, event: dict, compiled: Any, visits: dict[str, dict], budget: _ReadBudget) -> dict | None:
    """Derive a bounded, causally authenticated wake from a stored event."""
    body = _decode(_hashed(event['event_bytes'], event['event_digest']), budget)
    kind, state, outcome, cause = None, None, None, None
    if event['kind'] == 'held':
        kind, state, cause = 'held', 'held', body['cause']
    elif event['kind'] == 'transition':
        edge = body['decision']['edge']
        if edge['action'] == 'hold':
            kind, state, cause = 'held', 'held', edge.get('cause') or 'agent_hold'
        elif edge['action'] in ('terminal', 'fail'):
            kind, state = ('failed' if edge['action'] == 'fail' else 'returned'), 'finished'
            outcome = 'failed' if edge['action'] == 'fail' else 'completed'
            cause = edge.get('code')
    elif event['kind'] == 'cancellation_finished' and 'visit_id' in body and 'actor' not in body:
        kind, state, outcome = 'cancellation_finished', 'finished', 'cancelled'
    if kind is None:
        return None
    visit = visits.get(event['source_visit_id'] or body.get('visit_id'))
    _require(visit is not None, 'initiator_wake_visit_conflict')
    node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
    return dict(format='workflow-sequential-initiator-wake@2', notification_id=_id('wake', event['id']),
        run_id=run['id'], event_id=event['id'], event_sequence=event['sequence'],
        initiator_task_id=run['source_task_id'], initiator_agent_id=run['source_principal'],
        kind=kind, state=state, terminal_outcome=outcome, node_id=node.id, role_id=node.role,
        visit_id=visit['id'], step_task_id=visit['task_id'], result_id=event['source_result_id'],
        cause=cause, diagnostic=cause or outcome, assignment_generation=visit['assignment_generation'],
        selected_output_refs=body.get('decision', {}).get('selections', []), effect_disposition='unverified')


def wake_uncommitted(conn: sqlite3.Connection, run: dict, event: dict, compiled: Any,
                     visits: dict[str, dict], budget: _ReadBudget) -> str | None:
    # S3/S4 singleton low-level histories remain supported without source adoption.
    memberships = _rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
    if not memberships:
        return None
    body = _wake_body(run, event, compiled, visits, budget)
    if body is None:
        return None
    raw = _bytes(body)
    _require(len(raw) <= 16384, 'initiator_wake_bounds')
    prior = _rows(conn, 'workflow_seq_inbox', budget, 'event_id=?', (event['id'],))
    if prior:
        _require(prior[0]['notification_bytes'] == raw, 'initiator_wake_conflict')
    else:
        conn.execute('INSERT INTO workflow_seq_inbox VALUES (?,?,?,?,?,?,?)',
            (run['source_task_id'], body['notification_id'], run['source_principal'], run['id'],
             event['id'], raw, hashlib.sha256(raw).hexdigest()))
    return body['notification_id']


def hold_and_wake_uncommitted(conn: sqlite3.Connection, db: Any, *, org_slug: str, run_id: str,
                              visit_id: str, expected_cas: int, compiled: Any, authority: Any,
                              capture: Any, unavailable: bool = False, launch_refused: bool = False,
                              allowance_exhausted: bool = False) -> str:
    """S5 member hold wrapper: deferred event FK and wake share one COMMIT."""
    from runtime.workflows.sequential_business_hold import generic_hold_cause, hold_generic_uncommitted
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        run = _rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))[0]
        if _rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run_id,)):
            visit = _rows(conn, 'workflow_seq_visits', budget, 'id=?', (visit_id,))[0]
            cause, proof = generic_hold_cause(conn, run=run, visit=visit, compiled=compiled,
                budget=budget, unavailable=unavailable, launch_refused=launch_refused,
                allowance_exhausted=allowance_exhausted)
            event_id = _id('event', run_id, str(run['event_count'] + 1))
            event_raw = _bytes(dict(cause=cause))
            event = dict(id=event_id, kind='held', sequence=run['event_count'] + 1,
                source_visit_id=visit_id, source_result_id=proof['result_id'], event_bytes=event_raw,
                event_digest=hashlib.sha256(event_raw).hexdigest())
            conn.execute('PRAGMA defer_foreign_keys=ON')
            wake_uncommitted(conn, run, event, compiled, {visit_id: visit}, budget)
        return hold_generic_uncommitted(conn, db, org_slug=org_slug, run_id=run_id,
            visit_id=visit_id, expected_cas=expected_cas, compiled=compiled, authority=authority,
            capture=capture, unavailable=unavailable, launch_refused=launch_refused,
            allowance_exhausted=allowance_exhausted)


def source_owner(conn: sqlite3.Connection, run: dict, *, targeted: bool = False) -> bool:
    """Version-selected source relation; a wait set never selects one member."""
    owner = selected_owner(conn, run['source_task_id'], run['org_slug'], targeted=targeted)
    if owner == ('legacy', None, None):
        return True  # Retained unmounted S3/S4 singleton histories.
    if owner[0] != 'seq_source_wait_set':
        return False
    row = conn.execute('SELECT source_task_id,source_result_id,start_operation_key FROM '
        'workflow_seq_source_memberships WHERE wait_set_id=? AND run_id=?', (owner[1], run['id'])).fetchone()
    return row is not None and tuple(row) == (run['source_task_id'], run['source_result_id'], run['start_operation_key'])


def validate_batch_history(conn: sqlite3.Connection, data: dict, runs: dict,
                           budget: _ReadBudget, org_slug: str, *, targeted: bool = False,
                           cumulative_writer: bool = False) -> None:
    """Original wait-set and complete original-batch predicates, unchanged."""
    waits = {row['id']: row for row in data['workflow_seq_source_wait_sets']}
    members = {row['run_id']: row for row in data['workflow_seq_source_memberships']}
    groups: dict[tuple[str, int], list[dict]] = {}
    for wait in waits.values():
        budget.step()
        _require(wait['org_slug'] == org_slug and wait['id'] == _id('wait-set', org_slug, wait['source_task_id'])
            and selected_owner(conn, wait['source_task_id'], org_slug, targeted=targeted) == ('seq_source_wait_set', wait['id'], None),
            'initiator_wait_set_conflict')
        _require(any(row['wait_set_id'] == wait['id'] for row in members.values()), 'initiator_membership_missing')
    for row in members.values():
        budget.step()
        run, wait = runs.get(row['run_id']), waits.get(row['wait_set_id'])
        _require(run is not None and wait is not None and run['engine_version'] == 2
            and (row['source_task_id'], row['source_result_id'], row['start_operation_key']) ==
                (run['source_task_id'], run['source_result_id'], run['start_operation_key'])
            and (wait['source_task_id'], wait['source_principal']) == (run['source_task_id'], run['source_principal']),
            'initiator_membership_conflict')
        groups.setdefault((run['source_task_id'], run['source_result_id']), []).append(run)
    descriptors = None
    if cumulative_writer and len(groups) > 1:
        budget.reserve(512)
        descriptors = {}
    for (_, result_id), group in groups.items():
        with budget.record():
            budget.work(len(group))
            _require(1 <= len(group) <= 8, 'initiator_batch_bounds')
            run = group[0]
            native = _rows(conn, 'task_results', budget, 'id=?', (result_id,), descriptors=descriptors)
            _require(len(native) == 1 and type(native[0]['decision_json']) is str
                and native[0]['status'] == 'completed' and native[0]['waiting_on_job_ids'] is None,
                'initiator_batch_result_conflict')
            value = native_decision(native[0]['decision_json'].encode('utf8'), budget)
            value.pop('_manager_self_evaluation', None)
            _require(set(value) in ({'action', 'workflows'}, {'action', 'workflows', 'consume_notifications'})
                and value['action'] == 'workflow_start' and type(value['workflows']) is list
                and len(value['workflows']) == len(group), 'initiator_batch_result_conflict')
            originals = {run['start_bytes'] for run in group}
            _require(len(originals) == len(group) and {_bytes(item) for item in value['workflows']} == originals,
                'initiator_batch_result_conflict')


def validate_run_inbox(data: dict, runs: dict, visits: dict, events: dict,
                       definitions: dict, budget: _ReadBudget) -> dict:
    """Original event/wake equality, scoped to the selected runs."""
    members = {row['run_id']: row for row in data['workflow_seq_source_memberships']}
    expected = {}
    for event in events.values():
        with budget.record():
            run = runs[event['run_id']]
            if run['id'] not in members:
                continue
            body = _wake_body(run, event, definitions[run['definition_id']], visits, budget)
            if body:
                if budget._settle_records:
                    size = 24 * len(_bytes(body)) + 512
                    budget.reserve(size)
                    budget.keep(size)
                expected[body['notification_id']] = body
    actual = {}
    for row in data['workflow_seq_inbox']:
        with budget.record():
            budget.step()
            body = _decode(_hashed(row['notification_bytes'], row['notification_digest']), budget)
            _require(len(row['notification_bytes']) <= 16384 and body == expected.get(row['notification_id'])
                and row['notification_bytes'] == _bytes(body)
                and (row['initiator_task_id'], row['initiator_principal'], row['run_id'], row['event_id']) ==
                    (body['initiator_task_id'], body['initiator_agent_id'], body['run_id'], body['event_id']),
                'initiator_wake_conflict')
            budget.keep(24 * len(row['notification_bytes']) + 512)
            actual[row['notification_id']] = body
    _require(actual.keys() == expected.keys(), 'initiator_wake_missing')
    return actual


def validate_run_pending(conn: sqlite3.Connection, data: dict, budget: _ReadBudget) -> None:
    """Only existence facts for each own inbox key; no session-history replay."""
    for row in data['workflow_seq_inbox']:
        key = (row['initiator_task_id'], row['notification_id'])
        budget.step()
        consumed = conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications '
            'WHERE initiator_task_id=? AND notification_id=?', key).fetchone() is not None
        budget.step()
        pending = conn.execute('SELECT 1 FROM workflow_seq_pending '
            'WHERE initiator_task_id=? AND notification_id=?', key).fetchone() is not None
        budget.reserve(64)
        _require(pending == (not consumed), 'initiator_pending_conflict')


def validate_initiator_history(conn: sqlite3.Connection, data: dict, runs: dict, visits: dict,
                               events: dict, definitions: dict, budget: _ReadBudget, org_slug: str, *,
                               cumulative_writer: bool = False,
                               rebriefs: dict[int, str] | None = None) -> None:
    """Authenticate S5 normalized rows on the original complete-read budget."""
    validate_batch_history(conn, data, runs, budget, org_slug, cumulative_writer=cumulative_writer)
    actual = validate_run_inbox(data, runs, visits, events, definitions, budget)
    controls = None
    if rebriefs is not None:
        rows = data['workflow_seq_controls']
        budget.reserve(512 + 256 * len(rows))
        controls = {}
        for control in rows:
            budget.work(4)  # index, uniqueness, finished replacement, disposal
            actor = control['actor_result_id']
            if actor in controls or control['action'] != 'rebrief' or control['new_visit_id'] is None:
                controls[actor] = None
            else:
                controls[actor] = control if runs[control['run_id']]['state'] == 'finished' else None
    expected_consumed = validate_session_history(conn, data, actual, budget, cumulative_writer=cumulative_writer,
                                                 controls=controls, rebriefs=rebriefs)
    if 'workflow_seq_pending' in data:
        budget.work(len(data['workflow_seq_pending']) + len(data['workflow_seq_inbox']) + len(expected_consumed))
        pending = {(row['initiator_task_id'], row['notification_id']) for row in data['workflow_seq_pending']}
        inbox = {(row['initiator_task_id'], row['notification_id']) for row in data['workflow_seq_inbox']}
        consumed = {(task, notification) for task, notification, _, _ in expected_consumed}
        _require(pending == inbox - consumed, 'initiator_pending_conflict')


def _receipt_value(conn: sqlite3.Connection, row: dict, page: list[str],
                   budget: _ReadBudget, *, descriptors: dict | None = None,
                   originals: dict[int, str] | None = None) -> tuple[dict, dict]:
    budget.step()
    decision = _hashed(row['decision_bytes'], row['decision_digest'])
    value = _decision(conn, row['initiator_task_id'], row['principal'], row['session_id'], row['result_id'],
                      decision, budget, descriptors=descriptors, originals=originals)
    raw = _hashed(row['receipt_bytes'], row['receipt_digest'])
    _require(len(raw) <= 49152, 'initiator_receipt_bounds')
    receipt = _decode(raw, budget)
    _require(set(receipt) == {'format', 'initiator_task_id', 'principal', 'session_id', 'result_id',
        'consume_notifications', 'effects'} and receipt['format'] == 'workflow-sequential-decision-receipt@2'
        and type(receipt['effects']) is dict and _bytes(receipt) == raw
        and type(receipt['result_id']) is int and receipt['result_id'] > 0
        and all(receipt[key] == row[key] for key in ('initiator_task_id', 'principal', 'session_id', 'result_id'))
        and row['id'] == _id('receipt', row['initiator_task_id'], row['session_id'], str(row['result_id'])),
        'initiator_receipt_conflict')
    ids = receipt['consume_notifications']
    _require(type(ids) is list and len(ids) <= 32 and all(type(key) is str for key in ids) and len(set(ids)) == len(ids)
        and ids == value.get('consume_notifications', sorted(page)), 'initiator_receipt_conflict')
    return value, receipt


def publication_effects(conn: sqlite3.Connection, org_slug: str, source: str, result_id: int,
                        budget: _ReadBudget) -> tuple[dict, dict] | None:
    """Independently bind the committed action before result publication."""
    from runtime.workflows.sequential_source_questions import source_rows

    receipts = _rows(conn, 'workflow_seq_consumption_receipts', budget,
                     'result_id=? AND initiator_task_id=?', (result_id, source))
    _require(len(receipts) == 1, 'initiator_receipt_missing')
    row = receipts[0]
    principal, session = row['principal'], row['session_id']
    tasks = source_rows(conn, source, budget)
    _require(len(tasks) == 1, 'initiator_identity_conflict')
    task = tasks[0]
    budget.work(5)
    if ((task['assigned_agent'], task['current_session_id'], task['status']) != (principal, session, 'in_progress')
            or task['cancelled_at'] is not None or task['completed_at'] is not None):
        return None
    waits = _rows(conn, 'workflow_seq_source_wait_sets', budget, 'source_task_id=?', (source,))
    _require(len(waits) == 1 and (waits[0]['org_slug'], waits[0]['source_principal']) == (org_slug, principal),
             'initiator_wait_set_conflict')
    _require(selected_owner(conn, source, org_slug) == ('seq_source_wait_set', waits[0]['id'], None),
             'initiator_wait_set_conflict')
    deliveries = _rows(conn, 'workflow_seq_inbox_deliveries', budget, 'initiator_task_id=? AND session_id=?',
                       (source, session))
    _require(len(deliveries) <= 32, 'initiator_page_bounds')
    budget.reserve(256 + 128 * len(deliveries))
    page = [delivery['notification_id'] for delivery in deliveries]
    value, receipt = _receipt_value(conn, row, page, budget)
    selected = set(receipt['consume_notifications'])
    _require(selected <= set(page), 'initiator_consume_not_delivered')
    on_page = _rows(conn, 'workflow_seq_consumed_notifications', budget,
                    'initiator_task_id=? AND notification_id IN (' + ','.join('?' for _ in page) + ')',
                    (source, *page)) if page else []
    spent = _rows(conn, 'workflow_seq_consumed_notifications', budget,
                  'initiator_task_id=? AND receipt_id=?', (source, row['id']))
    budget.reserve(128 * (len(spent) + len(on_page)))
    budget.work(4 * (len(spent) + len(on_page)) + len(selected))
    _require(all((item['session_id'] == session) == (item['receipt_id'] == row['id']) for item in on_page)
             and {item['notification_id'] for item in on_page if item['receipt_id'] == row['id']} == selected
             and {(item['initiator_task_id'], item['notification_id'], item['session_id'], item['receipt_id'])
                  for item in spent} == {(source, key, session, row['id']) for key in selected},
             'initiator_consumption_conflict')
    _validate_receipt_effects(conn, org_slug, waits[0]['id'], row, value, receipt['effects'], budget)
    return task, receipt['effects']


def _validate_receipt_effects(conn: sqlite3.Connection, org_slug: str, wait_id: str,
                              row: dict, value: dict, effects: dict, budget: _ReadBudget, *,
                              membership: Callable[..., list[dict]] | None = None) -> None:
    if membership is None:
        from runtime.workflows.sequential_source_questions import member_runs
        membership = member_runs

    source, principal, session, result_id = (
        row['initiator_task_id'], row['principal'], row['session_id'], row['result_id'])
    if value.get('action') == 'workflow_wait':
        _require(effects == {'action': 'workflow_wait'}, 'initiator_effects_invalid')
    elif value.get('action') == 'workflow_start':
        commands = value.get('workflows')
        _require(type(commands) is list and 1 <= len(commands) <= 8, 'initiator_batch_bounds')
        budget.work(len(commands))
        run_ids = [_id('run', org_slug, principal, source, command['operation_key']) for command in commands]
        _require(effects == {'action': 'workflow_start', 'run_ids': run_ids}, 'initiator_effects_invalid')
        runs = membership(conn, source, wait_id, tuple(run_ids), budget)
        _require({(run['id'], run['source_result_id'], run['source_session_id']) for run in runs}
                 == {(key, result_id, session) for key in run_ids}, 'initiator_membership_conflict')
    else:
        from runtime.workflows.sequential_control import parse_control
        _require(value.get('action') == 'workflow_control', 'initiator_effects_invalid')
        request = _bytes(value['workflow'])
        command = parse_control(request)
        _require(len(membership(conn, source, wait_id, (command.run_id,), budget)) == 1,
                 'initiator_membership_conflict')
        rows = _rows(conn, 'workflow_seq_controls', budget, 'run_id=? AND operation_key=?',
                     (command.run_id, command.operation_key))
        _require(len(rows) == 1, 'control_receipt_conflict')
        control = rows[0]
        _require((control['actor_task_id'], control['actor_principal'], control['actor_session_id'],
                  control['actor_result_id'], control['action']) == (source, principal, session, result_id, command.action)
                 and _hashed(control['request_bytes'], control['request_digest']) == request, 'control_actor_conflict')
        events = _rows(conn, 'workflow_seq_events', budget, 'id=? AND run_id=?', (control['event_id'], command.run_id))
        _require(len(events) == 1 and events[0]['kind'] in ('control', 'cancellation_finished')
                 and events[0]['operation_key'] == command.operation_key, 'control_receipt_conflict')
        body = _decode(_hashed(events[0]['event_bytes'], events[0]['event_digest']), budget)
        _require(body.get('actor') == dict(task_id=source, principal=principal, session_id=session, result_id=result_id)
                 and body.get('command_digest') == control['request_digest'], 'control_actor_conflict')
        visit_id = control['new_visit_id']
        task_id = None
        if visit_id is not None:
            visits = _rows(conn, 'workflow_seq_visits', budget, 'id=? AND run_id=? AND predecessor_event_id=?',
                           (visit_id, command.run_id, control['event_id']))
            _require(len(visits) == 1 and body.get('new_visit_id') == visit_id, 'control_receipt_conflict')
            task_id = visits[0]['task_id']
            outbox = _rows(conn, 'workflow_seq_outbox', budget, 'event_id=? AND kind=?',
                            (control['event_id'], 'visit_queued'))
            _require(len(outbox) == 1 and (outbox[0]['run_id'], outbox[0]['visit_id'], outbox[0]['task_id'])
                     == (command.run_id, visit_id, task_id), 'control_receipt_conflict')
        expected = dict(format='workflow-sequential-control-receipt@2', run_id=command.run_id,
                        event_id=control['event_id'], new_visit_id=visit_id, new_task_id=task_id)
        _require(_hashed(control['receipt_bytes'], control['receipt_digest']) == _bytes(expected)
                 and effects == expected, 'control_receipt_conflict')
    budget.check()


def _matches_rebrief(row: dict, control: dict, value: dict, receipt: dict, budget: _ReadBudget) -> bool:
    """Join the two already authenticated records without relying on optional effect checks."""
    budget.reserve(512)  # closed envelope comparison and release
    budget.work(12)  # actor, action, closed envelope, workflow and effects
    if (row['initiator_task_id'] != control['actor_task_id'] or row['principal'] != control['actor_principal']
            or row['session_id'] != control['actor_session_id'] or value.get('action') != 'workflow_control'
            or len(value) > 4 or not value.keys() <= {'action', 'workflow', 'consume_notifications',
                                                       '_manager_self_evaluation'}):
        return False
    command, effects = value.get('workflow'), receipt['effects']
    if type(command) is not dict or len(command) > 11 or len(effects) != 5:
        return False
    # Only flat, bounded objects. Exact canonical bytes below bind every key,
    # scalar type, CAS, held event, operation, assignment result and new visit.
    for obj in (command, effects):
        for item in obj.values():
            budget.step()
            if type(item) not in (str, int, type(None)):
                return False
    if type(command.get('supplement')) is not str or len(command['supplement']) <= 512:
        return False
    budget.work(6)  # two encodings, comparisons and release
    budget.reserve(20 * len(row['decision_bytes']) + 4096)
    if _bytes(command) != control['request_bytes']:
        return False
    budget.reserve(20 * len(row['receipt_bytes']) + 4096)
    return _bytes(effects) == control['receipt_bytes']


def validate_session_history(conn: sqlite3.Connection, data: dict, actual: dict,
                             budget: _ReadBudget, *,
                             cumulative_writer: bool = False,
                             handled: frozenset[str] = frozenset(),
                             controls: dict | None = None, rebriefs: dict[int, str] | None = None,
                             check_effects: Callable[[dict, dict, dict], None] | None = None) -> set[tuple]:
    """Shared unchanged delivery/receipt predicates for complete or exact pages."""
    deliveries = set()
    pages: dict[tuple[str, str], list[str]] = {}
    for row in data['workflow_seq_inbox_deliveries']:
        budget.step()
        body = actual.get(row['notification_id'])
        _require(row['notification_id'] in handled or
                 (body is not None and body['initiator_task_id'] == row['initiator_task_id']),
                 'initiator_delivery_conflict')
        deliveries.add((row['initiator_task_id'], row['session_id'], row['notification_id']))
        pages.setdefault((row['initiator_task_id'], row['session_id']), []).append(row['notification_id'])
    _require(all(len(ids) <= 32 for ids in pages.values()), 'initiator_page_bounds')
    expected_consumed = set()
    descriptors = None
    if cumulative_writer and len(data['workflow_seq_consumption_receipts']) > 1:
        budget.reserve(512)
        descriptors = {}
    for row in data['workflow_seq_consumption_receipts']:
        with budget.record():
            control = None
            if controls is not None:
                budget.work(3)  # lookup, selection and removal on a miss
                control = controls.get(row['result_id'])
            value, receipt = _receipt_value(conn, row, pages.get((row['initiator_task_id'], row['session_id']), []),
                                            budget, descriptors=descriptors,
                                            originals=rebriefs if control is not None else None)
            if control is not None and rebriefs is not None:
                if not _matches_rebrief(row, control, value, receipt, budget):
                    del rebriefs[row['result_id']]
            for key in receipt['consume_notifications']:
                _require((row['initiator_task_id'], row['session_id'], key) in deliveries, 'initiator_consume_not_delivered')
                expected_consumed.add((row['initiator_task_id'], key, row['session_id'], row['id']))
    _require({tuple(row[key] for key in ('initiator_task_id', 'notification_id', 'session_id', 'receipt_id'))
        for row in data['workflow_seq_consumed_notifications']} == expected_consumed, 'initiator_consumption_conflict')
    if check_effects is not None:
        _require(len(data['workflow_seq_consumption_receipts']) == 1, 'initiator_receipt_conflict')
        check_effects(row, value, receipt['effects'])
    return expected_consumed


def validate_source_outer(conn: sqlite3.Connection, run: dict, rows: list[dict], budget: _ReadBudget, *,
                          targeted: bool = False) -> None:
    """A source outer record retains its native source meaning, never a SID page."""
    _require(len(rows) <= 1, 'initiator_source_outer_conflict')
    for row in rows:
        value = _decode(_hashed(row['evidence_bytes'], row['evidence_digest']), budget)
        _require(row['kind'] == 'outer' and row['visit_id'] is None and value.keys() == {
            'format', 'invocation_id', 'task_id', 'principal', 'session_id', 'result_id', 'positive', 'cause'}
            and value['format'] == 'workflow-sequential-source-outer@2'
            and (value['task_id'], value['principal'], value['session_id'], value['result_id']) ==
                (run['source_task_id'], run['source_principal'], run['source_session_id'], run['source_result_id'])
            and type(value['invocation_id']) is str and bool(value['invocation_id'])
            and type(value['positive']) is bool and value['cause'] == (None if value['positive'] else 'source_outer_unsettled')
            and _bytes(value) == row['evidence_bytes'], 'initiator_source_outer_conflict')
        _require(source_owner(conn, run, targeted=targeted), 'initiator_source_outer_conflict')


def source_released(conn: sqlite3.Connection, run: dict) -> bool:
    from runtime.workflows.sequential_dispatch import _evidence
    body = _evidence(conn, run['id'], None, 'outer')
    return body is not None and body.get('positive') is True


def settle_source_runs(dispatcher: Any, invocation: Any, *, failed: bool, cleanup: Any,
                       native_entry: dict | None, close_disposition: dict | None,
                       release_disposition: dict | None) -> None:
    """Commit original batch proofs, then validate and publish separately."""
    from runtime.workflows.sequential_dispatch import _evidence
    from runtime.workflows.sequential_proof import source_outer_proofs
    org = dispatcher.org
    selected = source_outer_proofs(dispatcher, invocation, failed=failed, cleanup=cleanup,
        native_entry=native_entry, close_disposition=close_disposition, release_disposition=release_disposition)
    from runtime.workflows.sequential_refusals import RolledBackRefusal, report, rollback_refusals
    from runtime.workflows.sequential_refusals import observe_refusals
    with observe_refusals(org.db, 'proof_seam', source_task_id=invocation.task.id):
        try:
            from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
            if fence_terminal_source(org, invocation.task.id, settlement=True):
                return
            if not selected:
                return
            budget = _ReadBudget()
            ready = []
            with rollback_refusals(org.db, dispatcher._writer()) as conn, _sql_budget(conn, budget):
                from runtime.workflows.sequential_source_history import session_mode
                _, narrow = session_mode(conn, budget)
                _audience(conn, invocation.task.id, invocation.agent, invocation.session_id, budget, current=False, targeted=narrow)
                positive = False
                from runtime.workflows.sequential_source_questions import RUN_COLUMNS
                from runtime.workflows.sequential_engine import _engine_rows
                for run_id in selected:
                    runs = (_engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,), columns=RUN_COLUMNS)
                        if narrow else _rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,)))
                    _require(len(runs) == 1, 'initiator_source_outer_conflict')
                    run = runs[0]
                    _result(conn, run['source_result_id'], invocation.task.id, invocation.agent, invocation.session_id, budget)
                    proof = _evidence(conn, run_id, None, 'outer')
                    _require(proof is not None, 'initiator_source_outer_conflict')
                    positive = positive or proof['positive']
                    if proof['positive'] and run['state'] == 'running' and run['progress'] == 'queued':
                        visit = _rows(conn, 'workflow_seq_visits', budget, 'id=?', (run['active_visit_id'],))[0]
                        _require(visit['state'] == 'queued' and visit['session_id'] is None, 'initiator_source_outer_conflict')
                        ready.append(visit['task_id'])
                if positive:
                    _audience(conn, invocation.task.id, invocation.agent, invocation.session_id, budget, current=True, targeted=narrow)
                _validate_write(conn, org.slug, budget, source_id=invocation.task.id,
                    batch_runs=selected if narrow else None)
        except RolledBackRefusal as exc:
            report(exc, db=org.db, run_ids=selected)
            return
    # Every proof commits before publication. Recovery replays the durable outbox;
    # queue insertion never acknowledges the source's inbox.
    for task_id in ready:
        dispatcher.notify_queued(task_id, org.orchestrator._queue)


def finish_cancel_and_wake_uncommitted(conn: sqlite3.Connection, db: Any, *, org_slug: str,
        run: dict, compiled: Any, authority: Any, capture: Any) -> str:
    """Keep S4a's finish bytes intact; its member inbox FK is deferred like Held."""
    from runtime.workflows.sequential_control import finish_cancellation_uncommitted
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        visits = _rows(conn, 'workflow_seq_visits', budget, 'run_id=?', (run['id'],))
        event = dict(id=_id('event', run['id'], str(run['event_count'] + 1)),
            kind='cancellation_finished', sequence=run['event_count'] + 1,
            source_visit_id=None, source_result_id=None)
        raw = _bytes(dict(visit_id=run['active_visit_id']))
        event.update(event_bytes=raw, event_digest=hashlib.sha256(raw).hexdigest())
        conn.execute('PRAGMA defer_foreign_keys=ON')
        wake_uncommitted(conn, run, event, compiled, {row['id']: row for row in visits}, budget)
    event_id = finish_cancellation_uncommitted(conn, db, org_slug=org_slug, run_id=run['id'],
        expected_cas=run['cas'], compiled=compiled, authority=authority, capture=capture)
    budget.check()
    return event_id
