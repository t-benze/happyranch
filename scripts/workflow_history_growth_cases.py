"""Issue #2027 cases in the existing private schema-shell venue.

The generator uses real admission and cancel writers, without a provider or
listener. Exported databases are synthetic; overlay never rewrites existing rows.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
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
    retained = _Budget()
    started = time.monotonic()
    with patch.object(_ReadBudget, '__init__', created):
        result = read_sequential_history(conn, expected_org_slug=slug, retained_budget=retained,
                                         **({'startup': True} if startup else {}))
    return dict(runs=len(result.run_ids), seconds=time.monotonic() - started,
                retained=_cost(retained), ledgers=[_cost(item) for item in ledgers])


def ledger_cases():
    """Original hard record limits, sticky exhaustion and no new runtime credit."""
    for budget in (_Budget(), _ReadBudget()):
        initial = _cost(budget)
        with budget.startup_accounting():
            for _ in range(100):
                with budget.record():
                    _reserve(budget, 1000000)
                    budget.keep(512)
                    budget.candidate()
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
    for n in range(count):
        task = TaskRecord(id='growth-source-' + str(n), assigned_agent='s3_manager', team='engineering',
                          task_type='task', status='in_progress', current_session_id='growth-session-' + str(n),
                          brief='Private issue 2027 generated history')
        f.db.insert_task(task)
        command = dict(f.command, operation_key='growth-start-' + str(n))
        decision = _bytes(dict(action='workflow_start', workflows=[command]))
        result_id = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,decision_json,created_at) '
            'VALUES(?,?,?,?,?,?,?)', (task.id, task.assigned_agent, task.current_session_id, 'completed',
                'Synthetic history report. ' * 480, decision.decode(), task.created_at.isoformat())).lastrowid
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
    return f


def run_cases(fixture):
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
            with sqlite3.connect(target) as dest:
                f.conn.backup(dest)
            print('EXPORTED synthetic database', flush=True)
