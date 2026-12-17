"""Candidate-first @2 publication; discovery never supplies launch authority."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any

from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, _require, _sql_budget


def publication_page(conn: sqlite3.Connection, org_slug: str, after: int,
                     budget: _ReadBudget) -> tuple[list[int], int]:
    """Stable rowid candidates can advance even past a malformed run ID.

    Eligible storage is org-owned and engine-2-only. The existing unfinished
    engine index carries rowid; each candidate rechecks its org and identity.
    """
    keys = []
    with closing(conn.execute("SELECT rowid FROM workflow_seq_runs "
            "INDEXED BY workflow_seq_headroom_runs WHERE engine_version=2 "
            "AND state IN ('running','held') AND rowid>? ORDER BY rowid LIMIT 33", (after,))) as cursor:
        for (position,) in cursor:
            budget.candidate()
            _require(type(position) is int and position > 0, 'publication_discovery_invalid')
            budget.reserve(64)
            keys.append(position)
    return keys[:32], keys[31] if len(keys) > 32 else 0


def publish_candidate(org: Any, position: int, queue: Any) -> None:
    """Inspect one active visit, then use the original exact admission recheck."""
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'rowid=?', (position,),
            columns=('id', 'org_slug', 'engine_version', 'state', 'progress', 'active_visit_id'))
        _require(len(runs) == 1 and runs[0]['org_slug'] == org.slug and runs[0]['engine_version'] == 2,
            'publication_candidate_invalid')
        run = runs[0]
        run_id = run['id']
        _require(type(run_id) is str and 0 < len(run_id.encode('utf8')) <= 128 and '\x00' not in run_id,
            'publication_candidate_invalid')
        if run['state'] != 'running' or run['progress'] != 'queued':
            return
        visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (run['active_visit_id'],),
            columns=('id', 'run_id', 'task_id', 'state', 'selected'))
        _require(len(visits) == 1 and visits[0]['run_id'] == run_id, 'publication_candidate_invalid')
        visit = visits[0]
        if visit['state'] != 'queued' or visit['selected'] != 1:
            return
        tasks = _engine_rows(conn, 'tasks', budget, 'id=?', (visit['task_id'],), columns=('id', 'status'))
        _require(len(tasks) == 1, 'publication_candidate_invalid')
        if tasks[0]['status'] != 'pending':
            return
        task_id = tasks[0]['id']
    # notify_queued re-reads exact run/visit/task/source proof and current native
    # authority. A stale discovery, fence or task change cannot enqueue a visit.
    org.workflow_sequential_dispatch.notify_queued(task_id, queue)
