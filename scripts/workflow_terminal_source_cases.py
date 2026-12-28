"""Terminal-source layout regressions in the existing private schema-shell venue."""
from __future__ import annotations

from contextlib import ExitStack
import json
import logging
from io import StringIO
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema import _execute_ddl, _install_foundation, _install_owner_indexes
from runtime.infrastructure.workflow_coding_schema import CANONICAL_WORKFLOW_CODING_DDL
from runtime.infrastructure.workflow_sequential_schema import sequential_ddl
from runtime.infrastructure.workflow_sequential_ownership import sequential_binding_view_ddl, sequential_ownership_ddl
from runtime.models import TaskRecord
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_history import _bytes, read_sequential_layout


def initialize_f_coding(path: Path, *, expected_org_slug: str, owner_indexed: bool = True) -> Database:
    """Literal historical F+Coding capsule, never a downgrade or live migration."""
    db = Database(path)
    with db.workflow_schema_transaction() as conn:
        _install_foundation(conn, expected_org_slug=expected_org_slug)
        _execute_ddl(conn, CANONICAL_WORKFLOW_CODING_DDL)
        if owner_indexed:
            _install_owner_indexes(conn, 'F', coding_extension=True, existing=frozenset())
        _execute_ddl(conn, sequential_ddl(2))
        conn.execute('INSERT INTO workflow_seq_schema_versions VALUES (2)')
        _execute_ddl(conn, sequential_ownership_ddl(2))
        conn.execute(sequential_binding_view_ddl('F', coding_extension=True))
    return db


def earlier_starts(f: Any) -> None:
    """Real unrelated admitted starts and their original completion-report audits.

    One 180-KiB native summary suffices: complete recognition copies/parses
    the audit and compares all sources on the unchanged shared 16-MiB allowance.
    Add audits last so preparation itself does not encounter the regression.
    """
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    saved = []
    for n in range(1):
        task = TaskRecord(id='earlier-' + str(n), assigned_agent=f.source.assigned_agent,
            team=f.source.team, status='in_progress', current_session_id='earlier-session-' + str(n),
            brief='Unrelated historical start')
        f.db.insert_task(task)
        command = dict(f.command, operation_key='earlier-start-' + str(n))
        decision = _bytes(dict(action='workflow_start', workflows=[command]))
        result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,output_summary,decision_json,created_at) '
            'VALUES(?,?,?,?,?,?,?)', (task.id, task.assigned_agent, task.current_session_id, 'completed',
                'Synthetic earlier summary. ' * 7200, decision.decode(), task.created_at.isoformat())).lastrowid
        f.conn.commit()
        claim = RetryClaim.from_task(task, result_row_id=result)
        captures = prepare_generic_batch(f.org, decision=decision, source=claim)
        with f.org.workflow_authority.admission_writer(captures[0].authority) as writer:
            admit_batch_uncommitted(writer, f.db, org_slug=f.org.slug, source=claim, decision=decision,
                captures=captures, authority=f.org.workflow_authority, remaining=f.remaining)
        row = dict(f.conn.execute('SELECT * FROM task_results WHERE id=?', (result,)).fetchone())
        saved.append((task, completion_report_from_result_row(task.id, row).model_dump()))
    for task, body in saved:
        f.db.insert_audit_log(task.id, task.assigned_agent, 'completion_report', body)


def snapshot(f: Any) -> tuple:
    return tuple(f.conn.iterdump())


def run_cases(fixture: Callable[..., Any], land: Callable[..., Any], page: Callable[..., Any],
              ordinary: Callable[..., Any], fenced: Callable[..., Any], damage_row: Callable[..., Any],
              finish: Callable[..., Any]) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.orchestrator.launch_refusals import settle_refusal
    from runtime.workflows.coding_start_history import _sequential_completion_audit
    from runtime.workflows.coding_authority_history import _BYTE_LIMIT

    for layout in ('F', 'J'):
        for damage in ('none', 'membership', 'task_drift', 'foreign_child'):
            with fixture(layout=layout, width=3) as f:
                # Keep original Held A and live B. A third, finished run supplies
                # the consumed receipt without dismissing A's pending Held wake.
                returned = f.batch_ids[2]
                finish(f, 2)
                f.batch_ids = f.batch_ids[:2]
                f.ids = f.batch_ids[0]
                f.org.orchestrator._sessions = f.org.sessions
                with f.db.coherent_read_view() as conn:
                    observed = read_sequential_layout(conn)
                assert (observed.document, observed.coding, observed.owner_indexed, observed.ownership,
                        observed.schema_version) == (layout, True, True, 2, 2), observed
                child = ordinary(f, parent=f.source.id, task_id='completed-ordinary',
                    decision=dict(action='done'))
                from runtime.orchestrator.orchestrator import completion_report_from_result_row
                from runtime.orchestrator.run_step import _consume_completion_report
                result = f.db.get_latest_task_result(child.id, child.assigned_agent, child.current_session_id)
                _consume_completion_report(f.org.orchestrator, child.id,
                    completion_report_from_result_row(child.id, result), result_row_id=result['id'])
                child = f.db.get_task(child.id)
                assert child.status == 'completed' and child.completed_at is not None
                f.conn.execute('UPDATE tasks SET current_session_id=? WHERE id=?', ('wait-after-hold', f.source.id))
                f.conn.commit()
                notifications = page(f, 'wait-after-hold', write=True)['notifications']
                assert notifications
                land(f, 'wait-after-hold', dict(action='workflow_wait', run_ids=[ids.run_id for ids in f.batch_ids],
                    consume_notifications=[n['notification_id'] for n in notifications if n['run_id'] == returned.run_id]))
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] > 0
                # Genuine refused preparation; no provider, process or systemd call.
                f.db.update_task(f.source.id, status='pending', block_kind=None)
                owner = TaskInvocation(f.org.orchestrator, f.db.get_task(f.source.id), f.source.assigned_agent,
                    'refused-preparation-session')
                owner.prepare()
                owner.failed_cleanup()
                assert settle_refusal(owner, OSError('synthetic refused launch'), prepared=True)
                source = f.db.get_task(f.source.id)
                assert source.status == 'failed' and 'launch_refused: unclosed_preparation' in source.note
                journal = f.db._task_pause_store.row_uncommitted('s5-parent')['journal']
                assert any(e['id'] == owner.identity and e['phase'] == 'unknown' for e in journal['entries'])
                earlier_starts(f)
                if damage == 'membership':
                    damage_row(f, 'workflow_seq_source_memberships',
                        'DELETE FROM workflow_seq_source_memberships WHERE run_id=?', (f.ids.run_id,))
                elif damage == 'foreign_child':
                    ordinary(f, parent=f.batch_ids[1].visit_task_id, task_id='live-foreign-child')
                before, source_before, child_before = snapshot(f), f.db.get_task(source.id), f.db.get_task(child.id)
                proofs = tuple(tuple(r) for r in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id'))
                with ExitStack() as stack:
                    # An actual changed row after read-only planning, before DML.
                    if damage == 'task_drift':
                        from runtime.workflows import sequential_mixed_cancel as cancel
                        unchanged = cancel._unchanged
                        def drift(conn: Any, history: Any, budget: Any) -> None:
                            conn.execute('PRAGMA query_only=OFF')
                            conn.execute("UPDATE tasks SET note='concurrent task drift' WHERE id=?", (source.id,))
                            unchanged(conn, history, budget)
                        stack.enter_context(patch.object(cancel, '_unchanged', side_effect=drift))
                    stack.enter_context(patch.object(f.org.orchestrator, '_run_agent', side_effect=AssertionError('executor forbidden')))
                    # Same publication sweep as the daemon's periodic path; no
                    # direct fence or manual cancellation command is invoked.
                    if damage == 'foreign_child':
                        import asyncio
                        from runtime.workflows.sequential_mixed_cancel import cancel_mixed
                        from runtime.orchestrator.run_step import _RootWorktreeTransitions
                        try:
                            asyncio.run(cancel_mixed(f.org, f.batch_ids[1].visit_task_id, cascade=False,
                                actor='founder', rationale='point stop with foreign child',
                                transitions=_RootWorktreeTransitions()))
                        except ValueError as exc:
                            assert str(exc) == 'sequential_cancellation_reconciliation_required', str(exc)
                        else:
                            raise AssertionError('point stop abandoned a live foreign child')
                    else:
                        f.org.orchestrator._workflow_continuation.rediscover(diagnostics=False)
                if damage == 'none':
                    for ids in f.batch_ids:
                        fenced(f, ids)
                    assert f.db.get_task(source.id) == source_before
                    assert f.db.get_task(child.id) == child_before
                    assert f.db._task_pause_store.row_uncommitted('s5-parent')['journal'] == journal
                    assert tuple(tuple(r) for r in f.conn.execute('SELECT * FROM workflow_seq_evidence ORDER BY id')) == proofs
                    # The original-owner disposition tail must stay targeted
                    # too; missing actual outer metadata remains unsettled.
                    from runtime.workflows.sequential_cancellation_tail import cancelled_owner_disposition_uncommitted
                    from runtime.workflows.sequential_history import _ReadBudget
                    visit = f.db.get_task(f.ids.visit_task_id)
                    original = TaskInvocation(f.org.orchestrator, visit, visit.assigned_agent,
                        visit.current_session_id, owner='sequential', workflow_dispatcher=f.dispatcher)
                    with f.db.coherent_read_view() as conn:
                        disposition = cancelled_owner_disposition_uncommitted(conn, f.org, original,
                            failed=False, cleanup=None, native_entry=None, close_disposition=None,
                            release_disposition=None, budget=_ReadBudget(), retained_budget=_Budget())
                    assert not disposition.settled, 'missing original outer metadata became clean'
                    stable = snapshot(f)
                    f.org.orchestrator._workflow_continuation.rediscover(diagnostics=False)
                    assert snapshot(f) == stable, 'second periodic tick changed durable state'
                else:
                    assert snapshot(f) == before, damage + ' refused without exact rollback'
                    assert f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (f.ids.run_id,)).fetchone()[0] == 'held'
                print('PASS periodic terminal source ' + layout + '+Coding ' + damage + ' (original unknown retained)', flush=True)

    # A positively unsupported indexed-layout variant remains complete-only.
    # Exercise the actual fence logger, not just the diagnostic helper.
    with fixture(layout='F-unindexed') as f:
        f.conn.execute("UPDATE tasks SET status='failed',block_kind=NULL WHERE id=?", (f.source.id,))
        f.conn.commit()
        earlier_starts(f)
        before = snapshot(f)
        messages = StringIO()
        handler = logging.StreamHandler(messages)
        logger = logging.getLogger('happyranch.workflows.sequential_settlement')
        logger.addHandler(handler)
        try:
            f.org.orchestrator._workflow_continuation.rediscover(diagnostics=False)
        finally:
            logger.removeHandler(handler)
        assert 'terminal_source_fence_refused cause=call_budget_exhausted journal_bytes=0' in messages.getvalue(), messages.getvalue()
        assert snapshot(f) == before, 'complete-only exhaustion changed durable state'
        print('PASS complete-only F fence log call_budget_exhausted; exact rollback', flush=True)

    from runtime.workflows.sequential_refusals import diagnostic

    # Both retained-reader callers must see the same failed reservation, even
    # when it did not debit the meter (reserve(0) cannot discover that refusal).
    body = dict(decision=dict(action='workflow_start', workflows=[]))
    for consumed in (_BYTE_LIMIT - 64, _BYTE_LIMIT):
        budget = _Budget(consumed=consumed)
        try:
            _sequential_completion_audit(dict(payload=json.dumps(body)), {}, budget)
        except ValueError as exc:
            cause = diagnostic(exc)
            assert cause is not None and cause.cause.value == 'call_budget_exhausted', (type(exc), cause)
        else:
            raise AssertionError('completion recognition swallowed original allowance exhaustion')
    print('PASS completion-audit refused reservation retains typed call_budget_exhausted', flush=True)

    # Unrelated starts must not be prepaid: one audit's cost stays flat as
    # history grows, and only its own task/agent source can match.
    with fixture(layout='F') as f:
        start = _bytes(dict(action='workflow_start', workflows=[f.command])).decode()

    def source(task_id: str, result_id: int, agent: str = 'manager') -> dict:
        return dict(id=result_id, task_id=task_id, agent=agent, session_id='session-' + task_id,
                    status='completed', output_summary='Synthetic summary. ' * 600,
                    decision_json=start,
                    confidence_score=90, created_at='2026-01-01T00:00:00+00:00')

    own = source('own', 1)
    payload = json.dumps(completion_report_from_result_row('own', own).model_dump())
    audit = dict(task_id='own', agent='manager', payload=payload)
    alone, crowded = _Budget(), _Budget()
    others = {n: source('other-' + str(n), n) for n in range(2, 66)}
    assert _sequential_completion_audit(audit, {1: own}, alone)
    assert _sequential_completion_audit(audit, {1: own, **others}, crowded)
    assert crowded.consumed == alone.consumed, (alone, crowded)
    assert crowded.traversed == alone.traversed + len(others), (alone, crowded)
    assert not _sequential_completion_audit(audit, others, _Budget())
    assert not _sequential_completion_audit(audit, {1: source('own', 1, 'other-agent')}, _Budget())
    assert not _sequential_completion_audit(audit, {1: own, 2: dict(own, id=2)}, _Budget())
    # A single initiator can submit several starts. Only the pinned source
    # can match, but its entire report must still agree, including ID types.
    pinned = dict(json.loads(payload), _result_row_id=1, _result_session_id=own['session_id'])
    repeated = {n: dict(own, id=n) for n in range(1, 65)}
    single, multiple = _Budget(), _Budget()
    exact = dict(audit, payload=json.dumps(pinned))
    assert _sequential_completion_audit(exact, {1: own}, single)
    assert _sequential_completion_audit(exact, repeated, multiple)
    assert multiple.consumed == single.consumed
    for change in (dict(_result_row_id=True), dict(_result_session_id='wrong'), dict(output_summary='changed')):
        assert not _sequential_completion_audit(dict(audit, payload=json.dumps(pinned | change)), repeated, _Budget())
    print('PASS completion-audit cost excludes unrelated workflow starts', flush=True)
