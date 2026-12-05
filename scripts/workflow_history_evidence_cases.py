"""Long-history room and visit measurements in the existing private schema venue."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import asdict
import json
import sqlite3
import time
from typing import Any, Iterator
from unittest.mock import patch


def _callback(ns: dict[str, Any], size: int, outcome: str) -> str:
    body = dict(format='workflow-sequential-callback@2', outcome=outcome,
        content_base64='', findings=[''])
    content = min(1048576, max(1, (size - len(ns['s4bytes'](body))) // 4 * 3))
    body['content_base64'] = base64.b64encode(b'x' * content).decode()
    body['findings'][0] = 'x' * (size - len(ns['s4bytes'](body)))
    raw = ns['s4bytes'](body).decode()
    assert len(raw.encode()) == size and len(body['findings'][0]) <= 16384
    return raw


@contextmanager
def _fixture(ns: dict[str, Any], *, width: int = 1, maximum: bool = False) -> Iterator[Any]:
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_contracts import GenericLimits
    original = ns['s3_definition']
    def definition() -> dict:
        value = original()
        value['limits'] = dict(max_visits=64, max_events=256, max_recoveries=2)
        for node in value['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
            node['limits'].update(attempts=64, recoveries=2)
        value['nodes'][0]['limits']['revisions'] = 63
        value['nodes'][0]['outcomes']['again'] = dict(action='next', node='develop',
            consume_counter='node_revisions', invalidate_dependents=True)
        return value
    with patch.dict(ns, {'s3_definition': definition}):
        with ns['s5fixture'](admitted=False, maximum_identities=maximum) as f:
            limits = GenericLimits(**definition()['limits'])
            f.remaining = limits if width == 1 else tuple(limits for _ in range(width))
            _batch(ns, f, 'history-evidence', count=width)
            ns['s5release'](f)
            yield f


def _sample(f: Any) -> tuple[dict, dict, dict]:
    from runtime.workflows.sequential_task_history import read_write_history
    from runtime.workflows.sequential_history_allowance import own_counters
    with f.db.coherent_read_view() as conn:
        selected = read_write_history(conn, expected_org_slug='scratch', deadline=time.monotonic()+5,
            run_ids=frozenset((f.ids.run_id,)), run_write=True)
        assert selected.run_owned
        native = selected.budget._native_usage
        return selected.data, asdict(own_counters(selected.budget)), dict(bytes=native[0], work=native[1], rows=native[2])


def _delta(before: dict, after: dict) -> dict:
    return {key: after[key] - before[key] for key in before}


def _control(ns: dict[str, Any], f: Any, action: str, *, covered: bool = False) -> None:
    from runtime.infrastructure.db.tasks import RetryClaim
    changes = dict(operation_key='k'*128, reason='r'*512) if covered else dict(reason='short')
    if action == 'rebrief':
        changes['supplement'] = 'short'
    command = ns['s4command'](f, action, **changes)
    sid = ('history-control-' + str(command['expected_cas'])).ljust(128 if covered or getattr(f, 'maximum_identities', False) else 32, 'x')
    ns['s5newsession'](f, sid)
    f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
        'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
            ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
            '2026-12-04T00:00:00+00:00')).lastrowid
    f.conn.commit()
    f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
    task_id = 'history-recovery-' + str(command['expected_cas'])
    if getattr(f, 'maximum_identities', False):
        task_id = task_id.ljust(128, 'x')
    ns['s4apply'](f, command, task_id=task_id)


def _advance(ns: dict[str, Any], f: Any, size: int) -> None:
    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
    ordinal, active = run['visit_count'], run['active_visit_id']
    outcome = 'pause' if ordinal <= 2 else 'again'
    ns['s4closed'](f, active, summary=_callback(ns, size, outcome), terminal='success')
    f.conn.execute('UPDATE task_results SET confidence_score=80 WHERE confidence_score IS NULL')
    f.conn.commit()
    capture = f.org.workflow_authority.capture_admission()
    f.history_phase = 'acceptance'
    with f.org.workflow_authority.admission_writer(capture) as conn:
        f.dispatcher._accept_generic_uncommitted(conn, run_id=run['id'], visit_id=active, capture=capture)
    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
    if run['state'] == 'held' and ordinal <= 2:
        event = ns['s4row'](f, 'workflow_seq_events', run['held_event_id'])
        if json.loads(event['event_bytes']).get('cause') != 'history_allowance_exhausted':
            f.history_phase = 'retry' if ordinal == 1 else 'rebrief'
            _control(ns, f, f.history_phase)


def _room(ns: dict[str, Any], f: Any) -> None:
    from runtime.workflows.sequential_history_allowance import hold_room, cancel_room, native_cancel_room
    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted, finish_cancel_and_wake_uncommitted
    active = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['active_visit_id']
    original_data, opening, native_opening = _sample(f)
    visit_count = original_data['workflow_seq_runs'][0]['visit_count']
    hold, cancel = asdict(hold_room(original_data)), asdict(cancel_room(original_data))
    with sqlite3.connect(':memory:') as saved:
        f.conn.backup(saved)
        try:
            for branch in ('held', 'running'):
                saved.backup(f.conn)
                if branch == 'running':
                    visit = ns['s4row'](f, 'workflow_seq_visits', active)
                    sid = 'history-running'.ljust(128, 'x')
                    f.conn.execute("UPDATE workflow_seq_visits SET state='running',session_id=? WHERE id=?", (sid, active))
                    f.conn.execute("UPDATE workflow_seq_runs SET progress='executing' WHERE id=?", (f.ids.run_id,))
                    f.conn.execute("UPDATE tasks SET status='in_progress',current_session_id=? WHERE id=?", (sid, visit['task_id']))
                    f.conn.commit()
                    _, opening, native_opening = _sample(f)
                else:
                    ns['s4closed'](f, active, summary=_callback(ns, 1414488, 'again'), terminal='success')
                    _, before_hold, native_before_hold = _sample(f)
                    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                            visit_id=active, expected_cas=run['cas'], compiled=f.compiled,
                            authority=f.org.workflow_authority, capture=capture)
                    _, opening, native_opening = _sample(f)
                    delta = _delta(before_hold, opening)
                    print('HISTORY_ROOM', json.dumps(dict(visits=visit_count, operation='hold', delta=delta,
                        room=hold, native_delta=_delta(native_before_hold, native_opening)), sort_keys=True), flush=True)
                    assert all(delta[k] <= hold[k] for k in delta), ('hold exceeds room', visit_count, delta, hold)
                _control(ns, f, 'cancel', covered=True)
                run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                if branch == 'running':
                    assert run['progress'] == 'cancelling', run
                    ns['s4closed'](f, active, summary=_callback(ns, 1414488, 'again'), terminal='success', preserve_session=True)
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        finish_cancel_and_wake_uncommitted(conn, f.db, org_slug='scratch', run=run,
                            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture)
                data, after, native_after = _sample(f)
                assert data['workflow_seq_runs'][0]['terminal_outcome'] == 'cancelled'
                delta = _delta(opening, after)
                native_delta = _delta(native_opening, native_after)
                # Same native derivation as the allowance, from the original
                # run selection, never an injected native capacity.
                native_room = asdict(native_cancel_room(original_data, 2, pending_callback=branch == 'running'))
                print('HISTORY_ROOM', json.dumps(dict(visits=visit_count, operation=branch+'-cancel', delta=delta,
                    room=cancel, native_delta=native_delta, native_room=native_room), sort_keys=True), flush=True)
                assert all(delta[k] <= cancel[k] for k in delta), ('cancel exceeds room', visit_count, delta, cancel)
                assert all(native_delta[k] <= native_room[k] for k in native_delta), ('native cancel exceeds room', native_delta, native_room)
        finally:
            saved.backup(f.conn)


def run_history_cases(ns: dict[str, Any], selected: str) -> None:
    # Full history is deliberately a durable-job selector. The quick prefix
    # owns the same room assertions before committing the measurement code.
    assert selected in ('allowance-history3', 'allowance-history')
    limit = 3 if selected.endswith('3') else 64
    measured = set()
    with _fixture(ns, maximum=True) as f:
        with sqlite3.connect(':memory:') as last:
            while True:
                run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                visits = run['visit_count']
                if visits in (3, 6, 16) and visits not in measured:
                    _room(ns, f)
                    measured.add(visits)
                if visits >= limit:
                    if visits not in measured:
                        _room(ns, f)
                        measured.add(visits)
                    print('HISTORY_BOUNDARY', json.dumps(dict(visits=visits, ended='quick-prefix' if limit == 3 else 'workflow-max-visits', measured=sorted(measured))), flush=True)
                    break
                f.conn.backup(last)
                try:
                    _advance(ns, f, 128)
                except (ValueError, RuntimeError, sqlite3.Error) as error:
                    from runtime.workflows.sequential_refusals import diagnostic
                    reason = diagnostic(error)
                    assert reason is not None and reason.cause.value in (
                        'call_budget_exhausted', 'call_deadline_exceeded', 'history_allowance_exhausted'), (type(error).__name__, str(error))
                    print('HISTORY_BOUNDARY', json.dumps(dict(visits=visits, ended=str(error),
                        cause=reason.cause.value, meter=_ending_meter(error), measured=sorted(measured))), flush=True)
                    last.backup(f.conn)
                    if visits not in measured:
                        _room(ns, f)
                        measured.add(visits)
                    break
                current = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                if current['state'] == 'held':
                    event = ns['s4row'](f, 'workflow_seq_events', current['held_event_id'])
                    print('HISTORY_BOUNDARY', json.dumps(dict(visits=visits, ended=json.loads(event['event_bytes']).get('cause'), measured=sorted(measured))), flush=True)
                    last.backup(f.conn)
                    if visits not in measured:
                        _room(ns, f)
                        measured.add(visits)
                    break
                assert current['visit_count'] == visits + 1, (visits, current['state'], current['progress'], current['visit_count'], current['event_count'])
    print('PASS long-history room; real writers/constants; measured', sorted(measured), flush=True)


def _ending_meter(error: BaseException) -> dict | None:
    from runtime.workflows._read_exhaustion import ReadExhaustion
    seen, pending = set(), [error]
    while pending:
        value = pending.pop()
        if id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, ReadExhaustion):
            meter = value.allowance
            return dict(kind=type(meter).__module__+'.'+type(meter).__qualname__,
                dimension=value.dimension, requested=value.requested, remaining=value.remaining,
                counters={key: getattr(meter, key, 0) for key in ('consumed', 'traversed', 'accepted_rows', 'sql_steps')})
        pending.extend(item for item in (value.__cause__, value.__context__) if item is not None)
    return None


def run_visit_case(ns: dict[str, Any], selected: str) -> None:
    from contextlib import nullcontext
    from scripts.workflow_run_baseline import observe_meters, _totals
    from runtime.workflows.sequential_refusals import diagnostic
    cases = dict(allowance_visits_2k=(2048, 1), allowance_visits_20k=(20480, 1),
        allowance_visits_200k=(204800, 1), allowance_visits_max=(1414488, 1),
        allowance_visits_2k_three=(2048, 3), allowance_visits_20k_three=(20480, 3))
    size, width = cases[selected.replace('-', '_')]
    allowance = []
    try:
        from runtime.workflows import sequential_history_allowance as policy
    except ImportError:
        instrument = nullcontext()
    else:
        real = policy.require_room
        def observe(data: dict, own: Any, capacity: Any, **kwargs: Any) -> None:
            try:
                real(data, own, capacity, **kwargs)
            except policy.HistoryAllowanceExhausted:
                allowance.append(dict(own=asdict(own), capacity=asdict(capacity), native=kwargs.get('native'),
                    hold=asdict(policy.hold_room(data)), cancel=asdict(policy.cancel_room(data))))
                raise
        instrument = patch.object(policy, 'require_room', observe)
    with instrument, _fixture(ns, width=width) as f:
        for _ in range(65):
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            visits = run['visit_count']
            error = None
            with observe_meters() as meters:
                try:
                    _advance(ns, f, size)
                except (ValueError, RuntimeError, sqlite3.Error) as exc:
                    error = exc
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_visits WHERE run_id=?',
                (f.ids.run_id,)).fetchone()[0] == run['visit_count']
            if error is not None:
                cause = diagnostic(error)
                assert cause is not None and cause.cause.value in (
                    'call_budget_exhausted', 'call_deadline_exceeded', 'history_allowance_exhausted'), (type(error).__name__, str(error))
                # Callback and native closure commit before acceptance. A refused
                # growing writer may retain those original facts, not a partial
                # candidate transition. The whole-refusal keepers own atomicity.
                ending = dict(error_type=type(error).__name__, code=str(error),
                    cause=cause.cause.value, meter=_ending_meter(error))
            elif run['state'] == 'held':
                event = ns['s4row'](f, 'workflow_seq_events', run['held_event_id'])
                payload = json.loads(event['event_bytes'])
                ending = dict(cause=payload.get('cause') or payload.get('decision', {}).get('reason'), meter=None)
                if ending['cause'] != 'history_allowance_exhausted':
                    assert visits == 64, (visits, ending, payload)
                    ending['cause'] = 'workflow_visit_limit'
            else:
                assert run['visit_count'] == visits + 1
                continue
            ending.update(ending_phase=f.history_phase, callback_bytes=size, unfinished_runs=width, visits_reached=run['visit_count'],
                allowance=allowance[-1] if allowance else None, operation_totals=_totals(meters),
                topology='two recovery visits (retry/rebrief), then bounded self-revision; immutable-document callbacks',
                native='synthetic closure inputs; real workflow writers; unchanged product constants')
            print('D27_VISITS', json.dumps(ending, sort_keys=True), flush=True)
            return
    raise AssertionError('authored 64-visit limit was not reached or refused')
