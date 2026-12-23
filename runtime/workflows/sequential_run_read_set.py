"""One transaction-local cancellation read set for run-owned writes.

Complete, mixed, settings and retained readers keep their original selection.
This selects data, never authority or a reusable integrity conclusion.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from runtime.infrastructure.workflow_sequential_schema import sequential_tables
from runtime.workflows.sequential_cancel_clock import CancellationClock
from runtime.workflows.sequential_history import _ReadBudget, _require
from runtime.workflows.sequential_run_validation import _read_selected, _selected_rows


@dataclass
class _Choice:
    connection: sqlite3.Connection
    clock: CancellationClock
    selected: bool | None = None


_choice: ContextVar[_Choice | None] = ContextVar('workflow_run_read_choice', default=None)


@contextmanager
def run_read_scope(conn: sqlite3.Connection) -> Iterator[CancellationClock]:
    """Keep the compatibility choice inside its original writer transaction.

    Admission and dispatch transaction owners enter after BEGIN and leave before
    commit/rollback. Nested validators reuse only this selection; every replay,
    native check and authority check still executes on its original meter.
    """
    _require(conn.in_transaction, 'task_history_requires_snapshot')
    enclosing = _choice.get()
    if enclosing is not None and enclosing.connection is conn:
        yield enclosing.clock
        return
    clock = CancellationClock(conn)
    token = _choice.set(_Choice(conn, clock))
    try:
        yield clock
    finally:
        _choice.reset(token)


def current_cancellation_clock() -> CancellationClock:
    """Capture the writer's clock on entry to its transaction scope."""
    scope = _choice.get()
    _require(scope is not None and scope.connection.in_transaction, 'cancellation_clock_conflict')
    return scope.clock


def cancellation_clock(conn: sqlite3.Connection) -> CancellationClock:
    clock = current_cancellation_clock()
    _require(clock.conn is conn, 'cancellation_clock_conflict')
    return clock


def use_run_read_set(conn: sqlite3.Connection, pending: bool, budget: _ReadBudget) -> bool:
    """Choose once from recognized layout and indexed operational facts.

    No caught failure selects compatibility. Dormant catalog seeds do not count
    as operational rows. Empty retained tables use their first key, not a scan
    over current sequential/native history.
    """
    _require(conn.in_transaction, 'task_history_requires_snapshot')
    scope = _choice.get()
    if scope is not None and scope.connection is conn and scope.selected is not None:
        if scope.selected:
            from runtime.infrastructure.task_pause_journal import enable_journal_sharing
            enable_journal_sharing(conn)
        return scope.selected
    if not pending:
        return False
    budget.step()
    engine1 = conn.execute('SELECT source_result_id FROM workflow_seq_runs '
        'WHERE engine_version=1 LIMIT 1').fetchone() is not None
    from runtime.infrastructure.workflow_schema import RETIRED_DOCUMENT_TABLES
    terms = ["EXISTS(SELECT 1 FROM workflow_task_ownership INDEXED BY workflow_seq_retained_owners "
        "WHERE version=1 AND kind!='legacy')",
        "EXISTS(SELECT 1 FROM org_settings WHERE section='coding')"]
    terms += ['EXISTS(SELECT 1 FROM ' + table + ' LIMIT 1)' for table in (
        *RETIRED_DOCUMENT_TABLES, 'workflow_coding_mappings', 'workflow_coding_runs',
        'workflow_coding_attempts', 'workflow_coding_events')]
    budget.step()
    unsupported = conn.execute('SELECT ' + ' OR '.join(terms)).fetchone()[0]
    selected = not engine1 and not unsupported
    if selected:
        from runtime.infrastructure.task_pause_journal import enable_journal_sharing
        enable_journal_sharing(conn)
    if scope is not None and scope.connection is conn:
        scope.selected = selected
    return selected


def cancellation_read_set(conn: sqlite3.Connection, metadata: dict, budget: _ReadBudget, *,
                          run_ids: frozenset[str], definition_ids: frozenset[str],
                          settings_ids: frozenset[str]) -> tuple[dict, dict]:
    """Addressed runs in full; their original batches as headers, not replay.

    Every run-owned writer, including cancel/finish, uses this selection. Source
    session deliveries, consumption and receipts are deliberately outside it.
    Their only per-run facts are keyed consumption/pending existence checks.
    """
    from runtime.workflows.sequential_task_history import _in
    def read(table: str, column: str, keys: set | frozenset) -> list[dict]:
        return _read_selected(conn, metadata, table, budget, *_in(column, keys)) if keys else []

    data = {table: [] for table in sequential_tables(2, pending=True)}
    data['workflow_seq_schema_versions'] = _read_selected(conn, metadata,
        'workflow_seq_schema_versions', budget, '1', ())
    data['workflow_seq_runs'] = read('workflow_seq_runs', 'id', run_ids)
    _require({row['id'] for row in data['workflow_seq_runs']} == run_ids, 'run_missing')
    _require(all(row['engine_version'] == 2 for row in data['workflow_seq_runs']), 'run_pin_invalid')
    for table in ('workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_evidence',
                  'workflow_seq_outputs', 'workflow_seq_outbox', 'workflow_seq_assignments',
                  'workflow_seq_controls', 'workflow_seq_node_counters', 'workflow_seq_inbox'):
        data[table] = read(table, 'run_id', run_ids)
    members = read('workflow_seq_source_memberships', 'run_id', run_ids)
    data['workflow_seq_source_memberships'] = members
    data['workflow_seq_source_wait_sets'] = read('workflow_seq_source_wait_sets', 'id',
        {row['wait_set_id'] for row in members})

    # One exact original result has at most eight commands. Header projection
    # excludes another run's events, outputs, controls and mutable projections.
    header_fields = {'id', 'org_slug', 'engine_version', 'definition_id', 'settings_id',
        'source_task_id', 'source_principal', 'source_session_id', 'source_result_id',
        'start_operation_key', 'start_bytes', 'assignment_snapshot_bytes', 'carrier_task_id'}
    columns = tuple(row[1] for row in metadata['workflow_seq_runs'] if row[1] in header_fields)
    headers: dict[str, dict] = {}
    batch_members: dict[str, dict] = {}
    for source, result in sorted({(row['source_task_id'], row['source_result_id'])
                                  for row in data['workflow_seq_runs']}):
        group = list(_selected_rows(conn, 'workflow_seq_runs', metadata['workflow_seq_runs'], budget,
            columns=columns, where='source_task_id=? AND source_result_id=?', args=(source, result)))
        _require(1 <= len(group) <= 8, 'initiator_batch_bounds')
        headers.update((row['id'], row) for row in group)
        for member in _read_selected(conn, metadata, 'workflow_seq_source_memberships', budget,
                'source_task_id=? AND source_result_id=?', (source, result)):
            batch_members[member['run_id']] = member

    # Native plural discrimination authenticates every command of this fixed
    # original batch, including its immutable definition/settings/receipt pins.
    definitions = definition_ids | {row['definition_id'] for row in headers.values()}
    settings = settings_ids | {row['settings_id'] for row in headers.values()}
    data['workflow_seq_settings'] = read('workflow_seq_settings', 'id', settings)
    definitions |= {row['definition_id'] for row in data['workflow_seq_settings']}
    data['workflow_seq_definitions'] = read('workflow_seq_definitions', 'id', definitions)
    _require({row['id'] for row in data['workflow_seq_settings']} == settings and
        {row['id'] for row in data['workflow_seq_definitions']} == definitions, 'selected_pin_missing')
    data['workflow_seq_settings_operations'] = read('workflow_seq_settings_operations', 'settings_id', settings)
    batch = dict(data, workflow_seq_runs=list(headers.values()),
        workflow_seq_source_memberships=list(batch_members.values()))
    return data, batch
