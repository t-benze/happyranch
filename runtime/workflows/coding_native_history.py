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
from runtime.workflows.coding_authority_history import _decoded
from runtime.workflows.coding_bootstrap import decode_row, encode_row, identity
from runtime.workflows._coding_settings_execution import _read_authority, _read_json
from runtime.workflows.coding_saved_records import (
    _canonical, _check, _closed, _hash, _integer, _timestamp, _token,
)
from runtime.workflows.coding_source_history import _TASK_COLUMNS, _TASK_TYPES

KINDS = ('session_bound', 'launch_reserved', 'launch_observed', 'callback_recorded',
         'terminal_recorded', 'cleanup_settled', 'held', 'host_reconciled')
FACTS = {
    'session_bound': 'claim session_start_audit_id session_purpose session_id',
    'launch_reserved': 'host retry',
    'launch_observed': 'host',
    'callback_recorded': 'accepted attempt_id session_id callback_digest historical_only',
    'terminal_recorded': 'host accepted_result_id terminal_class positive_no_launch outer_cleanup_pending',
    'cleanup_settled': 'host_identity claim_token pause_entry_id disposition_bytes_base64 disposition_digest settled execution_unknown settlement_error',
    'held': 'reason owner_event_ids resume_state required_owner required_action',
    'host_reconciled': 'host source_owner_event_ids observation_bytes_base64 observation_digest recovery_owner',
}
HOST_KEYS = ('logical_request_key execution_key invocation_id host_attempt session_id claim_token claim_owner '
             'launch_started request_bytes_base64 request_digest handle_id backend terminal_receipt cleanup')
CLAIM_KEYS = 'token owner invocation_id pause_entry_id pause_generation task_fingerprint claimed_at'


def _row(value: Any) -> dict:
    row = decode_row(value)
    _check(set(row) == set(_TASK_COLUMNS))
    for name, types in zip(_TASK_COLUMNS, _TASK_TYPES, strict=True):
        item = row[name]
        actual = ('null' if item is None else 'integer' if type(item) is int else
                  'real' if type(item) is float else 'text' if type(item) is str else 'invalid')
        _check(actual in types)
    return row


def _audit(conn: Any, budget: Any, row: dict, storage: Any) -> None:
    from runtime.workflows.coding_start_history import rows, same
    _integer(row['id'], 1)
    actual = list(rows(conn, 'audit_log', budget, where='id=?', args=(row['id'],), maximum=1))
    _check(len(actual) == 1 and same(actual[0], row))
    storage.add('audit_log', row)


def _host(value: Any, claim: dict, sid: str, principal: str, org: str, attempt_id: str, budget: Any) -> dict:
    host = _closed(value, HOST_KEYS)
    _check(host['claim_token'] == claim['token'] and host['claim_owner'] == claim['owner']
           and host['invocation_id'] == claim['invocation_id'] and host['session_id'] == sid
           and host['host_attempt'] == 0 and type(host['host_attempt']) is int
           and host['launch_started'] is True)
    raw = base64.b64decode(host['request_bytes_base64'], validate=True)
    request = _closed(_read_json(raw, budget, 1048576),
                      'org invocation_kind logical_id executor_profile enqueued_at retry_attempt agent_id')
    _check(host['request_digest'] == _hash(raw) and _canonical(request) == raw
           and request['org'] == org and request['invocation_kind'] == 'task'
           and request['logical_id'] == host['logical_request_key']
           and request['retry_attempt'] == 0 and type(request['retry_attempt']) is int)
    _token(host['logical_request_key'])
    _check(host['execution_key'] == host['logical_request_key'])
    _check(request['agent_id'] == principal
           and host['logical_request_key'] == identity('host', attempt_id, claim['invocation_id'])
           and type(request['enqueued_at']) in (int, float) and request['enqueued_at'] >= 0)
    for name in ('handle_id', 'backend'):
        if host[name] is not None:
            _token(host[name])
    return host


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


def _admission(conn: Any, org: str, budget: Any, value: Any, *, callback: bool,
               command: dict, mapping: dict, roles: dict, source: dict, tasks: dict,
               run: dict, attempt: dict, native: dict, claim: dict | None, source_ancestors: list, storage: Any) -> None:
    """Independent original-time predicates; no current roster substitution."""
    from runtime.workflows._coding_settings_execution import _current_configuration, _native_format, _settings_family
    from runtime.workflows.coding_start_records import effective_mapping
    from runtime.workflows.coding_authority_history import _capture_admission
    from runtime.infrastructure.task_pause_controls import decode_journal
    from runtime.workflows.coding_start_history import rows, same
    new = _settings_family(command)
    value = _closed(value, 'format phase authority manager_teams tasks bindings pause invocation move capacity '
                    'max_revise_rounds effective_bindings_base64 record'
                    + (' settings mapping' if new and attempt['stage'] == 'development' else '')
                    + (' attempt_id revision' if attempt['revision'] > 1 or attempt['attempt_sequence'] > 1 else ''))
    if new and attempt['stage'] == 'development':
        _check(same(value['settings'], command['settings']) and same(value['mapping'], command['mapping']))
    if attempt['revision'] > 1 or attempt['attempt_sequence'] > 1:
        _check(value['attempt_id'] == attempt['id'] and type(value['revision']) is int and value['revision'] == attempt['revision'])
    _check(value['format'] == ('workflow-coding-successor-native-admission@1' if attempt['attempt_sequence'] > 1 else 'workflow-coding-revision-native-admission@1' if attempt['revision'] > 1 else _native_format(command, attempt['stage']))
           and value['phase'] == ('callback' if callback else 'launch'))
    original_native = value['invocation']
    _check(same(original_native, native))
    native = original_native
    authority = value['authority']
    grant, snapshot = _read_authority(authority, org, budget)
    _check(grant == _canonical(command) and authority['admission_record_id'] == identity(
        'native-admission', attempt['id'], native['id'], run['cas_version']))
    pin = authority['pin']
    expected_record = dict(id=authority['admission_record_id'], namespace=pin['namespace'],
        generation=pin['generation'], request_digest=_hash(grant), admitted_by='service:coding-dispatcher:' + org)
    _check(same(value['record'], expected_record))
    _capture_admission(conn, expected_record, authority, budget)
    storage.add('workflow_admission_records', expected_record)
    _current_configuration(mapping, snapshot, command, budget)
    _check(roles == effective_mapping(mapping, command)['roles']
           and value['manager_teams'] == [roles['agent_manager']['team']]
           and roles['agent_manager']['principal'] == source['principal'])
    from runtime.workflows.coding_bootstrap import effective_bindings
    _check(base64.b64decode(value['effective_bindings_base64'], validate=True) ==
           effective_bindings(run['instance_id'], roles))
    _check(type(value['tasks']) is list and 1 <= len(value['tasks']) <= 512)
    closure = {}
    for encoded in value['tasks']:
        row = _row(encoded)
        _check(row['id'] not in closure)
        closure[row['id']] = row
    for key, row in tasks.items():
        _check(key in closure and same(closure[key], row) and row['cancelled_at'] is None
               and row['zombie_flagged_at'] is None)
    leaf = tasks[attempt['task_id']]
    role = {'development': 'implementer', 'code_review': 'code_reviewer',
            'qa': 'qa_engineer', 'manager_closeout': 'agent_manager'}[attempt['stage']]
    _check((leaf['assigned_agent'], leaf['team']) ==
           (roles[role]['principal'], roles[role]['team']))
    chain, seen = [], set()
    current = leaf
    while True:
        _check(current['id'] not in seen and len(chain) < 23)
        seen.add(current['id'])
        chain.append(current)
        _check(current['cancelled_at'] is None and current['zombie_flagged_at'] is None
               and current['team'] == (roles[role]['team'] if new and current['id'] == leaf['id']
                                       else roles['agent_manager']['team'])
               and current['status'] not in ('completed', 'failed', 'cancelled', 'superseded'))
        if current['parent_task_id'] is None:
            break
        _check(current['parent_task_id'] in closure)
        current = closure[current['parent_task_id']]
    _check(chain[-1]['id'] == source['root_ancestor_id'] and chain[2]['id'] == source['task_id']
           and same(chain[3:], source_ancestors))
    for task in closure.values():
        for key in ('parent_task_id', 'revisit_of_task_id'):
            _check(task[key] is None or task[key] in closure)
    pause = _closed(decode_row(value['pause']), 'root_task_id schema_version held generation paused_at resumed_at updated_at actor release_pending_generation admission_journal_json')
    _check(type(pause['schema_version']) is int)
    _check(pause['root_task_id'] == source['root_ancestor_id'] and pause['schema_version'] == 1)
    _integer(pause['generation'])
    _integer(pause['held'])
    _check(pause['held'] in (0, 1) and pause['held'] == pause['generation'] % 2
           and native['generation'] <= pause['generation'])
    journal = decode_journal(pause['admission_journal_json'])
    matches = [e for e in journal['entries'] if e['id'] == native['id']]
    _check(matches == [native] and native['owner'] == 'coding' and native['owner_identity'] == {}
           and native['task_id'] == leaf['id'] and native['agent'] == attempt['principal']
           and native['org'] == org and native['root_task_id'] == source['root_ancestor_id']
           and not native['context'].get('execution_unknown') and not native['context'].get('producer_settled'))
    f = native['fingerprint']
    _check(f['brief_digest'] == _hash(leaf['brief'].encode('utf8')) and f['parent'] == leaf['parent_task_id']
           and f['agent'] == leaf['assigned_agent'] == attempt['principal'])
    limits = source['budgets']
    _check(type(value['max_revise_rounds']) is int and value['max_revise_rounds'] == limits['max_revise_rounds']
           and 1 <= attempt['revision'] <= min(3, limits['coding_revision_limit'])
           and (attempt['attempt_sequence'] == 1 or attempt['attempt_sequence'] == 2
                and attempt['stage'] == 'manager_closeout' and limits['coding_same_principal_retry_limit'] >= 1)
           and limits['coding_attempt_limit'] >= ({'manager_closeout': 4, 'qa': 3, 'code_review': 2}.get(attempt['stage'], 1))
           and leaf['session_timeout_seconds'] == limits['session_timeout_seconds']
           and tasks[source['task_id']]['orchestration_step_count'] == limits['source_step']
           and tasks[source['task_id']]['revision_count'] == limits['source_revision']
           and run['state'] == attempt['stage'] and run['cas_version'] + (1 if callback else 2) <= limits['coding_event_limit'])
    if callback:
        _check(value['capacity'] is None and claim is not None
               and native['id'] == claim['invocation_id'] == claim['pause_entry_id']
               and native['fingerprint'] == claim['task_fingerprint'] and native['generation'] == claim['pause_generation']
               and leaf['status'] == 'in_progress' and leaf['block_kind'] is None
               and leaf['current_session_id'] == native['session_id'] == attempt['session_id']
               and leaf['orchestration_step_count'] == f['count'] + 1
               and native['phase'] in ('possible_launch', 'running', 'result_processing'))
    else:
        _check(pause['held'] == 0 and native['generation'] == pause['generation']
               and native['phase'] == 'prepared' and leaf['status'] == 'pending'
               and leaf['current_session_id'] is None and leaf['block_kind'] is None
               and f['count'] == leaf['orchestration_step_count'] and f['session_id'] is None)
        capacity = _closed(value['capacity'], 'sessions tasks work_hours')
        _check(type(capacity['sessions']) is list and len(capacity['sessions']) <= 1024
               and capacity['tasks'] == [] and capacity['work_hours'] == [])
        for session in capacity['sessions']:
            _check(type(session) is list and len(session) == 3 and all(type(v) is str and v for v in session)
                   and (session[1] != attempt['principal'] or session[0] == leaf['id']))
    if value['move'] is not None:
        from runtime.infrastructure.team_move_store import MoveRequest, _decode
        move = decode_row(value['move'])
        request = _decode(MoveRequest, move['request_bytes'])
        actual = list(rows(conn, 'team_move_operations', budget,
            where='operation_id=?', args=(move['operation_id'],), maximum=1))
        _check(len(actual) == 1 and actual[0]['request_bytes'] == move['request_bytes']
               and actual[0]['request_digest'] == move['request_digest'] == _hash(move['request_bytes'])
               and request.org_slug == org and move['active_slot'] == 1)
        affected = set(request.affected_agents)
        def referenced(item):
            if type(item) is dict:
                return (any(item.get(k) in affected for k in ('agent', 'manager_agent', 'principal')
                            if type(item.get(k)) is str) or item.get('team') == request.source_team
                        or any(referenced(v) for v in item.values()))
            return type(item) is list and any(referenced(v) for v in item)
        _check(not referenced(roles))
        for task in closure.values():
            _check(task['team'] != request.source_team and task['assigned_agent'] not in affected)
            if task['assigned_agent'] is None and task['status'] not in ('completed', 'failed', 'cancelled', 'superseded'):
                team = next(t for t in snapshot['teams'] if t['name'] == task['team'])
                manager = team['manager']
                _check((manager if type(manager) is str else manager['principal']) not in affected)
            for name in ('active_chain', 'active_fanout'):
                if task[name] is not None:
                    _check(not referenced(json.loads(task[name])))
        _check(type(value['bindings']) is list and len(value['bindings']) <= 512)
        for bound in value['bindings']:
            _closed(bound, 'instance_id binding')
            binding = decode_row(bound['binding'])
            _check(_hash(binding['binding_bytes']) == binding['binding_digest'])
            payload = _read_json(binding['binding_bytes'], budget, 1048576)
            # Coding bindings carry unselected replacements as history. Only
            # the independently reconstructed effective four-role set is live.
            _check(not referenced(roles if bound['instance_id'] == run['instance_id'] else payload))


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
