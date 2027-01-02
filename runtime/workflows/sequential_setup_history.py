"""Snapshot-local Setup pins/current settings; compatibility keeps its readers."""
from __future__ import annotations

import sqlite3

from runtime.infrastructure.workflow_sequential_schema import sequential_tables
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import (
    SequentialHistory, SequentialLayout, _ReadBudget, _definitions, _native_contract, _read_layout, _require, _sql_budget,
)
from runtime.workflows.sequential_run_read_set import use_run_read_set
from runtime.workflows.sequential_run_validation import _read_selected, _selected_settings
from runtime.workflows.sequential_task_history import ScopedSequentialHistory, _data_types, _foreign_keys, _in, _roots


def current_settings(conn: sqlite3.Connection, org_slug: str, identity: str,
                     budget: _ReadBudget) -> list[dict]:
    """One current generation via the existing org/identity/generation index."""
    return _engine_rows(conn, 'workflow_seq_settings', budget,
        'id=(SELECT id FROM workflow_seq_settings WHERE org_slug=? AND definition_identity=? '
        'ORDER BY generation DESC LIMIT 1)', (org_slug, identity))


def read_setup_history(conn: sqlite3.Connection, *, expected_org_slug: str, deadline: float,
                       definition_ids: frozenset[str] = frozenset(),
                       settings_ids: frozenset[str] = frozenset(),
                       definition_identities: frozenset[str] = frozenset(),
                       definition_identity: str | None = None,
                       definition_id: str | None = None,
                       include_current: bool = True,
                       catalog: bool = False) -> ScopedSequentialHistory | None:
    """Authenticate selected immutable pins/receipts plus current generation.

    None positively selects the caller's original compatibility reader, never
    a caught refusal. No run inventory, chain certificate or current authority
    is produced. The caller keeps its locks, snapshot and absolute deadline.
    """
    _require(conn.in_transaction, 'task_history_requires_snapshot')
    budget = _ReadBudget(deadline=deadline)
    observed, reference = _ReadBudget(deadline=deadline), _ReadBudget(deadline=deadline)
    layout, metadata = _read_layout(conn, observed, reference, budget)
    with _sql_budget(conn, budget):
        if not layout.sequential or not use_run_read_set(conn, layout.pending, budget):
            return None
        _require(layout.ownership == 2, 'companion_ownership_required')
    return read_selected_pins(conn, expected_org_slug, layout, metadata, observed, budget,
        definition_ids=definition_ids, settings_ids=settings_ids, definition_identities=definition_identities,
        definition_identity=definition_identity, definition_id=definition_id,
        include_current=include_current, catalog=catalog)


def read_selected_pins(conn: sqlite3.Connection, expected_org_slug: str, layout: SequentialLayout,
                       metadata: dict, observed: _ReadBudget, budget: _ReadBudget, *,
                       definition_ids: frozenset[str], catalog: bool, include_current: bool,
                       settings_ids: frozenset[str] = frozenset(),
                       definition_identities: frozenset[str] = frozenset(),
                       definition_identity: str | None = None,
                       definition_id: str | None = None) -> ScopedSequentialHistory:
    """Authenticate just these pins in the caller's verified layout and snapshot.

    Catalog reservations expand the definition check, never the selection of
    current settings. No run, owner or compatibility inventory is implied.
    """
    _require(conn.in_transaction, 'task_history_requires_snapshot')
    with _sql_budget(conn, observed):
        _native_contract(conn, observed)
    with _sql_budget(conn, budget):
        definition_ids, settings_ids = (_roots(ids, budget) for ids in (definition_ids, settings_ids))
        data = {table: [] for table in sequential_tables(2, pending=True)}
        data['workflow_seq_schema_versions'] = _read_selected(conn, metadata,
            'workflow_seq_schema_versions', budget, '1', ())
        _require([tuple(row.values()) for row in data['workflow_seq_schema_versions']] == [(layout.schema_version,)],
            'schema_marker_invalid')

        def selected(table: str, column: str, keys: set | frozenset) -> list[dict]:
            return _read_selected(conn, metadata, table, budget, *_in(column, keys)) if keys else []

        definitions = {row['id']: row for row in selected('workflow_seq_definitions', 'id', definition_ids)}
        settings = {row['id']: row for row in selected('workflow_seq_settings', 'id', settings_ids)}
        _require(definition_ids <= definitions.keys() and settings_ids <= settings.keys(), 'selected_pin_missing')
        if definition_id is not None:
            definitions.update((row['id'], row) for row in _read_selected(conn, metadata,
                'workflow_seq_definitions', budget, 'id=?', (definition_id,)))
        if catalog:
            from runtime.workflows.sequential_release import MANIFEST, STAGED_GENERIC
            from runtime.workflows.sequential_engine import _identity
            for (identity, version), entry in (*MANIFEST.items(), *STAGED_GENERIC.items()):
                definitions.update((row['id'], row) for row in _read_selected(conn, metadata,
                    'workflow_seq_definitions', budget, '(identity=? AND version=?) OR id=? OR definition_digest=?',
                    (identity, version, _identity('definition', entry.pin.definition_digest), entry.pin.definition_digest)))
        identities = set(_roots(definition_identities, budget)) | {row['identity'] for row in definitions.values()} | {
            row['definition_identity'] for row in settings.values()}
        if definition_identity is not None:
            # The bounded public query preserves not-found for empty/unknown identities.
            identities.add(definition_identity)
        # A definitions GET shows definitions only. Other callers authenticate
        # current settings for their selected identities and their own pins.
        if include_current and not catalog:
            for identity in sorted(identities):
                settings.update((row['id'], row) for row in current_settings(conn, expected_org_slug, identity, budget))
        definitions.update((row['id'], row) for row in selected('workflow_seq_definitions', 'id', {
            row['definition_id'] for row in settings.values()} - definitions.keys()))
        data['workflow_seq_definitions'] = list(definitions.values())
        data['workflow_seq_settings'] = list(settings.values())
        data['workflow_seq_settings_operations'] = selected('workflow_seq_settings_operations', 'settings_id', set(settings))
        _data_types(data, budget)
        for table, rows in data.items():
            _foreign_keys(conn, table, rows, budget, schema_budget=observed)
        compiled = _definitions(conn, data, budget, expected_org_slug)
        _selected_settings(conn, data, compiled, expected_org_slug, budget)
        budget.check()
        return ScopedSequentialHistory(SequentialHistory(layout, 'storage readable', tuple(sorted(compiled)), ()),
            data, metadata, budget)
