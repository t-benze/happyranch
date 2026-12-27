"""Rule2 run-write cases in the existing private schema-load venue."""
from __future__ import annotations

from contextlib import closing, nullcontext
import sqlite3
import time
from typing import Any
from unittest.mock import patch

from runtime.workflows.sequential_history import read_sequential_history


def _damage(conn: Any, table: str, sql: str, args: tuple) -> None:
    # Adversarial synthetic rows; restore the exact guards before any reader.
    triggers = [tuple(row) for row in conn.execute(
        "SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND tbl_name=?", (table,))]
    for name, _ in triggers:
        conn.execute('DROP TRIGGER "' + name + '"')
    conn.execute(sql, args)
    for _, ddl in triggers:
        conn.execute(ddl)
    conn.commit()


def _refused(call: Any, cause: str) -> None:
    try:
        call()
    except ValueError as exc:
        assert str(exc) == cause, (type(exc).__name__, str(exc), cause)
    else:
        raise AssertionError('damaged read set accepted: ' + cause)


def _damage_cases(ns: dict[str, Any]) -> None:
    from scripts.workflow_pending_layout_cases import _classic_fixture
    from scripts.workflow_run_baseline import _batch, _finish
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    for pending, own in ((True, False), (True, True), (False, False)):
        creation = nullcontext() if pending else patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture})
        with creation, ns['s5fixture'](admitted=False, recoveries=2) as f:
            first = _batch(ns, f, 'damage-first')
            _finish(ns, f)
            second = _batch(ns, f, 'damage-second')
            target = second if own else first
            _damage(f.conn, 'workflow_seq_events',
                'UPDATE workflow_seq_events SET event_digest=? WHERE id=?', ('0' * 64, target.event_id))
            cause = 'workflow_seq_digest_invalid'
            _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), cause)
            before = tuple(f.conn.iterdump())
            capture = f.org.workflow_authority.capture_admission()
            def cancel() -> None:
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=second.run_id,
                        compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic() + 5)
            if own or not pending:
                _refused(cancel, cause)
                assert tuple(f.conn.iterdump()) == before, 'refused cancel committed effects'
            else:
                cancel()
                row = ns['s4row'](f, 'workflow_seq_runs', second.run_id)
                assert (row['state'], row['terminal_outcome']) == ('finished', 'cancelled')
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE run_id=?',
                    (second.run_id,)).fetchone()[0] == 1
                _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), cause)
            print('PASS PR2 run damage', 'pending' if pending else 'classic', 'own' if own else 'other', flush=True)


def _flat_cases(ns: dict[str, Any], *, dimensions: dict | None = None) -> None:
    from scripts.workflow_run_baseline import _batch, _DIMENSIONS, _measure, _operations, _seed
    results = []
    if dimensions is None:
        dimensions = _DIMENSIONS
    for dimension, sizes in dimensions.items():
        for size in sizes:
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                # Keep the run's own INTEGER identities the same width as
                # unrelated results accumulate. Their JSON encoding is part
                # of the owned callback, rather than history-reading cost.
                f.conn.execute('INSERT INTO task_results(id,task_id,agent,session_id,status,created_at) '
                    'VALUES (1000000,?,?,?,?,?)', (f.source.id, f.source.assigned_agent,
                        'flat-id-width-anchor', 'completed', '2026-12-03T00:00:00+00:00'))
                f.conn.commit()
                if dimension == 'settings_generations':
                    _batch(ns, f, 'target-00000')
                _seed(ns, f, dimension, size)
                if dimension == 'earlier_source_batches' and size:
                    # Keep the pending page fixed while finished history grows.
                    # The expanded done-check otherwise measures more actual
                    # obligations, which legitimately costs more than an empty page.
                    sid = 'flat-historical-consume'
                    ns['s5newsession'](f, sid)
                    page = ns['s5page'](f, sid, write=True)
                    assert len(page['notifications']) == size
                    ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
                if dimension == 'settings_generations':
                    # A measured fresh Start must pin the latest generation.
                    # Give it the same Save receipt shape at every size: the
                    # initial registration receipt has different own bytes.
                    # Keep the original 1/2/3 historical inputs, then append
                    # this one identical-shape owned pin in every fixture.
                    import asyncio
                    from runtime.workflows.sequential_settings import GenericSettingsCommand, settings_operation
                    command = GenericSettingsCommand(format='workflow-sequential-settings-put@2',
                        operation_key='measurement-pin', expected_generation=size,
                        definition=f.compiled.pin, limits=f.compiled.definition.limits)
                    asyncio.run(settings_operation(f.org, key='measurement-pin', command=command,
                        revalidate=lambda: None, kind=command.format))
                if dimension != 'settings_generations':
                    # Match the seed's history-NNNN tag width: source queries
                    # may prove a first membership whose owned key is returned.
                    _batch(ns, f, 'target-00000')
                with sqlite3.connect(':memory:') as saved:
                    f.conn.backup(saved)
                    original = f.ids, f.source, f.actor, f.batch_ids, f.decision
                    for operation, prepare, call in _operations(ns, f):
                        if operation not in ('start', 'advance', 'hold_then_retry', 'single_run_cancel',
                                'initiator_done_check', 'source_settlement'):
                            continue
                        if f.conn.in_transaction:
                            f.conn.rollback()
                        saved.backup(f.conn)
                        f.ids, f.source, f.actor, f.batch_ids, f.decision = original
                        f.queue = ns['TaskQueue']()
                        f.org.orchestrator._queue = f.queue
                        prepare()
                        result = _measure(dimension, size, operation, call)
                        assert result['status'] == 'returned', result
                        results.append(result)
                    saved.backup(f.conn)
        if dimension == 'lineage_depth':
            # The real native ancestor walk is deliberately linear in depth.
            continue
        for operation in ('start', 'advance', 'hold_then_retry', 'single_run_cancel',
                'initiator_done_check', 'source_settlement'):
            selected = [row for row in results if row['dimension'] == dimension and row['operation'] == operation]
            assert len(selected) == 3
            for counter in ('consumed', 'traversed', 'accepted_rows'):
                values = [row['totals'][counter] for row in selected]
                assert max(values) == min(values), (dimension, operation, counter, values)
            # Each independent progress handler charges whole 1000-step ticks.
            # Allow 10 ticks across all nested handlers plus index-depth noise;
            # bytes/work/rows remain exact and cannot hide a growing read set.
            sql = [row['totals']['sql_steps'] for row in selected]
            assert max(sql) - min(sql) <= 10000, (dimension, operation, 'sql_steps', sql)
        print('PASS PR2 flat run writes', dimension, sizes, flush=True)


def _control(ns: dict[str, Any], f: Any, action: str) -> None:
    from runtime.infrastructure.db.tasks import RetryClaim
    command = ns['s4command'](f, action)
    sid = 'damage-control-' + command['operation_key']
    ns['s5newsession'](f, sid)
    f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
        'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
            ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
            '2026-12-03T00:00:00+00:00')).lastrowid
    f.conn.commit()
    f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
    ns['s4apply'](f, command, task_id='damage-retry-' + f.ids.run_id + '-' + str(command['expected_cas']))


def _refuse_member_cancel(ns: dict[str, Any], f: Any, index: int) -> None:
    """Source observation may omit replay; the member's own write may not."""
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    before = tuple(f.conn.iterdump())
    capture = f.org.workflow_authority.capture_admission()
    def cancel() -> None:
        with f.org.workflow_authority.admission_writer(capture) as conn:
            native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch',
                run_id=f.batch_ids[index].run_id, compiled=f.compiled,
                authority=f.org.workflow_authority, capture=capture,
                origin='founder_cancel', deadline=time.monotonic() + 5)
    _refused(cancel, 'workflow_seq_digest_invalid')
    assert tuple(f.conn.iterdump()) == before, 'damaged member write changed database'


def _control_damage(ns: dict[str, Any]) -> None:
    from runtime.infrastructure.db.tasks import RetryClaim
    from scripts.workflow_run_baseline import _batch
    # One genuine held/retried/held history owns all seven storage families.
    with ns['s5fixture'](admitted=False, recoveries=3) as f:
        _batch(ns, f, 'control-damage')
        ns['s5release'](f)
        ns['s5hold'](f)
        _control(ns, f, 'retry')
        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        ns['s4closed'](f, run['active_visit_id'])
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
        capture = f.org.workflow_authority.capture_admission()
        with f.org.workflow_authority.admission_writer(capture) as conn:
            hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                visit_id=run['active_visit_id'], expected_cas=run['cas'], compiled=f.compiled,
                authority=f.org.workflow_authority, capture=capture)
        cases = (
            ('events', 'workflow_seq_events', 'event_digest', '0' * 64, 'digest_invalid'),
            ('visits', 'workflow_seq_visits', 'input_selection_digest', '0' * 64, 'digest_invalid'),
            ('evidence', 'workflow_seq_evidence', 'evidence_digest', '0' * 64, 'business_hold_proof_digest'),
            ('controls', 'workflow_seq_controls', 'request_digest', '0' * 64, 'digest_invalid'),
            ('counters', 'workflow_seq_node_counters', 'visits', 1, 'control_counter_conflict'),
            ('inbox', 'workflow_seq_inbox', 'notification_digest', '0' * 64, 'digest_invalid'),
            ('run', 'workflow_seq_runs', 'assignment_generation', 12, 'generic_projection_conflict'),
        )
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            for action in ('retry', 'rebrief', 'reassign', 'cancel'):
                for name, table, column, value, suffix in cases:
                    saved.backup(f.conn)
                    command = ns['s4command'](f, action)
                    sid = 'control-damage-' + action + '-' + name
                    ns['s5newsession'](f, sid)
                    f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                        'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
                            ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                            '2026-12-04T00:00:00+00:00')).lastrowid
                    f.conn.commit()
                    f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                    from runtime.workflows.sequential_control import prepare_control
                    prepared = prepare_control(f.org, command_bytes=ns['s4bytes'](command), compiled=f.compiled)
                    key = 'id' if table == 'workflow_seq_runs' else 'run_id'
                    _damage(f.conn, table, f'UPDATE {table} SET {column}=? WHERE {key}=?', (value, f.ids.run_id))
                    before = tuple(f.conn.iterdump())
                    _refused(lambda: ns['s4apply'](f, command, prepared=prepared), 'workflow_seq_' + suffix)
                    assert tuple(f.conn.iterdump()) == before, (action, name, 'database changed')
                    print('PASS D25 whole-database rollback', action, name, flush=True)
            saved.backup(f.conn)
    # Cancellation overwrites progress and an unbound active visit's state.
    for column, value, table, suffix in (
            ('progress', 'executing', 'workflow_seq_runs', 'generic_projection_conflict'),
            ('state', 'running', 'workflow_seq_visits', 'generic_visit_conflict')):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            _batch(ns, f, 'control-running-damage')
            command = ns['s4command'](f, 'cancel')
            f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
            result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, f.source.current_session_id, 'completed',
                    ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                    '2026-12-04T00:00:00+00:00')).lastrowid
            f.conn.commit()
            f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
            from runtime.workflows.sequential_control import prepare_control
            prepared = prepare_control(f.org, command_bytes=ns['s4bytes'](command), compiled=f.compiled)
            _damage(f.conn, table, f'UPDATE {table} SET {column}=? WHERE id=?',
                (value, f.ids.run_id if table.endswith('runs') else f.ids.visit_id))
            before = tuple(f.conn.iterdump())
            _refused(lambda: ns['s4apply'](f, command, prepared=prepared), 'workflow_seq_' + suffix)
            assert tuple(f.conn.iterdump()) == before
            print('PASS D25 pre-overwrite check', table, column, flush=True)


def _damage_core(ns: dict[str, Any]) -> None:
    """One restored real history per pair, with outputs, closure and recovery."""
    import asyncio
    from scripts.workflow_pending_layout_cases import _classic_fixture
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted, validate_control_write
    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
    from runtime.workflows.sequential_settings import GenericSettingsCommand, settings_operation

    def cancel(f: Any, run_id: str) -> None:
        capture = f.org.workflow_authority.capture_admission()
        with f.org.workflow_authority.admission_writer(capture) as conn:
            native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=run_id,
                compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                origin='founder_cancel', deadline=time.monotonic() + 5)

    def history(f: Any, tag: str) -> Any:
        ids = _batch(ns, f, tag)
        ns['s5release'](f)
        ns['s4closed'](f, ids.visit_id, summary=ns['s4bsummary'](), terminal='success')
        assert ns['s4baccept'](f), 'must produce an output and successor'
        run = ns['s4row'](f, 'workflow_seq_runs', ids.run_id)
        visit_id = run['active_visit_id']
        ns['s4closed'](f, visit_id)
        capture = f.org.workflow_authority.capture_admission()
        with f.org.workflow_authority.admission_writer(capture) as conn:
            hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=ids.run_id,
                visit_id=visit_id, expected_cas=run['cas'], compiled=f.compiled,
                authority=f.org.workflow_authority, capture=capture)
        _control(ns, f, 'retry')
        return ids

    # The digest mutations cover independently acquired storage families. The
    # non-digest cases exercise replay semantics, rather than just encoding.
    cases = [
        ('canonical_start', 'workflow_seq_runs', 'start_digest', 'id', 'run', '0' * 64, 'digest_invalid'),
        ('original_limits', 'workflow_seq_runs', 'original_limits_bytes', 'id', 'run',
            ns['s4bytes'](dict(max_visits=64, max_events=4096, max_recoveries=64, node_revisions={})),
            'generic_admission_pin_conflict'),
        ('assignment_snapshot', 'workflow_seq_runs', 'assignment_snapshot_digest', 'id', 'run', '0' * 64, 'digest_invalid'),
        ('event_hash', 'workflow_seq_events', 'event_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('event_chain', 'workflow_seq_events', 'prior_digest', 'run_id', 'run', '0' * 64, 'generic_event_conflict'),
        ('contiguous_sequence', 'workflow_seq_events', 'sequence', 'id', 'last_event', 100, 'generic_history_order'),
        ('projection', 'workflow_seq_runs', 'recovery_count', 'id', 'run', 2, 'generic_projection_conflict'),
        ('cas', 'workflow_seq_runs', 'cas', 'id', 'run', 99, 'generic_projection_conflict'),
        ('visit_count', 'workflow_seq_runs', 'visit_count', 'id', 'run', 10, 'generic_projection_conflict'),
        ('native_closure', 'workflow_seq_evidence', 'evidence_digest', 'run_id', 'run', '0' * 64, 'business_hold_proof_digest'),
        ('output', 'workflow_seq_outputs', 'content_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('recovery_request', 'workflow_seq_controls', 'request_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('recovery_assignment', 'workflow_seq_assignments', 'snapshot_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('node_counters', 'workflow_seq_node_counters', 'visits', 'run_id', 'run', 10, 'control_counter_conflict'),
        ('outbox', 'workflow_seq_outbox', 'notification_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('inbox', 'workflow_seq_inbox', 'notification_digest', 'run_id', 'run', '0' * 64, 'digest_invalid'),
        ('pinned_settings', 'workflow_seq_settings', 'snapshot_digest', 'id', 'setting', '0' * 64, 'digest_invalid'),
        ('pin_receipt', 'workflow_seq_settings_operations', 'receipt_digest', 'settings_id', 'setting', '0' * 64, 'digest_invalid'),
        ('successor_inputs', 'workflow_seq_visits', 'input_selection_digest', 'run_id', 'run', '0' * 64, 'result_visit_mismatch'),
        ('batch_commands', 'task_results', 'decision_json', 'id', 'result',
            '{"action":"workflow_start","workflows":[]}', 'initiator_batch_result_conflict'),
        ('ownership', 'workflow_task_ownership', 'owner_id', 'task_id', 'visit_task',
            'unknown-owner', 'ownership_relation_conflict'),
    ]
    for pending in (True, False):
        creation = nullcontext() if pending else patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture})
        with creation, ns['s5fixture'](admitted=False, recoveries=2) as f:
            first = history(f, 'core-first')
            cancel(f, first.run_id)
            command = GenericSettingsCommand(format='workflow-sequential-settings-put@2',
                operation_key='damage-new-pin', expected_generation=1, definition=f.compiled.pin,
                limits=f.compiled.definition.limits)
            asyncio.run(settings_operation(f.org, key='damage-new-pin', command=command,
                revalidate=lambda: None, kind=command.format))
            second = history(f, 'core-second')
            with sqlite3.connect(':memory:') as saved:
                f.conn.backup(saved)
                original_dump = tuple(f.conn.iterdump())
                for own in (True, False):
                    target = second if own else first
                    run = ns['s4row'](f, 'workflow_seq_runs', target.run_id)
                    keys = dict(run=target.run_id, setting=run['settings_id'], last_event=run['last_event_id'],
                        result=run['source_result_id'], visit_task=target.visit_task_id)
                    selected_cases = cases + ([('pending_custody', 'workflow_seq_pending', None,
                        'notification_id', 'notification', None, 'initiator_pending_conflict')] if pending else [])
                    # One held notification belongs to both the finished and
                    # still-running fixtures. Restore before selecting its key.
                    saved.backup(f.conn)
                    keys['notification'] = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox '
                        'WHERE run_id=? ORDER BY notification_id LIMIT 1', (target.run_id,)).fetchone()[0]
                    for name, table, column, key_column, key, value, suffix in selected_cases:
                        saved.backup(f.conn)
                        assert tuple(f.conn.iterdump()) == original_dump, 'damage isolation did not restore storage'
                        statement, args = ((f'UPDATE {table} SET {column}=? WHERE {key_column}=?',
                            (value, keys[key])) if column else
                            (f'DELETE FROM {table} WHERE {key_column}=?', (keys[key],)))
                        _damage(f.conn, table, statement, args)
                        cause = suffix if suffix == 'result_visit_mismatch' else 'workflow_seq_' + suffix
                        _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), cause)
                        before = tuple(f.conn.iterdump())
                        def validate() -> None:
                            with f.org.workflow_authority.admission_writer(
                                    f.org.workflow_authority.capture_admission()) as conn:
                                validate_control_write(conn, org_slug='scratch', deadline=time.monotonic() + 5,
                                    run_ids=frozenset((second.run_id,)))
                        if own or not pending:
                            _refused(validate, cause)
                            assert tuple(f.conn.iterdump()) == before
                            cancel_cause = ('workflow_seq_native_cancel_state_conflict'
                                if own and name == 'cas' else cause)
                            _refused(lambda: cancel(f, second.run_id), cancel_cause)
                            assert tuple(f.conn.iterdump()) == before, 'refused native cancel committed effects'
                        else:
                            validate()
                            cancel(f, second.run_id)
                            assert ns['s4row'](f, 'workflow_seq_runs', second.run_id)['state'] == 'finished'
                        print('PASS PR2 core damage', name, 'pending' if pending else 'classic',
                            'own' if own else 'other', cause,
                            'cancel=committed' if pending and not own else 'cancel=refused:' + cancel_cause,
                            flush=True)
                saved.backup(f.conn)
                assert tuple(f.conn.iterdump()) == original_dump


def _compatibility_queue_cases(ns: dict[str, Any]) -> None:
    from runtime.infrastructure import workflow_sequential_schema
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows.sequential_history import read_sequential_layout
    from scripts.workflow_history_allowance_cases import _queue_loop
    from scripts.workflow_run_baseline import _batch

    class PreparationReached(Exception):
        pass

    pending_supported = hasattr(workflow_sequential_schema, 'SEQUENTIAL_PENDING_OBJECTS')
    if pending_supported:
        from scripts.workflow_pending_layout_cases import _classic_fixture
    refusals = []
    for kind in ('classic', 'engine1', 'retained'):
        creation = patch.dict(ns, initialize_fresh_org_database=_classic_fixture) if kind == 'classic' and pending_supported else nullcontext()
        with creation, ns['s5fixture'](admitted=False, recoveries=2) as f:
            _batch(ns, f, 'compatibility-launch', count=2)
            ns['s5release'](f)
            if kind == 'engine1':
                ns['s7legacy'](f)
                assert f.conn.execute('SELECT 1 FROM workflow_seq_runs WHERE engine_version=1').fetchone()
            elif kind == 'retained':
                f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                    ('retained-launch', 'scratch', 'release/happyranch/coding', 1, 'founder',
                     'retained-op', 'a' * 64, b'{}', 'b' * 64, '2026-12-03T00:00:00+00:00'))
                f.conn.commit()
            assert getattr(read_sequential_layout(f.conn), 'pending', False) == (pending_supported and kind != 'classic')
            target, sibling = f.batch_ids
            _damage(f.conn, 'workflow_seq_events',
                'UPDATE workflow_seq_events SET event_digest=? WHERE id=?', ('0' * 64, sibling.event_id))
            before = tuple(f.conn.iterdump())
            reached = []
            with _queue_loop(f):
                assert f.dispatcher.queue_admission_allowed(target.visit_task_id)
                sid = 'compatibility-prospective-session'
                instruction = f.dispatcher._render_node_instruction(
                    target.visit_task_id, f.db.get_task(target.visit_task_id).assigned_agent, sid)
                assert instruction

                def stop_at_preparation(invocation: Any) -> None:
                    assert invocation.task.id == target.visit_task_id
                    assert invocation.sequential_instruction == instruction
                    reached.append(invocation.task.id)
                    # Observe the actual queue boundary without entering native
                    # preparation, probing a backend or launching a provider.
                    raise PreparationReached()

                with patch.object(f.org.orchestrator, '_build_session_id', return_value=sid), \
                        patch.object(TaskInvocation, 'prepare', stop_at_preparation):
                    try:
                        f.dispatcher.queue_started(target.visit_task_id)
                    except PreparationReached:
                        assert reached == [target.visit_task_id]
                        print('PASS PR2 queue compatibility', kind, 'rendered instruction reaches preparation', flush=True)
                    except ValueError as error:
                        refusals.append((kind, str(error)))
                        print('REFUSED PR2 queue compatibility', kind, str(error), flush=True)
                    else:
                        raise AssertionError('queue did not reach the original preparation boundary')
            assert tuple(f.conn.iterdump()) == before, (kind, 'compatibility queue changed storage')
            assert not f.dispatcher._queue_live and not f.db._task_pause_store._live
    assert not refusals, ('compatibility queued launch gained a sibling-history veto', refusals)


def _choice_cases(ns: dict[str, Any]) -> None:
    from scripts.workflow_pending_layout_cases import _classic_fixture
    from scripts.workflow_run_baseline import observe_meters, _totals
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted, validate_control_write
    from runtime.workflows.sequential_run_read_set import use_run_read_set
    from runtime.workflows.sequential_task_history import read_write_history
    from runtime.workflows.sequential_history import _ReadBudget

    _compatibility_queue_cases(ns)

    # The same two active siblings are selected either way. Only full
    # source validation can retain paid originals and the last compilation.
    from runtime.workflows.coding_authority_history import _Budget
    with ns['s5fixture'](recoveries=2) as f:
        runs = frozenset(ids.run_id for ids in f.batch_ids)
        assert len(runs) == 2
        before = tuple(f.conn.iterdump())
        with f.db.coherent_read_view() as conn:
            meter = _Budget()
            costs = []
            for narrow in (True, False, False):
                opening = meter.consumed
                selected = read_write_history(conn, expected_org_slug='scratch',
                    deadline=time.monotonic() + 5, run_ids=runs, run_write=narrow, retained_budget=meter)
                assert selected.run_owned == narrow and set(selected.history.run_ids) == runs
                assert {row['start_operation_key']: row['start_bytes'] for row in selected.data['workflow_seq_runs']} == {
                    command['operation_key']: ns['s4bytes'](command) for command in f.value['workflows']}
                costs.append(meter.consumed - opening)
            # Two canonical reconstructions and one repeated compilation,
            # less two retained references and two typed key comparisons.
            saved = 2 * (12 * len(f.decision.decode()) + 4096) + 48 * len(f.compiled.raw) + 512
            assert costs[0] - costs[1] == saved - 2 * (128 + 1024), (costs, saved)
            assert costs[1] == costs[2], costs
        assert tuple(f.conn.iterdump()) == before
        print('PASS PR2 native plural original and compile charges', costs, flush=True)

    def questions(statements: list[str]) -> tuple[int, int]:
        return (sum(sql.startswith('SELECT source_result_id FROM workflow_seq_runs WHERE engine_version=1 LIMIT 1')
                    for sql in statements),
                sum(sql.startswith('SELECT EXISTS(SELECT 1 FROM workflow_task_ownership INDEXED BY workflow_seq_retained_owners')
                    for sql in statements))

    # Real writer transactions, including a resulting-history check after the
    # fence, share the choice. A later transaction has to acquire it again.
    with ns['s5fixture'](recoveries=2) as f:
        capture = f.org.workflow_authority.capture_admission()
        for transaction in range(2):
            statements: list[str] = []
            with f.db.observe_trace(statements.append) as observation, f.org.workflow_authority.admission_writer(capture) as conn:
                for ids in f.batch_ids:
                    validate_control_write(conn, org_slug='scratch', deadline=time.monotonic() + 5,
                        run_ids=frozenset((ids.run_id,)))
                if transaction == 1:
                    native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                        compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic() + 5)
                assert questions(statements) == (1, 1), questions(statements)
            assert not observation.failed
            print('PASS PR2 read choice transaction', transaction, 'questions=1/1', flush=True)

    # The native completion callback owns its own Database transaction, rather
    # than an admission_writer transaction. Exercise that real owner too.
    with ns['s6fixture'](recoveries=2) as f:
        sid = 'choice-native-callback'
        ns['s6sid'](f, sid)
        page = ns['s5page'](f, sid, write=True)
        decision = dict(action='workflow_control', workflow=ns['s4command'](f, 'cancel'),
            consume_notifications=[row['notification_id'] for row in page['notifications']])
        statements = []
        result = ns['s6callback'](f, sid, decision, trace=statements.append)
        assert questions(statements) == (1, 1), questions(statements)
        assert f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?',
            (result['id'],)).fetchone()
        print('PASS PR2 read choice native callback questions=1/1; result/receipt committed', flush=True)

    with ns['s5fixture'](admitted=False, recoveries=2, packaged=True) as f:
        import asyncio
        import io
        from runtime.orchestrator.host_supervisor import HostSessionSupervisor, canary_policy
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.workflows import sequential_release as release
        package = f.compiled.raw + b'\n'
        entry = release.StagedGenericDefinition(package='runtime', resource=('workflows', 'builtin_templates', 'public.json'),
            size=len(package), pin=f.compiled.pin)
        class Resource:
            def joinpath(self, *parts: str) -> Any:
                return self
            def open(self, mode: str) -> Any:
                return io.BytesIO(package)
        sid = 'choice-native-start'
        ns['s6sid'](f, sid)
        statements = []
        async def native_start() -> Any:
            f.org.orchestrator._main_loop = asyncio.get_running_loop()
            f.org.orchestrator._host_supervisor = HostSessionSupervisor(backend=PassthroughBackend(),
                policy=canary_policy(), publisher=lambda receipt: None)
            async with f.db._workflow_continuation.callback_admission(f.source.id, f.value, status='completed'):
                with f.db.observe_trace(statements.append) as observation:
                    assert f.db.admit_task_completion_callback(task_id=f.source.id, agent=f.source.assigned_agent,
                        session_id=sid, output_summary='Private choice Start2 callback', confidence_score=80,
                        status='completed', decision_json=ns['s4bytes'](f.value).decode())
                assert not observation.failed
            return f.db.get_latest_task_result(f.source.id, f.source.assigned_agent, sid)
        with patch.dict(release.STAGED_GENERIC, {(f.compiled.pin.identity, 1): entry}), patch.object(
                release, 'GENERIC_CATALOG', {(f.compiled.pin.identity, 1): entry}), patch.object(
                release.resources, 'files', return_value=Resource()), patch.object(
                f.org.orchestrator, '_run_agent', side_effect=AssertionError('provider launch forbidden')):
            result = asyncio.run(native_start())
        assert questions(statements) == (1, 1), questions(statements)
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_runs WHERE source_result_id=?',
            (result['id'],)).fetchone()[0] == 2
        assert f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?',
            (result['id'],)).fetchone()
        print('PASS PR2 read choice native batch questions=1/1; two runs/result/receipt committed', flush=True)

    # The positive compatibility inputs execute the exact complete selected
    # reader too: identical rows/bytes and answers, plus the two fixed questions
    # on pending layouts. The engine1 row is admitted by its real original owner.
    for kind in ('classic', 'engine1', 'retained'):
        creation = patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture}) if kind == 'classic' else nullcontext()
        with creation, ns['s5fixture'](recoveries=2) as f:
            if kind == 'engine1':
                ns['s7legacy'](f)
                assert f.conn.execute('SELECT 1 FROM workflow_seq_runs WHERE engine_version=1').fetchone()
            elif kind == 'retained':
                f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                    ('retained-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
                     'retained-op', 'a' * 64, b'{}', 'b' * 64, '2026-12-03T00:00:00+00:00'))
                f.conn.commit()
            before = tuple(f.conn.iterdump())
            def read(narrow: bool) -> tuple[object, dict]:
                # A fresh uncached comparison connection makes SQLite's
                # cumulative prepared-VM tick phase identical for both paths.
                # The product meters/handlers and nested accounting stay real.
                with closing(sqlite3.connect(f.db.db_path, cached_statements=0)) as conn, observe_meters() as meters:
                    conn.row_factory = sqlite3.Row
                    conn.execute('PRAGMA foreign_keys=ON')
                    conn.execute('BEGIN')
                    try:
                        selected = read_write_history(conn, expected_org_slug='scratch',
                            deadline=time.monotonic() + 5, run_ids=frozenset((f.ids.run_id,)), run_write=narrow)
                        answer = selected.data
                    except ValueError as exc:
                        answer = str(exc)
                    finally:
                        conn.rollback()
                return answer, _totals(meters)
            old, old_cost = read(False)
            current, current_cost = read(True)
            assert current == old, (kind, current, old)
            for counter in ('consumed', 'accepted_rows'):
                assert current_cost[counter] == old_cost[counter], (kind, counter, old_cost, current_cost)
            assert current_cost['traversed'] - old_cost['traversed'] == (0 if kind == 'classic' else 2)
            assert abs(current_cost['sql_steps'] - old_cost['sql_steps']) <= 2000, (kind, old_cost, current_cost)
            assert tuple(f.conn.iterdump()) == before
            print('PASS PR2 read choice compatibility', kind, 'old=', old_cost, 'current=', current_cost,
                'answer=', 'same data' if isinstance(old, dict) else old, flush=True)
            _damage(f.conn, 'workflow_seq_events',
                'UPDATE workflow_seq_events SET event_digest=? WHERE id=?', ('0' * 64, f.batch_ids[1].event_id))
            old, old_cost = read(False)
            current, current_cost = read(True)
            assert current == old == 'workflow_seq_digest_invalid', (kind, current, old)
            print('PASS PR2 read choice compatibility damage', kind, current, flush=True)

    # A failed operational question propagates its database error. It never
    # selects the complete reader as a recovery path.
    with ns['s5fixture']() as f:
        capture = f.org.workflow_authority.capture_admission()
        before = tuple(f.conn.iterdump())
        with f.org.workflow_authority.admission_writer(capture) as conn:
            def deny(action: int, table: str, column: str, database: str, source: str) -> int:
                return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table == 'workflow_coding_mappings' else sqlite3.SQLITE_OK
            conn.set_authorizer(deny)
            try:
                try:
                    use_run_read_set(conn, True, _ReadBudget())
                except sqlite3.DatabaseError:
                    pass
                else:
                    raise AssertionError('failed compatibility read selected a reader')
            finally:
                conn.set_authorizer(None)
            assert use_run_read_set(conn, True, _ReadBudget()) is True, 'failed read cached a conclusion'
        assert tuple(f.conn.iterdump()) == before
        print('PASS PR2 read choice failed question propagates; no cached conclusion', flush=True)


def _pin_commands(ns: dict[str, Any], f: Any, width: int, *, distinct: bool = True) -> tuple[list[dict], Any]:
    """Reuse the existing mixed-pin fixture's exact definition/settings rows."""
    from copy import deepcopy
    from runtime.workflows.sequential_definition import compile_generic_definition
    import json
    definition = json.loads(f.conn.execute('SELECT definition_bytes FROM workflow_seq_definitions WHERE identity=?',
        (f.compiled.pin.identity,)).fetchone()[0])
    commands = [deepcopy(f.command)]
    commands[0]['operation_key'] = 'mixed-first'
    compiled = f.compiled
    for index in range(1, width):
        if not distinct:
            command = deepcopy(f.command)
            command['operation_key'] = 'mixed-shared-' + str(index)
            commands.append(command)
            continue
        suffix = '' if index == 1 else '-' + str(index)
        definition['identity'] = 'release/synthetic/second-workflow' + suffix
        raw = ns['assignment_bytes'](definition)
        digest = ns['assignment_digest']
        compiled = compile_generic_definition(raw, source_digest=digest(raw))
        pin = compiled.pin
        saved = ns['assignment_bytes'](dict(format='workflow-sequential-settings-storage@2',
            definition=pin.model_dump(mode='json'), bindings=[],
            limits=definition['limits'], admission='Allowed'))
        request = ns['assignment_bytes'](dict(format='workflow-sequential-settings-operation-storage@1',
            operation_key='mixed-save' + suffix, principal='founder', settings_id='mixed-settings' + suffix, expected_generation=0,
            snapshot_digest=digest(saved)))
        receipt = ns['assignment_bytes'](dict(format='workflow-sequential-settings-receipt-storage@1',
            operation_id='mixed-operation' + suffix, settings_id='mixed-settings' + suffix, generation=1, snapshot_digest=digest(saved)))
        f.conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
            ('mixed-definition' + suffix, pin.identity, pin.version, raw, pin.definition_digest, pin.source_digest,
             pin.compiler, pin.validator, pin.interpreter, pin.capabilities))
        f.conn.execute('INSERT INTO workflow_seq_settings VALUES (?,?,?,?,?,?,?)',
            ('mixed-settings' + suffix, 'scratch', 'mixed-definition' + suffix, pin.identity, 1, saved, digest(saved)))
        f.conn.execute('INSERT INTO workflow_seq_settings_operations VALUES (?,?,?,?,?,?,?,?,?)',
            ('mixed-operation' + suffix, 'scratch', 'founder', 'mixed-save' + suffix, request, digest(request),
             'mixed-settings' + suffix, receipt, digest(receipt)))
        command = deepcopy(f.command)
        command.update(operation_key='mixed-second' + suffix, definition=pin.model_dump(mode='json'),
            settings=dict(generation=1, snapshot_digest=digest(saved)))
        commands.append(command)
    return commands, compiled


def _mixed_pins(ns: dict[str, Any], *, lifecycle: bool = False, width: int = 2, measure: bool = False) -> None:
    """A healthy original batch may contain two different registered pins."""
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        commands, compiled = _pin_commands(ns, f, width)
        f.decision = ns['s4bytes'](dict(action='workflow_start', workflows=commands))
        f.conn.execute('UPDATE task_results SET decision_json=? WHERE id=?',
            (f.decision.decode(), f.actor.result_row_id))
        f.conn.commit()
        before = tuple(f.conn.iterdump())
        def admit() -> Any:
            captures = prepare_generic_batch(f.org, decision=f.decision, source=f.actor)
            try:
                with f.org.workflow_authority.admission_writer(captures[0].authority) as conn:
                    return admit_batch_uncommitted(conn, f.db, org_slug='scratch', source=f.actor,
                        decision=f.decision, captures=captures, authority=f.org.workflow_authority,
                        remaining=tuple(f.remaining for _ in commands))
            except ValueError:
                assert tuple(f.conn.iterdump()) == before, 'mixed-pin admission leaked allocations'
                raise
        if measure:
            from scripts.workflow_run_baseline import _measure
            admitted = []
            result = _measure('distinct_batch_pins', width, 'start', lambda: admitted.append(admit()))
            assert result['status'] == 'returned', result
            ids = admitted[0]
        else:
            ids = admit()
        assert len(ids) == width
        assert f.conn.execute('SELECT count(DISTINCT definition_id) FROM workflow_seq_runs').fetchone()[0] == width
        assert f.conn.execute('PRAGMA foreign_key_check').fetchone() is None
        print('PASS PR2 healthy mixed-pin batch admitted atomically', flush=True)
        if measure:
            from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
            def measured_cancel() -> None:
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=ids[0].run_id,
                        compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic() + 5)
            result = _measure('distinct_batch_pins', width, 'single_run_cancel', measured_cancel)
            assert result['status'] == 'returned', result
        if not lifecycle:
            return
        from scripts.workflow_run_baseline import _batch
        from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
        original_compiled = f.compiled
        def cancel(run_id: str) -> None:
            capture = f.org.workflow_authority.capture_admission()
            with f.org.workflow_authority.admission_writer(capture) as conn:
                native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=run_id,
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                    origin='founder_cancel', deadline=time.monotonic() + 5)
        # Every member exercises the same real advancement/hold/retry/cancel
        # owners. Restore the identical admitted batch for each addressed run.
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            for index, selected in enumerate(ids):
                saved.backup(f.conn)
                f.ids = selected
                f.compiled = (original_compiled, compiled)[index]
                f.source = f.db.get_task(f.source.id)
                ns['s5release'](f)
                ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary'](), terminal='success')
                assert ns['s4baccept'](f), 'mixed member must advance'
                run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                ns['s4closed'](f, run['active_visit_id'])
                from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                        visit_id=run['active_visit_id'], expected_cas=run['cas'], compiled=f.compiled,
                        authority=f.org.workflow_authority, capture=capture)
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['state'] == 'held'
                _control(ns, f, 'retry')
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['state'] == 'running'
                cancel(f.ids.run_id)
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                print('PASS PR2 mixed member advance/hold/retry/cancel', index, flush=True)
            saved.backup(f.conn)
            f.ids, f.compiled = ids[0], original_compiled
            f.source = f.db.get_task(f.source.id)
            original_actor = f.actor
            damages = (('workflow_seq_definitions', 'definition_digest', 'id', 'mixed-definition'),
                ('workflow_seq_settings', 'snapshot_digest', 'id', 'mixed-settings'),
                ('workflow_seq_settings_operations', 'receipt_digest', 'settings_id', 'mixed-settings'))
            for table, column, key_column, key in damages:
                saved.backup(f.conn)
                _damage(f.conn, table, f'UPDATE {table} SET {column}=? WHERE {key_column}=?', ('0' * 64, key))
                _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), 'workflow_seq_digest_invalid')
                before = tuple(f.conn.iterdump())
                _refused(lambda: cancel(ids[0].run_id), 'workflow_seq_digest_invalid')
                assert tuple(f.conn.iterdump()) == before, 'same batch pin refusal leaked effects'
                print('PASS PR2 sibling pin refused with complete cause', table, flush=True)
            saved.backup(f.conn)
            for index, selected in enumerate(ids):
                f.compiled = (original_compiled, compiled)[index]
                cancel(selected.run_id)
            f.compiled, f.actor = original_compiled, original_actor
            _batch(ns, f, 'mixed-other-batch')
            same_source = f.ids.run_id
            from scripts.workflow_run_baseline import _source
            _source(f, 'mixed-independent')
            _batch(ns, f, 'mixed-independent')
            with sqlite3.connect(':memory:') as other:
                f.conn.backup(other)
                for table, column, key_column, key in damages:
                    other.backup(f.conn)
                    _damage(f.conn, table, f'UPDATE {table} SET {column}=? WHERE {key_column}=?', ('0' * 64, key))
                    _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), 'workflow_seq_digest_invalid')
                    # Classic validates all batches of the selected source.
                    # Both layouts must still isolate the independent source.
                    if ns['pr2_classic']:
                        damaged = tuple(f.conn.iterdump())
                        _refused(lambda: cancel(same_source), 'workflow_seq_digest_invalid')
                        assert tuple(f.conn.iterdump()) == damaged
                    else:
                        cancel(same_source)
                        assert ns['s4row'](f, 'workflow_seq_runs', same_source)['terminal_outcome'] == 'cancelled'
                    cancel(f.ids.run_id)
                    assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                    _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), 'workflow_seq_digest_invalid')
                    other.backup(f.conn)
                    cancel(same_source)
                    assert ns['s4row'](f, 'workflow_seq_runs', same_source)['terminal_outcome'] == 'cancelled'
                    print('PASS PR2 other batch pin', table, 'classic', ns['pr2_classic'],
                          'same-source scope, disconnected isolation and healthy retry', flush=True)


def _member_definition(f: Any, run_id: str) -> Any:
    from runtime.workflows.sequential_definition import compile_generic_definition
    definition = f.conn.execute('SELECT d.definition_bytes,d.source_digest FROM workflow_seq_runs r '
        'JOIN workflow_seq_definitions d ON d.id=r.definition_id WHERE r.id=?', (run_id,)).fetchone()
    return compile_generic_definition(definition[0], source_digest=definition[1])


def _cancel_population(ns: dict[str, Any], seed: Any, admitted: list, mode: str, state: str) -> None:
    """Restore both the durable population and fresh process owners for each Stop."""
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    from scripts.workflow_run_baseline import _measure

    width = len(admitted)
    original = ns['s5snap'](seed)
    assert {row[0] for row in seed.conn.execute('SELECT run_id FROM workflow_seq_source_memberships')} == {
        ids.run_id for ids in admitted}
    for index, ids in enumerate(admitted):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            seed.conn.backup(f.conn)
            assert ns['s5snap'](f) == original and f.queue._queue.empty()
            assert not f.dispatcher._queue_live and not f.db._task_pause_store._live
            f.ids = ids
            previous = ns['s4row'](f, 'workflow_seq_runs', ids.run_id)
            assert previous['state'] == state
            f.source = f.db.get_task(previous['source_task_id'])
            f.compiled = _member_definition(f, ids.run_id)
            others = {row['id']: dict(row) for row in f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id!=?', (ids.run_id,))}
            prior_inbox = f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE run_id=?', (ids.run_id,)).fetchone()[0]
            bridge = f.db._workflow_continuation
            bridge.rediscover(queue=f.queue)
            queued = tuple(f.queue._queue._queue)
            if state == 'running':
                expected = {item.visit_task_id for item in admitted} if mode.endswith('-released') else set()
                assert {item[1] for item in queued} == expected, (mode, width, index)
            events = []
            def cancel() -> None:
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    events.append(native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=ids.run_id,
                        compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic() + 5))
            measured = _measure(mode, width, 'cancel-' + str(index), cancel)
            assert measured['status'] == 'returned', measured
            run = ns['s4row'](f, 'workflow_seq_runs', ids.run_id)
            assert (run['state'], run['terminal_outcome']) == ('finished', 'cancelled'), run
            assert run['cas'] == previous['cas'] + 1 and run['last_event_id'] == events[0]
            assert run['active_visit_id'] is run['held_event_id'] is run['held_node_id'] is None
            assert ns['s4row'](f, 'workflow_seq_events', events[0])['kind'] == 'cancellation_finished'
            assert ns['s4row'](f, 'tasks', ids.carrier_task_id)['status'] == 'cancelled'
            assert {row['id']: dict(row) for row in f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id!=?', (ids.run_id,))} == others
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE run_id=?', (ids.run_id,)).fetchone()[0] == prior_inbox + 1
            notice, = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox WHERE event_id=? AND initiator_task_id=?',
                (events[0], f.source.id)).fetchall()
            if f.conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_pending'").fetchone():
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?',
                    (f.source.id, notice[0])).fetchone()[0] == 1
            if state == 'running':
                visit = ns['s4row'](f, 'workflow_seq_visits', ids.visit_id)
                assert (visit['state'], visit['selected']) == ('cancelled', 0)
                assert ns['s4row'](f, 'tasks', ids.visit_task_id)['status'] == 'pending'
            assert tuple(f.queue._queue._queue) == queued
            assert not f.dispatcher.queue_admission_allowed(ids.visit_task_id)
            after = ns['s5snap'](f)
            for table, rows in original.items():
                if table in ('workflow_seq_events', 'workflow_seq_inbox'):
                    assert after[table][:-1] == rows, table
                elif table in ('tasks', 'workflow_seq_runs', 'workflow_seq_visits'):
                    key = dict(tasks=ids.carrier_task_id, workflow_seq_runs=ids.run_id,
                               workflow_seq_visits=ids.visit_id if state == 'running' else None)[table]
                    assert [r for r in rows if r[0] != key] == [r for r in after[table] if r[0] != key], table
                else:
                    assert after[table] == rows, table
            with ns['s5reopen'](f) as reader:
                assert reader.execute('PRAGMA foreign_key_check').fetchone() is None
                assert reader.execute('SELECT last_event_id FROM workflow_seq_runs WHERE id=?', (ids.run_id,)).fetchone()[0] == events[0]
            durable = tuple(f.conn.iterdump())
            cancel()
            assert events == [run['last_event_id'], None] and tuple(f.conn.iterdump()) == durable
            bridge.rediscover(queue=f.queue)
            assert [item[1] for item in f.queue._queue._queue].count(f.source.id) == 1
            sid = 'bounds-wake'
            ns['s5newsession'](f, sid)
            page = ns['s5page'](f, sid, write=True)
            assert [item['notification_id'] for item in page['notifications']].count(notice[0]) == 1
            ns['s5consume'](f, sid, dict(action='workflow_wait', consume_notifications=[notice[0]]), lambda: dict(wait=True))
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications WHERE notification_id=?',
                (notice[0],)).fetchone()[0] == 1
        if mode.endswith('-released') and index == width // 2:
            # The direct fence leaves the pending task to its native cascade.
            from scripts.workflow_journal_cases import _route
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                seed.conn.backup(f.conn)
                f.ids = ids
                assert _route(f) is not None
                assert ns['s4row'](f, 'tasks', ids.visit_task_id)['status'] == 'cancelled'
                assert not f.dispatcher.queue_admission_allowed(ids.visit_task_id)
                assert {row['id']: dict(row) for row in f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id!=?', (ids.run_id,))} == others
    print('PR2_ADMISSION_BOUND', mode, width, 'admitted; every member cancelled independently', flush=True)


def _admission_bounds(ns: dict[str, Any], mode: str, *, widths: tuple[int, ...] = tuple(range(1, 9))) -> None:
    """D11: enumerate admitted widths; cancel each member from the same state."""
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.workflows.sequential_initiator import consume_decision_uncommitted, snapshot_delivery
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    from scripts.workflow_run_baseline import _measure, _source

    distinct = 'distinct' in mode
    independent = mode.endswith('-independent')
    successive = mode.endswith('successive') or independent
    admitted_widths = []
    for width in widths:
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            commands, _ = _pin_commands(ns, f, width, distinct=distinct)
            f.conn.commit()
            admitted = []
            groups = [[command] for command in commands] if successive else [commands]
            for ordinal, group in enumerate(groups):
                if independent:
                    _source(f, 'bounds-owner-%02d' % ordinal)
                sid = 'bounds-source-%02d' % ordinal
                ns['s5newsession'](f, sid)
                f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                f.source = f.db.get_task(f.source.id)
                first = independent or ordinal == 0
                value = dict(action='workflow_start', workflows=group)
                if not first:
                    # Earlier Held notices remain actionable across successive Starts.
                    page = snapshot_delivery(f.conn, f.source.id, f.source.assigned_agent, sid)
                    assert len(page['notifications']) == ordinal
                    value['consume_notifications'] = []
                decision = ns['s4bytes'](value)
                result_id = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,confidence_score,created_at) '
                    'VALUES (?,?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
                        decision.decode(), 80, '2026-12-03T00:00:00+00:00')).lastrowid
                f.conn.commit()
                actor = RetryClaim.from_task(f.source, result_row_id=result_id)
                created = []
                captures = ()
                def write(raw: bytes, *, fresh: bool = False) -> tuple:
                    with f.org.workflow_authority.admission_writer(captures[0].authority) as conn:
                        members = admit_batch_uncommitted(conn, f.db, org_slug='scratch', source=actor,
                            decision=raw, captures=captures, authority=f.org.workflow_authority,
                            remaining=tuple(f.remaining for _ in group))
                        if fresh:
                            # Ordinary wake authenticates even an empty Start receipt.
                            if first:
                                page = snapshot_delivery(conn, f.source.id, f.source.assigned_agent, sid, later_writer=False)
                                assert not page['notifications']
                            consume_decision_uncommitted(conn, initiator_task_id=f.source.id,
                                principal=f.source.assigned_agent, session_id=sid, result_id=result_id,
                                decision=raw, apply=lambda: dict(action='workflow_start', run_ids=[m.run_id for m in members]))
                            assert not conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications').fetchone()
                        return members
                def start() -> None:
                    nonlocal captures
                    captures = prepare_generic_batch(f.org, decision=decision, source=actor)
                    created.extend(write(decision, fresh=True))
                measured = _measure(mode, width, 'start-%d' % ordinal, start)
                assert measured['status'] == 'returned', (mode, width, measured)
                assert len(created) == len(group)
                admitted.extend(created)
                if len(group) in (2, 4, 8):
                    before = tuple(f.conn.iterdump())
                    assert write(decision) == tuple(created), 'replay changed ordered admission IDs'
                    reordered = ns['s4bytes'](dict(action='workflow_start', workflows=group[::-1]))
                    _refused(lambda: write(reordered), 'workflow_seq_batch_result_conflict')
                    assert tuple(f.conn.iterdump()) == before and f.queue._queue.empty()
                    with closing(sqlite3.connect(':memory:')) as saved:
                        f.conn.backup(saved)
                        _damage(f.conn, 'workflow_seq_source_memberships',
                            'DELETE FROM workflow_seq_source_memberships WHERE run_id=?', (created[1].run_id,))
                        damaged = tuple(f.conn.iterdump())
                        _refused(lambda: write(decision), 'workflow_seq_start_operation_conflict')
                        assert tuple(f.conn.iterdump()) == damaged and f.queue._queue.empty()
                        saved.backup(f.conn)
                    assert tuple(f.conn.iterdump()) == before
                    print('PR2 exact, reordered and incomplete replay', mode, width, flush=True)
                if successive:
                    f.ids, f.batch_ids = created[0], tuple(created)
                    f.compiled = _member_definition(f, f.ids.run_id)
                    ns['s5release'](f)
                    if not independent:
                        ns['s5hold'](f)
            assert len(admitted) == width
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state IN ('running','held')").fetchone()[0] == width
            assert f.conn.execute('SELECT count(DISTINCT definition_id) FROM workflow_seq_runs').fetchone()[0] == (width if distinct else 1)
            assert f.conn.execute('PRAGMA foreign_key_check').fetchone() is None
            admitted_widths.append(width)
            if independent:
                _cancel_population(ns, f, admitted, mode + '-released', 'running')
                continue
            _cancel_population(ns, f, admitted, mode, 'held' if successive else 'running')
            if not successive and width in (4, 8):
                f.batch_ids = tuple(admitted)
                ns['s5release'](f)
                _cancel_population(ns, f, admitted, mode + '-released', 'running')
                for index, ids in enumerate(admitted):
                    f.compiled = _member_definition(f, ids.run_id)
                    ns['s5hold'](f, index)
                _cancel_population(ns, f, admitted, mode + '-held', 'held')
    assert admitted_widths == list(widths), (mode, admitted_widths)
    if successive and not independent:
        _admission_bounds(ns, mode + '-independent', widths=tuple(w for w in widths if w in (4, 8)))
    print('PASS D11 D33 cap removal', mode, admitted_widths, 'every admitted member cancels independently', flush=True)


def _source_pages(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _finish, _source
    from runtime.workflows.sequential_initiator import consume_decision_uncommitted, snapshot_delivery
    from unittest import TestCase
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        for count in range(32):
            _batch(ns, f, 'page-history-%04d' % count)
            _finish(ns, f)
        live = _batch(ns, f, 'page-live-extra')
        sid = 'source-page-32'
        ns['s5newsession'](f, sid)
        page = ns['s5page'](f, sid, write=True)
        keys = [row['notification_id'] for row in page['notifications']]
        assert keys == sorted(keys) and len(keys) == 32
        assert len({row['run_id'] for row in page['notifications']}) == 32
        assert page['cursor'] == keys[-1]
        from scripts.workflow_source_page_cases import header_boundary
        header_boundary(ns, f, page, live)
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            last = page['notifications'][-1]
            definition_id = ns['s4row'](f, 'workflow_seq_runs', last['run_id'])['definition_id']
            for table, column, key_column, key in (
                    ('workflow_seq_events', 'event_digest', 'id', last['event_id']),
                    ('workflow_seq_inbox', 'notification_digest', 'notification_id', last['notification_id']),
                    ('workflow_seq_definitions', 'definition_digest', 'id', definition_id)):
                saved.backup(f.conn)
                _damage(f.conn, table, f'UPDATE {table} SET {column}=? WHERE {key_column}=?', ('0' * 64, key))
                before = tuple(f.conn.iterdump())
                _refused(lambda: ns['s5page'](f, sid), 'workflow_seq_digest_invalid')
                assert tuple(f.conn.iterdump()) == before
            saved.backup(f.conn)
        decision = dict(action='workflow_wait', consume_notifications=[keys[0], keys[-1]])
        result_id, receipt = ns['s5consume'](f, sid, decision, lambda: dict(wait=True))
        assert ns['s5page'](f, sid) == page, 'stored page must survive partial consumption'
        def replay() -> bytes:
            with f.org.workflow_authority.admission_writer(f.org.workflow_authority.capture_admission()) as conn:
                return consume_decision_uncommitted(conn, initiator_task_id=f.source.id,
                    principal=f.source.assigned_agent, session_id=sid, result_id=result_id,
                    decision=ns['s4bytes'](decision), apply=lambda: (_ for _ in ()).throw(AssertionError('receipt reapplied')))
        assert replay() == receipt
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            _damage(f.conn, 'workflow_seq_consumed_notifications',
                'DELETE FROM workflow_seq_consumed_notifications WHERE initiator_task_id=? AND notification_id=?',
                (f.source.id, keys[-1]))
            before = tuple(f.conn.iterdump())
            _refused(replay, 'workflow_seq_initiator_consumption_conflict')
            assert tuple(f.conn.iterdump()) == before
            saved.backup(f.conn)
        ns['s5newsession'](f, 'source-page-next')
        later = ns['s5page'](f, 'source-page-next', write=True)
        assert [row['notification_id'] for row in later['notifications']] == keys[1:-1]
        ns['s5consume'](f, 'source-page-next', dict(action='workflow_wait'), lambda: dict(wait=True))
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 32
        print('PASS PR2 full32-run page, partial/default consumption, replay and complete-set damage', flush=True)

        bad_source = f.source.id
        bad_principal = f.source.assigned_agent
        # A synthetic stale pending key has a genuine consumed inbox parent.
        _damage(f.conn, 'workflow_seq_pending', 'INSERT INTO workflow_seq_pending VALUES (?,?)', (bad_source, keys[0]))
        ns['s5newsession'](f, 'source-bad-pending')
        before = tuple(f.conn.iterdump())
        def refused_page() -> None:
            f.conn.execute('BEGIN')
            try:
                snapshot_delivery(f.conn, bad_source, bad_principal, 'source-bad-pending')
            finally:
                f.conn.rollback()
        with TestCase().assertLogs('happyranch.workflows.sequential_settlement', level='WARNING') as events:
            _refused(refused_page, 'workflow_seq_initiator_pending_conflict')
        assert any('workflow_pending_integrity' in line and bad_source in line for line in events.output)
        assert tuple(f.conn.iterdump()) == before
        _source(f, 'source-unaffected')
        _batch(ns, f, 'page-other-source')
        _finish(ns, f)
        ns['s5newsession'](f, 'source-good-pending')
        good = ns['s5page'](f, 'source-good-pending', write=True)
        assert len(good['notifications']) == 1 and good['notifications'][0]['initiator_task_id'] == f.source.id
        print('PASS PR2 pending integrity event and refusal isolated to its source', flush=True)


def _source_forty(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch, _finish, _measure, _operations
    results = []
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        # INTEGER width is owned callback data, not unrelated history cost.
        f.conn.execute('INSERT INTO task_results(id,task_id,agent,session_id,status,created_at) '
            'VALUES (1000000,?,?,?,?,?)', (f.source.id, f.source.assigned_agent,
                'flat-source-anchor', 'completed', '2026-12-03T00:00:00+00:00'))
        f.conn.commit()
        for count in range(1, 41):
            try:
                _batch(ns, f, 'source-history-%04d' % count)
                _finish(ns, f)
            except ValueError as exc:
                print('SOURCE40_SEED_REFUSED', count, str(exc), flush=True)
                raise
            sid = 'source-consume-%04d' % count
            ns['s5newsession'](f, sid)
            page = ns['s5page'](f, sid, write=True)
            assert len(page['notifications']) == 1
            ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
            assert not f.conn.execute('SELECT 1 FROM workflow_seq_inbox i WHERE NOT EXISTS '
                '(SELECT 1 FROM workflow_seq_consumed_notifications c WHERE '
                'c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id)').fetchone()
            if f.conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_pending'").fetchone():
                assert not f.conn.execute('SELECT 1 FROM workflow_seq_pending').fetchone()
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state='finished'").fetchone()[0] == count
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == count
            if count not in (1, 40):
                continue
            with sqlite3.connect(':memory:') as history:
                f.conn.backup(history)
                _batch(ns, f, 'target')
                with sqlite3.connect(':memory:') as saved:
                    f.conn.backup(saved)
                    original = f.ids, f.source, f.actor, f.batch_ids, f.decision
                    for operation, prepare, call in _operations(ns, f):
                        if operation not in ('start', 'advance', 'single_run_cancel', 'source_settlement',
                                'notification_delivery', 'notification_consumption_default_page'):
                            continue
                        saved.backup(f.conn)
                        f.ids, f.source, f.actor, f.batch_ids, f.decision = original
                        f.queue = ns['TaskQueue']()
                        f.org.orchestrator._queue = f.queue
                        prepare()
                        measured = _measure('finished_consumed_source_runs', count, operation, call)
                        assert measured['status'] == 'returned', measured
                        results.append(measured)
                history.backup(f.conn)
            print('PASS PR2 finished and consumed source checkpoint', count, flush=True)
    for operation in {row['operation'] for row in results}:
        pair = [row for row in results if row['operation'] == operation]
        assert len(pair) == 2
        for counter in ('consumed', 'traversed', 'accepted_rows'):
            values = [row['totals'][counter] for row in pair]
            assert min(values) == max(values), (operation, counter, values)
        sql = [row['totals']['sql_steps'] for row in pair]
        assert max(sql) - min(sql) <= 10000, (operation, 'sql_steps', sql)
    print('PASS PR2 forty real finished/consumed runs; all six operations flat', flush=True)


def run_write_cases(ns: dict[str, Any], selected: str) -> None:
    if selected.startswith('acceptance-'):
        from scripts.workflow_acceptance_evidence_cases import run_acceptance_cases
        run_acceptance_cases(ns, selected)
    elif selected.startswith('allowance-visits-'):
        from scripts.workflow_history_evidence_cases import run_visit_case
        run_visit_case(ns, selected)
    elif selected in ('allowance-history3', 'allowance-history'):
        from scripts.workflow_history_evidence_cases import run_history_cases
        run_history_cases(ns, selected)
    elif selected.startswith('allowance-'):
        from scripts.workflow_history_allowance_cases import run_allowance_cases
        run_allowance_cases(ns, selected)
    elif selected.startswith('admission-'):
        _admission_bounds(ns, selected)
    elif selected == 'control-damage':
        _control_damage(ns)
    elif selected == 'unit-costs':
        from scripts.workflow_source_question_cases import _unit_costs
        _unit_costs(ns)
    elif selected == 'source-payload-cancel':
        from scripts.workflow_source_question_cases import _payload_cancel
        _payload_cancel(ns)
    elif selected == 'source-unfinished':
        from scripts.workflow_source_question_cases import _unfinished_questions
        _unfinished_questions(ns)
    elif selected in ('source-questions', 'source-damage'):
        from scripts.workflow_source_question_cases import _source_questions, _source_damage
        (_source_questions if selected == 'source-questions' else _source_damage)(ns)
    elif selected == 'chain-ids':
        from scripts.workflow_source_question_cases import _chain_ids
        _chain_ids(ns)
    elif selected.startswith('journal-'):
        from scripts.workflow_journal_cases import run_journal_cases
        run_journal_cases(ns, selected)
    elif selected == 'source-pages':
        _source_pages(ns)
    elif selected == 'source-forty':
        _source_forty(ns)
    elif selected == 'damage':
        _damage_cases(ns)
    elif selected == 'flat':
        _flat_cases(ns)
    elif selected == 'damage-core':
        _damage_core(ns)
    elif selected == 'choice':
        _choice_cases(ns)
    elif selected == 'batch-width':
        for width in (1, 8):
            _mixed_pins(ns, width=width, measure=True)
    elif selected in ('mixed-pins', 'mixed-lifecycle'):
        _mixed_pins(ns, lifecycle=selected == 'mixed-lifecycle')
    else:
        raise AssertionError(selected)


def no_count_200(ns: dict[str, Any]) -> None:
    """D33: genuine unfinished population; candidate and one atomic subtree."""
    import asyncio
    import json
    from scripts.workflow_run_baseline import _batch, _measure
    from runtime.orchestrator.run_step import _RootWorktreeTransitions
    from runtime.workflows import sequential_cancel_selection as selection
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.sequential_mixed_cancel import cancel_mixed
    from runtime.workflows.sequential_refusals import diagnostic

    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        # Retain the existing per-member allowance; change only its batch shape.
        remaining = f.remaining
        admitted = []
        for ordinal in range(25):
            f.remaining = tuple(remaining for _ in range(8))
            try:
                _batch(ns, f, 'no-count-200-%03d' % ordinal, count=8)
            except ValueError as exc:
                raise AssertionError('200-run real admission refused after %d runs: %s' % (len(admitted), exc)) from exc
            admitted.extend(f.batch_ids)
            ns['s5release'](f)
        f.remaining = remaining
        assert len(admitted) == 200 and len({ids.run_id for ids in admitted}) == 200
        assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state IN ('running','held')").fetchone()[0] == 200
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_source_memberships WHERE source_task_id=?', (f.source.id,)).fetchone()[0] == 200
        print('NO_COUNT_200_SEEDED 200 real unfinished runs / 25 original batches; source closure observations synthetic', flush=True)
        original = f.ids, f.source, f.actor, f.batch_ids, f.decision
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            candidate = _measure('no-count-200', 200, 'candidate_start',
                lambda: _batch(ns, f, 'no-count-candidate'))
            assert candidate['status'] == 'returned', candidate
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state IN ('running','held')").fetchone()[0] == 201
            saved.backup(f.conn)
            f.ids, f.source, f.actor, f.batch_ids, f.decision = original
            f.queue = ns['TaskQueue']()
            f.org.orchestrator._queue = f.queue
            candidate = _measure('no-count-200', 200, 'candidate_publication',
                lambda: f.dispatcher.notify_queued(f.ids.visit_task_id, f.queue))
            assert candidate['status'] == 'returned', candidate
            assert ns['s6queue'](f) == [f.ids.visit_task_id], 'real candidate admission did not enqueue exactly its visit'
            saved.backup(f.conn)
            f.queue = ns['TaskQueue']()
            f.org.orchestrator._queue = f.queue
            before = f.conn.serialize()
            subtree = f.conn.execute('WITH RECURSIVE selected(id) AS (SELECT ? UNION ALL '
                'SELECT t.id FROM tasks t JOIN selected s ON t.parent_task_id=s.id) '
                'SELECT count(*) FROM selected', (f.source.id,)).fetchone()[0]
            assert subtree == 401, subtree
            selected, errors = [], []
            select = selection.select_cancel
            def observed_selection(*args, **kwargs):
                value = select(*args, **kwargs)
                assert value is not None
                selected.append(dict(tasks=len(value.tasks), runs=len(value.runs)))
                return value
            def cascade():
                try:
                    result = asyncio.run(cancel_mixed(f.org, f.source.id, cascade=True,
                        actor='founder', rationale='Private 200-run source cascade', transitions=_RootWorktreeTransitions()))
                    assert set(result['tasks']) == {f.source.id} | {key for ids in admitted for key in (ids.carrier_task_id, ids.visit_task_id)}
                    result['owners'].seal(failed=False)
                except (ValueError, RuntimeError, sqlite3.Error) as exc:
                    errors.append(exc)
                    raise
            # A committed lease insert/delete can leave identical bytes with secure_delete.
            # Only a separate connection observes the writer's commits via data_version.
            with closing(sqlite3.connect(f.db.path)) as observer, patch.object(selection, 'select_cancel', observed_selection):
                version = observer.execute('PRAGMA data_version').fetchone()[0]
                measured = _measure('no-count-200', 200, 'source_root_cascade', cascade)
                after_version = observer.execute('PRAGMA data_version').fetchone()[0]
            print('NO_COUNT_200_SUBTREE', json.dumps(dict(native_tasks=subtree, admitted_runs=200,
                completed_selection=selected, seconds=measured['seconds'], totals=measured['totals']), sort_keys=True), flush=True)
            if measured['status'] == 'refused':
                assert f.conn.serialize() == before, 'whole-call refusal changed database bytes'
                assert after_version == version, 'whole-call refusal committed a database write'
                pending, seen, bounds = list(errors), set(), []
                while pending:
                    error = pending.pop()
                    if id(error) in seen:
                        continue
                    seen.add(id(error))
                    if isinstance(error, ReadExhaustion):
                        bounds.append(dict(dimension=error.dimension, requested=error.requested,
                            remaining=error.remaining, journal_charge=error.journal_charge, journal_bytes=error.journal_bytes))
                    if error.__cause__ is not None:
                        pending.append(error.__cause__)
                assert bounds, 'whole-call refusal lacks attributable finite-bound evidence'
                if measured['cause'] not in ('call_budget_exhausted', 'call_deadline_exceeded', 'root_journal_exhausted'):
                    # The original schema owner preserves a plain ValueError;
                    # its causal ReadExhaustion still identifies the exact cap.
                    assert measured['code'] == 'workflow_owner_budget_exhausted', measured
                    assert any(row['dimension'] == 'rows' and row['requested'] == 1
                        and row['remaining'] == 0 for row in bounds), bounds
                detail = diagnostic(errors[-1])
                print('NO_COUNT_200_BOUND', json.dumps(dict(code=measured['code'], cause=measured['cause'],
                    journal_bytes=detail.journal_bytes if detail else None, bounds=bounds, database_unchanged=True), sort_keys=True), flush=True)
                print('PASS D33 no-count200 candidate admissions; cascade refused atomically at the reported genuine bound (not a count cap)', flush=True)
                return
            assert measured['status'] == 'returned', measured
            assert selected == [dict(tasks=401, runs=200)], selected
            assert f.db.get_task(f.source.id).status == 'cancelled'
            for ids in admitted:
                run = ns['s4row'](f, 'workflow_seq_runs', ids.run_id)
                assert run['state'] == 'finished' or run['progress'] == 'cancelling'
                assert not f.dispatcher.queue_admission_allowed(ids.visit_task_id)
            print('PASS D33 no-count200 candidate admissions and atomic source-root cascade; every fence excludes publication', flush=True)
