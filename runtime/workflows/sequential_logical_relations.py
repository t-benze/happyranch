"""Historical relation observations for the report-only paged audit."""
from __future__ import annotations

import sqlite3

from runtime.workflows.sequential_history import _ReadBudget, _decode, _hashed, _require
from runtime.workflows.sequential_run_validation import _read_selected


def receipt_row(conn: sqlite3.Connection, metadata: dict, org: str, domain: str,
                row: dict, budget: _ReadBudget) -> None:
    """Both receipt->complete consumed set and consumed->original receipt."""
    from runtime.workflows.sequential_source_history import validate_session
    from runtime.workflows.sequential_initiator import validate_session_history

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    receipts = ([row] if domain == 'consumption_receipts' else
        read('workflow_seq_consumption_receipts', 'id=?', (row['receipt_id'],)))
    _require(len(receipts) == 1, 'audit_receipt_missing')
    receipt = receipts[0]
    source, session = receipt['initiator_task_id'], receipt['session_id']
    # The original validator authenticates native result/decision, wake bodies,
    # source membership and exact immutable SID page on this same meter/snapshot.
    validate_session(conn, metadata, org, source, session, budget, result_id=receipt['result_id'])
    deliveries = read('workflow_seq_inbox_deliveries',
        'initiator_task_id=? AND session_id=?', (source, session))
    actual = {}
    for delivery in deliveries:
        inbox = read('workflow_seq_inbox', 'initiator_task_id=? AND notification_id=?',
                     (source, delivery['notification_id']))
        _require(len(inbox) == 1, 'audit_delivery_missing')
        actual[delivery['notification_id']] = _decode(
            _hashed(inbox[0]['notification_bytes'], inbox[0]['notification_digest']), budget)
    # Unlike the act-local validator's delivered-key probes, select ALL rows
    # naming this receipt: a corrupt extra key outside its page must be found.
    consumed = read('workflow_seq_consumed_notifications', 'receipt_id=?', (receipt['id'],))
    expected = validate_session_history(conn, dict(workflow_seq_inbox_deliveries=deliveries,
        workflow_seq_consumption_receipts=receipts, workflow_seq_consumed_notifications=consumed), actual, budget)
    if domain == 'consumed_notifications':
        _require(tuple(row[key] for key in ('initiator_task_id', 'notification_id', 'session_id', 'receipt_id'))
                 in expected, 'audit_consumed_extra')


def settings_row(conn: sqlite3.Connection, metadata: dict, org: str, domain: str,
                 row: dict, budget: _ReadBudget) -> None:
    """Keyed predecessor closure plus exact original operations, both ways."""
    from runtime.workflows.sequential_run_validation import _original_pins
    settings = ([row] if domain == 'settings' else _read_selected(conn, metadata,
        'workflow_seq_settings', budget, 'id=?', (row['settings_id'],)))
    _require(len(settings) == 1, 'audit_settings_missing')
    setting = settings[0]
    _original_pins(conn, metadata, org_slug=org, definition_id=setting['definition_id'],
                   settings_id=setting['id'], budget=budget)
    generation = setting['generation']
    _require(type(generation) is int and generation >= 1, 'audit_settings_generation')
    if generation > 1:
        # The unique (org, definition identity, generation) key makes every
        # predecessor probe bounded. No lifetime receipt/settings acquisition.
        budget.step()
        _require(conn.execute('SELECT 1 FROM workflow_seq_settings WHERE org_slug=? '
            'AND definition_identity=? AND generation=?',
            (org, setting['definition_identity'], generation - 1)).fetchone() is not None,
            'audit_settings_generation_gap')


def source_row(conn: sqlite3.Connection, metadata: dict, org: str, domain: str,
               row: dict, budget: _ReadBudget) -> None:
    """Wait/member/run directions meet at one complete original native batch."""
    from runtime.infrastructure.workflow_task_ownership import selected_owner
    from runtime.workflows.sequential_initiator import validate_batch_history
    from runtime.workflows.sequential_history import _result
    from runtime.workflows.sequential_run_validation import _original_pins
    from runtime.workflows.sequential_task_history import _data_types

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    if domain == 'source_wait_sets':
        # A lifetime-sized wait set is NOT acquired. One member witnesses its
        # nonemptiness; the membership domain separately checks every member.
        members = read('workflow_seq_source_memberships',
            'rowid IN (SELECT rowid FROM workflow_seq_source_memberships WHERE wait_set_id=? LIMIT 1)', (row['id'],))
        _require(len(members) == 1, 'audit_wait_empty')
        selected = read('workflow_seq_runs', 'id=?', (members[0]['run_id'],))
    elif domain == 'source_memberships':
        selected = read('workflow_seq_runs', 'id=?', (row['run_id'],))
    else:
        selected = [row]
    _require(len(selected) == 1 and selected[0]['engine_version'] == 2, 'audit_source_run_missing')
    run = selected[0]
    waits = read('workflow_seq_source_wait_sets', 'source_task_id=?', (run['source_task_id'],))
    members = read('workflow_seq_source_memberships', 'run_id=?', (run['id'],))
    if not waits and not members and domain == 'runs':
        # Same explicit legacy singleton boundary as source_owner/complete replay.
        _require(selected_owner(conn, run['source_task_id'], org, targeted=True) == ('legacy', None, None),
                 'audit_source_membership_missing')
        return
    _require(len(waits) == len(members) == 1, 'audit_source_membership_missing')
    if domain == 'source_wait_sets':
        _require(waits == [row], 'audit_wait_conflict')
    headers = read('workflow_seq_runs', 'source_task_id=? AND source_result_id=?',
                   (run['source_task_id'], run['source_result_id']))
    _require(1 <= len(headers) <= 8, 'audit_batch_bounds')
    keys = tuple(header['id'] for header in headers)
    # Both lookup directions, including a corrupt extra member under the native
    # batch identity or a run member carrying a foreign source/result identity.
    members = read('workflow_seq_source_memberships',
        '(source_task_id=? AND source_result_id=?) OR run_id IN (' + ','.join('?' for _ in keys) + ')',
        (run['source_task_id'], run['source_result_id'], *keys))
    _require({member['run_id'] for member in members} == set(keys), 'audit_batch_membership_set')
    if domain == 'source_memberships':
        _require(row in members, 'audit_member_conflict')
    data = dict(workflow_seq_source_wait_sets=waits, workflow_seq_source_memberships=members)
    _data_types(dict(data, workflow_seq_runs=headers), budget)
    for header in headers:
        _result(conn, header['source_result_id'], header['source_task_id'],
                header['source_principal'], header['source_session_id'], budget)
        _original_pins(conn, metadata, org_slug=org, definition_id=header['definition_id'],
                       settings_id=header['settings_id'], budget=budget)
    validate_batch_history(conn, data, {header['id']: header for header in headers}, budget, org, targeted=True)


def delivery_row(conn: sqlite3.Connection, metadata: dict, org: str,
                 row: dict, budget: _ReadBudget) -> None:
    """Every retained SID page, including those never consumed by a result."""
    from runtime.workflows.sequential_source_history import validate_session
    validate_session(conn, metadata, org, row['initiator_task_id'], row['session_id'], budget)
