"""Report-only global inventories, including compatibility and orphan rows.

These observations never select a runtime reader or confer execution authority.
"""
from __future__ import annotations

import sqlite3

from runtime.infrastructure.workflow_schema import RETIRED_DOCUMENT_TABLES
from runtime.workflows.sequential_history import _ReadBudget, _native_rows, _require, _sql_budget
from runtime.workflows.sequential_run_validation import _read_selected, _selected_layout, _selected_rows

FOREIGN_TABLES = (*RETIRED_DOCUMENT_TABLES, 'workflow_coding_mappings',
                  'workflow_coding_runs', 'workflow_coding_attempts', 'workflow_coding_events')
INVENTORY_TABLES = dict(ownership='workflow_task_ownership', native='tasks',
                       **{'foreign_' + table: table for table in FOREIGN_TABLES})


def _owner(conn: sqlite3.Connection, metadata: dict, org: str, task: str, budget: _ReadBudget) -> None:
    from runtime.infrastructure.workflow_task_ownership import selected_owner
    marks = _read_selected(conn, metadata, 'workflow_task_ownership', budget, 'task_id=?', (task,))
    _require(len(marks) == 1, 'audit_owner_missing')
    native = _native_rows(conn, 'tasks',
        ('id', 'parent_task_id', 'assigned_agent', 'current_session_id', 'status'),
        (('text',), ('text', 'null'), ('text', 'null'), ('text', 'null'), ('text',)), task, budget)
    _require(len(native) == 1, 'audit_native_missing')
    _require(all('\x00' not in value for value in native[0] if type(value) is str), 'audit_native_key')
    # Preflight every scalar the original selected reader will decode, including
    # hidden bindings. The fifth binding would already violate its <=1 owner.
    names = ('task_id', 'relation', 'owner_id', 'instance_id')
    sizes = conn.execute('SELECT ' + ','.join('length(CAST(' + name + ' AS BLOB))' for name in names)
        + ' FROM workflow_task_owner_bindings WHERE task_id=? LIMIT 4', (task,)).fetchall()
    for sizes_row in sizes:
        budget.step()
        _require(all(type(size) is int and 0 < size <= 1048576 for size in sizes_row), 'audit_binding_bounds')
        budget.reserve(512 + 24 * sum(sizes_row))
    kind, _, _ = selected_owner(conn, task, org, targeted=True)
    _require(kind == 'legacy' or kind in ('seq_source_wait_set', 'seq_source_waiting', 'seq_carrier', 'seq_visit'),
             'audit_foreign_owner')


def compatibility_causes(conn: sqlite3.Connection, metadata: dict, budget: _ReadBudget) -> list[str]:
    if 'workflow_seq_pending' not in metadata:
        return ['old_layout']
    causes = []
    probes = [('engine1', conn.execute('SELECT 1 FROM workflow_seq_runs WHERE engine_version=1 LIMIT 1').fetchone() is not None),
              ('retained_owner', conn.execute("SELECT 1 FROM workflow_task_ownership INDEXED BY workflow_seq_retained_owners WHERE version=1 AND kind!='legacy' LIMIT 1").fetchone() is not None),
              ('coding_settings', conn.execute("SELECT 1 FROM org_settings WHERE section='coding' LIMIT 1").fetchone() is not None)]
    for cause, present in probes:
        budget.step()
        if present:
            causes.append(cause)
    for table in FOREIGN_TABLES:
        budget.step()
        if (conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
                and conn.execute('SELECT 1 FROM ' + table + ' LIMIT 1').fetchone() is not None):
            causes.append(table)
    _require(bool(causes), 'audit_compatibility_changed')
    return causes


def inventory_page(conn: sqlite3.Connection, org: str, domain: str, position: dict,
                   job: dict | None = None) -> tuple[dict, dict, int]:
    from runtime.workflows.sequential_logical_audit import PageFailure, _range, initial_position
    _require(conn.in_transaction and conn.execute('PRAGMA query_only').fetchone() == (1,),
             'audit_requires_read_only_snapshot')
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        metadata = _selected_layout(conn, budget)
        table = INVENTORY_TABLES[domain]
        if job is None:
            present = conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
            job = (dict(kind=domain, **_range(conn, table, position, budget)) if present else
                   dict(kind=domain, after=0, end=0, high=0, count=0))
        try:
            if domain.startswith('foreign_'):
                _require(job['count'] == 0, 'audit_foreign_operational_row')
            elif domain == 'ownership':
                rows = _read_selected(conn, metadata, table, budget, 'rowid>? AND rowid<=?',
                                      (job['after'], job['end']))
                _require(len(rows) == job['count'], 'audit_range_changed')
                for row in rows:
                    _owner(conn, metadata, org, row['task_id'], budget)
            else:
                # Native task payloads/briefs are not inventory inputs.
                from runtime.workflows.coding_authority_history import _bounded_rows
                rows = list(_bounded_rows(conn, 'tasks', ('id',), (('text',),), budget,
                    where='rowid>? AND rowid<=?', args=(job['after'], job['end'])))
                _require(len(rows) == job['count'], 'audit_range_changed')
                for row in rows:
                    _owner(conn, metadata, org, row[0], budget)
            following = (initial_position(domain) if job['end'] == job['high'] else
                         dict(after=job['end'], high=job['high']))
            return job, following, job['count']
        except (ValueError, sqlite3.Error, KeyError, TypeError):
            raise PageFailure(job, 'logical_inventory_invalid') from None


def compatibility_page(conn: sqlite3.Connection, org: str, domain: str, position: dict,
                       job: dict | None = None) -> tuple[dict, dict, int]:
    """List excluded ranges truthfully; never call a complete compatibility reader."""
    from runtime.workflows.sequential_logical_audit import PageFailure, _range, initial_position
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        metadata = _selected_layout(conn, budget)
        causes = compatibility_causes(conn, metadata, budget)
        table = 'workflow_seq_runs' if domain == 'events' else 'workflow_seq_' + domain
        if table not in metadata:
            job = dict(kind=domain, after=0, end=0, high=0, count=0)
        elif job is None or job.get('unlocated') or 'mark' in job:
            job = dict(kind=domain, **_range(conn, table, position, budget))
        job['causes'] = causes
        if table == 'workflow_seq_runs':
            job['keys'] = [row['id'] for row in _selected_rows(conn, table, metadata[table], budget,
                columns=('id',), where='rowid>? AND rowid<=?', args=(job['after'], job['end']))]
        if domain == 'events':
            job['position'] = (initial_position(domain) if job['end'] == job['high'] else
                               dict(after=job['end'], high=job['high'], marks=[]))
        raise PageFailure(job, 'not_audited_compatibility')
