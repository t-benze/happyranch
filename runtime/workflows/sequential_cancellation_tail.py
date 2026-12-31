"""Unmounted original-owner cancellation disposition; never root clearance.

Only the native settle-live caller may supply its actual close/release arguments.
This SELECT-only interface neither persists them nor substitutes for aggregation
of every original owner and the existing root-worktree protection checks.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from runtime.infrastructure.task_pause_controls import decode_journal
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require, _sql_budget, read_sequential_layout
from runtime.workflows.sequential_mixed_history import MixedSequentialHistory, read_mixed_write_history_uncommitted


def drain_source_cancellations(org: Any, source_task_id: str, *, settlement: bool = False) -> None:
    """Rediscover committed original closure after a cancellation won the tail.

    Missing proofs retain the original native obligation even after business
    expiry. The finish writer authenticates the resulting history. This path
    cannot accept results or allocate replacement work.
    """
    from runtime.workflows.sequential_cancel_clock import prepare_clock
    prepare_clock()
    from runtime.workflows.sequential_refusals import observe_refusals
    with observe_refusals(org.db, 'cancellation_tail', source_task_id=source_task_id):
        from runtime.workflows.sequential_refusals import rollback_refusals
        reader = org.db.coherent_read_view()
        if settlement:
            reader = rollback_refusals(org.db, reader)
        with reader as conn:
            budget = _ReadBudget()
            with _sql_budget(conn, budget):
                layout = read_sequential_layout(conn)
                if not layout.sequential or layout.schema_version != 2:
                    return
                from runtime.workflows.sequential_run_read_set import use_run_read_set
                if use_run_read_set(conn, layout.pending, budget):
                    # The partial source index carries rowid. Page candidates
                    # before filtering cancelling; advance even past Held work.
                    cursors = getattr(org.db, '_cancellation_tail_cursors', None)
                    if cursors is None:
                        cursors = org.db._cancellation_tail_cursors = {}
                    keys = []
                    with closing(conn.execute("SELECT rowid, CASE WHEN typeof(id)='text' AND "
                            "length(CAST(id AS BLOB)) BETWEEN 1 AND 128 THEN id END, progress='cancelling' FROM workflow_seq_runs "
                            "INDEXED BY workflow_seq_unfinished_source WHERE source_task_id=? "
                            "AND state IN ('running','held') AND rowid>? ORDER BY rowid LIMIT 33",
                            (source_task_id, cursors.get(source_task_id, 0)))) as cursor:
                        for position, key, cancelling in cursor:
                            budget.candidate()
                            _require(type(position) is int and position > 0 and type(key) is str and bool(key)
                                and '\x00' not in key, 'cancellation_discovery_invalid')
                            budget.reserve(512 + 4 * len(key.encode('utf8')))
                            keys.append((position, key, cancelling))
                    if len(keys) > 32:
                        cursors[source_task_id] = keys[31][0]
                    else:
                        cursors.pop(source_task_id, None)  # wrap, no lifetime source cache
                    runs = [dict(id=key) for _, key, cancelling in keys[:32] if cancelling]
                else:
                    runs = _engine_rows(conn, 'workflow_seq_runs', budget,
                        "source_task_id=? AND state IN ('running','held') AND engine_version=2 "
                        "AND state='running' AND progress='cancelling'", (source_task_id,), columns=('id',))
        for observed in runs:
            settle_cancellation(org, observed['id'], settlement=settlement)


def settle_cancellation(org: Any, run_id: str, *, settlement: bool) -> None:
    """Recheck one hint under the existing proof and business writers."""
    from runtime.workflows.sequential_cancel_clock import expiry_observation, observe_confirmation
    from runtime.workflows.sequential_definition import compile_generic_definition
    from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
    from runtime.workflows.sequential_refusals import rollback_refusals, capture_admission

    observe_confirmation(org.workflow_sequential_dispatch, run_id, settlement=settlement)
    capture = (capture_admission(org.workflow_authority) if settlement else
        org.workflow_authority.capture_admission())
    writer = org.workflow_authority.admission_writer(capture)
    if settlement:
        writer = rollback_refusals(org.db, writer)
    with writer as conn:
        # No discovery/run SQL scope encloses another run's finish.
        # Start counters and the deadline only after this writer owns its locks.
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            run = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))[0]
            if run['state'] != 'running' or run['progress'] != 'cancelling':
                return
            visit = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (run['active_visit_id'],))[0]
            confirmation, expiry = expiry_observation(conn, run, visit, budget)
            if confirmation is None and expiry is None:
                proofs = _engine_rows(conn, 'workflow_seq_evidence', budget,
                    "run_id=? AND visit_id=? AND kind IN ('terminal','outer')", (run['id'], visit['id']))
                if len(proofs) != 2:
                    from runtime.workflows.sequential_jobs import no_launch_closure
                    if no_launch_closure(conn, run, visit, budget) is None:
                        return
                    # A closed wait may still owe its host publication. The
                    # original recovery writer or deadline will recheck it.
                    from runtime.workflows.sequential_cancel_teardown import positive_witness
                    from runtime.workflows.sequential_refusals import HistoryRefusal
                    try:
                        positive_witness(conn, run, visit, budget)
                    except HistoryRefusal as exc:
                        if exc.code == 'hold_unsettled':
                            return
                        raise
                from runtime.workflows.sequential_jobs import job_drain_ready
                if not job_drain_ready(conn, run, visit, budget, db=org.db):
                    return
            pin = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (run['definition_id'],))[0]
            compiled = compile_generic_definition(pin['definition_bytes'], source_digest=pin['source_digest'])
            finish_cancel_and_wake_uncommitted(conn, org.db, org_slug=org.slug, run=run,
                compiled=compiled, authority=org.workflow_authority, capture=capture)
            budget.check()


@dataclass(frozen=True)
class CancelledOwnerDisposition:
    """Ephemeral observation of ONE original owner, not a reusable receipt."""

    run_id: str
    task_id: str
    invocation_id: str
    settled: bool


def shutdown_visit(conn: sqlite3.Connection, run: dict, visit_id: str | None, budget: _ReadBudget) -> dict:
    """Authenticate the original visit after failure removed active selection."""
    run_id = run['id']
    _require((run['engine_version'], run['state'], run['terminal_outcome'], run['active_visit_id']) ==
             (2, 'finished', 'failed', None), 'cancelled_owner_stop_required')
    from runtime.workflows.sequential_cancel_clock import validate_expiry
    from runtime.workflows.sequential_history import _decode, _hashed
    events = _engine_rows(conn, 'workflow_seq_events', budget, 'id=? AND run_id=?',
                          (run['last_event_id'], run_id))
    _require(len(events) == 1 and events[0]['kind'] == 'cancellation_finished',
             'cancelled_owner_stop_required')
    event = events[0]
    body = _decode(_hashed(event['event_bytes'], event['event_digest']), budget)
    _require('shutdown' in body and type(body.get('visit_id')) is str
             and (visit_id is None or body['visit_id'] == visit_id), 'cancelled_owner_stop_required')
    stopped = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=? AND run_id=?',
                           (body['visit_id'], run_id))
    _require(len(stopped) == 1 and stopped[0]['state'] == 'cancelled' and stopped[0]['selected'] == 0,
             'cancelled_owner_stop_required')
    validate_expiry(conn, run, stopped[0], event, body, budget)
    return stopped[0]


def _selected(conn: sqlite3.Connection, org: Any, invocation: Any, budget: _ReadBudget,
              retained_budget: _Budget, *, targeted: bool = True) -> tuple[str, str, bool, bool]:
    native = None
    if targeted:
        from runtime.workflows.sequential_cancel_selection import planning_scope, select_original
        with _sql_budget(conn, budget), planning_scope(conn, budget):
            native = select_original(conn, org_slug=org.slug, task_id=invocation.task.id, budget=budget)
    if native is None:
        history = read_mixed_write_history_uncommitted(conn, org_slug=org.slug,
            task_id=invocation.task.id, budget=_ReadBudget(deadline=budget.deadline),
            retained_budget=retained_budget)
        _require(isinstance(history, MixedSequentialHistory) and history.task_history is not None,
                 'cancelled_owner_history_required')
        native = history.task_history
    budget.reserve(512 * len(native.owners))
    budget.work(len(native.owners))
    owners = [owner for owner in native.owners if owner[0] == invocation.task.id]
    _require(len(owners) == 1 and owners[0][1] in ('seq_source_waiting', 'seq_visit'),
             'cancelled_owner_kind_invalid')
    _, kind, owner_id, run_id = owners[0]
    with _sql_budget(conn, budget):
        runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))
        _require(len(runs) == 1, 'cancelled_owner_stop_required')
        run = runs[0]
        generic = run.get('engine_version', 1) == 2
        shutdown = generic and (run['state'], run['terminal_outcome']) == ('finished', 'failed')
        if shutdown:
            shutdown_visit(conn, run, owner_id if kind == 'seq_visit' else None, budget)
        else:
            _require(run['state'] == 'cancelled' or (generic and (run['progress'] == 'cancelling' or
                     (run['state'], run['terminal_outcome']) == ('finished', 'cancelled'))),
                     'cancelled_owner_stop_required')
        prepared = False
        if kind == 'seq_source_waiting':
            expected = (run['source_task_id'], run['source_principal'], run['source_session_id'])
            _require(invocation.owner in ('ordinary', 'v2') and owner_id == run_id,
                     'cancelled_owner_binding_conflict')
        else:
            visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (owner_id,))
            _require(len(visits) == 1 and visits[0]['run_id'] == run_id
                     and invocation.owner == 'sequential'
                     and invocation.workflow_dispatcher is org.workflow_sequential_dispatch,
                     'cancelled_owner_binding_conflict')
            expected = (visits[0]['task_id'], visits[0]['principal'], visits[0]['session_id'])
            if generic and expected[2] is None:
                # A reservation is not a visit binding. Only the captured
                # original can report this negative pre-admission observation.
                from runtime.workflows.sequential_cancel_clock import _digest, _fence, _link
                from runtime.workflows.sequential_engine import _identity
                key = run['last_event_id'] if run['progress'] == 'cancelling' else _identity(
                    'event', run_id, str(run['event_count'] - 1))
                fence, bracket = _fence(conn, run, visits[0], key, budget)
                custody = _link(fence, bracket, budget).get('custody') if bracket else None
                _require(custody is not None and custody.get('queue') == 'registered'
                         and custody['owner'] == _digest([invocation.identity, invocation.session_id])
                         and not invocation.admitted and not invocation.attempt_committed,
                         'cancelled_owner_binding_conflict')
                prepared = True
    _require(expected == (invocation.task.id, invocation.agent, None if prepared else invocation.session_id)
             and type(invocation.session_id) is str and bool(invocation.session_id),
             'cancelled_owner_binding_conflict')
    columns = native.task_columns
    budget.reserve(512 * len(native.tasks) + 128 * len(columns))
    budget.work(len(native.tasks))
    rows = {row[0]: row for row in native.tasks}
    task = dict(zip(columns, rows[invocation.task.id], strict=True))
    _require((task['assigned_agent'], task['current_session_id']) == expected[1:]
             and task['status'] in ('completed', 'failed', 'cancelled', 'superseded')
             and (task['status'] != 'cancelled' or task['cancelled_at'] is not None),
             'cancelled_owner_native_conflict')
    root = invocation.task.id
    while rows[root][columns.index('parent_task_id')] is not None:
        budget.step()
        root = rows[root][columns.index('parent_task_id')]
    return run_id, root, shutdown, prepared


def cancelled_owner_disposition_uncommitted(conn: sqlite3.Connection, org: Any, invocation: Any, *,
        failed: bool, cleanup: Any, native_entry: dict | None, close_disposition: dict | None,
        release_disposition: dict | None, budget: _ReadBudget, retained_budget: _Budget,
        targeted: bool = True) -> CancelledOwnerDisposition:
    """Qualify original native settlement without writing or removing ownership.

    Caller owns the original DB lock/snapshot and passes its original allowances.
    Missing observations yield unsettled; malformed identity/history refuses.
    A positive result MUST NOT clear a batch's teardown-incomplete flag: other
    captured owners, controls, uncertainty and root protections still apply.
    The captured request's compatibility choice persists through this tail.
    """
    from runtime.orchestrator.task_pause import TaskInvocation, fingerprint
    from runtime.workflows.sequential_dispatch import _native_metadata
    from runtime.platform.session_backend import TerminalReason

    budget.reserve(512)
    _require(conn is org.db._conn and conn.in_transaction and org.db._lock._is_owned()
             and isinstance(invocation, TaskInvocation) and invocation.orch is org.orchestrator
             and invocation.store is org.db._task_pause_store
             and invocation.store.org_slug == org.slug
             and org.workflow_sequential_dispatch is org.orchestrator._workflow_sequential_dispatch
             and org.sessions is org.orchestrator._sessions and type(failed) is bool,
             'cancelled_owner_snapshot_required')
    run_id, root, shutdown, prepared = _selected(conn, org, invocation, budget, retained_budget, targeted=targeted)

    def disposition(settled: bool) -> CancelledOwnerDisposition:
        budget.check()
        return CancelledOwnerDisposition(run_id, invocation.task.id, invocation.identity, settled)

    if prepared:
        return disposition(False)
    terminal = getattr(invocation, 'native_terminal_observation', None)
    if not (type(native_entry) is dict and type(close_disposition) is dict
            and type(release_disposition) is dict and type(terminal) is dict):
        return disposition(False)
    # Bound all supplied native metadata before encoding/decoding or comparing.
    # This uses the existing finite native metadata ceiling, never a new budget.
    size = _native_metadata(invocation.task.id, invocation.agent, invocation.session_id,
        dict(native=native_entry, close=close_disposition, release=release_disposition, terminal=terminal))
    budget.reserve(48 * size + 512)
    budget.work(size)
    entry = decode_journal(_bytes(dict(version=1, entries=[native_entry])).decode('utf8'))['entries'][0]
    _require((entry['id'], entry['org'], entry['root_task_id'], entry['task_id'], entry['agent'],
              entry['session_id'], entry['owner']) == (invocation.identity, org.slug, root,
              invocation.task.id, invocation.agent, invocation.session_id, invocation.owner)
             and entry['fingerprint'] == fingerprint(invocation.task)
             and entry['owner_identity'] == {key: invocation.metadata[key] for key in
                 ('authority_v2_generation', 'trigger', 'triggering_job_id') if key in invocation.metadata}
             and close_disposition.get('invocation') == native_entry
             and (release_disposition.get('owner_id'), release_disposition.get('task_id'),
                  release_disposition.get('agent'), release_disposition.get('session_id')) ==
                 (invocation.identity, invocation.task.id, invocation.agent, invocation.session_id),
             'cancelled_owner_outer_conflict')
    request, receipt = terminal.get('request'), terminal.get('receipt')
    if not (failed is False and cleanup is not None and cleanup.kind == 'safe' and not cleanup.processes
            and invocation.unsettled is False and invocation.admitted is True
            and invocation.attempt_committed is True and invocation.recovery_deadline is None
            and entry['phase'] == 'result_processing' and not entry['context'].get('execution_unknown')
            and close_disposition.get('removed') is True and release_disposition.get('removed') is True
            and release_disposition.get('owner_live') is False and release_disposition.get('cleanup_failed') is False
            and type(release_disposition.get('possible_launch')) is bool
            and (release_disposition['possible_launch'] is False or release_disposition.get('quiescent') is True)
            and type(request) is dict and type(receipt) is dict and terminal.get('cleanup_error') is None
            and terminal.get('terminal_reason') in tuple(reason.value for reason in TerminalReason)
            and receipt.get('terminal_reason') == terminal['terminal_reason']
            and receipt.get('backend') in ('linux-systemd-cgroup-v2', 'macos-process-group')
            and receipt.get('quiescent') is True and receipt.get('survivors') == []
            and receipt.get('cleanup_status') in ('clean', 'term', 'kill')):
        return disposition(False)
    _require((request.get('org'), request.get('invocation_kind'), request.get('agent_id')) ==
             (org.slug, 'task', invocation.agent) and type(terminal.get('attempt')) is int
             and terminal['attempt'] >= 0 and type(request.get('retry_attempt')) is int
             and request['retry_attempt'] == terminal['attempt'], 'cancelled_owner_terminal_conflict')
    if invocation.owner == 'sequential':
        original = getattr(invocation, 'coding_request', None)
        running = getattr(invocation, 'coding_running', None)
        if original is None or running is None:
            return disposition(False)
        _require((original.org, original.invocation_kind, original.logical_id, original.agent_id,
                  original.retry_attempt, running.request_id, running.backend) ==
                 (org.slug, 'task', invocation.draft_request_key, invocation.agent, 0,
                  invocation.draft_request_key, receipt['backend'])
                 and request == dict(org=original.org, invocation_kind=original.invocation_kind,
                     logical_id=original.logical_id, executor_profile=original.executor_profile,
                     enqueued_at=original.enqueued_at, retry_attempt=original.retry_attempt, agent_id=original.agent_id)
                 and terminal['attempt'] == 0
                 and type(running.token) is str and bool(running.token), 'cancelled_owner_terminal_conflict')
    else:
        _require(request.get('logical_id') == invocation.task.id, 'cancelled_owner_terminal_conflict')
    with _sql_budget(conn, budget):
        from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
        if sharing_journal(conn, budget):
            if read_journal(conn, root, budget) is None:
                return disposition(False)
        else:
            rows = _engine_rows(conn, 'task_pause_controls', budget, 'root_task_id=?', (root,))
            if not rows:
                return disposition(False)
            _require(len(rows) == 1, 'cancelled_owner_journal_conflict')
            budget.reserve(24 * len(rows[0]['admission_journal_json'].encode('utf8')) + 512)
        # Reuse the native control reader's generation/identity semantics. In
        # particular, original entry generation need not equal today's Pause.
        pause = invocation.store.row_uncommitted(root)
        _require(pause is not None and entry['generation'] <= pause['generation'],
                 'cancelled_owner_journal_conflict')
        for current in pause['journal']['entries']:
            budget.step()
            if current['id'] == invocation.identity or current['task_id'] == invocation.task.id:
                return disposition(False)
    reservation = invocation.move_reservation
    if reservation is None:
        return disposition(False)
    _require((reservation.owner_id, reservation.task_id, reservation.identity.agent_id, reservation.session_id) ==
             (invocation.identity, invocation.task.id, invocation.agent, invocation.session_id)
             and all(release_disposition[key] == getattr(reservation, key) for key in
                 ('owner_live', 'cleanup_failed', 'possible_launch', 'quiescent')),
             'cancelled_owner_release_conflict')
    if (invocation.identity in invocation.store._live
            or invocation.identity in org.orchestrator._team_moves._reservations
            or org.sessions.get_active(invocation.task.id, invocation.agent) is not None
            or org.sessions.iter_task_cancel_controls(invocation.task.id)
            or org.sessions.iter_task_pids(invocation.task.id)):
        return disposition(False)
    # A failed shutdown needs separate durable cleanup before root disposal.
    return disposition(not shutdown)
