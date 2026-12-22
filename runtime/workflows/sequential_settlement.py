"""Business re-settlement of original closed visits; never native recovery.

Discovery is an ephemeral keyset hint. Only the existing admission, closure and
history owners can authorize a transition. Diagnostics have no mutation port.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from runtime.infrastructure.async_work import joined_thread
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget


logger = logging.getLogger('happyranch.workflows.sequential_settlement')
PAGE_SIZE = 32
STALL_SECONDS = 300
MAX_OBSERVATIONS = 4096


class _SettlementWait(StrEnum):
    SOURCE_FENCE = 'waiting for source fence'


@dataclass
class _Observation:
    fingerprint: str
    since: float
    age_basis: str
    warned: bool = False


@dataclass
class _Discovery:
    settlement_cursor: str = ''
    cleanup_cursor: str = ''
    observation_cursor: str = ''
    observations: dict[str, _Observation] = field(default_factory=dict)
    prune_cursor: str = ''


def _state(org: Any) -> _Discovery:
    state = getattr(org, '_sequential_settlement_discovery', None)
    if state is None:
        state = _Discovery()
        org._sequential_settlement_discovery = state
    return state


def _page(org: Any, cursor: str) -> tuple[list[dict], bool]:
    """Bound scalar acquisition before Python, and retain the SQL/deadline cap.

    Include terminal T and unbound Q independently of progress text. All running
    runs are observed, including incomplete/unknown native owners. No proof is
    acquired or authenticated here.
    """
    fields = {
        'run_id': 'r.id', 'visit_id': 'v.id', 'task_id': 'v.task_id',
        'principal': 'v.principal', 'session_id': 'v.session_id',
        'cas': 'r.cas', 'last_event': 'r.last_event_id', 'progress': 'r.progress',
        'native_status': 't.status', 'native_sid': 't.current_session_id',
        'completed_at': 't.completed_at', 'native_block': 't.block_kind',
        'result_id': '(SELECT max(id) FROM task_results WHERE task_id=v.task_id AND session_id=v.session_id)',
        'terminal': "(SELECT evidence_digest FROM workflow_seq_evidence WHERE run_id=r.id AND visit_id=v.id AND kind='terminal' LIMIT 1)",
        'outer': "(SELECT evidence_digest FROM workflow_seq_evidence WHERE run_id=r.id AND visit_id=v.id AND kind='outer' LIMIT 1)",
        'failure': "(SELECT max(id) FROM audit_log WHERE task_id=v.task_id AND action='workflow_seq_native_launch_failure')",
    }
    projection = ','.join(
        f"CASE WHEN typeof({value}) IN ('integer','null') OR "
        f"(typeof({value})='text' AND length(CAST({value} AS BLOB))<=256) THEN {value} END AS {key}"
        for key, value in fields.items())
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        table = conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_seq_runs'").fetchone()
        if table is None:
            return [], False
        rows = conn.execute('SELECT ' + projection + ' FROM workflow_seq_runs r '
            'LEFT JOIN workflow_seq_visits v ON v.id=r.active_visit_id AND v.run_id=r.id AND v.selected=1 '
            'LEFT JOIN tasks t ON t.id=v.task_id '
            "WHERE r.org_slug=? AND r.engine_version=2 AND r.state='running' AND r.id>? "
            'ORDER BY r.id LIMIT ?', (org.slug, cursor, PAGE_SIZE + 1)).fetchall()
        result = []
        for raw in rows[:PAGE_SIZE]:
            budget.step()
            budget.reserve(8192)
            row = dict(zip(fields, raw, strict=True))
            _require(type(row['run_id']) is str and bool(row['run_id']), 'settlement_discovery_invalid')
            result.append(row)
    return result, len(rows) > PAGE_SIZE


def _verified_live(org: Any, row: dict) -> bool:
    sessions = getattr(org.orchestrator, '_sessions', None)
    sid = row['session_id']
    return bool(sessions is not None and sid is not None
        and sessions.get_by_session(sid) == (row['task_id'], row['principal']))


def _live_owner(org: Any, row: dict) -> bool:
    sessions = getattr(org.orchestrator, '_sessions', None)
    # Any live binding for the recorded SID fences settlement, including a
    # conflicting tuple. Only an exact tuple suppresses the observational alarm.
    if sessions is not None and row['session_id'] is not None and sessions.get_by_session(row['session_id']) is not None:
        return True
    store = getattr(org.db, '_task_pause_store', None)
    with org.db._lock:
        return bool(store is not None and any(inv.task.id == row['task_id'] for inv in store._live.values()))


def _require_no_obligation(conn: Any, task_id: str) -> None:
    """Retain every conflicting journal entry, including sticky unknown."""
    from runtime.infrastructure.task_pause_controls import MAX_JOURNAL_BYTES, decode_journal
    budget = _ReadBudget()
    current, seen = task_id, set()
    with _sql_budget(conn, budget):
        while current is not None:
            budget.step()
            _require(current not in seen and len(seen) < 256, 'settlement_native_conflict')
            seen.add(current)
            from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
            if sharing_journal(conn, budget):
                acquired = read_journal(conn, current, budget)
                journal = acquired[1] if acquired is not None else None
            else:
                pause = conn.execute("SELECT CASE WHEN typeof(admission_journal_json)='text' AND "
                    "length(CAST(admission_journal_json AS BLOB))<=? THEN admission_journal_json END "
                    'FROM task_pause_controls WHERE root_task_id=?', (MAX_JOURNAL_BYTES, current)).fetchone()
                journal = None
                if pause is not None:
                    _require(type(pause[0]) is str, 'settlement_native_conflict')
                    from runtime.workflows._read_exhaustion import journal_charge
                    with journal_charge(budget):
                        budget.reserve(24 * len(pause[0].encode('utf8')) + 512)
                    journal = decode_journal(pause[0])
            if journal is not None:
                _require(not any(entry['task_id'] == task_id for entry in journal['entries']),
                    'settlement_native_unsettled')
            parent = conn.execute("SELECT CASE WHEN typeof(parent_task_id)='text' AND "
                'length(CAST(parent_task_id AS BLOB))<=256 THEN parent_task_id END, '
                'typeof(parent_task_id) FROM tasks WHERE id=?', (current,)).fetchone()
            _require(parent is not None and (parent[1] == 'null' or type(parent[0]) is str),
                'settlement_native_conflict')
            current = parent[0]


@contextmanager
def _candidate_writer(org: Any, row: dict, capture: Any):
    authority = org.workflow_authority
    if row['session_id'] is not None or row['failure'] is None:
        with authority.admission_writer(capture) as conn:
            yield conn
        return
    # An unbound failure may change a pending native task. Serialize that
    # decision with preparation, including registrations after discovery.
    task = row['task_id']
    store = org.db._task_pause_store
    with org.db._lock:
        root = store.root_uncommitted(task)['id']
    with authority._admission_ownership(capture), store.gate(root), org.orchestrator._team_moves.gate:
        with authority._admission_transaction() as conn:
            authority._validate_admission_uncommitted(conn, capture)
            _require(store.root_uncommitted(task)['id'] == root, 'settlement_selection_changed')
            yield conn


def _settle_candidate(org: Any, row: dict, capture: Any) -> str | None:
    dispatcher = org.workflow_sequential_dispatch
    if _live_owner(org, row):
        return None
    with _candidate_writer(org, row, capture) as conn:
        run, visit, compiled = dispatcher._entry(conn, row['task_id'])
        _require((run['id'], visit['id']) == (row['run_id'], row['visit_id']),
            'settlement_selection_changed')
        if run['state'] != 'running' or run['active_visit_id'] != visit['id'] or visit['selected'] != 1:
            return None
        from runtime.workflows.sequential_jobs import closed_wait, ready
        wait = closed_wait(conn, run, visit) if visit['session_id'] is not None else None
        if wait is not None and run['progress'] != 'cancelling':
            from runtime.workflows.sequential_jobs import no_launch_closure
            closure = no_launch_closure(conn, run, visit, _ReadBudget())
            if closure['kind'] == 'job_wait_continuation_no_launch':
                return dispatcher._accept_generic_uncommitted(conn, run_id=run['id'], visit_id=visit['id'], capture=capture)
            return visit['task_id'] if ready(dispatcher, conn, run, visit) is not None else None
        if row['session_id'] is None and visit['session_id'] is None and row['failure'] is not None and run['progress'] == 'queued':
            from runtime.workflows.sequential_launch_failures import recover_preparation
            if recover_preparation(conn, dispatcher, run, visit, compiled, capture):
                return None  # The original journal still fences cleanup and control.
        _require_no_obligation(conn, visit['task_id'])
        if run['progress'] == 'cancelling':
            from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
            finish_cancel_and_wake_uncommitted(conn, org.db, org_slug=org.slug,
                run=run, compiled=compiled, authority=org.workflow_authority, capture=capture)
            new_task = None
        else:
            source = conn.execute("SELECT status IN ('failed','cancelled','superseded') FROM tasks WHERE id=?",
                (run['source_task_id'],)).fetchone()
            if source is not None and source[0] == 1:
                from runtime.workflows.sequential_business_hold import generic_closed_visit
                if generic_closed_visit(conn, run=run, visit=visit, budget=_ReadBudget(), cancellation=True)['kind'] == 'settled':
                    return _SettlementWait.SOURCE_FENCE
            new_task = dispatcher._accept_generic_uncommitted(conn,
                run_id=run['id'], visit_id=visit['id'], capture=capture)
    return new_task


async def settle_closed_visits(org: Any, queue: Any) -> None:
    """One page; one admission transaction/allowance per candidate, no launch.

    Failure of one candidate never consumes the next one's allowance or prevents
    its observation. The caller separately owns publication and the alarm.
    """
    state = _state(org)
    rows, more = await joined_thread(_page, org, state.settlement_cursor)
    state.settlement_cursor = rows[-1]['run_id'] if rows and more else ''
    if more:
        logger.warning('observation_incomplete org=%s reason=settlement_partial_page', org.slug)
    dispatcher = org.workflow_sequential_dispatch
    for row in rows:
        # This is just a candidate filter. Never_launched without a positive
        # original receipt is not a failure and must not be Held by the sweep.
        terminal = row['native_status'] in ('completed', 'failed', 'cancelled')
        receipt_backed = row['session_id'] is None and row['failure'] is not None
        if not row['task_id'] or not (terminal or receipt_backed or row['native_block'] == 'blocked_on_job'):
            continue
        try:
            if await joined_thread(_live_owner, org, row):
                continue
            capture = await joined_thread(org.workflow_authority.capture_admission)
            async with org.workflow_authority._async_writer_lock, org.teams_lock, org.db_lock:
                new_task = await joined_thread(_settle_candidate, org, row, capture)
            if new_task is _SettlementWait.SOURCE_FENCE:
                logger.info('waiting for source fence org=%s run=%s visit=%s', org.slug, row['run_id'], row['visit_id'])
            elif new_task is not None:
                await joined_thread(dispatcher.notify_queued, new_task, queue)
        except Exception as exc:
            # Exception text can include arbitrary callback/authority content.
            from runtime.workflows.sequential_refusals import diagnostic, remember
            remember(org.db, exc, (row['run_id'],))
            cause = diagnostic(exc)
            logger.warning('sweep_failed org=%s run=%s visit=%s task=%s cause=%s journal_bytes=%d',
                org.slug, row['run_id'], row['visit_id'], row['task_id'],
                'unclassified' if cause is None else cause.cause.value, 0 if cause is None else cause.journal_bytes)


def observe_stalls(org: Any) -> None:
    """Independent SELECT-only observer. Missing liveness never proves death."""
    state = _state(org)
    rows, more = _page(org, state.observation_cursor)
    state.observation_cursor = rows[-1]['run_id'] if rows and more else ''
    if more:
        logger.warning('observation_incomplete org=%s reason=alarm_partial_page', org.slug)
    now = time.monotonic()
    wall = datetime.now(timezone.utc)
    # Bounded retirement even for finished runs no longer present in _page.
    keys = sorted(key for key in state.observations if key > state.prune_cursor)[:PAGE_SIZE]
    budget = _ReadBudget()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        for key in keys:
            budget.step()
            current = conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (key,)).fetchone()
            if current is None or current[0] != 'running':
                state.observations.pop(key, None)
    state.prune_cursor = keys[-1] if len(keys) == PAGE_SIZE else ''
    for row in rows:
        key = row['run_id']
        if row.get('native_block') == 'blocked_on_job':
            try:
                from runtime.workflows.sequential_jobs import closed_wait
                with org.workflow_sequential_dispatch._reader() as conn:
                    run, visit, _ = org.workflow_sequential_dispatch._entry(conn, row['task_id'])
                    if run['progress'] != 'cancelling' and closed_wait(conn, run, visit) is not None:
                        state.observations.pop(key, None)
                        continue
            except (ValueError, TypeError):
                pass  # Unverified reports retain the original stall observation.
        if _verified_live(org, row):
            state.observations.pop(key, None)
            continue
        fingerprint = hashlib.sha256(_bytes({k: v for k, v in row.items() if k != 'completed_at'})).hexdigest()
        observed = state.observations.get(key)
        if observed is None or observed.fingerprint != fingerprint:
            if observed is None and len(state.observations) >= MAX_OBSERVATIONS:
                logger.warning('observation_incomplete org=%s reason=alarm_capacity', org.slug)
                continue
            since = now
            age_basis = 'monotonic_window'
            if row['native_status'] in ('completed', 'failed', 'cancelled') and row['completed_at']:
                try:
                    completed = datetime.fromisoformat(row['completed_at'].replace('Z', '+00:00'))
                    age = (wall - completed).total_seconds()
                    if age >= 0:
                        since -= min(age, STALL_SECONDS)
                        age_basis = 'native_completion'
                except (ValueError, TypeError, OverflowError):
                    pass  # No trustworthy age: begin a monotonic window now.
            observed = _Observation(fingerprint, since, age_basis)
            state.observations[key] = observed
        if now - observed.since >= STALL_SECONDS and not observed.warned:
            reason = 'closure_unavailable' if not row['terminal'] or not row['outer'] else 'settlement_unavailable'
            logger.warning('sequential_stall org=%s run=%s visit=%s task=%s progress=%s age_seconds=%d '
                'reason=%s age_basis=%s liveness=no_verified_live_session', org.slug, key, row['visit_id'],
                row['task_id'], row['progress'], int(now - observed.since), reason, observed.age_basis)
            observed.warned = True


async def sweep_sequential(org: Any, queue: Any, *, publish: bool = True) -> None:
    """Shared startup/periodic hook; each failure domain remains independent."""
    from runtime.daemon.coding_startup_validation import reason
    if reason(org.db):
        return
    with org._runner_lifetime() as admitted:
        if admitted:
            await _sweep_sequential(org, queue, publish=publish)


async def _sweep_sequential(org: Any, queue: Any, *, publish: bool) -> None:
    if queue is not None and hasattr(queue, "bind_loop"):
        queue.bind_loop(asyncio.get_running_loop())
    try:
        await settle_closed_visits(org, queue)
    except Exception as exc:
        logger.warning('sweep_failed org=%s reason=%s', org.slug, type(exc).__name__)
    try:
        from runtime.workflows.sequential_launch_cleanup import sweep
        await sweep(org, _state(org), PAGE_SIZE)
    except Exception as exc:
        logger.warning('launch_cleanup_discovery_failed org=%s reason=%s', org.slug, type(exc).__name__)
    if publish:
        try:
            await joined_thread(org.orchestrator._workflow_continuation.rediscover, queue=queue)
        except Exception as exc:
            logger.warning('publication_failed org=%s reason=%s', org.slug, type(exc).__name__)
    try:
        await joined_thread(observe_stalls, org)
    except Exception as exc:
        logger.warning('observation_incomplete org=%s reason=%s', org.slug, type(exc).__name__)
