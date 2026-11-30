"""Coding-owned ordered edges through final manager; no generic delegate or external effect.

The native outer owner records settlement first. A separate current-authority
transaction reselects that original result and graph. Only committed queued
work is notified. A performed merge returns the original source and carrier
only after positive original native settlement.
"""
from __future__ import annotations

from copy import deepcopy
import json
from datetime import datetime
from typing import Any

from runtime.models import TaskRecord
from runtime.workflows.coding_revision import current_stage, independent
from runtime.workflows._coding_import_support import _capture
from runtime.workflows._coding_settings_execution import _current_configuration, _read_json
from runtime.workflows.coding_authority_history import _Budget, _decoded
from runtime.workflows.coding_bootstrap import encode_row, identity
from runtime.workflows.coding_saved_records import _canonical, _check, _hash
from runtime.workflows.coding_start import CodingStartError
from runtime.workflows.coding_start_history import rows
from runtime.workflows.coding_start_records import parse_final_output, parse_stage_output, selected_repository


def settled_upstreams(entry: dict, *, budget: _Budget | None = None) -> tuple[dict, list]:
    """Original INTEGER callbacks, successful hosts AND positive native outer closure."""
    _check(entry['native'].get('cancellation') is None)
    pins, results, subject, findings = {}, [], None, set()
    for stage, outcome in (('development', 'produced'), ('code_review', 'APPROVE'), ('qa', 'PASS')):
        attempt = current_stage(entry['attempts'], entry['attempt']['revision'], stage)
        _check(attempt is not None)
        native = entry['native']['stages'][attempt['id']]
        result = native['callback']
        _check(attempt['state'] == 'completed' and native['source_settled']
               and native['cleanup_recorded'] and native['cleanup'] and native['terminal'] == 'success'
               and native['claim'] is not None and not native.get('ownership_unknown')
               and result is not None and type(result['output_summary']) is str
               and len(result['output_summary']) <= 65536)
        if budget is not None:
            budget.consumed += 12 * len(result['output_summary'])
            _check(budget.remaining_bytes >= 0)
        output = parse_stage_output(result, instance=entry['run']['instance_id'], attempt=attempt,
            work=entry['command']['work'], subject=subject)
        if budget is not None:
            _decoded(output, budget)
        _check(output['outcome'] == outcome and output['findings'] not in findings)
        subject = output['subject']
        findings.add(output['findings'])
        pins[stage] = dict(attempt_id=attempt['id'], task_id=attempt['task_id'],
            session_id=attempt['session_id'], principal=attempt['principal'], result_id=result['id'],
            outcome=outcome, output_digest=_hash(result['output_summary'].encode('utf8')))
        results.append(dict(identity=pins[stage], summary=result['output_summary'], verdict=result['verdict']))
    return pins, results


def final_selection(entry: dict, *, budget: _Budget | None = None) -> dict:
    from runtime.workflows.coding_start_records import CodingBoundFinalSelection, CodingFinalSelection, CodingRevisionFinalSelection
    pins, results = settled_upstreams(entry, budget=budget)
    a = entry['attempt']
    if budget is not None:
        budget.consumed += 4 * len(a['scope_bytes'])
        _check(budget.remaining_bytes >= 0)
    scope = json.loads(a['scope_bytes'])
    if budget is not None:
        _decoded(scope, budget)
    revised = scope['format'] == 'workflow-coding-final-scope@3' or scope['format'] == 'workflow-coding-final-scope@4' and a['revision'] > 1
    repaired = revised or scope['format'] in ('workflow-coding-final-scope@2', 'workflow-coding-final-scope@4')
    bound = {}
    if repaired:
        reference = selected_repository(entry['mapping'], entry['command']['work'])
        _check(scope['repository_reference'] == reference and entry['native'].get('workspace') is not None)
        bound = dict(repository_reference=reference, workspace=entry['native']['workspace'])
    selected = (CodingRevisionFinalSelection if revised else CodingBoundFinalSelection if repaired else CodingFinalSelection).model_validate(dict(
        format='workflow-coding-final-selection@3' if revised else 'workflow-coding-final-selection@2' if repaired else 'workflow-coding-final-selection@1', **bound,
        instance_id=entry['run']['instance_id'], attempt_id=a['id'], task_id=a['task_id'],
        session_id=a['session_id'], principal=a['principal'], revision=a['revision'],
        subject=scope['subject'], upstream_results=pins, results=results,
        release=entry['command']['release'], mapping=entry['command']['mapping'], scope_digest=a['scope_digest'])).model_dump()
    if budget is not None:
        _decoded(selected, budget)
    return selected


def _settled(entry: dict, *, budget: _Budget | None = None, manager_retry: bool = False) -> dict | None:
    attempt, native = entry['attempt'], entry['native']
    retry_hold = (manager_retry and attempt['stage'] == 'manager_closeout' and entry['run']['state'] == 'held'
                  and native.get('manager_retry_hold') is not None)
    if ((entry['run']['state'] != attempt['stage'] and not retry_hold) or attempt['state'] != 'completed'
            or native.get('ownership_unknown') or not native['source_settled']
            or not native['cleanup_recorded'] or not native['cleanup'] or native['terminal'] != 'success'):
        return None
    result = native['callback']
    if result is None:
        return None
    scope = None if attempt['stage'] == 'development' else json.loads(attempt['scope_bytes'])
    if budget is not None:
        _check(type(result['output_summary']) is str and len(result['output_summary']) <= 65536)
        budget.consumed += 12 * len(result['output_summary'])
        _check(budget.remaining_bytes >= 0)
    if attempt['stage'] == 'manager_closeout':
        selected = final_selection(entry, budget=budget)
        output = parse_final_output(result, instance=entry['run']['instance_id'], attempt=attempt,
            work=entry['command']['work'], subject=scope['subject'], upstream=selected['upstream_results'], selected=selected)
        _check(output['evidence']['intent']['selected_digest'] == _hash(_canonical(selected)))
        _check(all(json.loads(v['summary'])['findings'] != output['findings'] for v in selected['results']))
        if budget is not None:
            _decoded(output, budget)
        return output
    output = parse_stage_output(result, instance=entry['run']['instance_id'], attempt=attempt,
        work=entry['command']['work'], subject=None if scope is None else scope['subject'])
    if budget is not None:
        _decoded(output, budget)
    if attempt['stage'] == 'development' and attempt['revision'] > 1:
        own = json.loads(attempt['scope_bytes'])
        _check(output['subject']['head'] != own['previous_subject']['head'])
    if attempt['stage'] == 'qa':
        for stage, outcome in (('development', 'produced'), ('code_review', 'APPROVE')):
            upstream = current_stage(entry['attempts'], entry['attempt']['revision'], stage)
            _check(upstream is not None)
            original = native['stages'][upstream['id']]['callback']
            _check(original is not None and type(original['output_summary']) is str
                   and len(original['output_summary']) <= 65536)
            if budget is not None:
                budget.consumed += 12 * len(original['output_summary'])
                _check(budget.remaining_bytes >= 0)
            prior = parse_stage_output(original, instance=entry['run']['instance_id'], attempt=upstream,
                work=entry['command']['work'], subject=output['subject'])
            if budget is not None:
                _decoded(prior, budget)
            _check(prior['outcome'] == outcome and prior['findings'] != output['findings'])
    return output


def _admission(dispatcher: Any, conn: Any, entry: dict, capture: Any, sessions: tuple,
               budget: _Budget, *, destination: str | None = None, target: int | None = None, manager_retry: bool = False) -> dict:
    from runtime.workflows.activation import author_capacity_blocked
    org, db = dispatcher.org, dispatcher.db
    _check(not org._runner_admission_closed and org.orchestrator._db is db)
    org.workflow_authority._validate_admission_uncommitted(conn, capture)
    mapping = entry['mapping']
    current = _read_json(capture.ready.snapshot_bytes, budget)
    _current_configuration(mapping, current, entry['command'], budget)
    roles, source = entry['roles'], entry['source']
    _check(org.teams.teams_for_manager(source['principal']) == (roles['agent_manager']['team'],)
           and len({b['principal'] for b in roles.values()}) == 4)
    root, pause = db._task_pause_store.held_uncommitted(source['task_id'])
    _check(pause is not None and root['id'] == source['root_ancestor_id'] and not pause['held'])
    pending, closure = [source['task_id']], {}
    while pending:
        budget.step()
        key = pending.pop()
        if key in closure:
            continue
        _check(len(closure) < 512)
        selected = list(rows(conn, 'tasks', budget, where='id=?', args=(key,), maximum=1))
        _check(len(selected) == 1)
        row = selected[0]
        closure[key] = row
        _check(row['cancelled_at'] is None and row['zombie_flagged_at'] is None
               and row['active_chain'] is None and row['active_fanout'] is None)
        pending.extend(r['id'] for r in rows(conn, 'tasks', budget,
            where='parent_task_id=? OR revisit_of_task_id=?', args=(key, key), maximum=512))
        pending.extend(row[k] for k in ('parent_task_id', 'revisit_of_task_id') if row[k] is not None)
    _check(not any(e['task_id'] in closure for e in pause['journal']['entries']))
    qa = entry['attempt']['stage'] == 'code_review'
    final = entry['attempt']['stage'] == 'qa'
    from runtime.workflows.coding_revision import ROLES
    independent(entry['attempts'], roles)
    reviewer = roles[ROLES[destination] if destination is not None else 'agent_manager' if final else 'qa_engineer' if qa else 'code_reviewer']['principal']
    if destination is not None:
        _check(type(target) is int and (1 if manager_retry else 2) <= target <= min(3, source['budgets']['coding_revision_limit']))
    if manager_retry:
        _check(destination == 'manager_closeout' and target == entry['attempt']['revision']
               and entry['run']['state'] == 'held' and entry['native'].get('manager_retry_hold') is not None)
    _check((entry['attempt']['stage'] in ('development', 'code_review', 'qa') or manager_retry)
           and source['budgets']['coding_revision_limit'] >= 1
           and len(entry['attempts']) + 1 <= source['budgets']['coding_attempt_limit']
           and entry['run']['cas_version'] + (2 if manager_retry else 3 if qa or final else 4) <= source['budgets']['coding_event_limit'])
    _check(len(sessions) <= 1024)
    if author_capacity_blocked(conn, author=reviewer, task_id=None, active_sessions=sessions):
        raise CodingStartError('coding_capacity_unavailable')
    authority = _capture(capture, identity('edge-admission', entry['run']['instance_id'],
        entry['run']['cas_version']), _canonical(entry['command']))
    pin = authority['pin']
    record = dict(id=authority['admission_record_id'], namespace=pin['namespace'], generation=pin['generation'],
        request_digest=_hash(_canonical(entry['command'])), admitted_by='service:' + dispatcher.producer)
    result = dict(format='workflow-coding-edge-admission@3' if final else 'workflow-coding-edge-admission@2' if qa else 'workflow-coding-edge-admission@1', authority=authority, record=record,
        tasks=[encode_row(closure[k]) for k in sorted(closure)],
        pause=encode_row({k: v for k, v in pause.items() if k != 'journal'}),
        move=None, sessions=[list(s) for s in sessions],
        capacity_tasks=[encode_row(r) for r in rows(conn, 'tasks', budget,
            where="assigned_agent=? AND status='in_progress' AND block_kind IS NULL AND cancelled_at IS NULL AND current_session_id IS NOT NULL",
            args=(reviewer,))],
        work_hours=[encode_row(r) for r in rows(conn, 'work_hours', budget,
            where="agent_name=? AND status='running'", args=(reviewer,))],
        max_revise_rounds=source['budgets']['max_revise_rounds'])
    if destination is not None:
        result.update(format='workflow-coding-edge-admission@5' if manager_retry else 'workflow-coding-edge-admission@4', destination=destination, target_revision=target,
            attempt_count=len(entry['attempts']))
    _check(len(_canonical(result)) <= 4194304)
    conn.execute('INSERT INTO workflow_admission_records VALUES (?,?,?,?,?)', tuple(record.values()))
    return result
