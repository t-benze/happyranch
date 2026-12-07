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
