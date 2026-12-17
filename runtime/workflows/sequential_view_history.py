"""Snapshot-local page keys and own-run replay, never access authority."""
from __future__ import annotations

import sqlite3

from contextlib import closing
from runtime.infrastructure.workflow_sequential_ownership import read_sequential_owner
from runtime.workflows.sequential_history import (
    SequentialHistory, _ReadBudget, _native_contract, _read_layout, _require, _sql_budget,
)
from runtime.workflows.sequential_run_read_set import cancellation_read_set, use_run_read_set
from runtime.workflows.sequential_task_history import _replay


def view_history(conn: sqlite3.Connection, *, org_slug: str, kind: str,
                 selected: str | None, after: str, budget: _ReadBudget) -> tuple | None:
    """None positively selects the original compatibility reader.

    Page keys use the run PK or (wait_set_id,run_id) PK before any replay.
    The lookahead is a key only; its run is validated when actually shown.
    All keys are withheld unless their original Token bounds fit.
    """
    deadline = budget.deadline
    observed, reference = _ReadBudget(deadline=deadline), _ReadBudget(deadline=deadline)
    layout, metadata = _read_layout(conn, observed, reference, budget)
    with _sql_budget(conn, budget):
        if not layout.sequential or not use_run_read_set(conn, layout.pending, budget):
            return None
        if kind == 'run':
            query, args = 'SELECT id FROM workflow_seq_runs WHERE id=?', (selected,)
        elif kind == 'task':
            relation, owner, _ = read_sequential_owner(conn, task_id=selected,
                org_slug=org_slug, targeted=True)
            if relation == 'legacy':
                # Ordinary / pre-wait-set source tasks retain the existing
                # source reader, selected by their indexed ownership question.
                return None
            if relation == 'seq_source_wait_set':
                query = ('SELECT run_id FROM workflow_seq_source_memberships '
                    'WHERE wait_set_id=? AND run_id>? ORDER BY run_id LIMIT 33')
                args = (owner, after)
                # A selected wait set cannot silently lose all of its members.
                _require(conn.execute('SELECT 1 FROM workflow_seq_source_memberships '
                    'WHERE wait_set_id=? LIMIT 1', (owner,)).fetchone() is not None,
                    'initiator_membership_missing')
            elif relation in ('seq_carrier', 'seq_source_waiting'):
                query, args = 'SELECT id FROM workflow_seq_runs WHERE id=? AND id>?', (owner, after)
            elif relation == 'seq_visit':
                query = ('SELECT run_id FROM workflow_seq_visits WHERE id=? AND task_id=? '
                    'AND run_id>?')
                args = (owner, selected, after)
            else:
                query, args = 'SELECT id FROM workflow_seq_runs WHERE 0', ()
        else:
            query, args = 'SELECT id FROM workflow_seq_runs WHERE id>? ORDER BY id LIMIT 33', (after,)
        # Gate before fetching even these small keys; malformed selected data
        # refuses at this act rather than turning into an empty/widened read.
        query = ('SELECT CASE WHEN typeof(page_key)=\'text\' AND '
            'length(CAST(page_key AS BLOB)) BETWEEN 1 AND 128 THEN page_key END '
            'FROM (' + query.replace('SELECT run_id ', 'SELECT run_id AS page_key ', 1)
                .replace('SELECT id ', 'SELECT id AS page_key ', 1) + ')')
        keys = []
        with closing(conn.execute(query, args)) as cursor:
            for row in cursor:
                budget.candidate()
                key = row[0]
                _require(type(key) is str and bool(key) and '\x00' not in key, 'identity_invalid')
                budget.reserve(512 + 4 * len(key.encode('utf8')))
                keys.append(key)
    page = keys[:32]
    with _sql_budget(conn, observed):
        _native_contract(conn, observed)
    definitions = set()
    # D31: a page authenticates at most 32 independent runs. Keep one original
    # finite replay allowance per run, the shared absolute request deadline,
    # and the existing response allowance. No count-dependent ledger increase.
    # Schema/layout is still freshly checked once in this same snapshot.
    for key in page:
        own = _ReadBudget(deadline=deadline)
        native = _ReadBudget(deadline=deadline)
        with _sql_budget(conn, own):
            data, batch = cancellation_read_set(conn, metadata, own,
                run_ids=frozenset((key,)), definition_ids=frozenset(), settings_ids=frozenset())
            _require([tuple(row.values()) for row in data['workflow_seq_schema_versions']] == [(layout.schema_version,)],
                'schema_marker_invalid')
            definitions.update(_replay(conn, metadata, data, expected_org_slug=org_slug,
                budget=own, schema_budget=native, run_batch=batch))
    history = SequentialHistory(layout, 'storage readable', tuple(sorted(definitions)), tuple(page))
    return history, tuple(page), page[-1] if len(keys) > 32 else None
