"""Indexed source questions; no writes, conclusions or cross-call state."""
from __future__ import annotations

import sqlite3

from runtime.workflows.sequential_history import _ReadBudget, _require


def chain_join_ids(conn: sqlite3.Connection, task: dict, budget: _ReadBudget, *, narrow: bool) -> list[str]:
    from runtime.workflows.sequential_start_metadata import _json
    chain = _json(task['active_chain'], budget)
    if narrow and 'current_child_id' in chain:
        key = chain['current_child_id']
        _require(type(key) is str and 0 < len(key.encode('utf8')) <= 128 and '\x00' not in key,
                 'initiator_dependency_missing')
        from runtime.workflows.sequential_engine import _engine_rows
        rows = _engine_rows(conn, 'tasks', budget, 'id=?', (key,), columns=('id', 'parent_task_id'))
        _require(len(rows) == 1 and rows[0]['parent_task_id'] == task['id']
            and conn.execute('SELECT 1 FROM workflow_seq_runs WHERE carrier_task_id=?', (key,)).fetchone() is None,
            'initiator_dependency_missing')
        return [key]
    # Pre-version chains and every classic-layout chain retain main's query.
    # Its history cost lasts only until that chain is next written/completed.
    return [row[0] for row in conn.execute(
        'SELECT id FROM tasks WHERE parent_task_id=? AND NOT EXISTS '
        '(SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) '
        'ORDER BY created_at DESC,rowid DESC LIMIT 1', (task['id'],))]
