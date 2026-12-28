"""Issue #2027 cases in the existing private schema-shell venue.

The generator uses real admission and cancel writers, without a provider or
listener. Exported databases are synthetic; overlay never rewrites existing rows.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from runtime.infrastructure.db.tasks import RetryClaim
from runtime.models import TaskRecord
from runtime.orchestrator.orchestrator import completion_report_from_result_row
from runtime.workflows.coding_authority_history import _Budget, _BYTE_LIMIT
from runtime.workflows.coding_start_history import _sequential_completion_audit
from runtime.workflows.sequential_history import _ReadBudget, _bytes, read_sequential_history
from runtime.workflows.sequential_start_metadata import _reserve


def _cost(budget):
    return dict(bytes=budget.consumed, steps=budget.traversed, rows=budget.accepted_rows,
                sql=getattr(budget, 'sql_steps', 0))


def measure(conn, slug, *, startup=True):
    """Observe the shipping reader's own ledgers, never serialize native rows."""
    ledgers = []
    original = _ReadBudget.__init__
    def created(self, *args, **kwargs):
        original(self, *args, **kwargs)
        ledgers.append(self)
    from runtime.workflows import sequential_run_validation as validation
    per_run = {'original': [], 'generated': []}
    validate = validation._generic_admission_history
    def observed_run(*args, **kwargs):
        budget = kwargs['budget']
        opening, opening_rows = budget.traversed, budget.accepted_rows
        try: return validate(*args, **kwargs)
        finally:
            kind = 'generated' if kwargs['run']['source_task_id'].startswith('growth-source-') else 'original'
            per_run[kind].append((budget.traversed - opening, budget.accepted_rows - opening_rows))
    retained = _Budget()
    started = time.monotonic()
    with patch.object(validation, '_generic_admission_history', observed_run), patch.object(_ReadBudget, '__init__', created):
        result = read_sequential_history(conn, expected_org_slug=slug, retained_budget=retained,
                                         **({'startup': True} if startup else {}))
    return dict(runs=len(result.run_ids), seconds=time.monotonic() - started,
                retained=_cost(retained), ledgers=[_cost(item) for item in ledgers],
                run_cost={kind: dict(count=len(values), minimum_steps=min(v[0] for v in values),
                                    maximum_steps=max(v[0] for v in values), maximum_rows=max(v[1] for v in values))
                          for kind, values in per_run.items() if values})


def _wait_history_cases() -> None:
    """Replay two pages of wait receipts amidst unrelated audit traffic."""
    from runtime.workflows import sequential_jobs as jobs
    from runtime.workflows.sequential_business_hold import generic_callback_bytes
    from runtime.workflows.sequential_dispatch import _native_result
    from runtime.workflows.sequential_engine import SequentialRefusal
    from runtime.workflows.sequential_refusals import HistoryRefusal

    run = dict(org_slug='scratch', id='run')
    visit = dict(task_id='task', principal='agent', id='visit', assignment_id='assignment',
                 assignment_generation=1, input_selection_digest='0' * 64, session_id='s33')
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.executescript("""
            CREATE TABLE task_results(id INTEGER PRIMARY KEY, task_id, agent, session_id, status,
                output_summary, decision_json, confidence_score, risks_flagged, output_dir,
                waiting_on_job_ids, verdict, local_ci);
            CREATE TABLE audit_log(id INTEGER PRIMARY KEY, task_id TEXT, agent TEXT, action TEXT, payload TEXT);
            CREATE INDEX by_task ON audit_log(task_id);
            CREATE INDEX by_action ON audit_log(action);
        """)
        insert = "INSERT INTO audit_log(task_id,agent,action,payload) VALUES(?, 'agent', ?, ?)"
        conn.executemany(insert, (('other', jobs.WAIT, '{') for _ in range(4000)))
        for n in range(1, 34):
            sid = 's' + str(n - 1)
            conn.execute("""INSERT INTO task_results VALUES(?, 'task', 'agent', ?, 'blocked',
                'summary', NULL, 1, NULL, NULL, '["job"]', NULL, NULL)""", (n, sid))
            pins = dict(jobs._pins(run, visit, sid), wait_result_id=n)
            wait = dict(pins, format='workflow-sequential-job-wait@1', origin_count=n,
                        result_digest=jobs._digest(_native_result(conn, n)))
            conn.execute(insert, ('task', jobs.WAIT, _bytes(wait).decode()))
            closed = dict(pins, format='workflow-sequential-job-wait-closed@1')
            receipt_id = conn.execute(insert, ('task', jobs.CLOSED, _bytes(closed).decode())).lastrowid
            resume = dict(pins, format='workflow-sequential-job-wait-resumed@1', closed_id=receipt_id,
                          closed_digest=jobs._digest(closed), session_id='s' + str(n), step_count=n + 1)
            conn.execute(insert, ('task', jobs.RESUMED, _bytes(resume).decode()))

        def replay() -> None:
            budget = _ReadBudget(sql_limit=100000)
            with budget.startup_accounting(), budget.full_snapshot(conn, {}), budget.run_record():
                assert jobs.discover_result(conn, run, visit, budget, wait_only=True) is None

        replay()
        for action, payload in ((jobs.WAIT, _bytes(wait).decode()), (jobs.CLOSED, '{'),
                                (jobs.RESUMED, _bytes(resume).decode())):
            conn.execute('SAVEPOINT damaged')
            conn.execute(insert, ('task', action, payload))
            try:
                replay()
            except HistoryRefusal as exc:
                assert exc.code == 'job_wait_receipt_conflict'
            else:
                raise AssertionError('invalid wait history admitted')
            finally:
                conn.execute('ROLLBACK TO damaged')
                conn.execute('RELEASE damaged')

        # A later duplicate must not hide the first bad result or action.
        def receipt(action: str, result: int) -> tuple[int, str]:
            row, = conn.execute("""SELECT id,payload FROM audit_log WHERE task_id='task'
                AND action=? AND json_extract(payload,'$.wait_result_id')=?""", (action, result))
            return row

        first, _ = receipt(jobs.WAIT, 1)
        acceptance, raw = receipt(jobs.WAIT, 32)
        closure, proof = receipt(jobs.CLOSED, 32)
        faults = (
            ('missing', 'DELETE FROM audit_log WHERE id=?', (first,), jobs.WAIT, 32),
            ('native', 'UPDATE task_results SET confidence_score=NULL WHERE id=1', (), jobs.WAIT, 32),
            ('missing32', 'DELETE FROM audit_log WHERE id=?', (acceptance,), jobs.WAIT, 33),
            ('native32', 'UPDATE task_results SET confidence_score=NULL WHERE id=32', (), jobs.WAIT, 33),
            ('acceptance', 'UPDATE audit_log SET payload=? WHERE id=?',
             (_bytes(dict(json.loads(raw), result_digest='bad')).decode(), acceptance), jobs.CLOSED, 32),
            ('bounds', 'UPDATE audit_log SET payload=? WHERE id=?', (proof.ljust(16385), closure), jobs.RESUMED, 32),
            ('malformed', "UPDATE audit_log SET payload='{' WHERE id=?", (first,), None, None),
        )
        observed = {}
        for name, damage, args, duplicate, ordinal in faults:
            conn.execute('SAVEPOINT competing')
            try:
                if duplicate:
                    conn.execute(insert, ('task', duplicate, receipt(duplicate, ordinal)[1]))
                conn.execute(damage, args)
                try:
                    replay()
                except (HistoryRefusal, SequentialRefusal, json.JSONDecodeError) as exc:
                    observed[name] = type(exc), getattr(exc, 'code', None)
            finally:
                conn.execute('ROLLBACK TO competing')
                conn.execute('RELEASE competing')
        assert observed == {
            'missing': (HistoryRefusal, 'job_wait_acceptance_missing'),
            'native': (SequentialRefusal, 'sequential_carrier_identity_conflict'),
            'missing32': (HistoryRefusal, 'job_wait_acceptance_missing'),
            'native32': (SequentialRefusal, 'sequential_carrier_identity_conflict'),
            'acceptance': (HistoryRefusal, 'job_wait_acceptance_conflict'),
            'bounds': (HistoryRefusal, 'job_wait_receipt_bounds'),
            'malformed': (json.JSONDecodeError, None),
        }, observed

        # One scan fits the same SQL allowance. Repeating it at result 33 does not.
        conn.executemany(insert, (('task', 'progress', '{"message":"busy"}') for _ in range(10000)))
        replay()

        print('PASS first faults within and across wait pages, lone malformed WAIT and busy task', flush=True)

        budget = _ReadBudget(consumed=17)
        with budget.startup_accounting():
            for n in range(1, 34):
                with budget.run_record():
                    first = generic_callback_bytes(conn, n, budget)
                    assert budget.consumed > 17 and first is not None
                    assert generic_callback_bytes(conn, n, budget) is first
                assert not budget.callback_cache and budget.consumed == 17
        with budget.run_record():
            generic_callback_bytes(conn, 1, budget)
        assert 1 in budget.callback_cache and budget.consumed > 17
    print('PASS paged waits, damaged receipts and run-local callback charges', flush=True)


def ledger_cases() -> None:
    """Original hard record limits, sticky exhaustion and no new runtime credit."""
    from runtime.infrastructure.workflow_coding_schema import _refuse_coding_metadata
    from runtime.workflows._read_exhaustion import ReadExhaustion

    _wait_history_cases()

    # A pair costs one step plus decoded key/direct string lengths. Each
    # original value is walked, even if overwritten. Selected parents still
    # visit nodes and members for depth, without rescanning characters.
    # Default replay and the cancellation sample also walk the final
    # object. Only selected decisions can omit this last traversal.
    cases = [
        (json.dumps({'x': {'y': 'a' * 512}}), 1554, 522),
        (json.dumps({'x': {'y': 'a' * 513}}), 1557, 1037),
        (json.dumps({'x': {'a' * 512: 'y'}}), 1554, 522),
        (json.dumps({'x': {'a' * 513: 'y'}}), 1557, 1037),
        ('{}', 2, 1), ('{"x":1}', 8, 4), ('{"xx":1}', 10, 5),
        ('{"x":"a"}', 10, 5), ('{"x":"ab"}', 12, 6),
        ('{"x":[[],1,null,"abc"]}', 16, 8), ('{"x":[[],1,null,"abcd"]}', 16, 8),
        ('{"x":{"y":"z"}}', 21, 11), ('{"x":{"y":"zz"}}', 24, 12),
        ('{"x":[{"y":"z"}]}', 23, 12), (r'{"x":{"y":"z"},"\u0078":1}', 20, 14),
        ('{"x":1,"x":2}', 11, 7), ('{"x":[1,2],"x":null}', 13, 9),
        ('[1,[],true,"x"]', 5, 5), ('[]', 1, 1), ('"abc"', 1, 1),
    ]
    for raw, original, selected in cases:
        budget = _Budget()
        _refuse_coding_metadata(raw, location='task_results.decision_json', budget=budget)
        assert budget.traversed == original, (raw, budget.traversed, original)
        budget = _Budget()
        _refuse_coding_metadata(raw, location='task_results.decision_json', budget=budget,
                                verified_decision=True)
        assert budget.traversed == selected, (raw, budget.traversed, selected)

    # Two decision objects on one allowance. One extra character must still
    # refuse at the original attempted step, without reclaiming prior work.
    for delta in (-1, 0, 1):
        budget = _Budget()
        for size in (16000, 16760 + delta):
            raw = json.dumps({'x': 'r' * size})
            try:
                _refuse_coding_metadata(raw, location='task_results.decision_json', budget=budget,
                                        verified_decision=True)
            except ValueError as exc:
                assert delta == 1 and size == 16761
                assert isinstance(exc.__cause__, ReadExhaustion) and exc.__cause__.dimension == 'work'
                assert budget.traversed == 32769
                break
        else:
            assert delta <= 0 and budget.traversed == 32768 + delta
    print('PASS native metadata pairs, parent walks, duplicates and cumulative work 32767/32768/32769')
    for budget in (_Budget(), _ReadBudget()):
        initial = _cost(budget)
        with budget.startup_accounting():
            for _ in range(100):
                with budget.record():
                    _reserve(budget, 1000000)
                    budget.candidate()
                    budget.keep(512, rows=1)
        assert budget.consumed == 51200 and budget.accepted_rows == 100
        assert budget.traversed == initial['steps']
        assert set(vars(budget)) >= {'consumed', 'accepted_rows', 'traversed'}
        assert '_settle_records' not in vars(budget) and '_record_opening' not in vars(budget)
        # Runtime still spends every byte; mode never escapes its read.
        before = budget.consumed
        with budget.record():
            _reserve(budget, 123)
        assert budget.consumed == before + 123
        with budget.startup_accounting():
            try:
                with budget.record():
                    _reserve(budget, budget.remaining_bytes + 1)
            except ValueError as exc:
                from runtime.workflows._read_exhaustion import exhausted
                assert exhausted(exc)
                first = exc
            else:
                raise AssertionError('oversized record admitted')
        try:
            budget.step()
        except ValueError as exc:
            assert exc is first, 'settlement replaced the original exhaustion'
        else:
            raise AssertionError('exhausted ledger became reusable')
    # A declined audit reservation must poison even a record that returns False.
    for consumed in (_BYTE_LIMIT - 64, _BYTE_LIMIT):
        b = _Budget(consumed=consumed)
        with b.startup_accounting():
            try:
                _sequential_completion_audit(dict(payload=json.dumps(dict(
                    decision=dict(action='workflow_start', workflows=[])))), {}, b)
            except ValueError as exc:
                from runtime.workflows._read_exhaustion import exhausted
                assert exhausted(exc)
            else:
                raise AssertionError('recognition swallowed exhaustion')
            assert b.consumed == consumed, 'declined reservation changed credit'
    print('PASS startup per-record bounds, retained charges, sticky exhaustion; runtime cumulative', flush=True)


def _expected_acquisitions(f):
    """Fresh F registers the two Coding releases plus the fixture definition."""
    from runtime.workflows.sequential_engine import _identity

    coding = 'release/happyranch/coding'
    definitions = {
        (coding, 2): _identity('definition', 'a3b012d117c5905a1bac3c67a3158a8b1afa5a571acdba73c876ac7de24f790c'),
        (coding, 3): _identity('definition', '65b1045adf4f204f918a70a281b5a3c8cae7eaa7d9b603a3e7f3bd6242581dae'),
        ('release/synthetic/assignments', 1): 's3-definition',
    }
    assert {(r['identity'], r['version']): r['id']
            for r in f.conn.execute('SELECT * FROM workflow_seq_definitions')} == definitions
    expected = Counter()

    def sequential(table, *key):
        expected['workflow_seq_' + table, True, key] += 1

    sequential('schema_versions', 2)
    for key in definitions.values():
        sequential('definitions', key)
    sequential('settings', 's3-settings')
    sequential('settings_operations', 's3-operation')
    for n in range(4):
        source = 'growth-source-' + str(n)
        run = _identity('run', f.org.slug, 's3_manager', source, 'growth-start-' + str(n))
        wait = _identity('wait-set', f.org.slug, source)
        sequential('runs', run)
        sequential('visits', _identity('visit', run, '1'))
        for node in ('develop', 'review', 'final'):
            sequential('assignments', _identity('assignment', run, node, '1'))
        sequential('events', _identity('event', run, '1'))
        cancelled = _identity('event', run, '2')
        sequential('events', cancelled)
        sequential('outbox', _identity('outbox', run, '1'))
        sequential('source_wait_sets', wait)
        sequential('source_memberships', wait, run)
        sequential('inbox', source, _identity('wake', cancelled))

        result, = f.conn.execute('SELECT * FROM task_results WHERE task_id=?', (source,))
        audit, = f.conn.execute("SELECT * FROM audit_log WHERE task_id=? AND action='completion_report'", (source,))
        report = completion_report_from_result_row(source, dict(result), fallback_agent='s3_manager')
        assert json.loads(audit['payload']) == report.model_dump(mode='json')
        # The candidate by rowid and the nested source by id are distinct reads.
        expected['task_results', True, (result['id'],)] += 1
        expected['task_results', False, (result['id'],)] += 1
        expected['audit_log', False, (audit['id'],)] += 1
    assert len(expected) == 50 + 4 + 4 + 4
    return expected


def row_cases(fixture):
    """Actual transient metadata and retained native rows share the original cap."""
    from runtime.infrastructure.workflow_schema import _structure_cells
    from runtime.workflows._read_exhaustion import exhausted
    from runtime.workflows.coding_authority_history import _CALL_ROW_LIMIT, _bounded_rows

    from runtime.workflows import coding_authority_history

    with fixture(layout='F') as f:
        generate(f, 4)
        acquisitions = _expected_acquisitions(f)
        expected = {row[0] for row in f.conn.execute('SELECT id FROM workflow_seq_runs')}
        for startup in (False, True):
            deadline = time.monotonic() + 5
            observed, reference, data = (_ReadBudget(deadline=deadline) for _ in range(3))
            legacy = _ReadBudget(deadline=deadline, sql_limit=32000000)
            # A supplied complete-read ledger already spent 8000 row charges.
            # These four runs' retained data fits the remaining 192; repeated
            # native result metadata must fit each record, not accumulate.
            data.accepted_rows = 8000
            retained = _Budget()
            seen = Counter()

            def observe(conn, table, columns, allowed, budget, **kwargs):
                for row in _bounded_rows(conn, table, columns, allowed, budget, **kwargs):
                    if budget is retained:
                        seen[table, kwargs.get('with_rowid', False), kwargs['args']] += 1
                    yield row

            with patch.object(coding_authority_history, '_bounded_rows', observe):
                history = read_sequential_history(f.conn, expected_org_slug=f.org.slug,
                    startup=startup, deadline=deadline, retained_budget=retained,
                    _budgets=(observed, reference, data, legacy))
            assert set(history.run_ids) == expected and len(expected) == 4
            assert 8000 < data.accepted_rows <= _CALL_ROW_LIMIT, 'caller row credit was reset'
            assert seen == acquisitions, (seen - acquisitions, acquisitions - seen)
            assert retained.traversed == 2 * 50  # build and enroll each expected key
            assert retained.accepted_rows == 50 + 4 + 4 + 4
            assert data.accepted_rows == 8000 + 50 + retained.accepted_rows <= _CALL_ROW_LIMIT == 8192
            print('PASS complete reader preserves incoming and retained rows; transient rows settle', startup, flush=True)

    with sqlite3.connect(':memory:') as conn:
        conn.execute('CREATE TABLE native_record(value INTEGER)')
        conn.executemany('INSERT INTO native_record VALUES(?)', ((n,) for n in range(65)))
        for budget_type in (_Budget, _ReadBudget):
            budget = budget_type(accepted_rows=7)
            with budget.startup_accounting():
                # Each acquisition returns one independently known column and
                # charges both its scalar and payload rows. Cumulative repeats
                # exceed 8192, but none survives its enclosing validation record.
                for _ in range(_CALL_ROW_LIMIT // 2 + 1):
                    with budget.record():
                        with budget.record():
                            columns = _structure_cells(conn, 'SELECT * FROM pragma_table_xinfo(?)',
                                ('cid', 'name', 'type', 'notnull', 'dflt_value', 'pk', 'hidden'),
                                ('cid',), budget, ('native_record',))
                            assert columns == [(0, 'value', 'INTEGER', 0, None, 0, 0)]
                assert budget.accepted_rows == 7, 'transient rows remained charged across records'
            print('PASS transient metadata rows settle', budget_type.__name__, flush=True)

            # The native iterator's own records cannot refund rows that escape
            # them into a retained complete-table collection.
            budget = budget_type(accepted_rows=_CALL_ROW_LIMIT - 64)
            retained = []
            with budget.startup_accounting():
                try:
                    retained.extend(_bounded_rows(conn, 'native_record', ('value',), (('integer',),), budget))
                except ValueError as exc:
                    assert exhausted(exc), type(exc).__name__
                    first = exc
                else:
                    raise AssertionError('retained native rows received credit')
            assert len(retained) == 64 and [row[0] for row in retained] == list(range(64))
            try:
                budget.candidate()
            except ValueError as exc:
                assert exc is first, 'row exhaustion lost its original cause'
            else:
                raise AssertionError('row-exhausted ledger became reusable')

            # Nested scopes share the same remaining allowance until the outer
            # record closes; they cannot split one oversized validation record.
            budget = budget_type(accepted_rows=_CALL_ROW_LIMIT - 3)
            with budget.startup_accounting():
                try:
                    with budget.record():
                        for _ in range(2):
                            with budget.record():
                                _structure_cells(conn, 'SELECT * FROM pragma_table_xinfo(?)',
                                    ('cid', 'name', 'type', 'notnull', 'dflt_value', 'pk', 'hidden'),
                                    ('cid',), budget, ('native_record',))
                except ValueError as exc:
                    assert exhausted(exc), type(exc).__name__
                else:
                    raise AssertionError('nested records created row credit')
            print('PASS retained native row cap and nested sticky exhaustion', budget_type.__name__, flush=True)


def generate(f, count):
    """Append finished one-visit @2 runs through real private production writers.

    Each source has a 12-KiB report, a native completion audit, three assignment
    rows, one pristine visit, admitted/control/finish events and wait-set rows.
    These are smaller than a real 74-row/5499-step multi-visit run; the emitted
    curve must not be presented as that worst-case workload.
    """
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    import asyncio
    from runtime.daemon.routes.tasks import cancel_task, CancelBody
    from runtime.workflows.sequential_contracts import GenericLimits
    floor = 1000000000
    for table in ('task_results', 'audit_log'):
        f.conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (floor, table))
    f.conn.commit()
    for n in range(count):
        task = TaskRecord(id='growth-source-' + str(n), assigned_agent='s3_manager', team='engineering',
                          task_type='task', status='in_progress', current_session_id='growth-session-' + str(n),
                          brief='Private issue 2027 generated history')
        f.db.insert_task(task)
        command = dict(f.command, operation_key='growth-start-' + str(n))
        decision = _bytes(dict(action='workflow_start', workflows=[command]))
        result_id = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,decision_json,created_at) '
            'VALUES(?,?,?,?,?,?,?)', (task.id, task.assigned_agent, task.current_session_id, 'completed',
                'Synthetic history report. ' * 960, decision.decode(), task.created_at.isoformat())).lastrowid
        f.conn.commit()
        source = RetryClaim.from_task(task, result_row_id=result_id)
        captures = prepare_generic_batch(f.org, decision=decision, source=source)
        with f.org.workflow_authority.admission_writer(captures[0].authority) as writer:
            ids, = admit_batch_uncommitted(writer, f.db, org_slug=f.org.slug, source=source, decision=decision,
                captures=captures, authority=f.org.workflow_authority,
                remaining=GenericLimits(max_visits=3, max_events=8, max_recoveries=0, node_revisions={}))
        asyncio.run(cancel_task(task.id, CancelBody(rationale='Private finished history'), f.org))
        state = f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (ids.run_id,)).fetchone()[0]
        assert state == 'finished', state
        row = dict(f.conn.execute('SELECT * FROM task_results WHERE id=?', (result_id,)).fetchone())
        f.db.insert_audit_log(task.id, task.assigned_agent, 'completion_report',
                              completion_report_from_result_row(task.id, row).model_dump())
        if n + 1 in (4, 25, 100):
            print('CURVE', n + 1, json.dumps(measure(f.conn, f.org.slug)), flush=True)
            target = os.environ.get('WORKFLOW_HISTORY_OVERLAY')
            if target:
                overlay(Path(target), f.conn, n + 1, f.org.slug)
    return f


def run_cases(fixture):
    started = time.monotonic()
    ledger_cases()
    count = int(os.environ.get('WORKFLOW_HISTORY_STARTS', '4'))
    assert count in (4, 25, 100)
    with fixture(slug=os.environ.get('WORKFLOW_HISTORY_ORG', 'scratch'), layout='F') as f:
        generate(f, count)
        result = measure(f.conn, f.org.slug)
        assert result['runs'] == count
        # Reuse imports only settled totals, once for this original certificate.
        from runtime.infrastructure.workflow_schema_load import org_load_validation, read_workflow_schema_for_org_load, _current
        with org_load_validation(f.db, org_slug=f.org.slug):
            saved = read_workflow_schema_for_org_load(f.conn, expected_org_slug=f.org.slug)
            owner = _current.get()
            budget = _Budget()
            for _ in range(8):
                assert read_workflow_schema_for_org_load(f.conn, expected_org_slug=f.org.slug, budget=budget) is saved
            assert (owner.full_runs, owner.hits) == (1, 8), (owner.full_runs, owner.hits)
            assert _cost(budget)['bytes'] == saved[1].budget.consumed
        print('PASS generated finished runs and startup reuse one full/eight reused', count, flush=True)
        export = os.environ.get('WORKFLOW_HISTORY_EXPORT')
        if export:
            target = Path(export).resolve()
            assert target.is_relative_to(Path(os.environ['TMPDIR']).resolve())
            assert not target.exists()
            with sqlite3.connect(Path(f.db.db_path).resolve().as_uri() + '?mode=ro', uri=True) as source, sqlite3.connect(target) as dest:
                source.backup(dest)
            print('EXPORTED synthetic database', flush=True)
    print('CASE_SECONDS', round(time.monotonic() - started, 6), flush=True)


def read_cases(fixture):
    """Complete observations grow; writer/cancellation allowances stay finite."""
    from runtime.daemon.routes.identities import list_identities
    from runtime.identities.registry import refresh_names
    from runtime.infrastructure.workflow_schema import validate_workflow_schema
    from runtime.infrastructure.workflow_task_ownership import install_task_ownership
    from runtime.orchestrator.authority import POLICY_BY_TEAM, _server_evidence, run_authority_hook
    from runtime.workflows._read_exhaustion import exhausted
    from runtime.workflows.cutover import WorkflowCutoverError, WorkflowCutoverStore
    from runtime.workflows.sequential_control import validate_control_write

    with fixture(layout='F') as f:
        generate(f, 25)
        for startup in (False, True):
            result = measure(f.conn, f.org.slug, startup=startup)
            assert result['runs'] == 25, result
            print('PASS complete history record settlement', startup, json.dumps(result), flush=True)
        # Exercise the actual compatibility writer boundary, including cancel's
        # post-write validation (which does not request future headroom).
        for reserve in (False, True):
            try:
                validate_control_write(f.conn, org_slug=f.org.slug,
                    deadline=time.monotonic() + 5, reserve_cancellation=reserve)
            except (ValueError, sqlite3.Error) as exc:
                assert exhausted(exc), type(exc).__name__
            else:
                raise AssertionError('complete writer received record settlement')
            print('PASS compatibility writer keeps cumulative accounting', reserve, flush=True)
        assert len(read_sequential_history(f.conn, expected_org_slug=f.org.slug).run_ids) == 25

        store = WorkflowCutoverStore(f.db, org_slug=f.org.slug)
        before = f.conn.total_changes
        try:
            store.request(action='enable', operation_key='stale', expected_generation=99)
        except WorkflowCutoverError as exc:
            assert exhausted(exc)
            refusal = exc.code
        else:
            raise AssertionError('stale request accepted')
        try:
            projection = store.get()
        except WorkflowCutoverError as exc:
            raise AssertionError(f'25-run show refused: {exc.code}, writer: {refusal}') from exc
        assert (projection['state'], projection['generation']) == ('installed_legacy_only', 1)
        assert refusal == 'cutover_read_exhausted', refusal
        assert f.conn.total_changes == before and not f.conn.in_transaction
        print('PASS 25-run cutover show, distinct cumulative writer exhaustion, zero writes', flush=True)

        def schema():
            return validate_workflow_schema(f.conn, expected_org_slug=f.org.slug)

        def ownership():
            install_task_ownership(f.db, org_slug=f.org.slug)

        def evidence():
            return _server_evidence(f.org.orchestrator, f.source, 's3_manager',
                                    POLICY_BY_TEAM['engineering'], {})

        for operation in (store.recover_authorized, store.downgrade_preflight):
            try:
                operation()
            except WorkflowCutoverError as exc:
                assert exc.code == 'cutover_read_exhausted' and exhausted(exc)
            else:
                raise AssertionError(operation.__name__ + ' lost cumulative accounting')

        init = _ReadBudget.__init__
        def spent(self, *args, **kwargs):
            init(self, *args, **kwargs)
            self.traversed = self.traversal_limit

        with patch.object(_ReadBudget, '__init__', spent):
            for observe in (schema, ownership, evidence):
                try:
                    observe()
                except ValueError as exc:
                    assert exhausted(exc), observe.__name__
                else:
                    raise AssertionError(observe.__name__ + ' swallowed exhaustion')
            assert not refresh_names(f.org, install=True)
            assert list_identities(f.org).naming_diagnostic == 'naming_workflow_read_exhausted'
        assert schema() == 'F'
        ownership()
        assert refresh_names(f.org, install=True), f.org.naming_diagnostic
        assert f.conn.total_changes == before and not f.conn.in_transaction
        print('PASS 25-run schema, ownership, naming, typed exhaustion and cumulative recovery/downgrade', flush=True)

        # The hook still escalates, recording a capture failure before evaluation.
        result_id = f.conn.execute('SELECT id FROM task_results WHERE task_id=?', (f.source.id,)).fetchone()[0]
        with patch.object(_ReadBudget, '__init__', spent):
            assert run_authority_hook(f.org.orchestrator, f.source, 's3_manager',
                                      'Synthetic escalation', result_id) == 'escalate'
        outcomes = [row['payload'] for row in f.db.get_audit_logs(f.source.id)
                    if row['action'] == 'authority_hook']
        assert len(outcomes) == 1 and outcomes[0]['outcome'] == 'capture_failure'
        assert outcomes[0]['error'] == 'workflow_schema_read_exhausted'
        print('PASS legacy authority escalates with typed schema capture failure', flush=True)

        # Damage only the disposable fixture after the positive observation.
        f.conn.execute("UPDATE workflow_cutover_events SET event_digest=? WHERE event_seq=1", ('0' * 64,))
        f.conn.commit()
        try:
            store.get()
        except WorkflowCutoverError as exc:
            assert exc.code == 'cutover_storage_corrupt' and not exhausted(exc)
        else:
            raise AssertionError('cutover accepted a damaged install event')
        try:
            schema()
        except ValueError as exc:
            assert str(exc) == 'workflow_schema_marker_mismatch' and not exhausted(exc)
        else:
            raise AssertionError('schema accepted a damaged install event')
        print('PASS damaged cutover digest refused as corruption', flush=True)


def overlay(target: Path, generated: sqlite3.Connection, count: int, slug: str):
    """Append synthetic history to an existing task-private backup, without updates.

    Native INTEGER identities start at 1e9. Any existing different primary-key
    row refuses the import. Existing rows are never replaced, deleted or edited.
    """
    target = target.resolve(strict=True)
    assert target.is_relative_to(Path(os.environ['TMPDIR']).resolve())
    source_tasks = {'growth-source-' + str(n) for n in range(count)}
    run_rows = [dict(row) for row in generated.execute('SELECT * FROM workflow_seq_runs')
                if row['source_task_id'] in source_tasks]
    run_ids = {row['id'] for row in run_rows}
    tasks = source_tasks | {row['carrier_task_id'] for row in run_rows}
    tasks.update(row['task_id'] for row in generated.execute('SELECT * FROM workflow_seq_visits')
                 if row['run_id'] in run_ids)
    tables = ['tasks', 'task_results', 'audit_log', 'workflow_task_ownership', 'task_pause_controls']
    tables += [row[0] for row in generated.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name LIKE 'workflow_seq_%'")
               if row[0] != 'workflow_seq_schema_versions']
    with sqlite3.connect(target) as dest:
        dest.row_factory = sqlite3.Row
        dest.execute('PRAGMA foreign_keys=ON')
        dest.execute('BEGIN')
        dest.execute('PRAGMA defer_foreign_keys=ON')
        for table in tables:
            columns = list(generated.execute('PRAGMA table_info(' + table + ')'))
            names = [row[1] for row in columns]
            keys = [row[1] for row in sorted(columns, key=lambda row: row[5]) if row[5]]
            assert keys
            for row in generated.execute('SELECT * FROM ' + table):
                item = dict(row)
                if table == 'tasks' and item['id'] not in tasks:
                    continue
                if table in ('task_results', 'audit_log', 'workflow_task_ownership') and item['task_id'] not in tasks:
                    continue
                if table == 'task_pause_controls' and item['root_task_id'] not in tasks:
                    continue
                if 'run_id' in item and item['run_id'] not in run_ids:
                    continue
                if 'source_task_id' in item and item['source_task_id'] not in source_tasks:
                    continue
                if table == 'workflow_seq_runs' and item['id'] not in run_ids:
                    continue
                # Pinned synthetic definition/settings operation only; bundled
                # rows already present in the original backup stay untouched.
                if table in ('workflow_seq_definitions', 'workflow_seq_settings', 'workflow_seq_settings_operations') and not item['id'].startswith('s3-'):
                    continue
                where = ' AND '.join('"' + key + '" IS ?' for key in keys)
                existing = dest.execute('SELECT * FROM ' + table + ' WHERE ' + where, tuple(item[k] for k in keys)).fetchone()
                if existing is not None:
                    assert dict(existing) == item, 'synthetic primary-key collision'
                    continue
                dest.execute('INSERT INTO ' + table + '(' + ','.join('"' + name + '"' for name in names)
                             + ') VALUES(' + ','.join('?' for _ in names) + ')', tuple(item[name] for name in names))
        assert dest.execute('PRAGMA foreign_key_check').fetchone() is None
        dest.commit()
        result = measure(dest, slug)
    print('OVERLAY_CURVE', count, json.dumps(result), flush=True)
    return result


def damage_cases():
    """Selected real reader refusals among a synthetic hundred-run inventory."""
    path = Path(os.environ['WORKFLOW_HISTORY_DAMAGE']).resolve(strict=True)
    assert path.is_relative_to(Path(os.environ['TMPDIR']).resolve())
    from runtime.workflows.sequential_refusals import diagnostic
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        slug = conn.execute('SELECT org_slug FROM workflow_seq_runs LIMIT 1').fetchone()[0]
        for position in (0, 50, 99):
            task = 'growth-source-' + str(position)
            result = conn.execute('SELECT id,decision_json FROM task_results WHERE task_id=?', (task,)).fetchone()
            audit = conn.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='completion_report'", (task,)).fetchone()
            run = conn.execute('SELECT id,start_bytes FROM workflow_seq_runs WHERE source_task_id=?', (task,)).fetchone()
            for family in ('decision', 'audit', 'sequential'):
                for damage in ('corrupt', 'mismatch', 'duplicate', 'oversized'):
                    conn.execute('SAVEPOINT damage')
                    try:
                        if family == 'decision':
                            raw = result['decision_json']
                            if damage == 'corrupt': raw = raw[:-1]
                            elif damage == 'duplicate': raw = '{"action":"workflow_start",' + raw[1:]
                            elif damage == 'oversized': raw = '{"action":"workflow_start","padding":"' + 'x' * 1048576 + '"}'
                            else:
                                value = json.loads(raw); value['workflows'][0]['operation_key'] += '-different'; raw = json.dumps(value)
                            conn.execute('UPDATE task_results SET decision_json=? WHERE id=?', (raw, result['id']))
                        elif family == 'audit':
                            raw = audit['payload']
                            if damage == 'corrupt': raw = raw[:-1]
                            elif damage == 'duplicate': raw = '{"decision":null,' + raw[1:]
                            elif damage == 'oversized': raw = '{"decision":{"action":"workflow_start"},"padding":"' + 'x' * 1048576 + '"}'
                            else:
                                value = json.loads(raw); value['output_summary'] += 'mismatch'; raw = json.dumps(value)
                            conn.execute('UPDATE audit_log SET payload=? WHERE id=?', (raw, audit['id']))
                        else:
                            raw = run['start_bytes']
                            if damage == 'corrupt': raw = raw[:-1]
                            elif damage == 'duplicate': raw = b'{"format":"workflow-sequential-start@2",' + raw[1:]
                            elif damage == 'oversized': raw += b'x' * 1048576
                            else: raw = raw.replace(b'Private assignment goal', b'Different assignment goal')
                            # Same private corruption recipe as s6bdamage: restore
                            # all canonical triggers BEFORE the reader runs.
                            triggers = list(conn.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND tbl_name='workflow_seq_runs'"))
                            for name, _ in triggers: conn.execute('DROP TRIGGER "' + name + '"')
                            digest = __import__('hashlib').sha256(raw).hexdigest()
                            conn.execute('UPDATE workflow_seq_runs SET start_bytes=?,start_digest=? WHERE id=?', (raw, digest, run['id']))
                            for _, ddl in triggers: conn.execute(ddl)
                        try:
                            read_sequential_history(conn, expected_org_slug=slug, startup=True)
                        except (ValueError, sqlite3.Error) as exc:
                            cause = diagnostic(exc)
                            print('REFUSED', family, damage, position,
                                  cause.cause.value if cause else 'unclassified', flush=True)
                        else:
                            raise AssertionError('damaged record accepted: ' + family + '/' + damage)
                    finally:
                        conn.execute('ROLLBACK TO damage')
                        conn.execute('RELEASE damage')
        assert len(read_sequential_history(conn, expected_org_slug=slug, startup=True).run_ids) == 100
        print('PASS selected synthetic damage rolled back; all hundred originals readable', flush=True)


def caller_limit_cases():
    from runtime.infrastructure.workflow_coding_schema import _read_retained_coding
    from runtime.infrastructure.workflow_schema import _sequential_legacy_read
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.sequential_history import _read_layout, _sql_budget, _reserve_generic_cancellation
    from runtime.workflows.sequential_retained_absence import read_absent_retained_inventory
    path = Path(os.environ['WORKFLOW_HISTORY_DAMAGE']).resolve(strict=True)
    assert path.is_relative_to(Path(os.environ['TMPDIR']).resolve())
    def dimension(error):
        pending, seen = [error], set()
        while pending:
            item = pending.pop()
            if id(item) in seen: continue
            seen.add(id(item))
            if isinstance(item, ReadExhaustion): return item.dimension
            pending.extend(x for x in (item.__cause__, item.__context__) if x is not None)
        return None
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        slug = conn.execute('SELECT org_slug FROM workflow_seq_runs LIMIT 1').fetchone()[0]
        read_sequential_history(conn, expected_org_slug=slug, startup=True)
        _, metadata = _read_layout(conn, _ReadBudget(), _ReadBudget(), _ReadBudget())
        data = {table: [dict(row) for row in conn.execute('SELECT * FROM ' + table)]
                for table in metadata if table.startswith('workflow_seq_')}
        for caller in ('complete', 'absence'):
            for limit in ('bytes', 'rows', 'deadline'):
                budget = _Budget(consumed=_BYTE_LIMIT - 64) if limit == 'bytes' else _Budget(accepted_rows=8192 if limit == 'rows' else 0)
                clock = _ReadBudget(sql_limit=32000000)
                token = _sequential_legacy_read.set((conn, data))
                try:
                    with budget.startup_accounting(), _sql_budget(conn, clock):
                        if limit == 'deadline': clock.deadline = time.monotonic() - 1
                        if caller == 'complete':
                            _read_retained_coding(conn, expected_org_slug=slug, budget=budget)
                        else:
                            read_absent_retained_inventory(conn, metadata=metadata, data=data,
                                task_ids={'unrelated-probe'}, run_ids=set(), instance_ids=set(), result_ids=set(),
                                budget=budget, clock=clock)
                except (ValueError, sqlite3.Error) as exc:
                    assert dimension(exc) == limit, (caller, limit, type(exc).__name__, dimension(exc))
                    print('PASS caller exhaustion', caller, limit, flush=True)
                else: raise AssertionError('caller swallowed exhaustion: ' + caller + '/' + limit)
                finally:
                    _sequential_legacy_read.reset(token)
        conn.rollback()
    with sqlite3.connect(':memory:') as conn:
        budget = _ReadBudget()
        try:
            with budget.startup_accounting(), budget.record(), _sql_budget(conn, budget):
                conn.execute('WITH RECURSIVE n(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM n WHERE x<1000000) SELECT sum(x) FROM n').fetchone()
        except (ValueError, sqlite3.Error) as exc:
            assert dimension(exc) == 'sql'
        else: raise AssertionError('SQL allowance was ignored')
        try: budget.step()
        except ValueError as exc: assert dimension(exc) == 'sql'
        else: raise AssertionError('SQL-exhausted ledger became reusable')
        print('PASS unchanged SQL cap and sticky interrupted ledger', flush=True)
    # Compatibility summed-H primitive retains all four original ledgers.
    # D33 cap removal applies these same unchanged constants per eligible OWN read.
    for count in range(5):
        budget = _ReadBudget()
        runs = [dict(engine_version=2, state='running', id='run-' + str(n), source_task_id='source-' + str(n),
            source_principal='manager', source_session_id='session', carrier_task_id='carrier', active_visit_id=None)
            for n in range(count)]
        try:
            _reserve_generic_cancellation(dict(workflow_seq_runs=runs, workflow_seq_visits=[]), budget)
        except ValueError as exc:
            assert count == 4 and dimension(exc) == 'bytes'
        else:
            assert count <= 3 and budget.accepted_rows == 32 * count and budget.traversed == 4097 * count
            assert budget.sql_steps == 65536 * count and budget.consumed >= 16777216 * count
        print('PASS runtime original cancellation reserve', count, json.dumps(_cost(budget)), flush=True)
