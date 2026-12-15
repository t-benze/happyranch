"""PR2 baseline observations in the existing private schema-load venue.

This is test-side measurement, not a replacement budget, writer or read oracle.
The caller supplies the S3/S4/S5 fixture functions already used by that venue.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import deepcopy
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
from typing import Any
from unittest.mock import patch

from runtime.models import TaskRecord
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_history import _ReadBudget


_COUNTERS = ('consumed', 'traversed', 'accepted_rows', 'sql_steps')
_DIMENSIONS = {
    'finished_org_runs': (0, 1, 3),
    'earlier_source_batches': (0, 1, 3),
    'independent_sources': (1, 2, 3),
    'settings_generations': (1, 2, 3),
    'unrelated_ordinary_history': (0, 50, 500),
    'terminal_siblings': (0, 50, 500),
    'lineage_depth': (1, 5, 15),
}


@contextmanager
def observe_meters() -> Iterator[list[dict[str, Any]]]:
    """Observe every real base/subclass ledger, including reset counter writes.

    Keep strong references, so an id cannot be reused. Positive deltas preserve
    prior work if a caller reinitializes a ledger. Never change a value, limit,
    handler, deadline, or reader. Nested ledgers remain separate in the output.
    """
    records: dict[int, tuple[Any, dict[str, Any]]] = {}
    output: list[dict[str, Any]] = []

    def assigned(meter: Any, name: str, value: Any) -> None:
        if name in _COUNTERS and type(value) is int:
            previous = getattr(meter, name, 0)
            key = id(meter)
            if key not in records:
                record = dict(kind=type(meter).__module__ + '.' + type(meter).__qualname__,
                              increments=dict.fromkeys(_COUNTERS, 0), resets=0)
                records[key] = (meter, record)
                output.append(record)
            record = records[key][1]
            if value < previous:
                record['resets'] += 1
            record['increments'][name] += max(0, value - previous)
        object.__setattr__(meter, name, value)

    with patch.object(_Budget, '__setattr__', assigned):
        yield output
    for meter, record in records.values():
        record['final'] = {name: getattr(meter, name, 0) for name in _COUNTERS}


def _meter_proof() -> None:
    # Known independent inputs: two ledgers, a reset and post-reset work. This
    # detects lost nested work and final-state-only accounting without a seam.
    with observe_meters() as meters:
        outer = _ReadBudget()
        outer.reserve(7)
        inner = _ReadBudget()
        inner.reserve(11)
        inner.candidate()
        inner.progress()
        outer.consumed = 0
        outer.reserve(13)
    totals = _totals(meters)
    assert totals == dict(consumed=31, traversed=3, accepted_rows=1, sql_steps=1000), totals
    assert len(meters) == 2 and sum(row['resets'] for row in meters) == 1
    print('PASS PR2 meter observation: nested/reset totals 31 bytes / 3 work / 1 row / 1000 SQL', flush=True)


def _totals(meters: list[dict[str, Any]]) -> dict[str, int]:
    return {name: sum(row['increments'][name] for row in meters) for name in _COUNTERS}


def _emit(value: dict[str, Any]) -> None:
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'))
    destination = os.environ.get('WORKFLOW_BASELINE_OUTPUT')
    if destination:
        path = Path(destination)
        if path.suffix != '.gz' or not path.is_absolute():
            raise ValueError('baseline output must be an absolute .gz path')
        # Compress while writing: no oversized plain evidence file is created.
        with gzip.open(path, 'at', encoding='utf8') as stream:
            stream.write(encoded + '\n')
    concise = {key: item for key, item in value.items() if key != 'meters'}
    print('PR2_BASELINE ' + json.dumps(concise, sort_keys=True), flush=True)


def _measure(dimension: str, size: int, operation: str,
             call: Callable[[], Any], *, provenance: str =
             'real writers; synthetic native callbacks/closure observations; no provider') -> dict[str, Any]:
    started = time.monotonic()
    error: Exception | None = None
    from runtime.workflows import sequential_refusals as refusals
    contained = []
    diagnostics: list[str] = []
    original_report = refusals.report

    class DiagnosticObserver(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            kind = str(record.msg).split(' ', 1)[0]
            if kind in ('publication_failed', 'initiator_unavailable', 'observation_incomplete'):
                diagnostics.append(kind)

    def reported(exc: Any, **kwargs: Any) -> None:
        contained.append(exc.diagnostic.cause.value)
        original_report(exc, **kwargs)

    logger = logging.getLogger('happyranch.workflows.sequential_settlement')
    handler = DiagnosticObserver()
    logger.addHandler(handler)
    try:
        with observe_meters() as meters, patch.object(refusals, 'report', reported):
            try:
                call()
            except (ValueError, RuntimeError, sqlite3.Error) as exc:
                error = exc
    finally:
        logger.removeHandler(handler)
    from runtime.workflows.sequential_refusals import diagnostic
    reason = diagnostic(error) if error is not None else None
    result = dict(dimension=dimension, size=size, operation=operation,
                  status=('refused' if error else 'contained_refusal' if contained else
                          'contained_diagnostic' if diagnostics else 'returned'),
                  contained_causes=contained,
                  diagnostics=diagnostics,
                  error_type=type(error).__name__ if error else None,
                  code=str(error) if error else None,
                  cause=reason.cause.value if reason else None,
                  totals=_totals(meters), meter_count=len(meters), meters=meters,
                  seconds=round(time.monotonic() - started, 6),
                  provenance=provenance,
                  sql_unit='own charged SQL steps including reservations; progress uses 1000-step ticks')
    _emit(result)
    return result


def _batch(ns: dict[str, Any], f: Any, tag: str, *, count: int = 1) -> Any:
    """Use the real Start@2 preparer and batch writer, then its normal commit."""
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    from runtime.infrastructure.db.tasks import RetryClaim
    sid = 'baseline-source-session-' + tag
    if getattr(f, 'maximum_identities', False):
        sid = sid.ljust(128, 'x')
    ns['s5newsession'](f, sid)
    # Match S5's reachable later-session admission fixture: the native session
    # owns a fresh decision and is no longer blocked on the preceding decision.
    f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
    f.conn.commit()
    f.source = f.db.get_task(f.source.id)
    current = f.conn.execute('SELECT generation,snapshot_digest FROM workflow_seq_settings '
                             'WHERE definition_identity=? ORDER BY generation DESC LIMIT 1',
                             (f.compiled.pin.identity,)).fetchone()
    commands = []
    for index in range(count):
        command = deepcopy(f.command)
        command['operation_key'] = 'baseline-start-' + tag + '-' + str(index)
        command['settings'] = dict(generation=current[0], snapshot_digest=current[1])
        commands.append(command)
    f.decision = ns['s4bytes'](dict(action='workflow_start', workflows=commands))
    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,confidence_score,created_at) '
                            'VALUES (?,?,?,?,?,?,?)',
                            (f.source.id, f.source.assigned_agent, sid, 'completed', f.decision.decode(),
                             80, '2026-12-03T00:00:00+00:00')).lastrowid
    f.conn.commit()
    f.actor = RetryClaim.from_task(f.source, result_row_id=result)
    captures = prepare_generic_batch(f.org, decision=f.decision, source=f.actor)
    with f.org.workflow_authority.admission_writer(captures[0].authority) as writer:
        f.batch_ids = admit_batch_uncommitted(writer, f.db, org_slug='scratch', source=f.actor,
            decision=f.decision, captures=captures, authority=f.org.workflow_authority,
            remaining=f.remaining)
    f.ids = f.batch_ids[0]
    return f.ids


def _finish(ns: dict[str, Any], f: Any) -> None:
    ns['s5release'](f)
    ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary']('finish'), terminal='success')
    ns['s4baccept'](f)
    row = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
    assert row['state'] == 'finished' and row['terminal_outcome'] == 'completed', row['state']


def _source(f: Any, key: str) -> None:
    task = f.db.get_task(key)
    if task is None:
        f.db.insert_task(TaskRecord(id=key, assigned_agent='s3_manager', team='engineering',
            task_type='task', status='in_progress', current_session_id='baseline-unadmitted',
            brief='Private baseline source'))
    f.source = f.db.get_task(key)


def _seed(ns: dict[str, Any], f: Any, dimension: str, size: int) -> None:
    target = f.source.id
    if dimension in ('finished_org_runs', 'earlier_source_batches', 'independent_sources'):
        count = 3 if dimension == 'independent_sources' else size
        for index in range(count):
            if dimension != 'earlier_source_batches':
                key = index % size if dimension == 'independent_sources' else 0
                _source(f, 'baseline-history-source-%04d' % key)
            _batch(ns, f, 'history-%04d' % index)
            _finish(ns, f)
            # Each historic run is finished before another is admitted.
            assert not f.conn.execute("SELECT 1 FROM workflow_seq_runs WHERE state IN ('running','held')").fetchone()
        f.source = f.db.get_task(target)
    elif dimension == 'settings_generations':
        from runtime.workflows.sequential_settings import GenericSettingsCommand, settings_operation
        for generation in range(1, size):
            key = 'baseline-save-%04d' % generation
            command = GenericSettingsCommand(format='workflow-sequential-settings-put@2',
                operation_key=key, expected_generation=generation, definition=f.compiled.pin,
                limits=f.compiled.definition.limits)
            asyncio.run(settings_operation(f.org, key=key, command=command,
                revalidate=lambda: None, kind=command.format))
    elif dimension in ('unrelated_ordinary_results', 'unrelated_ordinary_audits'):
        key = 'baseline-native-independent'
        f.db.insert_task(TaskRecord(id=key, assigned_agent='s3_author', team='engineering',
            task_type='subtask', status='completed', brief='Fixed independent history owner'))
        for index in range(size):
            if dimension == 'unrelated_ordinary_results':
                f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,created_at) '
                    'VALUES (?,?,?,?,?,?)', (key, 's3_author', 'baseline-native-session', 'completed',
                        'Private fixed-width result', '2026-12-03T00:00:00+00:00'))
            else:
                f.conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
                    (key, 's3_author', 'baseline_ordinary', '{}', '2026-12-03T00:00:00+00:00'))
        f.conn.commit()
    elif dimension in ('unrelated_ordinary_history', 'unrelated_ordinary_tasks', 'terminal_siblings', 'lineage_depth'):
        parent = f.source.parent_task_id
        for index in range(size):
            key = 'baseline-native-%06d' % index
            ancestry = dimension == 'lineage_depth'
            f.db.insert_task(TaskRecord(id=key, assigned_agent='s3_author', team='engineering',
                task_type='subtask', status='completed' if not ancestry else 'in_progress',
                parent_task_id=parent if ancestry else target if dimension == 'terminal_siblings' else None,
                brief='Private fixed-width ordinary baseline input'))
            if ancestry:
                parent = key
            if dimension == 'unrelated_ordinary_history':
                f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,created_at) '
                    'VALUES (?,?,?,?,?,?)', (key, 's3_author', 'baseline-native-session', 'completed',
                                            'Private fixed-width result', '2026-12-03T00:00:00+00:00'))
                f.conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
                    (key, 's3_author', 'baseline_ordinary', '{}', '2026-12-03T00:00:00+00:00'))
        if dimension == 'lineage_depth':
            f.conn.execute('UPDATE tasks SET parent_task_id=? WHERE id=?', (parent, target))
        f.conn.commit()
        f.source = f.db.get_task(target)


def _operations(ns: dict[str, Any], f: Any) -> list[tuple[str, Callable[[], Any], Callable[[], Any]]]:
    from runtime.workflows.sequential_initiator import observe_dependencies
    from runtime.workflows.sequential_views import read_projection_v2
    from runtime.workflows.sequential_settlement import _page
    from runtime.daemon.workflow_setup_status import read_setup_status
    from runtime.runtime import daemon_home

    def released() -> None:
        ns['s5release'](f)

    def closed() -> None:
        released()
        ns['s4closed'](f, f.ids.visit_id)

    def advance_input() -> None:
        released()
        ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary']('ready'), terminal='success')

    def hold_retry() -> Any:
        ns['s5hold'](f)
        command = ns['s4command'](f)
        refresh_actor(command)
        return ns['s4apply'](f, command)

    def refresh_actor(command: dict[str, Any]) -> None:
        from runtime.infrastructure.db.tasks import RetryClaim
        sid = 'baseline-control-session'
        ns['s5newsession'](f, sid)
        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,confidence_score,created_at) '
            'VALUES (?,?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
                ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                80, '2026-12-03T00:00:00+00:00')).lastrowid
        f.conn.commit()
        f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)

    def cancel() -> Any:
        command = ns['s4command'](f, 'cancel')
        refresh_actor(command)
        return ns['s4apply'](f, command)

    def pending() -> None:
        released()
        ns['s5hold'](f)
        ns['s5newsession'](f, 'baseline-notification-session')
        f.source = f.db.get_task(f.source.id)

    def delivered() -> None:
        released()
        ns['s5finish'](f)
        ns['s5newsession'](f, 'baseline-notification-session')
        f.source = f.db.get_task(f.source.id)
        page = ns['s5page'](f, f.source.current_session_id, write=True)
        assert page['notifications'], 'consumption baseline must have a real delivery page'

    def done() -> Any:
        with f.db.coherent_read_view() as conn:
            return observe_dependencies(conn, f.db, f.source.id)

    return [
        ('start', lambda: None, lambda: _batch(ns, f, 'measured')),
        ('advance', advance_input, lambda: ns['s4baccept'](f)),
        ('hold_then_retry', closed, hold_retry),
        ('single_run_cancel', released, cancel),
        ('initiator_done_check', released, done),
        ('source_settlement', lambda: None, lambda: ns['s5release'](f)),
        ('notification_delivery', pending, lambda: ns['s5page'](f, f.source.current_session_id, write=True)),
        ('notification_consumption_default_page', delivered, lambda: ns['s5consume'](f,
            f.source.current_session_id, dict(action='workflow_wait'), lambda: dict(wait=True))),
        # Current main returns complete bounded lists; no paging is invented.
        ('org_list_current_first_response', released,
            lambda: asyncio.run(read_projection_v2(f.org, kind='runs'))),
        ('task_list_current_first_response', released,
            lambda: asyncio.run(read_projection_v2(f.org, kind='task', selected=f.source.id))),
        ('setup_get_reader', lambda: None,
            lambda: read_setup_status(daemon_home(), f.root.parent.parent, 'scratch')),
        ('settlement_candidate_page', released, lambda: _page(f.org, '')),
        ('publication_rediscovery', released,
            lambda: f.db._workflow_continuation.rediscover(queue=f.queue)),
    ]


def _matrix(ns: dict[str, Any], *, smoke: bool) -> None:
    dimensions = {'finished_org_runs': (0,)} if smoke else _DIMENSIONS
    results = []
    for dimension, sizes in dimensions.items():
        for size in sizes:
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                try:
                    # Keep the addressed run pinned to generation 1 while
                    # later saves grow the unrelated settings history.
                    if dimension == 'settings_generations':
                        _batch(ns, f, 'target')
                    _seed(ns, f, dimension, size)
                except (ValueError, RuntimeError, sqlite3.Error) as exc:
                    _emit(dict(dimension=dimension, size=size, operation='seed',
                               status='seed_refused', code=str(exc), error_type=type(exc).__name__))
                    if smoke:
                        raise
                    continue
                if dimension != 'settings_generations':
                    _batch(ns, f, 'target')
                assert not list(f.conn.execute('PRAGMA foreign_key_check'))
                with sqlite3.connect(':memory:') as saved:
                    f.conn.backup(saved)
                    original = (f.ids, f.source, f.actor, f.batch_ids, f.decision)
                    for operation, prepare, call in _operations(ns, f):
                        if f.conn.in_transaction:
                            f.conn.rollback()
                        saved.backup(f.conn)
                        f.ids, f.source, f.actor, f.batch_ids, f.decision = original
                        f.queue = ns['TaskQueue']()
                        f.org.orchestrator._queue = f.queue
                        # Input preparation is outside the measured operation.
                        # Refused preparation is explicitly distinct from a
                        # measured operation's refusal; do not report a pass.
                        try:
                            prepare()
                        except (ValueError, RuntimeError, sqlite3.Error) as exc:
                            _emit(dict(dimension=dimension, size=size, operation=operation,
                                       status='input_preparation_refused', code=str(exc),
                                       error_type=type(exc).__name__))
                            continue
                        results.append(_measure(dimension, size, operation, call))
                        if f.conn.in_transaction:
                            f.conn.rollback()
                    saved.backup(f.conn)
                # Org attachments are exclusive in-process. Close the real
                # original before measuring a complete reload, last of all.
                from runtime.daemon.org_state import OrgState
                from runtime.config import Settings
                f.org.close()

                def load() -> None:
                    loaded = OrgState.load(slug='scratch', root=f.root, settings=Settings())
                    loaded.close()

                results.append(_measure(dimension, size, 'org_load', load))
    for dimension in dimensions:
        for operation in sorted({row['operation'] for row in results}):
            rows = [row for row in results if row['dimension'] == dimension and row['operation'] == operation]
            if len(rows) < 2:
                continue
            growth = {name: [row['totals'][name] for row in rows] for name in _COUNTERS}
            _emit(dict(kind='growth', dimension=dimension, operation=operation,
                       sizes=[row['size'] for row in rows], counters=growth,
                       grows=[name for name, values in growth.items() if values[-1] > values[0]],
                       flat_assertion_committed=False))
    if smoke:
        assert len(results) == 14 and all(row['status'] == 'returned' for row in results), [
            (row['operation'], row['status'], row['code']) for row in results]


def _cap(ns: dict[str, Any]) -> None:
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        for count in range(1, 5):
            before = f.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0]
            result = _measure('unfinished_runs', count, 'start_cap',
                              lambda: _batch(ns, f, 'cap-%04d' % count))
            after = f.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0]
            if count < 4 or not ns['pr2_classic']:
                assert result['status'] == 'returned' and after == before + 1, ('D33 cap removal', result)
                ns['s5release'](f)
                ns['s5hold'](f)
                from runtime.workflows.sequential_settlement import _page
                page = _measure('held_runs_without_publication_candidate', count,
                                'settlement_candidate_page', lambda: _page(f.org, ''))
                assert page['status'] == 'returned'
                discovery = _measure('held_runs_without_publication_candidate', count,
                    'publication_rediscovery', lambda: f.db._workflow_continuation.rediscover(queue=f.queue))
                assert discovery['status'] == 'returned'
            else:
                assert result['status'] == 'refused' and after == before == 3, result
                assert result['code'] == 'workflow_seq_read_bytes_exhausted', result


def _pending_filters(ns: dict[str, Any], f: Any) -> dict[str, dict]:
    """Observe both real predicates on the writer template, before adding bulk rows."""
    from runtime.workflows import sequential_run_validation as validation
    from runtime.workflows.sequential_initiator import observe_dependencies

    # Both snapshot_delivery and pending_runs go through _read_selected.
    # Forward every call and keep only the WHERE clause and bindings.
    with patch.object(validation, '_pending_rows', wraps=validation._pending_rows) as reads:
        ns['s5page'](f, f.source.current_session_id, write=True)
        delivery, = reads.call_args_list
        reads.reset_mock()
        with f.db.coherent_read_view() as conn:
            dependencies = observe_dependencies(conn, f.db, f.source.id)
            assert dependencies and dependencies['pending']
        done, = reads.call_args_list
    return dict(delivery_candidates=delivery.kwargs, done_pending=done.kwargs)


def _pending_queries(f: Any, filters: dict[str, dict], state: str, size: int,
                     expected: list[str]) -> list[dict]:
    from runtime.workflows.sequential_history import _sql_budget
    from runtime.workflows.sequential_run_validation import _read_selected
    from runtime.workflows.sequential_source_history import session_mode
    from scripts.workflow_pending_layout_cases import _keys

    records = []
    with f.db.coherent_read_view() as conn:
        # Check the whole trigger-maintained work list outside the page meter.
        assert _keys(conn, 'workflow_seq_pending') == {(f.source.id, key) for key in expected}
        layout_budget = _ReadBudget()
        with _sql_budget(conn, layout_budget):
            metadata, narrow = session_mode(conn, layout_budget)
        assert narrow, 'expected the pending layout'

        def read_pending(predicate: dict) -> None:
            budget = _ReadBudget()
            with _sql_budget(conn, budget):
                rows = _read_selected(conn, metadata, 'workflow_seq_pending', budget, **predicate)
            keys = [item['notification_id'] for item in rows]
            assert keys == expected[:32], (state, size, keys, expected[:32])

        for operation, predicate in filters.items():
            row = _measure('pending_notifications_query', size, f'{operation}_{state}_QUERY_ONLY',
                lambda: read_pending(predicate), provenance='QUERY ONLY: pending projection via inbox/consumption '
                    'triggers, real reader predicate, SQL-valid bulk rows without replay-certified history')
            assert row['status'] == 'returned', row
            records.append(row)
            _emit(dict(kind='query_provenance', dimension=row['dimension'], size=size,
                operation=row['operation'], provenance=row['provenance'], expected_page=expected[:32],
                pending_count=len(expected), flat_assertion_committed=True))
    return records


def _notifications(ns: dict[str, Any], *, smoke: bool = False) -> None:
    """Separate real source-session writes from explicitly query-only scale.

    Bulk rows below obey the canonical SQL checks, keys and foreign keys. They
    are NOT replay-certified run histories: no business operation, validator or
    load is called on that corpus. This is only the permitted query baseline.
    """
    from runtime.workflows.sequential_history import _sql_budget
    from runtime.workflows.coding_authority_history import _bounded_rows
    from runtime.workflows.sequential_initiator import _rows
    from scripts.workflow_acceptance_evidence_cases import _flat

    # Measure the real writers until their actual source-history ceiling. Each
    # run finishes before another starts. No gate or allowance is changed.
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        points = (1, 3) if smoke else (1, 3, 10, 32, 100)
        for count in range(1, points[-1] + 1):
            try:
                _batch(ns, f, 'notification-history-%06d' % count)
                _finish(ns, f)
            except (ValueError, RuntimeError, sqlite3.Error) as exc:
                from runtime.workflows.sequential_refusals import diagnostic
                reason = diagnostic(exc)
                _emit(dict(kind='writer_ceiling', dimension='consumed_notifications',
                    size=count, operation='seed_finished_run', status='seed_refused',
                    code=str(exc), cause=reason.cause.value if reason else None,
                    provenance='real writers; no bulk rows or gate changes'))
                break
            sid = 'baseline-inbox-session-%06d' % count
            ns['s5newsession'](f, sid)
            f.source = f.db.get_task(f.source.id)
            measure = count in points
            deliver = lambda: ns['s5page'](f, sid, write=True)
            consume = lambda: ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
            if measure:
                first = _measure('consumed_notifications_real_writers', count,
                                 'notification_delivery', deliver)
                if first['status'] != 'returned':
                    break
                second = _measure('consumed_notifications_real_writers', count,
                                  'notification_consumption_default_page', consume)
                if second['status'] != 'returned':
                    break
                def done() -> Any:
                    from runtime.workflows.sequential_initiator import observe_dependencies
                    with f.db.coherent_read_view() as conn:
                        return observe_dependencies(conn, f.db, f.source.id)
                _measure('consumed_notifications_real_writers', count, 'initiator_done_check', done)
            else:
                try:
                    deliver()
                    consume()
                except (ValueError, RuntimeError, sqlite3.Error) as exc:
                    from runtime.workflows.sequential_refusals import diagnostic
                    reason = diagnostic(exc)
                    _emit(dict(kind='writer_ceiling', dimension='consumed_notifications', size=count,
                        operation='deliver_then_consume', status='seed_refused', code=str(exc),
                        cause=reason.cause.value if reason else None,
                        provenance='real writers; no bulk rows or gate changes'))
                    break

    # Actual multi-run page/default consumption and redelivery, using the same
    # synthetic current-session observations as the existing S5 venue.
    with ns['s5fixture'](recoveries=2) as f:
        ns['s5release'](f)
        ns['s5finish'](f, 0)
        ns['s5finish'](f, 1)
        pages = []
        for sid in ('baseline-redelivery-1', 'baseline-redelivery-2'):
            ns['s5newsession'](f, sid)
            f.source = f.db.get_task(f.source.id)
            page = ns['s5page'](f, sid, write=True)
            pages.append(page)
        assert pages[0] == pages[1] and len(pages[1]['notifications']) == 2
        assert len({row['run_id'] for row in pages[1]['notifications']}) == 2
        _, raw = ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
        # s5consume returns the real immutable receipt bytes.
        receipt = json.loads(raw)
        expected = sorted(row['notification_id'] for row in pages[1]['notifications'])
        assert receipt['consume_notifications'] == expected
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 2
        _emit(dict(kind='page_contract', status='returned', page=expected,
            run_count=2, later_sessions=2, default_consumed=receipt['consume_notifications'],
            provenance='real writers; synthetic current-session observations, no host launch'))

    sizes = (100,) if smoke else (100, 1000, 10000, 100000)
    pending_sizes = () if smoke or ns['pr2_classic'] else (1000, 10000)
    records = []
    for size in sizes:
        states = ('all_consumed', 'sparse')
        if size in pending_sizes:
            states += ('backlog',)
        for state in states:
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                _batch(ns, f, 'query-template')
                _finish(ns, f)
                ns['s5newsession'](f, 'baseline-query-template')
                f.source = f.db.get_task(f.source.id)
                if size in pending_sizes:
                    filters = _pending_filters(ns, f)
                else:
                    ns['s5page'](f, f.source.current_session_id, write=True)
                ns['s5consume'](f, f.source.current_session_id, dict(action='workflow_wait'), lambda: dict(wait=True))
                inbox = dict(f.conn.execute('SELECT * FROM workflow_seq_inbox').fetchone())
                event = dict(f.conn.execute('SELECT * FROM workflow_seq_events WHERE id=?', (inbox['event_id'],)).fetchone())
                run = dict(f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (inbox['run_id'],)).fetchone())
                receipt_id = f.conn.execute('SELECT id FROM workflow_seq_consumption_receipts').fetchone()[0]
                # History sizes include the consumed template. Backlog sizes
                # count pending keys only, in addition to that template.
                if state == 'backlog':
                    pending = range(size)
                    bulk_count = size
                else:
                    pending = (0, size // 2, size - 2) if state == 'sparse' else ()
                    bulk_count = size - 1

                def insert(table: str, value: dict[str, Any]) -> None:
                    # Identifiers are fixed test-side names, never user input.
                    f.conn.execute('INSERT INTO ' + table + ' (' + ','.join(value) + ') VALUES (' +
                        ','.join('?' for _ in value) + ')', tuple(value.values()))

                f.conn.execute('BEGIN')
                # SQL-valid scale corpus. A new finished run per <=1024 event
                # keys respects the canonical 4096-event CHECK. No triggers,
                # foreign keys or product gates are disabled to seed it.
                for index in range(bulk_count):
                    chunk, offset = divmod(index, 1024)
                    run_id = 'baseline-query-run-%06d' % chunk
                    event_id = 'baseline-query-event-%06d' % index
                    if offset == 0:
                        carrier = 'baseline-query-carrier-%06d' % chunk
                        f.db._insert_task_uncommitted(TaskRecord(id=carrier, assigned_agent='s3_manager',
                            team='engineering', task_type='subtask', status='completed',
                            parent_task_id=f.source.id, brief='Query-only constraint-valid corpus'))
                        value = dict(run, id=run_id, carrier_task_id=carrier,
                            start_operation_key='baseline-query-start-%06d' % chunk,
                            event_count=min(1024, bulk_count - index),
                            last_event_id='baseline-query-event-%06d' % min(bulk_count - 1, index + 1023))
                        insert('workflow_seq_runs', value)
                    value = dict(event, id=event_id, run_id=run_id, sequence=offset + 1,
                        operation_key='baseline-query-event-op-%06d' % index,
                        kind='held', source_visit_id=None, source_result_id=None)
                    insert('workflow_seq_events', value)
                    # Keep fixed-width ascending notification keys so sparse
                    # old/middle/new obligations have an independently known set.
                    key = 'baseline-query-wake-%06d' % index
                    body = json.loads(inbox['notification_bytes'])
                    body.update(notification_id=key, run_id=run_id, event_id=event_id,
                                event_sequence=offset + 1)
                    raw = ns['s4bytes'](body)
                    insert('workflow_seq_inbox', dict(inbox, notification_id=key, run_id=run_id,
                        event_id=event_id, notification_bytes=raw,
                        notification_digest=hashlib.sha256(raw).hexdigest()))
                    if index not in pending:
                        f.conn.execute('INSERT INTO workflow_seq_inbox_deliveries VALUES (?,?,?)',
                            (f.source.id, f.source.current_session_id, key))
                        f.conn.execute('INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                            (f.source.id, key, f.source.current_session_id, receipt_id))
                f.conn.commit()
                assert not list(f.conn.execute('PRAGMA foreign_key_check'))
                assert f.conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
                expected = ['baseline-query-wake-%06d' % index for index in pending]

                if size in pending_sizes:
                    records.extend(_pending_queries(f, filters, state, size, expected))
                    if state == 'backlog':
                        continue

                def query(delivery: bool) -> None:
                    budget = _ReadBudget()
                    with _sql_budget(f.conn, budget):
                        if delivery:
                            # Compatibility branch of snapshot_delivery;
                            # no delivery INSERT or full-source replay is run.
                            rows = list(_bounded_rows(f.conn, 'workflow_seq_inbox', ('notification_id',),
                                (('text',),), budget,
                                where='initiator_task_id=? AND notification_id IN (SELECT i.notification_id FROM workflow_seq_inbox i '
                                    'WHERE i.initiator_task_id=? AND (? IS NULL OR i.notification_id>?) AND NOT EXISTS '
                                    '(SELECT 1 FROM workflow_seq_consumed_notifications c WHERE '
                                    'c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id) '
                                    'ORDER BY i.notification_id LIMIT 32)',
                                args=(f.source.id, f.source.id, None, None), maximum=32))
                            observed = sorted(row[0] for row in rows)
                        else:
                            rows = _rows(f.conn, 'workflow_seq_inbox', budget,
                                'initiator_task_id=? AND NOT EXISTS '
                                '(SELECT 1 FROM workflow_seq_consumed_notifications c WHERE '
                                'c.initiator_task_id=workflow_seq_inbox.initiator_task_id '
                                'AND c.notification_id=workflow_seq_inbox.notification_id)', (f.source.id,))
                            observed = sorted(row['notification_id'] for row in rows)
                        assert observed == expected, (observed, expected)

                for delivery in (True, False):
                    row = _measure(f'{state}_notifications_query',
                        size, 'delivery_candidates_QUERY_ONLY' if delivery else 'done_pending_QUERY_ONLY',
                        lambda: query(delivery), provenance=(
                            'QUERY ONLY: compatibility inbox measurement, bulk SQL-CHECK/PK/UNIQUE/FK-valid corpus from real-writer '
                            'template; histories/receipts NOT replay-certified; no business operation called'))
                    _emit(dict(kind='query_provenance', dimension=row['dimension'], size=size,
                        operation=row['operation'], provenance=row['provenance'],
                        expected_pending=expected, consumed_history=size - len(pending), flat_assertion_committed=False))
    if pending_sizes:
        assert len(records) == 2 * 3 * len(pending_sizes)
        _flat(records)
        print('PASS PR2 pending notification query flat cost', pending_sizes, flush=True)


def run_baseline(ns: dict[str, Any], selected: str) -> None:
    """Selector entry point; no full schema suite or provider invocation."""
    _meter_proof()
    _emit(dict(kind='protocol', selector=selected, python=os.sys.version,
               sqlite=sqlite3.sqlite_version, source=str(Path(__file__).resolve()),
               protocol='one process, no concurrent private writer; new private org per dimension/size; '
                        'fixture-warm connection and OS cache; database restored between operations; '
                        'wall time descriptive only; no warmed-result or authority bypass',
               status=('flat cost asserted for pending notification queries only'
                       if selected == 'notifications' and not ns['pr2_classic']
                       else 'measurement only; no flat-cost assertion')))
    if selected in ('smoke', 'matrix'):
        _matrix(ns, smoke=selected == 'smoke')
    elif selected == 'cap':
        _cap(ns)
    elif selected in ('notifications', 'notifications-smoke'):
        _notifications(ns, smoke=selected == 'notifications-smoke')
    elif selected != 'meters':
        raise ValueError('unknown baseline selector')
