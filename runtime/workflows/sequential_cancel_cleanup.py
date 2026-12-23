"""Bounded active cleanup of the exact opaque visit control after failure."""
from __future__ import annotations

from contextlib import closing, contextmanager
import hashlib
import re
import sqlite3
from typing import Any, Iterator
from uuid import uuid4

from runtime.workflows import sequential_cancel_clock as clock
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require, _sql_budget

_ACTION = 'sequential_cancel_cleanup'
_DELAYS = (1, 2, 5, 10, 30, 60)
_WATCHDOG = 10
_INVALID = 'cancellation_cleanup_conflict'


def _elapsed(start: dict, now: dict, seconds: int) -> bool:
    key = 'elapsed_us' if start['boot'] and start['boot'] == now['boot'] else 'utc_us'
    return now[key] - start[key] >= seconds * 1_000_000


def _origin(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> dict | None:
    records = clock._receipts(conn, visit['task_id'], budget)
    if clock._RETURNED not in records or clock._TAKEN not in records:
        return None
    take, _, raw = records[clock._TAKEN]
    target = _decode(raw, budget)
    if type(target) is not dict or 'invocation' not in target:
        return None
    end, _, returned = records[clock._RETURNED]
    with closing(conn.execute(
            "SELECT id,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=1024 "
            "THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? LIMIT 2", (visit['task_id'], clock._EXPIRY))) as rows:
        budget.reserve(8192)
        budget.candidate()
        row = rows.fetchone()
        budget.candidate()
        _require(row is not None and row[1] is not None and rows.fetchone() is None, _INVALID)
        failure = _decode(row[1].encode(), budget)
    start = clock.failure_time(conn, visit, budget, row[0], failure)
    if start is None:
        return None
    ordinal, observed = start
    link = clock._digest([target, end, _decode(returned, budget), row[0], failure, ordinal])
    return dict(id=max(ordinal, end), slot=0, state='returned', observed=observed,
                generation=take, take=clock._digest(target), target=link)


def _next(event: str, previous: dict, state: str, observed: dict, claim: str, result: str | None = None) -> dict:
    value = dict(version=1, event=event, generation=previous['generation'], target=previous['target'], take=previous['take'],
                 prior=clock._digest(previous), slot=previous['slot'] + int(state == 'claimed'),
                 claim=claim, state=state, observed=observed)
    if state == 'returned':
        value['result'] = result
    return value


def history(conn: sqlite3.Connection, visit: dict, event: str, budget: _ReadBudget) -> dict | None:
    """Replay at most claim, overdue and return per slot. A missing return never ages out."""
    last = None
    claims = set()
    with closing(conn.execute(
            "SELECT id,agent=?,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 1024 THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? ORDER BY id LIMIT 19", (visit['principal'], visit['task_id'], _ACTION))) as rows:
        while True:
            budget.reserve(8192)
            row = rows.fetchone()
            if row is None:
                return last
            budget.candidate()
            ordinal, agent, raw = row
            if last is None:
                last = _origin(conn, visit, budget)
            _require(last is not None and ordinal > last['id'] and agent == 1 and raw is not None, _INVALID)
            value = _decode(raw.encode(), budget)
            _require(type(value) is dict and clock._sample_valid(value.get('observed')), _INVALID)
            state, claim, now = value.get('state'), value.get('claim'), value['observed']
            if last['state'] == 'returned':
                _require(state == 'claimed' and last['slot'] < len(_DELAYS)
                    and type(claim) is str and claim not in claims and re.fullmatch('[a-f0-9]{32}', claim)
                    and _elapsed(last['observed'], now, _DELAYS[last['slot']]), _INVALID)
                claims.add(claim)
            else:
                _require(claim == last['claim'], _INVALID)
                if state == 'overdue':
                    _require(last['state'] == 'claimed' and _elapsed(last['observed'], now, _WATCHDOG), _INVALID)
                else:
                    _require(state == 'returned' and value.get('result') in ('exception', 'returned', 'changed'), _INVALID)
            expected = _next(event, last, state, now, claim, value.get('result'))
            _require(_bytes(expected) == raw.encode(), _INVALID)
            last = dict(expected, id=ordinal)


def failure_cleanup(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> str:
    """Read the tip already authenticated by validate_expiry in this snapshot."""
    if clock._drain_row(conn, visit, budget):
        return 'verified'
    budget.reserve(8192)
    with closing(conn.execute(
            "SELECT payload FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? ORDER BY id DESC LIMIT 1", (visit['task_id'], _ACTION))) as rows:
        budget.candidate()
        row = rows.fetchone()
    if row is not None:
        last = _decode(row[0].encode(), budget)
        if last['slot'] == len(_DELAYS) and last['state'] == 'returned':
            return 'exhausted'
    return 'pending'


def _original(org: Any, visit: dict, last: dict) -> clock.InitialStop | None:
    """Called under the DB lock. Never reconstruct an invocation from a stored PID or SID."""
    from runtime.orchestrator.host_supervisor import CancellationToken
    key, agent, sid = visit['task_id'], visit['principal'], visit['session_id']
    store = getattr(org.db, '_task_pause_store', None)
    if not sid or store is None or org.sessions.get_active(key, agent) != sid:
        return None
    live = store.live_for_task(key)
    if len(live) != 1:
        return None
    identity, inv = live[0]
    if (inv.agent, inv.session_id) != (agent, sid) or inv.store is not store or inv.orch is not org.orchestrator:
        return None
    for owner in getattr(inv, '_sequential_cancel_owners', ()):
        stop = owner.stops.get(key)
        if (owner.org is not org or not owner.committed or stop is None or stop.receipt is None
                or stop.receipt[0] != last['generation'] or stop.identity != identity or stop.session != sid
                or owner.originals[identity][1] is not inv or stop.control is not getattr(inv, 'cancel_control', None)):
            continue
        if stop.receipt[1] != agent or hashlib.sha256(stop.receipt[2]).hexdigest() != last['take']:
            continue
        token = getattr(stop.control, '__self__', None)
        if (isinstance(token, CancellationToken) and token.cancelled and token.cancel == stop.control
                and org.sessions.get_cancel_control(key, agent) == token.cancel
                and stop.attempt is not None and token.current_control() is stop.attempt):
            return stop
    return None


def _due(last: dict, now: dict) -> bool:
    if last['state'] == 'claimed':
        return _elapsed(last['observed'], now, _WATCHDOG)
    slot = last['slot']
    return last['state'] == 'returned' and slot < len(_DELAYS) and _elapsed(last['observed'], now, _DELAYS[slot])


@contextmanager
def _writer(org: Any, run_id: str) -> Iterator[tuple]:
    """Replay and compare the current tail under the same immediate writer as the append."""
    with clock.cleanup_writer(org, run_id) as (conn, run, visit, budget):
        _require(clock._drain_row(conn, visit, budget) is None, _INVALID)
        event = run['last_event_id']
        last = history(conn, visit, event, budget) or _origin(conn, visit, budget)
        budget.reserve(16384)
        yield conn, visit, event, last


def _append(conn: sqlite3.Connection, visit: dict, value: dict) -> dict:
    raw = _bytes(value)
    _require(len(raw) <= 1024 and clock._sample_valid(value['observed']), _INVALID)
    return dict(value, id=clock._insert(conn, visit, _ACTION, raw.decode()))


def discover(org: Any, run_id: str) -> bool:
    """Cheap negative check, including after restart. Only the writer can change custody."""
    with org.db.coherent_read_view() as reader:
        budget = _ReadBudget()
        with _sql_budget(reader, budget), closing(reader.execute(
                "SELECT v.task_id,v.principal,v.session_id,r.last_event_id FROM workflow_seq_runs r "
                "JOIN workflow_seq_visits v ON v.run_id=r.id AND v.ordinal=r.visit_count "
                "WHERE r.id=? AND v.session_id IS NOT NULL AND EXISTS (SELECT 1 FROM main.audit_log "
                "INDEXED BY idx_audit_log_task_id WHERE task_id=v.task_id AND action=?) "
                "AND NOT EXISTS (SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=v.task_id AND action=?) AND length(CAST(v.task_id AS BLOB))<=128 "
                "AND length(CAST(v.principal AS BLOB))<=128 AND length(CAST(v.session_id AS BLOB))<=256 "
                "AND length(CAST(r.last_event_id AS BLOB))<=128 LIMIT 1",
                (run_id, clock._RETURNED, clock._DRAINED))) as rows:
            budget.reserve(4096)
            budget.candidate()
            row = rows.fetchone()
            if row is None:
                return False
            visit = dict(task_id=row[0], principal=row[1], session_id=row[2])
            last = history(reader, visit, row[3], budget) or _origin(reader, visit, budget)
            if not last or not _due(last, clock._sample(clock._boot)):
                return False
            if last['state'] == 'returned':
                stop = _original(org, visit, last)
                return stop is not None and stop.spent == last['slot']
    # Overdue is observation only. Even saturated cleanup workers cannot prevent it.
    with _writer(org, run_id) as (conn, visit, event, current):
        now = clock._sample(clock._boot)
        if current == last and _due(current, now):
            _append(conn, visit, _next(event, current, 'overdue', now, current['claim']))
    return False


def retry(org: Any, run_id: str) -> None:
    """Commit before effect. Lost publication keeps this claim outstanding indefinitely."""
    with _writer(org, run_id) as (conn, visit, event, last):
        now = clock._sample(clock._boot)
        if not last or last['state'] != 'returned' or not _due(last, now):
            return
        stop = _original(org, visit, last)
        if stop is None or stop.spent != last['slot']:
            return
        claim = _append(conn, visit, _next(event, last, 'claimed', now, uuid4().hex))
    with org.db.coherent_read_view() as reader:
        budget = _ReadBudget()
        with _sql_budget(reader, budget):
            _require(history(reader, visit, event, budget) == claim, _INVALID)
            # Also guard against a truncated audit suffix while this original
            # is still live. A rolled-back writer spent nothing.
            stop.spent = claim['slot']
            same = _original(org, visit, claim) is stop
    result = 'changed'
    try:
        if same:
            result = 'exception'
            stop.attempt.invoke()
            result = 'returned'
    except Exception:
        result = 'exception'
    finally:
        with _writer(org, run_id) as (conn, visit, event, current):
            _require(current == claim or (current and current['state'] == 'overdue'
                     and current['prior'] == clock._digest(claim)), _INVALID)
            _append(conn, visit, _next(event, current, 'returned', clock._sample(clock._boot), claim['claim'], result))
