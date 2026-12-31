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


def _row(conn: Any, table: str, key: str, identity: str | int, columns: tuple[str, ...]) -> dict:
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


def _visit(conn: Any, dispatcher: Any, invocation: Any, *, require_active: bool = True) -> tuple[dict, dict] | None:
    from runtime.workflows.sequential_dispatch import _check
    mark = _row(conn, 'workflow_task_ownership', 'task_id', invocation.task.id,
        ('org_slug', 'version', 'kind', 'owner_id'))
    _check(mark['org_slug'] == dispatcher.org.slug and mark['version'] == 2 and mark['kind'] == 'seq_visit')
    visit = _row(conn, 'workflow_seq_visits', 'id', mark['owner_id'],
        ('id', 'run_id', 'engine_version', 'task_id', 'principal', 'session_id', 'state', 'selected', 'assignment_id'))
    run = _row(conn, 'workflow_seq_runs', 'id', visit['run_id'],
        ('id', 'org_slug', 'engine_version', 'state', 'progress', 'active_visit_id', 'carrier_task_id', 'source_task_id'))
    if run['engine_version'] == 1:
        return None  # Retained writer owns every engine-1 check and write.
    _check(run['engine_version'] == visit['engine_version'] == 2 and run['org_slug'] == dispatcher.org.slug
        and visit['task_id'] == invocation.task.id)
    active = (run['state'] == 'running' and run['active_visit_id'] == visit['id']
        and visit['state'] == 'running' and visit['selected'] == 1)
    if not require_active and not active:
        # A prelaunch Held visit, finished/cancelled run or replaced selection
        # owes no outer proof. Keep the original settlement's quiet return.
        return run, visit
    _check(active)
    native = _row(conn, 'tasks', 'id', invocation.task.id,
        ('parent_task_id', 'assigned_agent', 'current_session_id'))
    _check(native['parent_task_id'] == run['carrier_task_id']
        and (native['assigned_agent'], native['current_session_id']) ==
            (visit['principal'], visit['session_id']) == (invocation.agent, invocation.session_id))
    return run, visit


def require_fenced_task(conn: Any, run: dict, visit: dict, budget: Any, *, allow_prior: bool) -> None:
    """A native terminal committed before cancellation is never restamped."""
    from runtime.workflows.sequential_business_hold import _proof
    from runtime.workflows.sequential_history import _native_rows, _require
    from runtime.workflows.sequential_launch_failures import _writer_stamp

    rows = _native_rows(conn, 'tasks', ('parent_task_id', 'assigned_agent', 'current_session_id',
        'status', 'cancelled_at', 'completed_at'), (('text',), ('text',), ('text', 'null'),
        ('text',), ('text', 'null'), ('text', 'null')), visit['task_id'], budget)
    _require(len(rows) == 1 and rows[0][:3] == (run['carrier_task_id'], visit['principal'], visit['session_id']),
             'generic_native_session_conflict')
    status, cancelled, completed = rows[0][3:]
    if status == 'cancelled':
        _require(cancelled is not None, 'generic_native_session_conflict')
        return
    _require(allow_prior and cancelled is None and _writer_stamp(completed) and bool(visit['session_id'])
        and status in ('completed', 'failed'), 'generic_native_session_conflict')
    terminal, _ = _proof(conn, run['id'], visit['id'], 'terminal', budget)
    _require(terminal.get('format') == 'workflow-sequential-terminal@1'
        and (terminal.get('task_id'), terminal.get('principal'), terminal.get('session_id')) ==
            (visit['task_id'], visit['principal'], visit['session_id'])
        and terminal.get('classification') in ('success', 'failed', 'blocked', 'unknown')
        and (terminal['classification'] == 'success') == (status == 'completed')
        and bool(terminal.get('invocation_id')), 'generic_terminal_conflict')


def _proof_visit(conn: Any, dispatcher: Any, invocation: Any, *, outer: bool = False) -> tuple[dict, dict] | None:
    """Only the original proof writers can follow a deselected shutdown visit."""
    from runtime.workflows.sequential_dispatch import _check
    selected = _visit(conn, dispatcher, invocation, require_active=False)
    if selected is None:
        _check(not outer)  # Engine 1 has its own outer writer.
        return None
    run, visit = selected
    if (run['state'] == 'running' and run['active_visit_id'] == visit['id']
            and visit['state'] == 'running' and visit['selected'] == 1):
        return selected
    if run['state'] != 'finished' or visit['state'] != 'cancelled' or visit['selected'] != 0:
        _check(outer)
        return None
    from runtime.workflows.sequential_cancellation_tail import shutdown_visit
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        run.update(_row(conn, 'workflow_seq_runs', 'id', run['id'],
            ('terminal_outcome', 'last_event_id', 'cas', 'event_count')))
        if run['terminal_outcome'] != 'failed':
            _check(outer)
            return None
        visit = shutdown_visit(conn, run, visit['id'], budget)
        require_fenced_task(conn, run, visit, budget, allow_prior=outer)
        _check(visit['task_id'] == invocation.task.id
            and (visit['principal'], visit['session_id']) == (invocation.agent, invocation.session_id)
            and bool(invocation.session_id) and invocation.draft_request_key ==
                hashlib.sha256(_bytes(dict(visit_id=visit['id'], invocation_id=invocation.identity))).hexdigest())
    return run, visit


def _callback(conn: Any, visit: dict) -> dict | None:
    from runtime.workflows.sequential_dispatch import CARRIER_LIMIT, _RESULT_COLUMNS, _check
    if visit.get('engine_version', 1) == 2:
        from runtime.workflows.sequential_dispatch import _discover_result, _callback_identity
        full = dict(conn.execute('SELECT * FROM workflow_seq_visits WHERE id=?', (visit['id'],)).fetchone())
        return _callback_identity(_discover_result(conn, full))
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


def _proof_evidence(conn: Any, run_id: str, visit_id: str | None, kind: str, body: dict | None = None) -> dict | None:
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
        selected = _proof_visit(conn, dispatcher, invocation)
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
        selected = _proof_visit(conn, dispatcher, invocation)
        _check(selected is not None)
        run, visit = selected
        if run['state'] == 'finished':
            _check(request.logical_id == invocation.draft_request_key)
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
        record_id = getattr(invocation, 'sequential_host_record_id', None)
        if record_id is not None:
            from runtime.workflows.sequential_cancel_teardown import expect_finish
            expect_finish(conn, run, visit, record_id, invocation.refusal_attempt_id, body)
        now = datetime.now(timezone.utc).isoformat()
        conn.execute("UPDATE tasks SET status=CASE WHEN status='cancelled' THEN status ELSE ? END,"
            'completed_at=COALESCE(completed_at,?),updated_at=?,block_kind=NULL WHERE id=?',
            ('completed' if classification == 'success' else 'failed', now, now, invocation.task.id))
        if run['state'] == 'running' and run['progress'] != 'cancelling':
            conn.execute("UPDATE workflow_seq_runs SET progress='result_pending_settlement' WHERE id=?", (run['id'],))
    return True


def outer_proof(dispatcher: Any, invocation: Any, native_entry: dict, tracker_clear: bool) -> tuple[dict, dict] | None:
    """Called only after the existing positive original close/release predicate."""
    from runtime.workflows.sequential_dispatch import _check
    with dispatcher._writer() as conn:
        selected = _proof_visit(conn, dispatcher, invocation, outer=True)
        if selected is None:
            return None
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
        # The proof is durable, but no business publication follows failure.
        return (run, visit) if run['state'] == 'running' else None


def source_outer_proofs(dispatcher: Any, invocation: Any, *, failed: bool, cleanup: Any,
                        native_entry: dict | None, close_disposition: dict | None,
                        release_disposition: dict | None) -> tuple[str, ...]:
    """Commit only this original source result's batch, before business reads.

    Source proofs retain their permanent negative form. No diagnostic, history,
    definition, journal or authority capture participates in this transaction.
    """
    from runtime.workflows.sequential_dispatch import _check
    from runtime.workflows.sequential_start import _source_outer_positive
    from runtime.workflows.sequential_history import _require
    _check(invocation.orch is dispatcher.org.orchestrator
        and invocation.store is dispatcher.org.db._task_pause_store
        and invocation.owner in ('ordinary', 'v2'))
    with dispatcher._writer() as conn:
        mark = _row(conn, 'workflow_task_ownership', 'task_id', invocation.task.id,
            ('org_slug', 'version', 'kind', 'owner_id'))
        _check((mark['org_slug'], mark['version'], mark['kind']) ==
            (dispatcher.org.slug, 3, 'seq_source_wait_set'))
        wait = _row(conn, 'workflow_seq_source_wait_sets', 'id', mark['owner_id'],
            ('id', 'org_slug', 'source_task_id', 'source_principal'))
        _check((wait['org_slug'], wait['source_task_id'], wait['source_principal']) ==
            (dispatcher.org.slug, invocation.task.id, invocation.agent))
        source = _row(conn, 'tasks', 'id', invocation.task.id,
            ('assigned_agent', 'current_session_id', 'status', 'cancelled_at', 'completed_at'))
        _check(source['assigned_agent'] == invocation.agent)
        if source['status'] in ('failed', 'cancelled', 'superseded'):
            return ()  # Keep today's terminal-source rule, without fencing first.
        # Existing task/agent/id index selects one scalar; authenticate its SID
        # before using the source/result index. Never scan historical batches.
        latest = conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? '
            'ORDER BY id DESC LIMIT 1', (invocation.task.id, invocation.agent)).fetchone()
        if latest is None:
            return ()
        result = _row(conn, 'task_results', 'id', latest[0], ('id', 'task_id', 'agent', 'session_id'))
        _check((result['task_id'], result['agent']) == (invocation.task.id, invocation.agent))
        if result['session_id'] != invocation.session_id:
            return ()  # A later ordinary SID has no original batch to release.
        ids = conn.execute('SELECT substr(id,1,16385) FROM workflow_seq_runs '
            'WHERE source_task_id=? AND source_result_id=? ORDER BY id LIMIT 9',
            (invocation.task.id, result['id'])).fetchall()
        _check(len(ids) <= 8 and all(type(row[0]) is str and len(row[0].encode('utf8')) <= 16384 for row in ids))
        if not ids:
            return ()
        positive = _source_outer_positive(dispatcher, invocation, failed=failed, cleanup=cleanup,
            native_entry=native_entry, close_disposition=close_disposition,
            release_disposition=release_disposition, use_capture=True)
        if positive:
            _require(source['current_session_id'] == invocation.session_id and source['status'] == 'in_progress'
                and source['cancelled_at'] is None and source['completed_at'] is None, 'initiator_session_conflict')
        selected = []
        for (run_id,) in ids:
            run = _row(conn, 'workflow_seq_runs', 'id', run_id,
                ('id', 'org_slug', 'engine_version', 'source_task_id', 'source_principal',
                 'source_session_id', 'source_result_id', 'start_operation_key'))
            member = _row(conn, 'workflow_seq_source_memberships', 'run_id', run_id,
                ('wait_set_id', 'run_id', 'source_task_id', 'source_result_id', 'start_operation_key'))
            _check(run['engine_version'] == 2 and run['org_slug'] == dispatcher.org.slug
                and (run['source_task_id'], run['source_principal'], run['source_session_id'], run['source_result_id']) ==
                    (invocation.task.id, invocation.agent, invocation.session_id, result['id'])
                and (member['wait_set_id'], member['run_id'], member['source_task_id'],
                     member['source_result_id'], member['start_operation_key']) ==
                    (wait['id'], run_id, invocation.task.id, result['id'], run['start_operation_key']))
            _proof_evidence(conn, run_id, None, 'outer', dict(format='workflow-sequential-source-outer@2',
                invocation_id=invocation.identity, task_id=invocation.task.id, principal=invocation.agent,
                session_id=invocation.session_id, result_id=result['id'], positive=positive,
                cause=None if positive else 'source_outer_unsettled'))
            selected.append(run_id)
        return tuple(selected)
