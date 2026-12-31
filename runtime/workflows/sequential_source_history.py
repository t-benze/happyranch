"""Bounded source-session notification custody, outside run cancellation replay."""
from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING
from dataclasses import dataclass

from runtime.workflows.sequential_history import _ReadBudget, _decode, _definitions, _hashed, _require
from runtime.workflows.sequential_run_validation import _read_selected, _selected_layout, _selected_rows


if TYPE_CHECKING:
    from runtime.models import TaskRecord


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


@dataclass(frozen=True)
class _ValidatedPage:
    connection: sqlite3.Connection
    budget: _ReadBudget
    org_slug: str
    source: str
    session: str
    wait_id: str
    principal: str
    ordered_keys: tuple[str, ...]
    notifications: dict[str, dict]
    handled: frozenset[str]
    observed_spend: bool
    ordinary_wake: bool


def _ordinary_candidates(conn: sqlite3.Connection, source: str, principal: str, session: str,
                         page: tuple[str, ...], budget: _ReadBudget) -> tuple[int | None, list[str]]:
    """Locate the first possible skip. The native selection alone grants none."""
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_initiator import native_decision

    results = _engine_rows(conn, 'task_results', budget, 'task_id=? AND agent=? AND session_id=?',
                           (source, principal, session), columns=('id', 'status', 'decision_json'))
    budget.step()
    if len(results) != 1 or results[0]['status'] != 'completed' or not results[0]['decision_json']:
        return None, []
    result = results[0]
    budget.reserve(256 + 4 * len(result['decision_json']) + 16 * len(page))
    command = native_decision(result['decision_json'].encode('utf8'), budget)
    if command.get('action') not in ('workflow_start', 'workflow_control', 'workflow_wait'):
        return None, []
    if 'consume_notifications' in command:
        keys = command['consume_notifications']
        if type(keys) is not list or len(keys) > 32:
            return None, []
    else:
        budget.work(len(page) * len(page).bit_length())
        keys = sorted(page)
    return result['id'], keys


def validate_session(conn: sqlite3.Connection, metadata: dict, org_slug: str,
                     source: str, session: str, budget: _ReadBudget, *,
                     result_id: int | None = None,
                     capture_page: bool = False,
                     prior_page: _ValidatedPage | None = None,
                     ordinary_wake: bool = False) -> _ValidatedPage | None:
    """Authenticate the whole delivered page and exact receipt's consumed set.

    No filtering to one run, no source lifetime replay and no cancellation H.
    Each notification derives from its immutable event, visit, definition and
    source membership; only these keys are acquired, never the run's history.
    """
    from runtime.workflows.sequential_initiator import (
        _bytes, _receipt_value, _validate_receipt_effects, _wake_body, validate_run_pending, validate_session_history,
    )
    from runtime.workflows.sequential_task_history import _data_types, _foreign_keys

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    data = {table: [] for table in ('workflow_seq_inbox', 'workflow_seq_inbox_deliveries',
        'workflow_seq_consumption_receipts', 'workflow_seq_consumed_notifications')}
    deliveries = read('workflow_seq_inbox_deliveries', 'initiator_task_id=? AND session_id=?', (source, session))
    _require(len(deliveries) <= 32, 'initiator_page_bounds')
    ordered_keys = ()
    if capture_page or prior_page is not None:
        budget.reserve(128 + 64 * len(deliveries))
        ordered_keys = tuple(row['notification_id'] for row in deliveries)
    if ordinary_wake:
        _require(capture_page and prior_page is None and result_id is None, 'initiator_delivery_conflict')
    if prior_page is not None:
        _require(conn.in_transaction and conn is prior_page.connection and budget is prior_page.budget
                 and (org_slug, source, session) == (prior_page.org_slug, prior_page.source, prior_page.session),
                 'initiator_delivery_conflict')
        budget.work(len(ordered_keys))
        _require(ordered_keys == prior_page.ordered_keys, 'initiator_delivery_conflict')
    data['workflow_seq_inbox_deliveries'] = deliveries
    if result_id is not None:
        receipts = read('workflow_seq_consumption_receipts', 'result_id=?', (result_id,))
        _require(len(receipts) == 1, 'initiator_receipt_conflict')
        data['workflow_seq_consumption_receipts'] = receipts
        for receipt in receipts:
            _require((receipt['initiator_task_id'], receipt['session_id']) == (source, session),
                'initiator_receipt_conflict')
            if prior_page is not None:
                budget.step()
                _require(receipt['principal'] == prior_page.principal, 'initiator_receipt_conflict')
            for delivery in deliveries:
                consumed = read('workflow_seq_consumed_notifications',
                    'initiator_task_id=? AND notification_id=?', (source, delivery['notification_id']))
                if prior_page is not None:
                    for spend in consumed:
                        budget.step()
                        current = spend['session_id'] == session and spend['receipt_id'] == receipt['id']
                        other = spend['session_id'] != session and spend['receipt_id'] != receipt['id']
                        _require(current or (other and not prior_page.ordinary_wake),
                                 'initiator_consumption_conflict')
                data['workflow_seq_consumed_notifications'].extend(row for row in consumed
                    if row['receipt_id'] == receipt['id'])
            if prior_page is not None:
                by_receipt = read('workflow_seq_consumed_notifications',
                    'initiator_task_id=? AND receipt_id=?', (source, receipt['id']))
                by_delivery = data['workflow_seq_consumed_notifications']
                keys = ('initiator_task_id', 'notification_id', 'session_id', 'receipt_id')
                budget.work(4 * (len(by_receipt) + len(by_delivery)))
                budget.reserve(128 * (len(by_receipt) + len(by_delivery)))
                _require({tuple(row[key] for key in keys) for row in by_receipt}
                         == {tuple(row[key] for key in keys) for row in by_delivery},
                         'initiator_consumption_conflict')
    waits = read('workflow_seq_source_wait_sets', 'source_task_id=?', (source,))
    _require(len(waits) == 1 and waits[0]['org_slug'] == org_slug, 'initiator_wait_set_conflict')
    if prior_page is not None:
        _require((waits[0]['id'], waits[0]['source_principal']) == (prior_page.wait_id, prior_page.principal),
                 'initiator_wait_set_conflict')
    actual = {} if prior_page is None else prior_page.notifications
    handled = set()
    candidates = None
    observed_spend = False
    if ordinary_wake:
        budget.reserve(256 + 128 * len(deliveries))
    if capture_page:
        # The selected layout already paid for this exact ordered xinfo.
        budget.work(3)
        budget.reserve(1024)
    for delivery in deliveries:
        rows = read('workflow_seq_inbox', 'initiator_task_id=? AND notification_id=?',
            (source, delivery['notification_id']))
        _require(len(rows) == 1, 'initiator_delivery_conflict')
        row = rows[0]
        data['workflow_seq_inbox'].append(row)
        if prior_page is not None:
            continue
        if ordinary_wake:
            # Spends are independent evidence, including when a selected spend
            # is missing. Do not let a later receipt mask an earlier visit fault.
            spends = read('workflow_seq_consumed_notifications',
                          'initiator_task_id=? AND notification_id=?', (source, delivery['notification_id']))
            budget.work(1 + len(spends))
            observed_spend = observed_spend or bool(spends)
            principal = waits[0]['source_principal']
            if candidates is None:
                candidate_id, candidates = _ordinary_candidates(conn, source, principal, session, ordered_keys, budget)
            key = delivery['notification_id']
            budget.work(len(candidates))
            if key in candidates:
                if not handled:
                    receipts = read('workflow_seq_consumption_receipts', 'result_id=?', (candidate_id,))
                    _require(len(receipts) == 1 and
                             (receipts[0]['initiator_task_id'], receipts[0]['principal'], receipts[0]['session_id'])
                             == (source, principal, session), 'initiator_receipt_conflict')
                    budget.reserve(256 + 16 * len(ordered_keys))
                    _, saved = _receipt_value(conn, receipts[0], list(ordered_keys), budget)
                    budget.work(len(candidates))
                    _require(saved['consume_notifications'] == candidates, 'initiator_receipt_conflict')
                    for selected in candidates:
                        budget.work(len(ordered_keys))
                        _require(selected in ordered_keys, 'initiator_consume_not_delivered')
                budget.work(3)
                _require(row['initiator_principal'] == waits[0]['source_principal'], 'initiator_wake_conflict')
                handled.add(key)
                continue
    if prior_page is None:
        notices = [row for row in data['workflow_seq_inbox'] if row['notification_id'] not in handled]
        actual = _verified_notices(conn, metadata, org_slug, source, notices, budget, wait=waits[0])
    _data_types(data, budget)
    for table, rows in data.items():
        _foreign_keys(conn, table, rows, budget, schema_budget=budget)
    if ordinary_wake:
        handled_keys = frozenset(handled)
    elif prior_page is not None:
        handled_keys = prior_page.handled
    else:
        handled_keys = frozenset()
    if prior_page is not None and prior_page.ordinary_wake:
        def check_effects(row: dict, value: dict, effects: dict) -> None:
            _validate_receipt_effects(conn, org_slug, waits[0]['id'], row, value, effects, budget)
    else:
        check_effects = None
    validate_session_history(conn, data, actual, budget, handled=handled_keys, check_effects=check_effects)
    validate_run_pending(conn, data, budget)
    if capture_page:
        return _ValidatedPage(conn, budget, org_slug, source, session,
                              waits[0]['id'], waits[0]['source_principal'], ordered_keys, actual,
                              handled_keys, observed_spend, ordinary_wake)
    return None


def retained_wait_cursor(conn: sqlite3.Connection, metadata: dict, audience: dict,
                         predecessor: TaskRecord, session: str, budget: _ReadBudget) -> str | None:
    """Only the immediately preceding committed wait can advance delivery."""
    from runtime.models import NextStep
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_initiator import native_decision

    source, principal = audience['source_task_id'], audience['source_principal']
    prior = predecessor.current_session_id
    _require((predecessor.id, predecessor.assigned_agent) == (source, principal)
        and prior != session, 'initiator_identity_conflict')
    if prior is None:
        return None
    results = _engine_rows(conn, 'task_results', budget, 'task_id=? AND agent=? AND session_id=?',
        (source, principal, prior), columns=('id', 'status', 'decision_json'))
    _require(len(results) <= 1, 'initiator_result_invalid')
    if not results or results[0]['decision_json'] is None:
        return None
    result = results[0]
    decision = native_decision(result['decision_json'].encode('utf8'), budget)
    if decision.get('action') != 'workflow_wait':
        return None
    _require(result['status'] == 'completed' and predecessor.status == 'in_progress'
        and predecessor.block_kind == 'delegated', 'initiator_session_conflict')
    decision.pop('_manager_self_evaluation', None)
    try:
        NextStep.model_validate(decision)
    except ValueError:
        _require(False, 'initiator_decision_conflict')

    # The fallback validates the complete source including this receipt before
    # the admission writer commits. Eligible storage validates just these keys.
    if metadata:
        validate_session(conn, metadata, audience['org_slug'], source, prior, budget, result_id=result['id'])
    receipts = _engine_rows(conn, 'workflow_seq_consumption_receipts', budget, 'result_id=?',
        (result['id'],), columns=('initiator_task_id', 'principal', 'session_id', 'receipt_bytes', 'receipt_digest'))
    _require(len(receipts) == 1 and (receipts[0]['initiator_task_id'], receipts[0]['principal'],
        receipts[0]['session_id']) == (source, principal, prior), 'initiator_receipt_conflict')
    receipt = _decode(_hashed(receipts[0]['receipt_bytes'], receipts[0]['receipt_digest']), budget)
    _require(receipt.get('effects') == {'action': 'workflow_wait'}, 'initiator_effects_invalid')
    deliveries = _engine_rows(conn, 'workflow_seq_inbox_deliveries', budget,
        'initiator_task_id=? AND session_id=?', (source, prior), columns=('notification_id',))
    keys = {row['notification_id'] for row in deliveries}
    _require(len(keys) == len(deliveries) <= 32, 'initiator_page_bounds')
    retained = keys.difference(decision.get('consume_notifications', keys))
    # Unlike historical replay, no later receipt may already own a retained key.
    for key in retained:
        budget.step()
        budget.reserve(64)
        _require(conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications '
            'WHERE initiator_task_id=? AND notification_id=?', (source, key)).fetchone() is None,
            'initiator_consumption_conflict')
    return max(keys) if retained and len(keys) == 32 else None


def _verified_notices(conn: sqlite3.Connection, metadata: dict, org_slug: str,
                      source: str, notices: list[dict], budget: _ReadBudget,
                      *, wait: dict | None = None) -> dict:
    """Authenticate inbox bodies independently of delivery or consumption."""
    from runtime.workflows.sequential_initiator import _bytes, _wake_body
    from runtime.workflows.sequential_task_history import _data_types, _foreign_keys

    def read(table: str, where: str, args: tuple) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, where, args)

    waits = [wait] if wait is not None else read('workflow_seq_source_wait_sets', 'source_task_id=?', (source,))
    _require(len(waits) == 1 and waits[0]['org_slug'] == org_slug, 'initiator_wait_set_conflict')
    from runtime.workflows.sequential_source_questions import RUN_COLUMNS

    # Both pages share one finite ledger. Reuse the exact schema already
    # matched in this snapshot and check each dependency's FKs by table.
    layout = metadata['workflow_seq_runs']
    columns = tuple(field[1] for field in layout if field[1] in RUN_COLUMNS)
    _require(set(columns) == set(RUN_COLUMNS), 'selected_columns_invalid')
    dependencies = dict(workflow_seq_runs=[], workflow_seq_events=[], workflow_seq_source_memberships=[],
        workflow_seq_definitions=[], workflow_seq_visits=[])
    budget.reserve(1024 + 256 * len(notices))
    compiled = {}
    actual = {}
    for row in notices:
        run = list(_selected_rows(conn, 'workflow_seq_runs', layout, budget,
            where='id=?', args=(row['run_id'],), columns=columns))
        event = read('workflow_seq_events', 'id=?', (row['event_id'],))
        member = read('workflow_seq_source_memberships', 'run_id=?', (row['run_id'],))
        _require(len(run) == len(event) == len(member) == 1
            and run[0]['org_slug'] == org_slug and run[0]['engine_version'] == 2
            and run[0]['source_task_id'] == source and event[0]['run_id'] == run[0]['id']
            and run[0]['source_principal'] == waits[0]['source_principal']
            and member[0]['wait_set_id'] == waits[0]['id']
            and (member[0]['source_task_id'], member[0]['source_result_id'], member[0]['start_operation_key']) ==
                (source, run[0]['source_result_id'], run[0]['start_operation_key']), 'initiator_membership_conflict')
        pin = run[0]['definition_id']
        if pin not in compiled:
            definition = read('workflow_seq_definitions', 'id=?', (pin,))
            compiled.update(_definitions(conn, dict(workflow_seq_definitions=definition), budget, org_slug))
            _require(pin in compiled, 'run_pin_invalid')
            dependencies['workflow_seq_definitions'].extend(definition)
        body = _decode(_hashed(event[0]['event_bytes'], event[0]['event_digest']), budget)
        visit_id = event[0]['source_visit_id'] or body.get('visit_id')
        visits = read('workflow_seq_visits', 'id=?', (visit_id,))
        _require(len(visits) == 1 and visits[0]['run_id'] == run[0]['id'], 'initiator_wake_visit_conflict')
        dependencies['workflow_seq_runs'].extend(run)
        dependencies['workflow_seq_events'].extend(event)
        dependencies['workflow_seq_source_memberships'].extend(member)
        dependencies['workflow_seq_visits'].extend(visits)
        expected = _wake_body(run[0], event[0], compiled[run[0]['definition_id']],
            {visits[0]['id']: visits[0]}, budget)
        notification = _decode(_hashed(row['notification_bytes'], row['notification_digest']), budget)
        _require(len(row['notification_bytes']) <= 16384 and notification == expected
            and row['notification_bytes'] == _bytes(notification)
            and row['notification_id'] == notification['notification_id']
            and row['initiator_principal'] == run[0]['source_principal'], 'initiator_wake_conflict')
        actual[row['notification_id']] = notification
    _data_types(dependencies, budget)
    for table, selected in dependencies.items():
        if selected:
            _foreign_keys(conn, table, selected, budget, schema_budget=budget)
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
