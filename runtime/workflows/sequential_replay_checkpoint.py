"""Text-free continuation for the shared generic semantic replay.

Only reference keys, digests, counters and closed enum tags leave a snapshot.
Selections/findings are rehydrated from one already reduced, digest-pinned
transition. The cursor and this continuation share one atomic checkpoint.
"""
from __future__ import annotations

import hashlib
import sqlite3

from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _hashed, _require

PROJECTION = ('active_visit_id', 'held_node_id', 'held_event_id', 'cas', 'event_count',
              'visit_count', 'recovery_count', 'assignment_generation', 'last_event_id')
TAGS = dict(state=('running', 'held', 'finished'),
            progress=(None, 'queued', 'executing', 'cancelling', 'result_pending_settlement'),
            terminal_outcome=(None, 'completed', 'failed', 'cancelled'))
KINDS = ('admitted', 'transition', 'held', 'control', 'cancelled', 'cancellation_finished')


def _event(conn: sqlite3.Connection, ref: dict, budget: _ReadBudget) -> dict:
    from runtime.workflows.sequential_engine import _engine_rows
    rows = _engine_rows(conn, 'workflow_seq_events', budget, 'id=?', (ref['id'],))
    _require(len(rows) == 1 and rows[0]['event_digest'] == ref['digest'], 'replay_reference_changed')
    return _decode(_hashed(rows[0]['event_bytes'], ref['digest']), budget)


def suspend(current: dict, visits: list[dict], events: list[dict], controls: list[dict],
            prior: str, revisions: list[dict], closed: set[str], decision: dict | None,
            clock_digest: str | None) -> dict:
    projection = {key: current[key] for key in PROJECTION}
    projection.update({key: values.index(current[key]) for key, values in TAGS.items()})
    hold = next((dict(id=row['id'], digest=row['event_digest']) for row in events
                 if row['id'] == current['held_event_id']), None)
    state = dict(projection=projection, visits=[row['id'] for row in visits],
        events=[dict(id=row['id'], kind=KINDS.index(row['kind']),
                     source_visit_id=row['source_visit_id'], source_result_id=row['source_result_id'],
                     digest=row.get('event_digest', row.get('digest'))) for row in events],
        controls=[row['id'] for row in controls], prior=prior, revisions=revisions,
        closed=sorted(closed), decision=decision, hold=hold)
    if clock_digest is not None:
        state['clock'] = clock_digest
    return dict(state, digest=hashlib.sha256(_bytes(state)).hexdigest())


def restore(conn: sqlite3.Connection, run: dict, visits: list[dict], controls: list[dict],
            saved: dict, budget: _ReadBudget) -> tuple:
    state = {key: value for key, value in saved.items() if key != 'digest'}
    raw = _bytes(state)
    budget.reserve(24 * len(raw) + 512)
    _require(hashlib.sha256(raw).hexdigest() == saved['digest'], 'replay_state_digest')
    current = dict(run, **state['projection'])
    for key, values in TAGS.items():
        tag = current[key]
        _require(type(tag) is int and 0 <= tag < len(values), 'replay_state_tag')
        current[key] = values[tag]
    if state['hold'] is not None:
        body = _event(conn, state['hold'], budget)
        current['hold_cause'] = body['cause'] if body['kind'] == 'held' else body['decision']['reason']
    selections, findings = (), ()
    if state['decision'] is not None:
        from runtime.workflows.sequential_reducer import GenericDecision
        value = _event(conn, state['decision'], budget)['decision']
        for key in ('before', 'after'):
            value[key]['nodes'] = dict(value[key]['nodes'])
        decision = GenericDecision.model_validate(value)
        selections, findings = decision.selections, decision.findings
    by_visit = {row['id']: row for row in visits}
    by_control = {row['id']: row for row in controls}
    _require(all(type(row['kind']) is int and 0 <= row['kind'] < len(KINDS)
                 for row in state['events']), 'replay_event_tag')
    events = [dict(id=row['id'], run_id=run['id'], kind=KINDS[row['kind']],
                   source_visit_id=row['source_visit_id'], source_result_id=row['source_result_id'],
                   event_digest=row['digest']) for row in state['events']]
    # A cancellation has no successor. The final visit remains the original
    # owner even when a later page has already reduced cancellation_finished.
    budget.work(len(events) + len(controls))
    cancels = {row['event_id'] for row in controls if row['action'] == 'cancel'}
    fence = next((row for row in events if row['kind'] == 'cancelled' or
                  (row['kind'] == 'control' and row['id'] in cancels)), None)
    if fence is not None:
        from runtime.workflows.sequential_cancel_clock import validate_clock
        visit = by_visit[state['visits'][-1]]
        ref = dict(id=fence['id'], digest=fence['event_digest'])
        bracket = validate_clock(conn, run, visit, fence['id'], _event(conn, ref, budget), budget)
        digest = None if bracket is None else hashlib.sha256(_bytes(bracket)).hexdigest()
        _require(digest == state.get('clock'), 'replay_reference_changed')
        if (current['terminal_outcome'] == 'cancelled' and visit['session_id'] is None
                and bracket and 'confirmed' not in bracket):
            from runtime.workflows.sequential_cancel_close import validate_human_close
            from runtime.workflows.sequential_engine import _engine_rows
            final = events[-1]
            rows = _engine_rows(conn, 'workflow_seq_events', budget, 'id=? AND run_id=?', (final['id'], run['id']))
            _require(len(rows) == 1 and rows[0]['event_digest'] == final['event_digest']
                     and rows[0]['prior_digest'] == fence['event_digest'], 'replay_reference_changed')
            body = _decode(_hashed(rows[0]['event_bytes'], final['event_digest']), budget)
            validate_human_close(conn, run, visit, rows[0], body, bracket, budget)
    else:
        _require('clock' not in state, 'replay_reference_changed')
    return (current, [by_visit[key] for key in state['visits']], events,
            [by_control[key] for key in state['controls']], state['prior'], selections,
            findings, state['revisions'], set(state['closed']), state['decision'])
