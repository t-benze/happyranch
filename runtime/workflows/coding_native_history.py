"""Independent SELECT-only development, review, QA and final-manager reconstruction.

This is a coding-specific closed transition reader, never a generic task change
bus. Unsupported mutations refuse. Original run_started and native captures stay
byte-identical; current access and executable readiness are separate decisions.
"""
from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from contextlib import closing
from copy import deepcopy
from typing import Any

from runtime.platform.session_backend import CleanupStatus, TerminalReason
from runtime.workflows.coding_bootstrap import decode_row
from runtime.workflows._coding_settings_execution import _read_json
from runtime.workflows.coding_saved_records import (
    _canonical, _check, _closed, _hash, _integer, _timestamp, _token,
)
from runtime.workflows.coding_source_history import _TASK_COLUMNS, _TASK_TYPES


def _row(value: Any) -> dict:
    row = decode_row(value)
    _check(set(row) == set(_TASK_COLUMNS))
    for name, types in zip(_TASK_COLUMNS, _TASK_TYPES, strict=True):
        item = row[name]
        actual = ('null' if item is None else 'integer' if type(item) is int else
                  'real' if type(item) is float else 'text' if type(item) is str else 'invalid')
        _check(actual in types)
    return row


def _queue_owner(value: Any, *, kind: str, task: dict, source: dict,
                 org: str, expected: dict | None, source_invocation: dict) -> dict:
    from runtime.infrastructure.task_pause_controls import decode_journal
    owner = _closed(value, 'owner_id queue_generation claim_identity native')
    native = owner['native']
    decode_journal(_canonical(dict(version=1, entries=[native])).decode('utf8'))
    _check(native['owner'] in (('ordinary', 'v2') if kind == 'source' else ('coding',))
           and native['id'] == owner['owner_id'] == owner['claim_identity']
           and native['generation'] == owner['queue_generation'] and native['phase'] == 'prepared'
           and native['task_id'] == task['id'] and native['agent'] == task['assigned_agent']
           and native['org'] == org and native['root_task_id'] == source['root_ancestor_id']
           and not native['context'].get('execution_unknown'))
    _integer(owner['queue_generation'])
    if kind == 'source':
        for key in ('id', 'owner', 'session_id', 'fingerprint', 'generation', 'owner_identity'):
            _check(native[key] == source_invocation[key])
        _check(native['id'] == source['result_claim']['owner_invocation_id'])
    else:
        f = native['fingerprint']
        _check(f['brief_digest'] == _hash(task['brief'].encode('utf8')) and f['parent'] == task['parent_task_id']
               and f['agent'] == task['assigned_agent'] and native['owner_identity'] == {})
        if task['current_session_id'] is None:
            _check(task['status'] == f['status'] == 'pending' and f['block_kind'] is task['block_kind'] is None
                   and f['session_id'] is None and f['count'] == task['orchestration_step_count'])
        else:
            _check(task['current_session_id'] == native['session_id']
                   and task['orchestration_step_count'] == f['count'] + 1)
    if expected is not None:
        _check(owner == expected)
    return owner


def fold_heartbeats(conn: Any, org: str, budget: Any, storage: Any, tasks: dict,
                    anchors: dict, *, through: int | None = None) -> tuple[dict, list]:
    """Full native rows; only the actual fixed heartbeat action can overlay clocks."""
    from runtime.workflows.coding_start_history import rows, same
    tasks = deepcopy(tasks)
    observations = []
    for task_id in sorted(tasks):
        anchor_id, anchor_digest, last_id = anchors[task_id]
        records = []
        args = (task_id, last_id or 0)
        where = "task_id=? AND action='coding_task_heartbeat' AND id>?"
        if through is not None:
            where += ' AND id<=?'
            args = (*args, through)
        for audit in rows(conn, 'audit_log', budget, where=where, args=args, maximum=1024):
            _check(len(records) < 1024)
            _integer(audit['id'], 1)
            from runtime.workflows.coding_source_history import _timestamp as native_timestamp
            native_timestamp(audit['timestamp'])
            _check(audit['task_id'] == task_id and audit['agent'] == 'orchestrator')
            body = _closed(_read_json(audit['payload'].encode('utf8'), budget, 1048576),
                'format instance_id task_id queue_owner session_id previous_audit_id anchor_event_id '
                'anchor_task_digest before_record after_record observed_at')
            _check(body['format'] == 'workflow-coding-task-heartbeat@2'
                   and body['instance_id'] == storage.heartbeat_instance
                   and body['task_id'] == task_id and body['previous_audit_id'] == last_id
                   and body['anchor_event_id'] == anchor_id and body['anchor_task_digest'] == anchor_digest)
            owner = _closed(body['queue_owner'], 'kind owner_id queue_generation claim_identity native')
            _check(owner['kind'] in ('source', 'attempt') and owner['kind'] != 'carrier')
            _token(owner['owner_id'])
            _token(owner['claim_identity'])
            _integer(owner['queue_generation'])
            expected_kind, expected_claim = storage.heartbeat_claims[task_id]
            _check(owner['kind'] == expected_kind
                   and (expected_claim is None or owner['claim_identity'] == expected_claim))
            captured = _queue_owner({k: v for k, v in owner.items() if k != 'kind'}, kind=expected_kind,
                task=tasks[task_id], source=storage.native_source, org=org,
                expected=storage.heartbeat_owners.get(task_id), source_invocation=storage.source_invocation)
            storage.heartbeat_owners[task_id] = captured
            before, after = _row(body['before_record']), _row(body['after_record'])
            _check(same(before, tasks[task_id]) and body['session_id'] == before['current_session_id'])
            _check(before['cancelled_at'] is None)
            _timestamp(body['observed_at'])
            _check(after['last_heartbeat'] == after['updated_at'] == body['observed_at'])
            _check(same(after, {**before, 'last_heartbeat': body['observed_at'], 'updated_at': body['observed_at']}))
            tasks[task_id] = after
            records.append(audit)
            storage.add('audit_log', audit)
            last_id = audit['id']
        if records:
            observations.append(dict(task_id=task_id, baseline_event_id=anchor_id,
                from_audit_id=anchors[task_id][2], to_audit_id=last_id, records=records))
        anchors[task_id] = (anchor_id, anchor_digest, last_id)
    return tasks, observations


def _native_journal_rows(conn: Any, budget: Any, source_ids: set[str]) -> Iterator[tuple[dict, dict]]:
    """Stream ordinary native history; retain aggregate Coding/source charges.

    Every row still passes the original storage/value gates and journal decoder.
    The per-row observation is discarded; only a Coding owner or original source
    invocation enters the cumulative Coding ledger. Complete readers retain their
    enclosing SQL/deadline guard, as for other ordinary native discriminators.
    """
    from runtime.infrastructure.task_pause_controls import decode_journal
    from runtime.workflows.coding_authority_history import _Budget
    from runtime.workflows.coding_start_history import rows, same

    with closing(conn.execute('SELECT rowid FROM task_pause_controls ORDER BY rowid')) as candidates:
        for (rowid,) in candidates:
            observed, = rows(conn, 'task_pause_controls', _Budget(),
                             where='rowid=?', args=(rowid,), maximum=1)
            journal = decode_journal(observed['admission_journal_json'])
            if any(entry['owner'] == 'coding' or entry['id'] in source_ids
                   for entry in journal['entries']):
                row, = rows(conn, 'task_pause_controls', budget,
                            where='rowid=?', args=(rowid,), maximum=1)
                _check(same(row, observed))
            else:
                row = observed
            yield row, journal


def validate_native_journals(conn: Any, org: str, budget: Any, storage: Any) -> None:
    """Current native coding owners must close into an authenticated J leaf.

    Shape decoding alone must not admit a coding owner on I, an orphan, a
    structural/source alias or a foreign SID. Historical event snapshots remain
    separate from current mutable Pause phase/generation observations.
    """
    if conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='task_pause_controls'").fetchone() is None:
        _check(not any(entry['native']['claim'] is not None for entry in storage.runs.values()))
        return
    selected, uncertain = set(), set()
    source_ids = {entry['source']['result_claim']['owner_invocation_id'] for entry in storage.runs.values()}
    for row, journal in _native_journal_rows(conn, budget, source_ids):
        for entry in storage.runs.values():
            state = entry['native']
            source_id = entry['source']['result_claim']['owner_invocation_id']
            original = [n for n in journal['entries'] if n['id'] == source_id]
            if original:
                for key in ('id', 'org', 'root_task_id', 'task_id', 'agent', 'session_id', 'owner', 'owner_identity', 'fingerprint', 'generation'):
                    _check(original[0][key] == state['source_invocation'][key])
                # A positive owned close removed this exact entry. Any retained
                # owner contradicts it; unknown must never be hidden by safe J.
                _check(not state['source_settled'])
        coding = [entry for entry in journal['entries'] if entry['owner'] == 'coding']
        if not coding:
            continue
        _check(type(row['schema_version']) is int and row['schema_version'] == 1
               and type(row['generation']) is int and row['generation'] >= 0
               and type(row['held']) is int and row['held'] == row['generation'] % 2)
        for native in coding:
            budget.step()
            owner = storage.owners.get(native['task_id'])
            _check(owner is not None and owner[0] == 'coding_attempt' and native['task_id'] not in selected)
            selected.add(native['task_id'])
            if (native['phase'] == 'unknown' or native['context'].get('execution_unknown')
                    or storage.runs[owner[1]]['native'].get('cancellation') is not None):
                uncertain.add(native['task_id'])
            entry = storage.runs[owner[1]]
            attempt = next(a for a in entry['attempts'].values() if a['task_id'] == native['task_id'])
            state = entry['native']['stages'][attempt['id']]
            _check(native['agent'] == attempt['principal'] and native['org'] == org
                   and native['root_task_id'] == row['root_task_id'] == entry['source']['root_ancestor_id']
                   and native['generation'] <= row['generation'] and native['owner_identity'] == {})
            cancellation = state.get('cancellation')
            if cancellation is not None:
                original = [n for n in cancellation['command']['native_owners'] if n['id'] == native['id']]
                _check(len(original) == 1)
                for key in ('id', 'task_id', 'agent', 'session_id', 'owner', 'owner_identity', 'fingerprint', 'generation'):
                    _check(original[0][key] == native[key])
            if state['claim'] is None:
                task = (cancellation['originals'][attempt['task_id']] if cancellation is not None
                        else entry['tasks'][attempt['task_id']])
                _check(attempt['state'] == ('cancelled' if cancellation is not None and task['status'] not in ('completed', 'failed', 'cancelled', 'superseded') else 'queued') and native['phase'] in ('prepared', 'unknown')
                       and native['fingerprint'] == dict(status=task['status'], block_kind=task['block_kind'],
                           count=task['orchestration_step_count'], session_id=task['current_session_id'],
                           agent=task['assigned_agent'], fanout=task['active_fanout'], jobs=task['blocked_on_job_ids'],
                           parent=task['parent_task_id'], brief_digest=_hash(task['brief'].encode('utf8'))))
                queued = state.get('queue_owner')
                if queued is not None:
                    _check(native['id'] == queued['claim_identity'] and native['generation'] == queued['queue_generation']
                           and native['session_id'] == queued['native']['session_id']
                           and native['fingerprint'] == queued['native']['fingerprint'])
            else:
                claim = state['claim']
                _check(native['id'] == claim['invocation_id'] and native['session_id'] == attempt['session_id']
                       and native['fingerprint'] == claim['task_fingerprint']
                       and native['generation'] == claim['pause_generation'])
                _check(not (state['cleanup_recorded'] and state['cleanup']))
        storage.add('task_pause_controls', row)
    for entry in storage.runs.values():
        for attempt in entry['attempts'].values():
            state = entry['native']['stages'][attempt['id']]
            # Missing native ownership never proves teardown, including an
            # earlier attempt after the current pointer has advanced.
            captured_preparation = (state.get('cancellation') is not None and any(
                n['task_id'] == attempt['task_id'] for n in state['cancellation']['command']['native_owners']))
            state['ownership_unknown'] = (attempt['task_id'] in uncertain or ((state['claim'] is not None or state['queue_owner'] is not None or captured_preparation)
                and not (state['cleanup_recorded'] and state['cleanup'])
                and attempt['task_id'] not in selected))
        current = entry['native']['stages'][entry['attempt']['id']]
        entry['native']['ownership_unknown'] = (any(s['ownership_unknown'] for s in entry['native']['stages'].values())
            or entry['native'].get('cancellation') is not None and not entry['native']['source_settled'])
        entry['native']['queue_owner'] = current['queue_owner']
