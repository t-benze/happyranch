"""Bounded audit-only launch evidence reader for later Health composition.

No launch outcomes are synthesized. In this three-action stream, a started
attempt without failed_before_start stays unresolved. A session's persisted
failed result is separate evidence, never an inferred attempt result.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from runtime.infrastructure import launch_attempt_audit
from runtime.infrastructure.launch_attempt_audit import ACTIONS

PAGE_SIZE = 50
VIEWS = ('recent_attempts', 'unresolved', 'failed_before_start', 'post_start_failure_evidence')

_CTE = '''
WITH events AS (
 SELECT id, task_id, agent, action, payload,
        json_extract(payload,'$.observed_at') AS timestamp,
        json_extract(payload,'$.attempt_id') AS attempt_id
 FROM audit_log
 WHERE action IN (?,?,?) AND id<=? AND json_valid(payload)
       AND length(payload)<=8192
       AND (? IS NULL OR json_extract(payload,'$.observed_at')>=?)
), groups AS (
 SELECT attempt_id, task_id, agent, MAX(id) AS id,
        MAX(CASE WHEN action='native_launch_attempt_started' THEN timestamp END) AS started_at,
        MIN(timestamp) AS first_observed_at,
        MAX(action='native_launch_attempt_failed_before_start') AS failed
 FROM events
 WHERE typeof(attempt_id)='text' AND length(attempt_id)=32
 GROUP BY attempt_id, task_id, agent
), attempts AS (
 SELECT g.*, e.payload FROM groups g JOIN events e ON e.id=g.id
)
'''


def investigation_links(org: str, scope: str, payload: dict) -> dict[str, str]:
    base = '/orgs/' + quote(org, safe='')
    links = {'audit': base + '/audit?' + urlencode({'task_id': scope, 'since': 'all'})}
    kind = payload.get('invocation_kind')
    if kind == 'task':
        links['task'] = base + '/tasks/' + quote(scope, safe='')
    elif kind == 'thread' and isinstance(payload.get('logical_id'), str):
        links['thread'] = base + '/threads/' + quote(payload['logical_id'], safe='')
    return links


def read_launch_attempts(
    db_path: Path, org: str, *, cursors: dict[str, int] | None = None,
    cutoff_id: int | None = None, since: str | None = None,
) -> dict:
    """Four independent 50+1 keyset pages at a pinned audit watermark.

    Existing action/task indices are reused; a 250ms SQLite VM budget and
    zero busy timeout fail explicitly unavailable, never an empty success.
    Callers keep cutoff_id/since and pass each page's next_before_id back.
    Counter scope is the current process lifetime, not an org/window total.
    """
    result: dict = {
        'not_measured': launch_attempt_audit.WRITER.not_measured,
        'counter_scope': 'process_lifetime',
        'recording': 'forward_only_partial',
        'since': since,
        'source_available': False,
        'post_start_sources': ['task_results: exact task/agent/session; session evidence only'],
    }
    connection = None
    try:
        connection = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0)
        connection.row_factory = sqlite3.Row
        deadline = time.monotonic() + 0.25
        connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        connection.execute('BEGIN')
        if cutoff_id is None:
            cutoff_id = connection.execute('SELECT MAX(id) FROM audit_log').fetchone()[0] or 0
        if type(cutoff_id) is not int or cutoff_id < 0:
            raise ValueError('invalid cutoff')
        result['cutoff_id'] = cutoff_id
        for view in VIEWS:
            before = (cursors or {}).get(view, cutoff_id + 1)
            if type(before) is not int or before < 1:
                raise ValueError('invalid cursor')
            predicate = {'recent_attempts': '1', 'unresolved': 'a.failed=0',
                         'failed_before_start': 'a.failed=1',
                         'post_start_failure_evidence': 'a.started_at IS NOT NULL AND r.id IS NOT NULL'}[view]
            # Exact session correlation is evidence at session granularity:
            # several 429 attempts may share it. Do not assign a cause/outcome.
            rows = connection.execute(_CTE + f'''
                SELECT a.*, r.id AS result_id, r.created_at AS result_at
                FROM attempts a LEFT JOIN task_results r ON r.id=(
                  SELECT tr.id FROM task_results tr
                  WHERE json_extract(a.payload,'$.invocation_kind')='task'
                    AND tr.task_id=a.task_id AND tr.agent=a.agent
                    AND tr.session_id=json_extract(a.payload,'$.session_id')
                    AND tr.status='failed' AND tr.created_at>=a.started_at
                  ORDER BY tr.id DESC LIMIT 1
                )
                WHERE a.id<? AND {predicate} ORDER BY a.id DESC LIMIT ?
            ''', (*ACTIONS, cutoff_id, since, since, before, PAGE_SIZE + 1)).fetchall()
            items = []
            for row in rows[:PAGE_SIZE]:
                payload = json.loads(row['payload'])
                item = {
                    'attempt_id': row['attempt_id'], 'audit_id': row['id'],
                    'scope_id': row['task_id'], 'agent': row['agent'],
                    'invocation_kind': payload.get('invocation_kind'),
                    'logical_id': payload.get('logical_id'), 'session_id': payload.get('session_id'),
                    'retry_ordinal': payload.get('retry_ordinal'),
                    'state': 'failed_before_start' if row['failed'] else 'unresolved',
                    'first_observed_at': row['first_observed_at'], 'started_at': row['started_at'],
                    'terminal_reason': payload.get('terminal_reason') if row['failed'] else None,
                    'links': investigation_links(org, row['task_id'], payload),
                }
                if view == 'post_start_failure_evidence':
                    item['evidence'] = {'source': 'task_results', 'row_id': row['result_id'],
                                        'observed_at': row['result_at'], 'correlation': 'session',
                                        'status': 'failed'}
                items.append(item)
            result[view] = {'items': items, 'more_results_available': len(rows) > PAGE_SIZE,
                            'next_before_id': rows[PAGE_SIZE - 1]['id'] if len(rows) > PAGE_SIZE else None}
        result['source_available'] = True
    except (sqlite3.Error, ValueError, TypeError):
        # No partial lists masquerade as complete/zero evidence.
        for view in VIEWS:
            result[view] = {'items': [], 'more_results_available': None, 'next_before_id': None}
        result['unavailable_reason'] = 'launch_attempt_source_unavailable_or_budget_exhausted'
    finally:
        if connection is not None:
            connection.close()
    return result
