"""Original engine-2 visit evidence, independent of business settlement reads.

Only keyed native identity and one callback enter these transactions. A proof
neither accepts a result nor grants native cleanup or launch authority.
"""
from __future__ import annotations

import codecs
import hashlib
from datetime import datetime, timezone
from typing import Any

from runtime.platform.session_backend import CleanupStatus, TerminalReason
from runtime.workflows.sequential_history import _bytes


def _row(conn: Any, table: str, key: str, identity: str, columns: tuple[str, ...]) -> dict:
    from runtime.workflows.sequential_dispatch import _check
    # Internal literal projections only. Preflight widths before materializing
    # any scalar; no definition, history, source state or journal is acquired.
    sizes = conn.execute('SELECT ' + ','.join(
        f'typeof({column}),length(CAST({column} AS BLOB))' for column in columns)
        + f' FROM {table} WHERE {key}=?', (identity,)).fetchone()
    _check(sizes is not None and all(kind in ('text', 'integer', 'null')
        and (kind == 'null' or type(size) is int and size <= 16384)
        for kind, size in zip(sizes[::2], sizes[1::2], strict=True)))
    row = conn.execute('SELECT ' + ','.join(columns) + f' FROM {table} WHERE {key}=?',
        (identity,)).fetchone()
    _check(row is not None)
    return dict(zip(columns, row, strict=True))


def _visit(conn: Any, dispatcher: Any, invocation: Any) -> tuple[dict, dict] | None:
    from runtime.workflows.sequential_dispatch import _check
    mark = _row(conn, 'workflow_task_ownership', 'task_id', invocation.task.id,
        ('org_slug', 'version', 'kind', 'owner_id'))
    _check(mark['org_slug'] == dispatcher.org.slug and mark['version'] == 2 and mark['kind'] == 'seq_visit')
    visit = _row(conn, 'workflow_seq_visits', 'id', mark['owner_id'],
        ('id', 'run_id', 'engine_version', 'task_id', 'principal', 'session_id', 'state', 'selected'))
    run = _row(conn, 'workflow_seq_runs', 'id', visit['run_id'],
        ('id', 'org_slug', 'engine_version', 'state', 'progress', 'active_visit_id', 'carrier_task_id', 'source_task_id'))
    if run['engine_version'] == 1:
        return None  # Retained writer owns every engine-1 check and write.
    native = _row(conn, 'tasks', 'id', invocation.task.id,
        ('parent_task_id', 'assigned_agent', 'current_session_id'))
    _check(run['engine_version'] == visit['engine_version'] == 2 and run['org_slug'] == dispatcher.org.slug
        and run['state'] == 'running' and run['active_visit_id'] == visit['id']
        and visit['task_id'] == invocation.task.id and visit['state'] == 'running' and visit['selected'] == 1
        and native['parent_task_id'] == run['carrier_task_id']
        and (native['assigned_agent'], native['current_session_id']) ==
            (visit['principal'], visit['session_id']) == (invocation.agent, invocation.session_id))
    return run, visit


def _callback(conn: Any, visit: dict) -> dict | None:
    from runtime.workflows.sequential_dispatch import CARRIER_LIMIT, _RESULT_COLUMNS, _check
    ids = conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? ORDER BY id DESC LIMIT 2',
        (visit['task_id'], visit['principal'])).fetchall()
    _check(len(ids) <= 1)
    if not ids:
        return None
    result_id = ids[0][0]
    # Preserve today's scalar/size gates, without copying the carrier or other
    # metadata into memory. Hash exactly one callback in 64 KiB pieces.
    sizes = conn.execute('SELECT ' + ','.join(
        f'typeof({column}),length(CAST({column} AS BLOB))' for column in _RESULT_COLUMNS)
        + ' FROM task_results WHERE id=?', (result_id,)).fetchone()
    _check(sizes is not None)
    for column, kind, size in zip(_RESULT_COLUMNS, sizes[::2], sizes[1::2], strict=True):
        allowed = ('integer',) if column in ('id', 'confidence_score') else ('text', 'null')
        _check(kind in allowed and (kind == 'null' or type(size) is int
            and size <= (CARRIER_LIMIT if column == 'output_summary' else 16384)))
    row = conn.execute('SELECT task_id,agent,session_id,status FROM task_results WHERE id=?',
        (result_id,)).fetchone()
    _check(row is not None and tuple(row[:3]) == (visit['task_id'], visit['principal'], visit['session_id']))
    index = 2 * _RESULT_COLUMNS.index('output_summary')
    kind, length = sizes[index:index + 2]
    _check(kind == 'text' and type(length) is int and length >= 0)
    digest, decoder = hashlib.sha256(), codecs.getincrementaldecoder('utf8')()
    for offset in range(0, length, 65536):
        count = min(65536, length - offset)
        raw = conn.execute('SELECT substr(CAST(output_summary AS BLOB),?,?) FROM task_results WHERE id=?',
            (offset + 1, count, result_id)).fetchone()[0]
        _check(type(raw) is bytes and len(raw) == count)
        decoder.decode(raw, final=offset + count == length)
        digest.update(raw)
    return dict(task_id=row[0], principal=row[1], session_id=row[2], result_id=result_id,
        status=row[3], carrier_digest=digest.hexdigest())


def _proof_evidence(conn: Any, run_id: str, visit_id: str, kind: str, body: dict | None = None) -> dict | None:
    from runtime.workflows.sequential_dispatch import _check, _evidence, _evidence_id
    columns = ('run_id', 'visit_id', 'kind', 'task_id', 'principal', 'session_id', 'result_id', 'evidence_digest')
    sizes = conn.execute('SELECT ' + ','.join(
        f'typeof({column}),length(CAST({column} AS BLOB))' for column in columns)
        + ' FROM workflow_seq_evidence WHERE id=?', (_evidence_id(run_id, visit_id, kind),)).fetchone()
    if sizes is not None:
        for column, storage, size in zip(columns, sizes[::2], sizes[1::2], strict=True):
            _check(storage in (('integer', 'null') if column == 'result_id' else ('text', 'null'))
                and (storage == 'null' or type(size) is int and size <= 16384))
    # Original byte/digest/key checks and INSERT. Its BLOB has its own 16 KiB
    # preflight; the scalar preflight above also bounds damaged row metadata.
    return _evidence(conn, run_id, visit_id, kind, body)


def terminal_proof(dispatcher: Any, invocation: Any, outcome: Any, *, expected_request: Any) -> bool:
    """True selects engine-2, including an unsafe end that records no proof."""
    from runtime.workflows.sequential_dispatch import _check
    _check(invocation is not None)
    _check(dispatcher._invocation(invocation.task.id, invocation.session_id) is invocation)
    with dispatcher._reader() as conn:
        selected = _visit(conn, dispatcher, invocation)
    if selected is None:
        return False
    if outcome is None:
        return True
    request, running = getattr(invocation, 'coding_request', None), getattr(invocation, 'coding_running', None)
    _check(request is not None and outcome.request is expected_request
        and expected_request is request and outcome.attempt == 0)
    actual = outcome.receipt
    if actual is None:
        return True
    receipt = dict(backend=actual.backend, terminal_reason=actual.terminal_reason,
        cleanup_status=actual.cleanup_status.value, quiescent=actual.quiescent,
        survivors=[] if not actual.survivors else [True])
    _check(receipt['terminal_reason'] == outcome.terminal_reason.value)
    safe = (running is not None and receipt['backend'] == running.backend
        and type(receipt['backend']) is str
        and receipt['backend'] in ('linux-systemd-cgroup-v2', 'macos-process-group')
        and type(receipt['terminal_reason']) is str
        and receipt['terminal_reason'] in tuple(reason.value for reason in TerminalReason)
        and receipt['quiescent'] is True and type(receipt['cleanup_status']) is str and receipt['cleanup_status'] in
            (CleanupStatus.CLEAN.value, CleanupStatus.TERM.value, CleanupStatus.KILL.value)
        and receipt['survivors'] == [] and outcome.cleanup_error is None)
    if not safe:
        return True
    _check(running.token is not None and running.request_id == request.logical_id
        and request.org == dispatcher.org.slug and request.agent_id == invocation.agent and request.retry_attempt == 0)
    with dispatcher._writer() as conn:
        selected = _visit(conn, dispatcher, invocation)
        _check(selected is not None)
        run, visit = selected
        callback = _callback(conn, visit)
        classification = ('success' if receipt['terminal_reason'] == 'success' and callback is not None
            and callback['status'] == 'completed' else 'failed' if callback is not None and callback['status'] == 'failed'
            else 'blocked' if callback is not None and callback['status'] == 'blocked' else 'unknown')
        body = dict(format='workflow-sequential-terminal@1', invocation_id=invocation.identity,
            task_id=invocation.task.id, principal=invocation.agent, session_id=invocation.session_id,
            classification=classification, request=dict(org=request.org, logical_id=request.logical_id,
                agent_id=request.agent_id, retry_attempt=request.retry_attempt),
            handle_digest=hashlib.sha256(_bytes(dict(token=running.token, request_id=running.request_id,
                backend=running.backend))).hexdigest(), receipt=receipt, callback=callback)
        if _proof_evidence(conn, run['id'], visit['id'], 'terminal') is not None:
            _proof_evidence(conn, run['id'], visit['id'], 'terminal', body)
            return True
        _proof_evidence(conn, run['id'], visit['id'], 'terminal', body)
        now = datetime.now(timezone.utc).isoformat()
        conn.execute("UPDATE tasks SET status=CASE WHEN status='cancelled' THEN status ELSE ? END,"
            'completed_at=COALESCE(completed_at,?),updated_at=?,block_kind=NULL WHERE id=?',
            ('completed' if classification == 'success' else 'failed', now, now, invocation.task.id))
        if run['progress'] != 'cancelling':
            conn.execute("UPDATE workflow_seq_runs SET progress='result_pending_settlement' WHERE id=?", (run['id'],))
    return True


def outer_proof(dispatcher: Any, invocation: Any, native_entry: dict, tracker_clear: bool) -> tuple[dict, dict] | None:
    """Called only after the existing positive original close/release predicate."""
    from runtime.workflows.sequential_dispatch import _check
    with dispatcher._writer() as conn:
        selected = _visit(conn, dispatcher, invocation)
        _check(selected is not None)
        run, visit = selected
        terminal = _proof_evidence(conn, run['id'], visit['id'], 'terminal')
        if terminal is None:
            return None
        _check(terminal['invocation_id'] == invocation.identity
            and (terminal['task_id'], terminal['principal'], terminal['session_id']) ==
                (invocation.task.id, invocation.agent, invocation.session_id))
        _proof_evidence(conn, run['id'], visit['id'], 'outer', dict(format='workflow-sequential-outer@1',
            invocation_id=invocation.identity, task_id=invocation.task.id, principal=invocation.agent,
            session_id=invocation.session_id, callback=terminal['callback'], positive=True,
            tracker_clear=tracker_clear, native_phase=native_entry['phase'], close_removed=True,
            release_removed=True, release_owner=invocation.identity, execution_unknown=False))
        return run, visit
