"""SELECT-only complete queued K3a closure under the enclosing native budget.

The initial start is reconstructed independently, followed by the closed
ordered edges and native reviewer/QA readers. Unsupported later-stage/control
families refuse.
Saved validity never supplies current access, readiness or permission.
"""
from __future__ import annotations

import json
import sqlite3
import struct
from typing import Any, Iterator
from dataclasses import dataclass, field
from datetime import datetime

from runtime.workflows._coding_settings_execution import _configuration, _resolve_start
from runtime.workflows.coding_authority_history import _Budget, _bounded_rows, _capture_admission, _decoded
from runtime.workflows.coding_bootstrap import (
    decode_row, encode_row, identity, initial_scope, journal_rows, pinned_rows, task_brief,
)
from runtime.workflows._coding_settings_execution import _read_authority, _read_json
from runtime.workflows.coding_saved_records import (
    _canonical, _check, _closed, _hash, _integer, _roles, _timestamp, _token,
)
from runtime.workflows.coding_source_history import (
    _RESULT_TYPES, _TASK_COLUMNS, _TASK_TYPES, _session_start, _task,
)
from runtime.workflows.coding_start_records import effective_mapping, parse_decision, parse_native_decision

# Literal native tables only. This is a row payload boundary, not a schema filter.
PIN_TABLES = (
    'workflow_authorization_revisions', 'workflow_active_authorizations',
    'workflow_binding_snapshots', 'workflow_contexts', 'workflow_instances',
    'workflow_activations', 'workflow_active_activations', 'workflow_activation_operations',
    'workflow_admission_records',
)


def rows(conn: sqlite3.Connection, table: str, budget: _Budget, *,
         where: str = '1', args: tuple = (), maximum: int = 8192) -> Iterator[dict]:
    from runtime.workflows.coding_source_history import _TASK_COLUMNS, _RESULT_COLUMNS
    columns = (_TASK_COLUMNS if table == 'tasks' else _RESULT_COLUMNS if table == 'task_results'
               else tuple(row[1] for row in conn.execute(f'PRAGMA table_xinfo("{table}")')))
    allowed = (_TASK_TYPES if table == 'tasks' else _RESULT_TYPES if table == 'task_results'
               else (('text', 'blob', 'integer', 'real', 'null'),) * len(columns))
    for row in _bounded_rows(conn, table, columns, allowed, budget,
                             where=where, args=args, maximum=maximum,
                             value_limit=16777216 if table == 'workflow_coding_events' else 1048576):
        yield dict(zip(columns, row[:len(columns)], strict=True))


def same(left: Any, right: Any) -> bool:
    if type(left) is float and type(right) is float:
        return struct.pack('>d', left) == struct.pack('>d', right)
    return type(left) is type(right) and (
        left.keys() == right.keys() and all(same(left[k], right[k]) for k in left)
        if type(left) is dict else
        len(left) == len(right) and all(same(a, b) for a, b in zip(left, right, strict=True))
        if type(left) is list else left == right)


def claim_for(row: dict, result_id: int) -> dict:
    return dict(task_id=row['id'], assigned_agent=row['assigned_agent'], team=row['team'],
        current_session_id=row['current_session_id'], step=row['orchestration_step_count'],
        active_chain=row['active_chain'], active_fanout=row['active_fanout'], revision=row['revision_count'],
        note=row['note'], status=row['status'], block_kind=row['block_kind'],
        cancelled_at=row['cancelled_at'], result_row_id=result_id)


@dataclass
class QueuedStorage:
    admitted: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)
    owners: dict = field(default_factory=dict)
    callbacks: dict = field(default_factory=dict)
    cancellations: dict = field(default_factory=dict)
    cancellation_comparisons: list = field(default_factory=list)
    cancellation_dependencies: set = field(default_factory=set)
    # Provisional per-graph cutoff; it grants nothing until full return replay.
    return_boundary: str | None = None

    def add(self, table: str, row: dict) -> None:
        key = _canonical(encode_row(row))
        self.admitted.setdefault(table, set()).add(key)

    def matches(self, table: str, row: dict) -> bool:
        return _canonical(encode_row(row)) in self.admitted.get(table, ())


def _reserved_rows(conn, table, column, budget, *, where, args=()):
    from runtime.infrastructure.workflow_coding_schema import _coding_metadata_candidate
    for rowid, raw in conn.execute(f'SELECT rowid,{column} FROM {table} WHERE ' + where
                                   + ' ORDER BY rowid', args):
        if _coding_metadata_candidate(raw, location=f'{table}.{column}'):
            yield from rows(conn, table, budget, where='rowid=?', args=(rowid,), maximum=1)


def _sequential_completion_audit(audit: dict, sources: dict[int, dict], budget: _Budget) -> bool:
    """Match only the original native report of one already recognized source.

    Failure leaves the raw row to its original discriminator. No Coding callback
    or graph membership follows from this local proof, even on an exact match.
    """
    from runtime.infrastructure.workflow_coding_schema import _coding_scalar
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.workflows import sequential_start_metadata as guard
    try:
        body = guard._json(audit['payload'], budget)
        if type(body.get('decision')) is not dict or body['decision'].get('action') != 'workflow_start':
            return False
        for key, value in body.items():
            guard._step(budget)
            if key == 'decision':
                continue  # Exact equality below binds the already recognized decision.
            guard._reserve(budget, 512)
            if key == 'manager_self_evaluation' and value is not None:
                guard._carrier(value, budget)
            if not guard._residual({key: value}, budget, _coding_scalar):
                return False
        matches = 0
        for source in sources.values():
            guard._step(budget)
            # Prepay the original model/parse and full typed equality workspace.
            # Failed work retains its charge on the same enclosing allowance.
            size = 0
            for value in source.values():
                guard._step(budget)
                if type(value) in (str, bytes):
                    size += len(value)
            guard._reserve(budget, 80 * size + 32768)
            expected = completion_report_from_result_row(source['task_id'], source).model_dump()
            if '_result_row_id' in body or '_result_session_id' in body:
                expected.update(_result_row_id=source['id'], _result_session_id=source['session_id'])
            _decoded(expected, budget)
            _decoded(body, budget)
            guard._step(budget)
            if ((audit['task_id'], audit['agent']) == (source['task_id'], source['agent'])
                    and same(expected, body)):
                matches += 1
        return matches == 1
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return False
