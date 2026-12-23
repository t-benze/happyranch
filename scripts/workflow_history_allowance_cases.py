"""Rule2 history allowance in the existing private-org schema venue."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator
from unittest.mock import patch

from runtime.workflows.sequential_history import _ReadBudget


@contextmanager
def _meter(mebibytes: int) -> Iterator[None]:
    # Only the fresh per-run allowance meter is smaller. Today's caller meters
    # and org-wide H stay unchanged, including batch admission of three.
    # 21 MiB puts these small histories below growth's hold + cancel room after
    # the hold event's two actual decode passes replaced the initial estimate.
    class SmallerMeter(_ReadBudget):
        @property
        def remaining_bytes(self) -> int:
            return mebibytes * 1048576 - self.consumed
    with patch('runtime.workflows.sequential_history_allowance._ReadBudget', SmallerMeter):
        yield


def _accept(ns: dict[str, Any], f: Any, *, check_rollback_cache: bool = False) -> str | None:
    capture = f.org.workflow_authority.capture_admission()
    with f.org.workflow_authority.admission_writer(capture) as conn:
        if not check_rollback_cache:
            return f.dispatcher._accept_generic_uncommitted(conn,
                run_id=f.ids.run_id, visit_id=f.ids.visit_id, capture=capture)
        from runtime.workflows.sequential_history import _sql_budget
        from runtime.infrastructure.task_pause_journal import enable_journal_sharing, read_journal
        meter = _ReadBudget()
        with _sql_budget(conn, meter):
            enable_journal_sharing(conn)
            original = read_journal(conn, 's5-parent', meter)
            assert original is not None
            opening = meter.consumed
            result = f.dispatcher._accept_generic_uncommitted(conn,
                run_id=f.ids.run_id, visit_id=f.ids.visit_id, capture=capture)
            assert read_journal(conn, 's5-parent', meter) == original
            assert meter.consumed - opening >= 24 * len(original[0].encode()), 'abandoned journal copy survived rollback'
            return result


def _cancel(ns: dict[str, Any], f: Any) -> None:
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    capture = f.org.workflow_authority.capture_admission()
    with f.org.workflow_authority.admission_writer(capture) as conn:
        native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
            origin='founder_cancel', deadline=time.monotonic() + 5)
    assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'


def _prepare_result(ns: dict[str, Any], f: Any, *, count: int = 1) -> None:
    from scripts.workflow_run_baseline import _batch
    _batch(ns, f, 'allowance-target', count=count)
    ns['s5release'](f)
    ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary'](), terminal='success')
    f.conn.execute('UPDATE task_results SET confidence_score=80 WHERE confidence_score IS NULL')
    f.conn.commit()


def _start(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch
    from scripts.workflow_run_write_cases import _refused
    from runtime.workflows.sequential_start import admit_batch_uncommitted, prepare_generic_batch
    from runtime.infrastructure.db.tasks import RetryClaim
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        # Fitting first, unchanged three-member admission remains allowed.
        f.remaining = tuple(f.remaining for _ in range(3))
        _batch(ns, f, 'allowance-fitting', count=3)
        assert len(f.batch_ids) == 3
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        # Build the real native decision outside the growing writer, then show
        # the whole two-member transaction rolls back on the smaller meter.
        f.decision = ns['s4bytes'](dict(action='workflow_start', workflows=[
            dict(f.command, operation_key='allowance-refuse-0'), dict(f.command, operation_key='allowance-refuse-1')]))
        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,confidence_score,created_at) VALUES (?,?,?,?,?,?,?)',
            (f.source.id, f.source.assigned_agent, f.source.current_session_id, 'completed', f.decision.decode(), 80,
             '2026-12-04T00:00:00+00:00')).lastrowid
        f.conn.commit()
        actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
        captures = prepare_generic_batch(f.org, decision=f.decision, source=actor)
        before = tuple(f.conn.iterdump())
        def start() -> None:
            with f.org.workflow_authority.admission_writer(captures[0].authority) as conn:
                admit_batch_uncommitted(conn, f.db, org_slug='scratch', source=actor, decision=f.decision,
                    captures=captures, authority=f.org.workflow_authority, remaining=(f.remaining, f.remaining))
        with _meter(21):
            _refused(start, 'history_allowance_exhausted')
        assert tuple(f.conn.iterdump()) == before
    print('PASS allowance Start: per-run fitting three, exhausted batch atomic')


def _acceptance(ns: dict[str, Any]) -> None:
    from runtime.workflows.sequential_history import read_sequential_history
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _prepare_result(ns, f)
        assert _accept(ns, f), 'fitting acceptance advances'
        assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['progress'] == 'queued'
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _prepare_result(ns, f)
        with f.db._task_pause_store.writer(f.source.id) as (root, row):
            if row is None:
                f.db._task_pause_store.ensure_uncommitted(root['id'])
        native = [tuple(row) for row in f.conn.execute('SELECT * FROM task_results ORDER BY id')]
        proofs = [tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')]
        tasks = [row[0] for row in f.conn.execute('SELECT id FROM tasks ORDER BY id')]
        owners = dict(getattr(f.db, '_task_pause_store', None)._live) if getattr(f.db, '_task_pause_store', None) else {}
        queue = tuple(f.queue._queue._queue)
        outbox = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_outbox ORDER BY id'))
        with _meter(21):
            assert _accept(ns, f, check_rollback_cache=True) is None
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            assert run['state'] == 'held' and run['event_count'] == 2 and run['visit_count'] == 1
            event = ns['s4row'](f, 'workflow_seq_events', run['held_event_id'])
            assert json.loads(event['event_bytes'])['cause'] == 'history_allowance_exhausted'
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE run_id=?', (f.ids.run_id,)).fetchone()[0] == 1
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_outputs').fetchone()[0] == 0
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_events WHERE kind='transition'").fetchone()[0] == 0
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_node_counters').fetchone()[0] == 0
            assert [row[0] for row in f.conn.execute('SELECT id FROM tasks ORDER BY id')] == tasks
            assert [tuple(row) for row in f.conn.execute('SELECT * FROM task_results ORDER BY id')] == native
            assert [tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')] == proofs
            assert (dict(getattr(f.db, '_task_pause_store', None)._live) if getattr(f.db, '_task_pause_store', None) else {}) == owners
            assert not f.dispatcher._queue_live
            assert tuple(f.queue._queue._queue) == queue
            assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_outbox ORDER BY id')) == outbox
            assert f.ids.run_id in read_sequential_history(f.conn, expected_org_slug='scratch').run_ids
            # Original result remains unaccepted. The source receives the wake
            # on the smaller meter and retains it until the run is controlled.
            ns['s5newsession'](f, 'allowance-source-wake')
            page = ns['s5page'](f, 'allowance-source-wake', write=True)
            assert len(page['notifications']) == 1 and page['notifications'][0]['cause'] == 'history_allowance_exhausted'
            ns['s5consume'](f, 'allowance-source-wake', dict(action='workflow_wait', consume_notifications=[]), lambda: dict(wait=True))
            _cancel(ns, f)
    print('PASS allowance acceptance: only arithmetic holds; abandoned rows/callback/counters/tasks/owners absent; cancel fits')


def _interrupted_write(ns: dict[str, Any]) -> None:
    from runtime.workflows._read_exhaustion import ReadExhaustion
    # Trace the real candidate INSERT; the existing SQL guard then interrupts
    # the write itself. No injected exception, replacement candidate or SQL.
    for dimension in ('sql', 'deadline'):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            _prepare_result(ns, f)
            before = tuple(f.conn.iterdump())
            candidate = f.dispatcher._accept_generic_candidate
            caught = []
            meter = _ReadBudget()
            armed = []
            def trace(sql: str) -> None:
                if sql.startswith('INSERT INTO workflow_seq_events'):
                    armed.append(sql.split('VALUES', 1)[0])
                    if dimension == 'sql':
                        meter.sql_limit = 0
                    else:
                        meter.deadline = time.monotonic() - 1
                    f.conn.set_progress_handler(meter.progress, 1)
            def observe(*args: Any, **kwargs: Any) -> Any:
                try:
                    return candidate(*args, **kwargs)
                except sqlite3.OperationalError as error:
                    caught.append(error)
                    assert error.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT
                    assert not f.conn.in_transaction, 'SQLite did not roll back interrupted write'
                    raise
            f.conn.set_trace_callback(trace)
            try:
                with patch.object(f.dispatcher, '_accept_generic_candidate', observe):
                    try:
                        _accept(ns, f)
                    except sqlite3.OperationalError as error:
                        assert caught and error is caught[0], ('original cause hidden', str(error))
                        assert str(error) == 'interrupted'
                        assert isinstance(meter._sql_exhaustion, ReadExhaustion)
                        assert meter._sql_exhaustion.dimension == dimension
                    else:
                        raise AssertionError('interrupted candidate was held or accepted')
            finally:
                f.conn.set_trace_callback(None)
                f.conn.set_progress_handler(None, 0)
            assert len(armed) == 1
            assert not f.conn.in_transaction
            assert tuple(f.conn.iterdump()) == before, 'interruption committed rows or hold'
            # Outer writer is released, and the same unaccepted result can be
            # accepted normally after the unrelated SQL/time cause is gone.
            assert _accept(ns, f)
            print('PASS actual candidate write interruption', dimension,
                'SQLITE_INTERRUPT; same exception; whole rollback; no hold; retry commits', flush=True)


def _controls(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_write_cases import _refused
    from runtime.infrastructure.db.tasks import RetryClaim
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _prepare_result(ns, f)
        with _meter(21):
            assert _accept(ns, f) is None
        for action in ('retry', 'rebrief', 'reassign'):
            command = ns['s4command'](f, action)
            sid = 'allowance-control-' + action
            ns['s5newsession'](f, sid)
            f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
            result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) VALUES (?,?,?,?,?,?)',
                (f.source.id, f.source.assigned_agent, sid, 'completed',
                 ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(), '2026-12-04T00:00:00+00:00')).lastrowid
            f.conn.commit()
            f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
            before = tuple(f.conn.iterdump())
            with _meter(21):
                _refused(lambda: ns['s4apply'](f, command), 'history_allowance_exhausted')
            assert tuple(f.conn.iterdump()) == before
        with _meter(25):
            _cancel(ns, f)
    print('PASS allowance Held retry/rebrief/reassign refuse with no append; cancel succeeds')



def _sample(f: Any) -> tuple[dict, Any]:
    from runtime.workflows.sequential_task_history import read_write_history
    from runtime.workflows.sequential_history_allowance import own_counters
    with f.db.coherent_read_view() as conn:
        selected = read_write_history(conn, expected_org_slug='scratch', deadline=time.monotonic() + 5,
            run_ids=frozenset((f.ids.run_id,)), run_write=True)
        assert selected.run_owned
        return selected.data, own_counters(selected.budget)


def _room_maxima(ns: dict[str, Any]) -> None:
    import base64
    from dataclasses import asdict
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_history_allowance import hold_room, cancel_room
    from runtime.infrastructure.db.tasks import RetryClaim
    original = ns['s3_definition']
    def document() -> dict:
        definition = original()
        for node in definition['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
        return definition
    measurements = []
    # Pinned native callback cap; maximum document plus bounded findings fills
    # the carrier to its exact legal 1414488-byte maximum. No product limit patch.
    body = dict(format='workflow-sequential-callback@2', outcome='unknown',
        content_base64=base64.b64encode(b'x' * 1048576).decode(), findings=['x'])
    body['findings'][0] += 'x' * (1414488 - len(ns['s4bytes'](body)))
    raw = ns['s4bytes'](body).decode()
    assert len(raw.encode()) == 1414488 and len(body['findings'][0]) <= 16384
    with patch.dict(ns, {'s3_definition': document}):
        for branch in ('hold_then_cancel', 'running_cancel'):
            with ns['s5fixture'](admitted=False, recoveries=3, maximum_identities=True) as f:
                _batch(ns, f, 'allowance-room')
                ns['s5release'](f)
                from scripts.workflow_run_write_cases import _control
                from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                for _ in range(2):
                    prior = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                    ns['s4closed'](f, prior['active_visit_id'])
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                            visit_id=prior['active_visit_id'], expected_cas=prior['cas'], compiled=f.compiled,
                            authority=f.org.workflow_authority, capture=capture)
                    _control(ns, f, 'retry')
                active = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['active_visit_id']
                data, before = _sample(f)
                hold, cancel = hold_room(data), cancel_room(data)
                ns['s4closed'](f, active, summary=raw, terminal='success')
                _, with_proofs = _sample(f)
                if branch == 'hold_then_cancel':
                    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                            visit_id=active, expected_cas=run['cas'], compiled=f.compiled,
                            authority=f.org.workflow_authority, capture=capture)
                    _, held = _sample(f)
                    delta = {key: max(0, getattr(held, key) - getattr(with_proofs, key)) for key in ('bytes', 'work', 'rows', 'sql')}
                    # Callback + original proofs arrive before hold. That future
                    # delta is in cancel room; the hold room covers its own rows.
                    assert all(delta[key] <= getattr(hold, key) for key in delta), delta
                    measurements.append(dict(operation='hold_after_original_callback_proofs', delta=delta,
                        room={key: getattr(hold,key) for key in delta}))
                    before = held
                # The 16KiB native decision is independently refused on main by
                # its legacy work meter (native-limit keeper). Use the largest
                # tested fitting native request here, keeping that refusal exact.
                command = ns['s4command'](f, 'cancel', operation_key='k' * 128, reason='r' * 512)
                sid = 'allowance-room-control'.ljust(128, 'x')
                ns['s5newsession'](f, sid)
                f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) VALUES (?,?,?,?,?,?)',
                    (f.source.id, f.source.assigned_agent, sid, 'completed',
                     ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(), '2026-12-04T00:00:00+00:00')).lastrowid
                f.conn.commit()
                f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                ns['s4apply'](f, command)
                run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                if run['progress'] == 'cancelling':
                    from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        finish_cancel_and_wake_uncommitted(conn, f.db, org_slug='scratch', run=run,
                            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture)
                _, after = _sample(f)
                delta = {key: max(0, getattr(after, key) - getattr(before, key)) for key in ('bytes', 'work', 'rows', 'sql')}
                print('ALLOWANCE_ROOM', json.dumps(dict(branch=branch, callback_bytes=len(raw),
                    control_reason_bytes=512, visits=3, source_id_chars=len(f.source.id),
                    principal_chars=len(f.source.assigned_agent), source_sid_chars=len(sid), delta=delta, cancel_room=asdict(cancel), hold_room=asdict(hold)), sort_keys=True), flush=True)
                # D22 stop gate: never raise the existing cancel room on failure.
                assert all(delta[key] <= getattr(cancel, key) for key in delta), ('D22 STOP cancel room too small', delta, cancel)
                assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                measurements.append(dict(operation=branch, delta=delta, room=asdict(cancel)))
    print('PASS measured legal maximum callback/control cancel deltas in all four unchanged ledgers', measurements)


def _native_cancel_limit(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'native-limit')
        ns['s5release'](f)
        ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary'](), terminal='success')
        command = ns['s4command'](f, 'cancel', reason='r' * 16384)
        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) VALUES (?,?,?,?,?,?)',
            (f.source.id, f.source.assigned_agent, f.db.get_task(f.source.id).current_session_id, 'completed',
             ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(), '2026-12-04T00:00:00+00:00')).lastrowid
        f.conn.commit()
        f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
        before = tuple(f.conn.iterdump())
        try:
            ns['s4apply'](f, command)
        except CodingAuthorityHistoryError as error:
            cause = error.__cause__
            assert isinstance(cause, ReadExhaustion) and cause.dimension == 'work', error
            assert cause.allowance.traversed == 32769
            print('NATIVE_CANCEL_LIMIT', json.dumps(dict(code=str(error), dimension=cause.dimension,
                consumed=cause.allowance.consumed, work=cause.allowance.traversed,
                rows=cause.allowance.accepted_rows, proof_count=f.conn.execute('SELECT count(*) FROM workflow_seq_evidence').fetchone()[0])), flush=True)
        else:
            raise AssertionError('expected unchanged native 32768-work refusal')
        assert tuple(f.conn.iterdump()) == before, 'native cancel refusal lost proof or changed rows'
    print('PASS original native metadata refusal is whole and retains earlier proofs')

def _native_allowance(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.workflows.sequential_history_allowance import HistoryAllowanceExhausted
    from runtime.workflows.sequential_refusals import diagnostic
    for action in ('retry', 'rebrief', 'reassign'):
        with ns['s5fixture'](admitted=False, recoveries=3) as f:
            _batch(ns, f, 'native-allowance')
            ns['s5release'](f)
            ns['s5hold'](f)
            with sqlite3.connect(':memory:') as saved:
                f.conn.backup(saved)
                refused = False
                accepted = sqlite3.connect(':memory:')
                # Keep the original 7000..10500 points and continue to the legal
                # text limit when the object-root saving moves the boundary.
                for length in (*range(7000, 16385, 250), 16384):
                    saved.backup(f.conn)
                    changes = {'supplement': 's' * length} if action == 'rebrief' else {'reason': 'r' * length}
                    command = ns['s4command'](f, action, **changes)
                    sid = 'native-allowance-' + action
                    ns['s5newsession'](f, sid)
                    f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                        'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
                            ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                            '2026-12-04T00:00:00+00:00')).lastrowid
                    f.conn.commit()
                    f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                    before = tuple(f.conn.iterdump())
                    try:
                        ns['s4apply'](f, command)
                        f.conn.backup(accepted)
                    except HistoryAllowanceExhausted as error:
                        assert diagnostic(error).cause.value == 'history_allowance_exhausted'
                        assert tuple(f.conn.iterdump()) == before
                        assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['state'] == 'held'
                        # Restore the largest admitted cumulative native prefix,
                        # then hold the recovered visit through genuine proofs.
                        accepted.backup(f.conn)
                        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                        ns['s4closed'](f, run['active_visit_id'])
                        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                        capture = f.org.workflow_authority.capture_admission()
                        with f.org.workflow_authority.admission_writer(capture) as conn:
                            hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                                visit_id=run['active_visit_id'], expected_cas=run['cas'], compiled=f.compiled,
                                authority=f.org.workflow_authority, capture=capture)
                        long = ns['s4command'](f, 'cancel', reason='r' * 8192)
                        ns['s5newsession'](f, 'native-long-cancel')
                        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                            'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, 'native-long-cancel', 'completed',
                                ns['s4bytes'](dict(action='workflow_control', workflow=long)).decode(),
                                '2026-12-04T00:00:00+00:00')).lastrowid
                        f.conn.commit()
                        f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                        exhausted = tuple(f.conn.iterdump())
                        try:
                            ns['s4apply'](f, long)
                        except ValueError as refusal:
                            assert diagnostic(refusal).cause.value == 'call_budget_exhausted'
                            from runtime.workflows._read_exhaustion import ReadExhaustion
                            assert isinstance(refusal.__cause__, ReadExhaustion)
                            assert refusal.__cause__.dimension == 'work' and refusal.__cause__.allowance.traversed == 32769
                            print('GENUINE_NATIVE_EXHAUSTION', action, 'work=32769 limit=32768 proofs unchanged', flush=True)
                        else:
                            raise AssertionError('long cancel did not exhaust native ledger')
                        assert tuple(f.conn.iterdump()) == exhausted, 'long cancel refusal changed DB/proofs'
                        # A new source session can still send the covered cancel.
                        short = ns['s4command'](f, 'cancel', operation_key='k' * 128, reason='r' * 512)
                        ns['s5newsession'](f, 'native-allowance-cancel')
                        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                            'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, 'native-allowance-cancel', 'completed',
                                ns['s4bytes'](dict(action='workflow_control', workflow=short)).decode(),
                                '2026-12-04T00:00:00+00:00')).lastrowid
                        f.conn.commit()
                        f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                        ns['s4apply'](f, short)
                        assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
                        print('NATIVE_ALLOWANCE', action, length, 'whole refusal; new-session covered cancel committed', flush=True)
                        refused = True
                        break
                accepted.close()
                assert refused, (action, 'native allowance boundary not reached')


def _start_boundary(ns: dict[str, Any], *, settle_siblings: bool = False) -> None:
    from scripts.workflow_run_baseline import _batch
    from runtime.infrastructure.db.tasks import RetryClaim
    for count in (1, 3):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            f.remaining = tuple(f.remaining for _ in range(count))
            with sqlite3.connect(':memory:') as saved:
                f.conn.backup(saved)
                lo, hi = 0, 16384
                last_cause = None
                while lo < hi:
                    length = (lo + hi + 1) // 2
                    saved.backup(f.conn)
                    f.command['request'] = 'r' * length
                    try:
                        _batch(ns, f, 'start-boundary', count=count)
                    except ValueError as refusal:
                        last_cause = str(refusal)
                        hi = length - 1
                    else:
                        lo = length
                saved.backup(f.conn)
                f.command['request'] = 'r' * lo
                _batch(ns, f, 'start-boundary', count=count)
                if settle_siblings:
                    # Leave the original batch intact but remove today's global
                    # H for the siblings before the largest callback arrives.
                    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
                    capture = f.org.workflow_authority.capture_admission()
                    for ids in f.batch_ids[1:]:
                        with f.org.workflow_authority.admission_writer(capture) as conn:
                            native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=ids.run_id,
                                compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                                origin='founder_cancel', deadline=time.monotonic()+5)
                # Worst covered native path: native callback row, a real hold,
                # then a maximum-operation-key 512-character reason cancel.
                ns['s5release'](f)
                ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary'](), terminal='success')
                run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                        visit_id=run['active_visit_id'], expected_cas=run['cas'], compiled=f.compiled,
                        authority=f.org.workflow_authority, capture=capture)
                command = ns['s4command'](f, 'cancel', operation_key='k' * 128, reason='r' * 512)
                ns['s5newsession'](f, 'start-boundary-cancel')
                f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
                result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                    'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, 'start-boundary-cancel', 'completed',
                        ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                        '2026-12-04T00:00:00+00:00')).lastrowid
                f.conn.commit()
                f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
                cancel_cause = None
                try:
                    ns['s4apply'](f, command)
                except ValueError as refusal:
                    cancel_cause = str(refusal)
                print('START_BOUNDARY', json.dumps(dict(batch=count, largest_request_characters=lo,
                    first_refusal=last_cause, cancel_cause=cancel_cause,
                    source_id_characters=len(f.source.id), principal_characters=len(f.source.assigned_agent))), flush=True)
                # On main a largest admission may already make cancel fail.
                if 'history_allowance_exhausted' == last_cause:
                    assert cancel_cause is None, 'branch admitted a run without covered-cancel room'


def _covered_boundary(ns: dict[str, Any]) -> None:
    import base64
    original, fixture = ns['s3_definition'], ns['s5fixture']
    def document() -> dict:
        definition = original()
        for node in definition['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
        return definition
    def maximum_fixture(**kwargs: Any) -> Any:
        return fixture(**kwargs, maximum_identities=True)
    body = dict(format='workflow-sequential-callback@2', outcome='unknown',
        content_base64=base64.b64encode(b'x' * 1048576).decode(), findings=['x'])
    body['findings'][0] += 'x' * (1414488 - len(ns['s4bytes'](body)))
    raw = ns['s4bytes'](body).decode()
    assert len(raw.encode()) == 1414488
    with patch.dict(ns, {'s3_definition': document, 's5fixture': maximum_fixture,
                        's4bsummary': lambda: raw}):
        _start_boundary(ns, settle_siblings=True)


def _start_stop(ns: dict[str, Any]) -> None:
    import base64
    from scripts.workflow_run_baseline import _batch, _measure
    from runtime.infrastructure.db.tasks import RetryClaim
    original = ns['s3_definition']
    def document() -> dict:
        value = original()
        for node in value['nodes']:
            node['output_contract']['type'] = 'immutable-document@1'
        return value
    with patch.dict(ns, {'s3_definition': document}), ns['s5fixture'](admitted=False, recoveries=2) as f:
        f.command['request'] = 'r' * 6000
        f.remaining = tuple(f.remaining for _ in range(3))
        started = _measure('D24_stop', 6000, 'start_three', lambda: _batch(ns, f, 'start-stop', count=3))
        if started['status'] != 'returned':
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == 0
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_source_memberships').fetchone()[0] == 0
            print('D24_STOP', json.dumps(dict(start=started['status'], cause=started['cause'],
                code=started['code'], totals=started['totals'], runs=0)), flush=True)
            return
        ns['s5release'](f)
        body = dict(format='workflow-sequential-callback@2', outcome='unknown',
            content_base64=base64.b64encode(b'x' * 1048576).decode(), findings=['x'])
        body['findings'][0] += 'x' * (1414488 - len(ns['s4bytes'](body)))
        raw = ns['s4bytes'](body).decode()
        assert len(raw.encode()) == 1414488
        ns['s4closed'](f, f.ids.visit_id, summary=raw, terminal='success')
        proofs = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id'))
        command = ns['s4command'](f, 'cancel', operation_key='k' * 128, reason='r' * 512)
        sid = 'start-stop-covered-cancel'
        ns['s5newsession'](f, sid)
        f.conn.execute('UPDATE tasks SET block_kind=NULL WHERE id=?', (f.source.id,))
        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
            'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, sid, 'completed',
                ns['s4bytes'](dict(action='workflow_control', workflow=command)).decode(),
                '2026-12-04T00:00:00+00:00')).lastrowid
        f.conn.commit()
        f.actor = RetryClaim.from_task(f.db.get_task(f.source.id), result_row_id=result)
        cancelled = _measure('D24_stop', 6000, 'covered_running_cancel', lambda: ns['s4apply'](f, command))
        assert cancelled['status'] == 'returned', cancelled
        run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
        from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
        capture = f.org.workflow_authority.capture_admission()
        def finish() -> None:
            with f.org.workflow_authority.admission_writer(capture) as conn:
                finish_cancel_and_wake_uncommitted(conn, f.db, org_slug='scratch', run=run,
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture)
        finished = _measure('D24_stop', 6000, 'covered_cancel_finish', finish)
        assert finished['status'] == 'returned', finished
        assert ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['terminal_outcome'] == 'cancelled'
        assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')) == proofs
        print('D24_STOP', json.dumps(dict(start='admitted', runs=3, callback_bytes=len(raw.encode()),
            cancel_reason_characters=512, operation_key_characters=128, cancel_finished=True, proofs_retained=True)), flush=True)


def _layout(ns: dict[str, Any]) -> None:
    import os
    from pathlib import Path
    import subprocess
    import sys
    from runtime.workflows import sequential_run_validation as owner
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from scripts.workflow_pending_layout_cases import _classic_fixture
    from scripts.workflow_run_write_cases import _refused

    def counters(meter: Any) -> tuple:
        return meter.consumed, meter.traversed, meter.accepted_rows, meter.sql_steps

    with ns['s5fixture'](admitted=False) as f:
        before = tuple(f.conn.iterdump())
        ledgers = []
        real = owner._selected_structure
        def observe(conn: Any, budget: Any) -> Any:
            ledgers.append((conn, budget))
            return real(conn, budget)
        caller = _ReadBudget()
        with patch.object(owner, '_selected_structure', observe):
            owner._selected_layout(f.conn, caller)
        assert len(ledgers) == 2 and ledgers[0] == (f.conn, caller)
        reference = ledgers[1][1]
        assert type(reference) is _ReadBudget and reference is not caller
        assert reference.deadline == caller.deadline
        print('LAYOUT_LEDGERS', counters(caller), counters(reference), flush=True)
        # The separate reference remains genuinely finite. Only its capacity
        # is smaller here; real org acquisition completes on the original one.
        class TinyReference(_ReadBudget):
            @property
            def remaining_bytes(self) -> int:
                return 1024 - self.consumed
        caller = _ReadBudget()
        with patch.object(owner, '_ReadBudget', TinyReference):
            try:
                owner._selected_layout(f.conn, caller)
            except ValueError as error:
                exhausted = error.__cause__
                assert isinstance(exhausted, ReadExhaustion)
                assert type(exhausted.allowance) is TinyReference
                assert exhausted.allowance.deadline == caller.deadline
                assert exhausted.dimension == 'bytes' and exhausted.allowance.consumed > 1024
            else:
                raise AssertionError('unbounded reference accepted')
        assert tuple(f.conn.iterdump()) == before
        for damage in ('missing', 'wrong', 'extra'):
            f.conn.execute('SAVEPOINT damaged_layout')
            try:
                if damage in ('missing', 'wrong'):
                    f.conn.execute('DROP INDEX workflow_seq_inbox_run')
                if damage == 'wrong':
                    f.conn.execute('CREATE INDEX workflow_seq_inbox_run ON workflow_seq_inbox(event_id)')
                if damage == 'extra':
                    f.conn.execute('CREATE INDEX workflow_seq_extra ON workflow_seq_inbox(event_id)')
                damaged = tuple(f.conn.iterdump())
                _refused(lambda: owner._selected_layout(f.conn, _ReadBudget()), 'workflow_seq_selected_layout_mismatch')
                assert tuple(f.conn.iterdump()) == damaged
            finally:
                f.conn.execute('ROLLBACK TO damaged_layout')
                f.conn.execute('RELEASE damaged_layout')
            assert tuple(f.conn.iterdump()) == before

    with patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture}), ns['s5fixture'](admitted=False) as f:
        ledgers = []
        caller = _ReadBudget()
        with patch.object(owner, '_selected_structure', observe):
            owner._selected_layout(f.conn, caller)
        assert len(ledgers) == 2 and all(meter is caller for _, meter in ledgers)
        root = os.environ.get('PR2_OLD_READER_ROOT')
        assert root, 'supply the unchanged main archive for byte-identical classic comparison'
        dbpath = f.conn.execute('PRAGMA database_list').fetchone()[2]
        code = ('import sqlite3,json,sys; from runtime.workflows.sequential_run_validation import _selected_layout; '
                'from runtime.workflows.sequential_history import _ReadBudget; b=_ReadBudget(); '
                '_selected_layout(sqlite3.connect(sys.argv[1]),b); '
                'print(json.dumps([b.consumed,b.traversed,b.accepted_rows,b.sql_steps]))')
        result = subprocess.run([sys.executable, '-c', code, dbpath], cwd=Path(root),
            env=dict(os.environ, PYTHONPATH=root), text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert tuple(json.loads(result.stdout)) == counters(caller), (result.stdout, counters(caller))
        print('CLASSIC_LAYOUT_MAIN_IDENTICAL', counters(caller), flush=True)
    print('PASS selected layout: finite reference, same deadline, exact damaged-shape refusal, classic main-identical')


@contextmanager
def _queue_loop(f: Any) -> Iterator[None]:
    import asyncio
    import threading
    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=loop.run_forever)
    previous = f.org.orchestrator._main_loop
    f.org.orchestrator._main_loop = loop
    runner.start()
    try:
        yield
    finally:
        loop.call_soon_threadsafe(loop.stop)
        runner.join(5)
        assert not runner.is_alive()
        loop.close()
        f.org.orchestrator._main_loop = previous


def _pristine(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_history import read_sequential_history
    from runtime.workflows.sequential_views import read_projection_v2
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'pristine', count=2)
        ns['s5release'](f)
        sibling = f.batch_ids[1].run_id
        tables = ('workflow_seq_runs', 'workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_evidence',
                  'workflow_seq_outputs', 'workflow_seq_controls', 'workflow_seq_node_counters')
        def sibling_rows() -> tuple:
            return tuple(tuple(tuple(row) for row in f.conn.execute('SELECT * FROM ' + table + ' WHERE '
                + ('id' if table == 'workflow_seq_runs' else 'run_id') + '=?', (sibling,))) for table in tables)
        unaffected = sibling_rows()
        with _queue_loop(f):
            before = tuple(f.conn.iterdump())
            assert f.dispatcher._hold_pristine_history(f.ids.visit_task_id) is False
            assert tuple(f.conn.iterdump()) == before, 'fitting pristine check wrote'
            from dataclasses import asdict
            from runtime.workflows.sequential_history_allowance import hold_room
            data, opening = _sample(f)
            room = hold_room(data)
            audits = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM audit_log ORDER BY id'))
            results = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM task_results ORDER BY id'))
            proofs = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id'))
            with _meter(21), patch.object(f.org.orchestrator, '_build_session_id', side_effect=AssertionError('SID invented')), \
                    patch.object(f.dispatcher, '_render_node_instruction', side_effect=AssertionError('render before allowance')), \
                    patch('runtime.orchestrator.task_pause.TaskInvocation', side_effect=AssertionError('invocation invented')):
                owner = f.dispatcher.queue_started(f.ids.visit_task_id)
                assert owner == dict(invocation=None, binding=None, history_allowance_hold=True)
                f.dispatcher.dispatch(f.ids.visit_task_id)
                f.dispatcher.queue_finished(f.ids.visit_task_id, owner)
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            visit = ns['s4row'](f, 'workflow_seq_visits', f.ids.visit_id)
            event = ns['s4row'](f, 'workflow_seq_events', run['held_event_id'])
            body = json.loads(event['event_bytes'])
            assert (run['state'], run['progress'], run['event_count'], visit['state'], visit['selected']) == ('held', None, 2, 'held', 0)
            assert body['cause'] == 'history_allowance_exhausted' and body['closure'] == dict(kind='pristine', result_id=None)
            assert visit['session_id'] is None and visit['result_id'] is None
            assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM audit_log ORDER BY id')) == audits
            assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM task_results ORDER BY id')) == results
            assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')) == proofs
            assert not f.dispatcher._queue_live and not f.db._task_pause_store._live
            assert sibling_rows() == unaffected
            _, held = _sample(f)
            delta = {key: max(0, getattr(held, key) - getattr(opening, key)) for key in ('bytes', 'work', 'rows', 'sql')}
            assert all(delta[key] <= getattr(room, key) for key in delta), (delta, room)
            print('PRISTINE_ROOM', json.dumps(dict(delta=delta, room=asdict(room))), flush=True)
            assert f.ids.run_id in read_sequential_history(f.conn, expected_org_slug='scratch').run_ids
            view = f.dispatcher._on_loop(read_projection_v2(f.org, kind='run', selected=f.ids.run_id)).model_dump(mode='json')
            assert view['run']['hold']['cause'] == 'history_allowance_exhausted', view
            ns['s5newsession'](f, 'pristine-source')
            page = ns['s5page'](f, 'pristine-source', write=True)
            assert [row['cause'] for row in page['notifications']] == ['history_allowance_exhausted']
            # Keep the Held wake pending while the separate cancellation runs.
            ns['s5consume'](f, 'pristine-source', dict(action='workflow_wait', consume_notifications=[]), lambda: dict(wait=True))
            with _meter(25):
                _cancel(ns, f)
            assert sibling_rows() == unaffected
            assert f.ids.run_id in read_sequential_history(f.conn, expected_org_slug='scratch').run_ids
    print('PASS pristine hold: before SID/render/preparation, no invented receipt, replay/view/wake/consume/cancel, sibling unchanged')


def _prepared(ns: dict[str, Any]) -> None:
    import threading
    from types import SimpleNamespace
    from scripts.workflow_run_baseline import _batch
    from scripts.workflow_run_write_cases import _refused
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        _batch(ns, f, 'allowance-prepared')
        ns['s5release'](f)
        task = f.db.get_task(f.ids.visit_task_id)
        invocation = TaskInvocation(f.org.orchestrator, task, task.assigned_agent, 'allowance-prepared-sid',
            owner='sequential', workflow_dispatcher=f.dispatcher)
        invocation.prepare()  # Native journal/reservation only; no launch or backend probe.
        assert invocation.prepare_complete and not invocation.commit_entered
        journal = f.db._task_pause_store.row_uncommitted(f.parent.id if hasattr(f, 'parent') else 's5-parent')['journal']
        before = tuple(f.conn.iterdump())
        reservation = invocation.move_reservation
        with _queue_loop(f), _meter(25):
            _refused(lambda: f.dispatcher.queue_started(task.id), 'sequential_queue_unavailable')
            capture = f.org.workflow_authority.capture_admission()
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            def forbidden_hold() -> None:
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    hold_and_wake_uncommitted(conn, f.db, org_slug='scratch', run_id=run['id'],
                        visit_id=f.ids.visit_id, expected_cas=run['cas'], compiled=f.compiled,
                        authority=f.org.workflow_authority, capture=capture, allowance_exhausted=True)
            _refused(forbidden_hold, 'workflow_seq_hold_pristine_native_pending')
            # A genuine commit entry that loses to an already-terminal native
            # context still has its original preparation; it is never pristine.
            assert invocation.commit(SimpleNamespace(_lock=threading.RLock(), _terminal_reason='cancelled')) is False
            assert invocation.commit_entered and not invocation.attempt_committed
            _refused(lambda: f.dispatcher.queue_started(task.id), 'sequential_queue_unavailable')
            _refused(forbidden_hold, 'workflow_seq_hold_pristine_native_pending')
            # Missing durable custody cannot erase a still-live original. This
            # is a corrupt private input, restored from the exact saved DB.
            with sqlite3.connect(':memory:') as checkpoint:
                f.conn.backup(checkpoint)
                try:
                    f.conn.execute("DELETE FROM task_pause_controls WHERE root_task_id='s5-parent'")
                    f.conn.commit()
                    orphan = tuple(f.conn.iterdump())
                    assert f.dispatcher.queue_admission_allowed(task.id), 'must reach the live-original guard'
                    _refused(lambda: f.dispatcher.queue_started(task.id), 'sequential_queue_unavailable')
                    assert tuple(f.conn.iterdump()) == orphan
                finally:
                    checkpoint.backup(f.conn)
        assert tuple(f.conn.iterdump()) == before, 'prepared owner was converted to pristine hold'
        assert invocation.store._live[invocation.identity] is invocation and invocation.move_reservation is reservation
        assert f.db._task_pause_store.row_uncommitted('s5-parent')['journal'] == journal
    print('PASS prepared owner remains original and outstanding; no pristine hold or synthetic closure')


def _race(ns: dict[str, Any]) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_engine import SequentialRefusal
    for iteration in range(2):
        with ns['s5fixture'](admitted=False, recoveries=2) as f, _queue_loop(f):
            _batch(ns, f, 'pristine-race')
            ns['s5release'](f)
            barrier, seen, lock = threading.Barrier(2), set(), threading.Lock()
            real = f.dispatcher.queue_admission_allowed
            def simultaneous(task: str, **kwargs: Any) -> bool:
                result = real(task, **kwargs)
                thread = threading.get_ident()
                with lock:
                    first = thread != f.org.orchestrator._main_loop._thread_id and thread not in seen
                    seen.add(thread)
                if first:
                    assert result, 'both workers must observe the original queued visit'
                    barrier.wait(5)
                return result
            def worker() -> Any:
                try:
                    return f.dispatcher.queue_started(f.ids.visit_task_id)
                except SequentialRefusal as error:
                    assert error.code == 'sequential_queue_unavailable'
                    return 'lost_queue'
            with _meter(21), patch.object(f.dispatcher, 'queue_admission_allowed', simultaneous), \
                    patch.object(f.org.orchestrator, '_build_session_id', side_effect=AssertionError('race prepared losing visit')):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(worker) for _ in range(2)]
                    results = [future.result(15) for future in futures]
            assert results.count('lost_queue') == 1 and sum(type(item) is dict for item in results) == 1
            owner = next(item for item in results if type(item) is dict)
            assert owner == dict(invocation=None, binding=None, history_allowance_hold=True)
            f.dispatcher.queue_finished(f.ids.visit_task_id, owner)
            assert f.conn.execute("SELECT count(*) FROM workflow_seq_events WHERE kind='held'").fetchone()[0] == 1
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == 1
            assert f.conn.execute('SELECT count(*) FROM task_results WHERE task_id=?', (f.ids.visit_task_id,)).fetchone()[0] == 0
            assert not f.db._task_pause_store._live and not f.dispatcher._queue_live
            _cancel(ns, f)
            print('PASS two-worker pristine race', iteration, 'one hold, one wake, no preparation', flush=True)


def _states(ns: dict[str, Any]) -> None:
    from dataclasses import asdict
    from scripts.workflow_run_baseline import _batch
    from runtime.workflows.sequential_history_allowance import cancel_room
    from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
    from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
    for state in ('held', 'cancelling'):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            if state == 'held':
                _prepare_result(ns, f, count=2)
                with _meter(21):
                    assert _accept(ns, f) is None
            else:
                _batch(ns, f, 'allowance-cancelling', count=2)
                ns['s5release'](f)
                visit = ns['s4row'](f, 'workflow_seq_visits', f.ids.visit_id)
                f.conn.execute("UPDATE workflow_seq_visits SET state='running',session_id='allowance-running' WHERE id=?", (visit['id'],))
                f.conn.execute("UPDATE workflow_seq_runs SET progress='executing' WHERE id=?", (f.ids.run_id,))
                f.conn.execute("UPDATE tasks SET status='in_progress',current_session_id='allowance-running' WHERE id=?", (visit['task_id'],))
                f.conn.commit()
            sibling = f.batch_ids[1].run_id
            def sibling_rows() -> tuple:
                return tuple(tuple(tuple(row) for row in f.conn.execute('SELECT * FROM ' + table + ' WHERE '
                    + ('id' if table == 'workflow_seq_runs' else 'run_id') + '=?', (sibling,))) for table in (
                        'workflow_seq_runs', 'workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_evidence',
                        'workflow_seq_outputs', 'workflow_seq_controls', 'workflow_seq_node_counters'))
            unaffected = sibling_rows()
            data, opening = _sample(f)
            room = cancel_room(data)
            capture = f.org.workflow_authority.capture_admission()
            # Cancel and finish must not even ask for allowance. Product reader
            # limits still apply; this patch only detects an accidental gate.
            with _meter(25), patch('runtime.workflows.sequential_history_allowance.require_room',
                    side_effect=AssertionError('cancel checked allowance')):
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                        compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                        origin='founder_cancel', deadline=time.monotonic()+5)
                if state == 'cancelling':
                    fenced = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                    assert fenced['progress'] == 'cancelling' and fenced['state'] == 'running'
                    assert not f.conn.execute('SELECT 1 FROM workflow_seq_outputs').fetchone()
                    ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary'](), terminal='success', preserve_session=True)
                    proofs = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id'))
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        finish_cancel_and_wake_uncommitted(conn, f.db, org_slug='scratch', run=fenced,
                            compiled=f.compiled, authority=f.org.workflow_authority, capture=capture)
                    assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')) == proofs
            final, after = _sample(f)
            assert final['workflow_seq_runs'][0]['terminal_outcome'] == 'cancelled'
            allowed = {'workflow_seq_runs', 'workflow_seq_visits', 'workflow_seq_events', 'workflow_seq_evidence', 'workflow_seq_inbox'}
            for table, rows in data.items():
                if table in ('workflow_seq_runs', 'workflow_seq_visits'):
                    continue
                previous = {tuple(sorted(row.items())) for row in rows}
                current = {tuple(sorted(row.items())) for row in final[table]}
                assert previous <= current, (state, table, 'earlier dependency changed')
                if table not in allowed:
                    assert current == previous, (state, table, 'unallowed read-set delta')
            expected = {'workflow_seq_events': 1 if state == 'held' else 2,
                'workflow_seq_evidence': 0 if state == 'held' else 2, 'workflow_seq_inbox': 1}
            for table, count in expected.items():
                assert len(final[table]) - len(data[table]) == count, (state, table)
            delta = {key: max(0, getattr(after, key) - getattr(opening, key)) for key in ('bytes', 'work', 'rows', 'sql')}
            assert all(delta[key] <= getattr(room, key) for key in delta), (state, delta, room)
            print('STATE_CANCEL_DELTA', json.dumps(dict(state=state, delta=delta, room=asdict(room))), flush=True)
            assert sibling_rows() == unaffected
            # Finished notification redelivery across later sessions cannot
            # grow this run's cancellation selection or consult its allowance.
            with _meter(1), patch('runtime.workflows.sequential_history_allowance.require_room',
                    side_effect=AssertionError('source session checked allowance')):
                ns['s5newsession'](f, state+'-redelivery-first')
                page = ns['s5page'](f, state+'-redelivery-first', write=True)
                ns['s5newsession'](f, state+'-redelivery-next')
                again = ns['s5page'](f, state+'-redelivery-next', write=True)
                assert page['notifications'] == again['notifications'] and page['notifications']
                ns['s5consume'](f, state+'-redelivery-next', dict(action='workflow_wait'), lambda: dict(wait=True))
            after_source, _ = _sample(f)
            assert after_source == final, 'source redelivery/consumption entered run read set'
            assert sibling_rows() == unaffected
            print('PASS outcome', state, 'then finished redelivery/consume/decision; exact prior read set plus bounded delta; sibling unchanged', flush=True)


def run_allowance_cases(ns: dict[str, Any], selected: str) -> None:
    {'allowance-interrupt': _interrupted_write, 'allowance-states': _states, 'allowance-race': _race, 'allowance-prepared': _prepared, 'allowance-pristine': _pristine, 'allowance-covered-boundary': _covered_boundary, 'allowance-layout': _layout, 'allowance-start-stop': _start_stop, 'allowance-start-boundary': _start_boundary, 'allowance-native': _native_allowance, 'allowance-start': _start, 'allowance-accept': _acceptance,
     'allowance-controls': _controls, 'allowance-room': _room_maxima, 'allowance-native-limit': _native_cancel_limit}[selected](ns)
