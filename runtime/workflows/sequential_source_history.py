"""Bounded source-session notification custody, outside run cancellation replay."""
from __future__ import annotations

import logging
import sqlite3

from runtime.workflows.sequential_history import _ReadBudget, _decode, _definitions, _hashed, _require
from runtime.workflows.sequential_run_validation import _read_selected, _selected_layout


def session_mode(conn: sqlite3.Connection, budget: _ReadBudget) -> tuple[dict, bool]:
    from runtime.workflows.sequential_run_read_set import use_run_read_set
    # Negative qualification keeps the original source reader and its ledgers;
    # do not add a second full schema read to classic/operational fallbacks.
    budget.step()
    pending = conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_seq_pending'").fetchone()
    if pending is None or not use_run_read_set(conn, True, budget):
        return {}, False
    metadata = _selected_layout(conn, budget)
    _require('workflow_seq_pending' in metadata, 'selected_layout_mismatch')
    return metadata, True


def pending_key(conn: sqlite3.Connection, metadata: dict, source: str, key: str,
                budget: _ReadBudget) -> None:
    """A work-list key grants no delivery authority; preserve the original facts."""
    inbox = _read_selected(conn, metadata, 'workflow_seq_inbox', budget,
        'initiator_task_id=? AND notification_id=?', (source, key))
    consumed = _read_selected(conn, metadata, 'workflow_seq_consumed_notifications', budget,
        'initiator_task_id=? AND notification_id=?', (source, key))
    if len(inbox) != 1 or consumed:
        # An integrity event survives the caller's rollback. Never log stored
        # payloads or exception text, and do not disable the source or org.
        logging.getLogger('happyranch.workflows.sequential_settlement').warning(
            'workflow_pending_integrity source_task_id=%s cause=history_invalid', source)
        _require(False, 'initiator_pending_conflict')


def validate_session(conn: sqlite3.Connection, metadata: dict, org_slug: str,
                     source: str, session: str, budget: _ReadBudget, *,
                     result_id: int | None = None) -> None:
    """Authenticate the whole delivered page and exact receipt's consumed set.

    No filtering to one run, no source lifetime replay and no cancellation H.
    Each notification derives from its immutable event, visit, definition and
    source membership; only these keys are acquired, never the run's history.
    """
    from runtime.workflows.sequential_initiator import (
        validate_run_pending, validate_session_history,
    )
    from runtime.workflows.sequential_task_history import _data_types, _foreign_keys

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    data = {table: [] for table in ('workflow_seq_inbox', 'workflow_seq_inbox_deliveries',
        'workflow_seq_consumption_receipts', 'workflow_seq_consumed_notifications')}
    deliveries = read('workflow_seq_inbox_deliveries', 'initiator_task_id=? AND session_id=?', (source, session))
    _require(len(deliveries) <= 32, 'initiator_page_bounds')
    data['workflow_seq_inbox_deliveries'] = deliveries
    if result_id is not None:
        receipts = read('workflow_seq_consumption_receipts', 'result_id=?', (result_id,))
        _require(len(receipts) == 1, 'initiator_receipt_conflict')
        data['workflow_seq_consumption_receipts'] = receipts
        for receipt in receipts:
            _require((receipt['initiator_task_id'], receipt['session_id']) == (source, session),
                'initiator_receipt_conflict')
            for delivery in deliveries:
                consumed = read('workflow_seq_consumed_notifications',
                    'initiator_task_id=? AND notification_id=?', (source, delivery['notification_id']))
                data['workflow_seq_consumed_notifications'].extend(row for row in consumed
                    if row['receipt_id'] == receipt['id'])
    for delivery in deliveries:
        rows = read('workflow_seq_inbox', 'initiator_task_id=? AND notification_id=?',
            (source, delivery['notification_id']))
        _require(len(rows) == 1, 'initiator_delivery_conflict')
        row = rows[0]
        data['workflow_seq_inbox'].append(row)
    actual = _verified_notices(conn, metadata, org_slug, source, data['workflow_seq_inbox'], budget)
    _data_types(data, budget)
    for table, rows in data.items():
        _foreign_keys(conn, table, rows, budget, schema_budget=budget)
    validate_session_history(conn, data, actual, budget)
    validate_run_pending(conn, data, budget)


def _verified_notices(conn: sqlite3.Connection, metadata: dict, org_slug: str,
                      source: str, notices: list[dict], budget: _ReadBudget) -> dict:
    """Authenticate inbox bodies independently of delivery or consumption."""
    from runtime.workflows.sequential_initiator import _bytes, _wake_body
    from runtime.workflows.sequential_task_history import _data_types, _foreign_keys

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    waits = read('workflow_seq_source_wait_sets', 'source_task_id=?', (source,))
    _require(len(waits) == 1 and waits[0]['org_slug'] == org_slug, 'initiator_wait_set_conflict')
    actual = {}
    for row in notices:
        from runtime.workflows.sequential_source_questions import RUN_COLUMNS
        from runtime.workflows.sequential_engine import _engine_rows
        run = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (row['run_id'],), columns=RUN_COLUMNS)
        event = read('workflow_seq_events', 'id=?', (row['event_id'],))
        member = read('workflow_seq_source_memberships', 'run_id=?', (row['run_id'],))
        _require(len(run) == len(event) == len(member) == 1
            and run[0]['org_slug'] == org_slug and run[0]['engine_version'] == 2
            and run[0]['source_task_id'] == source and event[0]['run_id'] == run[0]['id']
            and run[0]['source_principal'] == waits[0]['source_principal']
            and member[0]['wait_set_id'] == waits[0]['id']
            and (member[0]['source_task_id'], member[0]['source_result_id'], member[0]['start_operation_key']) ==
                (source, run[0]['source_result_id'], run[0]['start_operation_key']), 'initiator_membership_conflict')
        definition = read('workflow_seq_definitions', 'id=?', (run[0]['definition_id'],))
        compiled = _definitions(conn, dict(workflow_seq_definitions=definition), budget, org_slug)
        _require(run[0]['definition_id'] in compiled, 'run_pin_invalid')
        body = _decode(_hashed(event[0]['event_bytes'], event[0]['event_digest']), budget)
        visit_id = event[0]['source_visit_id'] or body.get('visit_id')
        visits = read('workflow_seq_visits', 'id=?', (visit_id,))
        _require(len(visits) == 1 and visits[0]['run_id'] == run[0]['id'], 'initiator_wake_visit_conflict')
        dependencies = dict(workflow_seq_runs=run, workflow_seq_events=event,
            workflow_seq_source_memberships=member, workflow_seq_definitions=definition,
            workflow_seq_visits=visits)
        _data_types(dependencies, budget)
        for table, selected in dependencies.items():
            _foreign_keys(conn, table, selected, budget, schema_budget=budget)
        expected = _wake_body(run[0], event[0], compiled[run[0]['definition_id']],
            {visits[0]['id']: visits[0]}, budget)
        notification = _decode(_hashed(row['notification_bytes'], row['notification_digest']), budget)
        _require(len(row['notification_bytes']) <= 16384 and notification == expected
            and row['notification_bytes'] == _bytes(notification)
            and row['initiator_principal'] == run[0]['source_principal'], 'initiator_wake_conflict')
        actual[row['notification_id']] = notification
    return actual


def pending_shutdown(conn: sqlite3.Connection, metadata: dict, org_slug: str,
                     source: str, budget: _ReadBudget) -> bool:
    """Probe beyond the immutable page without loading or delivering another page."""
    from runtime.workflows.sequential_initiator import _rows

    # Pending storage visits outstanding keys only. The compatibility reader
    # already validated the complete source and its consumed relation.
    candidates = ('workflow_seq_pending p CROSS JOIN workflow_seq_inbox i '
                  'ON i.initiator_task_id=p.initiator_task_id AND i.notification_id=p.notification_id'
                  if metadata else 'workflow_seq_inbox i')
    owner = 'p' if metadata else 'i'
    unconsumed = '' if metadata else (
        'AND NOT EXISTS (SELECT 1 FROM workflow_seq_consumed_notifications c '
        'WHERE c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id)')
    rows = _rows(conn, 'workflow_seq_inbox', budget,
        f'''initiator_task_id=? AND notification_id IN (
            SELECT i.notification_id FROM {candidates}
            CROSS JOIN workflow_seq_events e ON e.id=i.event_id
            CROSS JOIN workflow_seq_runs r ON r.id=i.run_id
            WHERE {owner}.initiator_task_id=? AND e.kind='cancellation_finished'
            AND r.terminal_outcome='failed' {unconsumed}
            LIMIT 1)''', (source, source))
    if not rows:
        return False
    if metadata:
        key = rows[0]['notification_id']
        pending_key(conn, metadata, source, key, budget)
        body = _verified_notices(conn, metadata, org_slug, source, rows, budget)[key]
        _require(body['notification_id'] == key and body['kind'] == 'cancellation_finished'
            and body['terminal_outcome'] == 'failed', 'initiator_wake_conflict')
    return True
