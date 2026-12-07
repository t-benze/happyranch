"""Run-local dependencies for the incremental report-only semantic replay."""
from __future__ import annotations

import hashlib
import sqlite3

from runtime.workflows.sequential_history import _ReadBudget, _native_rows, _outputs, _require
from runtime.workflows.sequential_task_history import _data_types
from runtime.workflows.sequential_run_validation import (
    _generic_admission_pins, _generic_control_replay, _original_pins, _read_selected,
)

TABLES = ('assignments', 'visits', 'outbox', 'outputs', 'evidence', 'controls', 'node_counters')


def _digest(run: dict, data: dict, conn: sqlite3.Connection, budget: _ReadBudget) -> str:
    """Pin mutable run/dependency projections across fresh page snapshots."""
    digest = hashlib.sha256()
    def add(value: object) -> None:
        raw = repr(value).encode('utf8')
        budget.reserve(2 * len(raw) + 512)
        digest.update(raw)
    add(run)
    for table in sorted(data):
        add(table)
        for row in sorted(data[table], key=lambda item: item.get('id', item.get('node_id'))):
            add(row)
    visits, controls, evidence = (data['workflow_seq_' + key] for key in ('visits', 'controls', 'evidence'))
    task_ids = {run['source_task_id'], run['carrier_task_id']} | {row['task_id'] for row in visits}
    columns = ('parent_task_id', 'assigned_agent', 'team', 'task_type', 'status', 'current_session_id',
               'completed_at', 'brief', 'model_override', 'reasoning_effort_override', 'override_source')
    for key in sorted(task_ids):
        add((key, _native_rows(conn, 'tasks', columns, (('text', 'null'),) * len(columns), key, budget)))
    results = {run['source_result_id']} | {row['result_id'] for row in visits + evidence} | {
        row['actor_result_id'] for row in controls}
    columns = ('task_id', 'agent', 'session_id', 'status', 'output_summary', 'decision_json')
    for key in sorted(results - {None}):
        add((key, _native_rows(conn, 'task_results', columns, (('text', 'null'),) * len(columns), key, budget)))
    return digest.hexdigest()


def replay_page(conn: sqlite3.Connection, metadata: dict, run: dict, events: list[dict],
                mark: dict, budget: _ReadBudget, *, complete: bool) -> dict:
    """Never call complete replay on a prefix; never recompute reduced events."""
    compiled, settings, snapshot = _original_pins(conn, metadata, org_slug=run['org_slug'],
        definition_id=run['definition_id'], settings_id=run['settings_id'], budget=budget)
    resolved = _generic_admission_pins(org_slug=run['org_slug'], run=run, compiled=compiled,
        settings=settings, snapshot=snapshot, budget=budget)
    data = {'workflow_seq_' + name: _read_selected(conn, metadata, 'workflow_seq_' + name,
        budget, 'run_id=?', (run['id'],)) for name in TABLES}
    _data_types(data, budget)
    stable = _digest(run, data, conn, budget)
    if mark.get('closure') is not None and mark['closure'] != stable:
        from runtime.workflows.sequential_logical_audit import PageFailure
        raise PageFailure({}, 'incomplete_run_changed')
    mark['closure'] = stable
    _require(run['epoch'] is None and run['content_returns'] is None, 'audit_generic_projection')
    visits = {row['id']: row for row in data['workflow_seq_visits']}
    _outputs(data, visits, {run['id']: run}, {run['definition_id']: compiled}, budget)
    data['workflow_seq_events'] = events
    state = _generic_control_replay(conn, org_slug=run['org_slug'], run=run, compiled=compiled,
        data=data, resolved=resolved, budget=budget, targeted_ownership=True,
        continuation=mark.get('replay'), complete=complete, checkpoint=True)
    if complete:
        expected = ({node.id for node in compiled.definition.nodes} if state['decision'] is not None else
            {visits[row['new_visit_id']]['node_id'] for row in data['workflow_seq_controls']
             if row['new_visit_id'] is not None})
        _require({row['node_id'] for row in data['workflow_seq_node_counters']} == expected,
                 'audit_counter_missing')
    # Wake identity/completeness is checked against the very events just reduced.
    from runtime.workflows.sequential_initiator import validate_run_inbox
    members = _read_selected(conn, metadata, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
    ids = tuple(row['id'] for row in events)
    inbox = _read_selected(conn, metadata, 'workflow_seq_inbox', budget,
        'event_id IN (' + ','.join('?' for _ in ids) + ')', ids)
    validate_run_inbox(dict(workflow_seq_source_memberships=members, workflow_seq_inbox=inbox),
        {run['id']: run}, visits, {row['id']: row for row in events}, {run['definition_id']: compiled}, budget)
    mark['replay'] = state
    return mark
