"""Private worker-level cases for the schema shell's ordinary_return selector."""
from __future__ import annotations

import asyncio
import base64
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx

from runtime.daemon import runtimes
from runtime.daemon.__main__ import _initialize_runnable_startup, discover_completed_workflow_handoffs
from runtime.daemon.app import create_app, _wire_then_start_workers
from runtime.daemon.jobs_runner import attach_jobs_resume_main_loop
from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
from runtime.daemon.state import DaemonState
from runtime.infrastructure.db.tasks import Committed
from runtime.orchestrator import run_step
from runtime.orchestrator.active_authority_policy import load_session_policy_binding
from runtime.orchestrator.executor_binary_registry import set_binary, validate_binary
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.task_pause import discover_pause_work, eligible
from runtime.orchestrator.workflow_continuation import observation
from runtime.platform.macos_process_group import MacOSProcessGroupBackend
from runtime.runtime import RuntimeDir, port_file
from runtime.workflows import sequential_initiator
from runtime.workflows.recovery import classify_task
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget, prepare_layout_references
from runtime.workflows.sequential_settlement import sweep_sequential
from runtime.workflows.sequential_source_history import session_mode

MANAGER = 's3_manager'
WORKER = 's3_author'
API = '/api/v1/orgs/scratch/tasks'
OUTCOMES = dict(develop='produced', review='APPROVE', qa='PASS', finalize='merged')


RECOVERY_CASES = ('resume', 'pause', 'landed', 'unlaunched')


def run_cases(shell: dict, *, usage: bool = False) -> None:
    if '_return_phase' in shell:
        asyncio.run(_arm(shell, *shell['_return_phase']))
        return

    # No inherited event loop, trackers, open DB, lifetime lock or cursor on boot.
    # Feed the identical shell source and layout selector to each interpreter.
    child = """
import sys
from scripts.org_fence_test_support import guardian_test_scope
_return_phase = tuple(sys.argv[1:3])
del sys.argv[1:3]
with guardian_test_scope():
    exec(compile(sys.stdin.read(), '<stdin>', 'exec'))
"""
    flags = ['--pr2-classic'] if shell['pr2_classic'] else []
    failures = []
    groups = ([('resume',), ('pause',), ('landed',), ('unlaunched',), ('linked',), ('manager_return',)] if usage else
              [('ordinary',), ('intact',), ('periodic',), ('lose', 'boot')])
    for phases in groups:
        with tempfile.TemporaryDirectory(prefix='ordinary-return-') as scratch:
            for phase in phases:
                print('BEGIN ordinary return', phase, sys.executable, sys.version, flush=True)
                result = subprocess.run([sys.executable, '-c', child, phase, scratch,
                    *flags, '--sequential=ordinary_usage' if usage else '--sequential=ordinary_return'],
                    input=shell['schema_source'], text=True, env=dict(os.environ, HOME=scratch))
                if result.returncode:
                    failures.append((phase, result.returncode))
                    break
        # Keep every failure. Independent phases can still report their
        # observations, even when a positive control prevents a verdict.
    assert not failures, failures


def _initialize(shell: dict, home: Path, mode: str) -> None:
    runtime = RuntimeDir.init(home / 'runtime')
    runtimes.register(runtime.root)
    root = runtime.orgs_dir / 'scratch'
    shell['_seed_skeleton'](root, from_example=None)
    (root / 'org/config.yaml').write_text('reviewer_agents: []\n')
    (root / 'org/teams.yaml').write_text(
        'teams:\n  engineering:\n    manager: s3_manager\n    workers: [s3_author, s3_alt, s3_review]\n')
    for name in (MANAGER, WORKER, 's3_alt', 's3_review'):
        agent = shell['AgentDef'](name=name, team='engineering',
            role='manager' if name == MANAGER else 'worker', executor='codex', model='gpt-5-target',
            reasoning_effort='high', allow_rules=(), repos={}, enrolled_by=None, enrolled_at_task=None,
            model_provider='qa-private' if name == WORKER and mode in RECOVERY_CASES else None,
            enrolled_at=None, system_prompt='Private ordinary return test')
        (root / 'org/agents' / (name + '.md')).write_text(shell['render_agent_text'](agent))
    paths = shell['OrgPaths'](root)
    with closing(shell['initialize_fresh_org_database'](paths.db_path, expected_org_slug='scratch')) as db:
        shell['initialize_fresh_reviewer_agents'](paths, db)
    binary = home / 'private-codex'
    if mode == 'manager_return':
        # Exercise the actual built-in parser on a clean return. Only a digest
        # crosses back from the private executable, never the prompt.
        binary.write_text("""#!/usr/bin/env python3
import hashlib, json, sys
received = sys.stdin.buffer.read()
provider = '10000000-0000-4000-8000-000000000002'
if 'resume' in sys.argv:
    assert sys.argv[1:4] == ['exec', 'resume', provider]
    assert b'work already performed' in received and b'Do not continue implementation' in received
print(json.dumps(dict(type='thread.started', thread_id=provider)))
print(json.dumps(dict(type='turn.completed', received=hashlib.sha256(received).hexdigest())))
""")
    else:
        binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
    binary.chmod(0o700)
    set_binary('codex', validate_binary(str(binary)))
    (home / 'daemon.token').write_text('synthetic-setup-founder')
    port_file().write_text('43210')


async def _configure(shell: dict, f: Any) -> None:
    shell['schema2_routing_fixture'](f.db)
    for name in (MANAGER, WORKER, 's3_alt', 's3_review'):
        workspace = f.root / 'workspaces' / name
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / 'AGENTS.md').write_text('Private synthetic instructions.\n')
        (workspace / 'CLAUDE.md').symlink_to('AGENTS.md')
        marker = f.org.orchestrator._readiness_marker(workspace, 'codex')
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text('Private initialized workspace.\n')
    selector = f.db.ensure_authority_selector('engineering')
    f.db.create_and_activate_authority_policy_v2(dict(team='engineering', policy_id='return-policy',
        title='Private return', create_request_id='return-create', activation_request_id='return-activate',
        based_on_selector_id=selector.selector_id, expected_selector_id=selector.selector_id,
        action='bootstrap', what_to_escalate='Uncertain authority', what_not_to_escalate='Ordinary work'))
    f.coordinator.synchronize_all_dependencies()
    f.org.workflow_authority.publish_current(publisher='private-ordinary-return')
    save = shell['setup_command'](f, 'return-save')
    await shell['setup_put'](f, save)
    allowed = await shell['setup_put'](f, shell['setup_admission'](save, 'return-allow', 1))
    f.settings = {f.primary: allowed.json()['original']}


def _assessment(binding: dict, task_id: str, sid: str) -> dict:
    assert binding['mode'] == 'v2'
    keys = ('activation_id', 'contract_digest', 'contract_id', 'contract_version', 'executor_kind',
            'model_id', 'policy_digest', 'policy_version', 'provider_id', 'release_id')
    return dict({key: binding[key] for key in keys}, root_task_id=task_id,
        manager_session_id=sid, activation_epoch=binding['selector_epoch'],
        what_to_escalate=dict(applicability='does_not_apply', confidence=100, uncertainty_codes=[]),
        what_not_to_escalate=dict(applicability='applies', confidence=100, uncertainty_codes=[]))


async def _callback(shell: dict, f: Any, sid: str, prompt: str) -> None:
    task_id, agent = f.org.sessions.get_by_session(sid)
    task = f.db.get_task(task_id)
    assert task.current_session_id == sid and task.assigned_agent == agent
    with closing(sqlite3.connect(f.db_path.as_uri() + '?mode=ro', uri=True)) as reader:
        assert reader.execute('SELECT status,current_session_id,orchestration_step_count '
            'FROM tasks WHERE id=?', (task_id,)).fetchone() == ('in_progress', sid, task.orchestration_step_count)
    binding = load_session_policy_binding(db=f.db, task_id=task_id, agent_name=agent, session_id=sid)
    body = dict(agent=agent, session_id=sid, status='completed', confidence=80, output_summary='Private return')
    if f.mode == 'linked':
        assert agent == WORKER and task.dispatched_from_thread_id == 'THR-private'
        action = 'linked'
        body['decision'] = dict(action='done', summary='Private linked return')
    elif task_id == f.parent:
        assert task.team == 'engineering' and agent == MANAGER and task.block_kind is None
        body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        f.source = task
        action = f.actions.pop(0)
        if action == 'start':
            assert not f.snapshots and not f.deliveries
            body['decision'] = await shell['dr_compose'](f)
        elif action == 'wait':
            notice, = f.conn.execute('SELECT run_id,notification_id FROM workflow_seq_inbox')
            assert notice[1] in prompt
            body['decision'] = dict(action='workflow_wait', run_ids=[notice[0]], consume_notifications=[notice[1]])
        elif action == 'delegate':
            body['decision'] = dict(action='delegate', agent=WORKER, prompt='ordinary work')
        else:
            assert action == 'done' and task.orchestration_step_count == f.step + 1
            if f.phase != 'ordinary':
                assert sid not in f.snapshots and f.deliveries[sid][0] == f.previous
                assert classify_task(f.db, task_id, org_slug='scratch').kind == 'seq_source_wait_set'
                with f.db.coherent_read_view() as conn:
                    page = sequential_initiator.delivered_page(conn, task_id, agent, sid)
                assert page == dict(notifications=[], cursor=None)
                rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
                # The executor gets role_guidance as an indented block scalar.
                delivery = json.loads(rendered.splitlines()[0])
                assert delivery['page'] == page
                assert not delivery['ordinary_outstanding'] and not delivery['unfinished_runs']
            body['decision'] = dict(action='done', summary='Ordinary work complete')
    elif task_id in f.children:
        assert agent == WORKER and task.parent_task_id == f.parent
        action = 'child'
    else:
        visit, = f.conn.execute('SELECT * FROM workflow_seq_visits WHERE task_id=?', (task_id,))
        action = visit['node_id']
        assert binding is None and 'workflow-sequential-node-brief@2' in prompt
        assert (visit['principal'], visit['session_id'], visit['state']) == (agent, sid, 'running')
        run, = f.conn.execute('SELECT * FROM workflow_seq_runs')
        assert (run['active_visit_id'], run['progress']) == (visit['id'], 'executing')
        body['output_summary'] = shell['s4bytes'](dict(format='workflow-sequential-callback@2',
            outcome=OUTCOMES[action], content_base64=base64.b64encode(b'{"synthetic":true}').decode(),
            findings=[])).decode()
    if task_id == f.parent and f.phase != 'ordinary' and action != 'start':
        prior, staged = f.deliveries[sid]
        assert prior != sid and sid not in f.snapshots
        with f.db.coherent_read_view() as conn:
            committed = sequential_initiator.delivered_page(conn, task_id, agent, sid)
        rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
        delivered = json.loads(rendered.splitlines()[0])['page']
        canonical = [{k: v for k, v in item.items() if k not in ('run_number', 'display_id')}
                     for item in delivered['notifications']]
        assert dict(delivered, notifications=canonical) == committed
        assert staged == [item['notification_id'] for item in committed['notifications']]
    response = await f.client.post(API + '/' + task_id + '/completion', headers=f.auth, json=body)
    assert response.status_code == 200, (action, response.status_code)
    if action == 'start':
        assert f.snapshots == [sid] and not f.deliveries
    row, = f.conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? AND session_id=?',
        (task_id, agent, sid))
    assert type(row[0]) is int
    f.entries.append((action, task_id, sid, row[0]))
    print('ENTRY callback', action, task_id, agent, sid, task.orchestration_step_count, row[0], flush=True)


def _child_snapshot(shell: dict, f: Any, child: str, stage: str) -> tuple:
    # One independent committed view per observation. Close it before the
    # original consumer runs, including on an assertion failure.
    with shell['usage_reader'](f) as reader:
        reader.execute('BEGIN')
        # The ordinary completion report precedes recovery consumption.
        # A plain completion and a landed origin have no second writer.
        if stage == 'entry' or (stage == 'retired' and f.mode in ('ordinary', 'landed')):
            assert reader.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND action='completion_report'",
                                  (child,)).fetchone()[0] == 1
        reports = reader.execute(
            "SELECT id,task_id,agent,action,payload,timestamp FROM audit_log "
            "WHERE task_id=? AND action='completion_report' ORDER BY id", (child,)).fetchall()
        results = reader.execute(
            'SELECT id,typeof(id),agent,session_id,status,output_summary,* FROM task_results WHERE task_id=? ORDER BY id',
            (child,)).fetchall()
        ledger = reader.execute(
            'SELECT agent,origin_session_id,recovery_session_id,accepted_result_session_id,'
            'accepted_result_id,typeof(accepted_result_id),state FROM task_completion_recoveries WHERE task_id=?',
            (child,)).fetchall()
        task = reader.execute('SELECT assigned_agent,current_session_id,status FROM tasks WHERE id=?',
                              (child,)).fetchone()
    print('A7 raw', f.mode, stage, 'reports', len(reports), 'results', len(results),
          'claims', len(ledger), 'task', task[2], flush=True)
    return reports, results, ledger, task


def _check_consumption(f: Any, child: str) -> None:
    (arguments, before, changed, after), = f.consumptions
    _, task, sid, result_id = f.entries[-1]
    assert task == child and type(result_id) is int and f.launches == [f.origin, sid]
    assert changed is True and f.committed == after
    assert (arguments['task_id'], arguments['agent'], arguments['session_id'],
            arguments['result_row_id']) == (child, WORKER, sid, result_id)
    assert type(arguments['result_row_id']) is int
    expected = dict(task_id=child, agent=WORKER, status='completed', confidence=80,
                    output_summary='Private return', verdict=None, decision=None,
                    manager_self_evaluation=None, risks_flagged=[], dependencies=[],
                    suggested_reviewer_focus=[], output_dir=None, waiting_on_job_ids=[], local_ci=None)
    assert arguments['completion_payload'] == expected
    result, = f.accepted[1]
    assert result[:6] == (result_id, 'integer', WORKER, sid, 'completed', 'Private return')
    assert not f.accepted[0]
    for snapshot, state, status in ((f.accepted, 'callback_accepted', 'in_progress'),
                                    (before, 'callback_accepted', 'in_progress'),
                                    (after, 'callback_consumed', 'completed')):
        reports, results, ledger, binding = snapshot
        assert results == [result]
        assert ledger == [(WORKER, f.origin, sid, sid, result_id, 'integer', state)]
        assert binding == (WORKER, sid, status)
    # One ordinary report is already durable. The transaction must preserve
    # its exact row and append exactly one more with the completed transition.
    assert len(after[0]) - len(before[0]) == 1
    prior, = before[0]
    preserved, appended = after[0]
    assert prior == preserved and prior[0] < appended[0]
    for audit in after[0]:
        assert type(audit[0]) is int and audit[1:4] == (child, WORKER, 'completion_report')
        assert json.loads(audit[4]) == expected
    print('A7 checked ordinary/consumption', f.mode, len(before[0]), len(after[0]) - len(before[0]), flush=True)


def _instrument(stack: ExitStack, shell: dict, f: Any) -> None:
    from runtime.orchestrator.executors import _run_command
    loop = asyncio.get_running_loop()
    queue = f.queue
    get, consume, put = queue._queue.get, queue._consume, queue._queue._put
    delegate = f.db.try_delegate
    snapshot = sequential_initiator.snapshot_delivery
    admission = sequential_initiator.admission_delivery
    f.deliveries = {}
    f.permits = asyncio.Semaphore(0)
    f.retired = asyncio.Queue()
    f.errors = []
    f.takes = []
    f.puts = []
    f.drop = False
    f.launches = []
    f.returns = []
    f.consumptions = []
    consume_recovery = f.db.consume_accepted_completed_task_completion_recovery

    def observe_recovery(**kwargs: Any) -> bool:
        child = kwargs['task_id']
        before = _child_snapshot(shell, f, child, 'entry')
        changed = consume_recovery(**kwargs)
        after = _child_snapshot(shell, f, child, 'exit')
        f.consumptions.append((kwargs, before, changed, after))
        return changed

    stack.enter_context(patch.object(f.db, 'consume_accepted_completed_task_completion_recovery', observe_recovery))
    if f.phase != 'ordinary':
        read_audit = f.db.terminal_worktree_raw_audit

        def observe_closure(task_id: str) -> list[dict]:
            if task_id == getattr(f, 'parent', None):
                count, size = f.conn.execute(
                    'SELECT count(*),sum(length(CAST(payload AS BLOB))) FROM audit_log WHERE task_id=?',
                    (task_id,)).fetchone()
                print('Closure rows/bytes', f.mode, count, size, flush=True)
            return read_audit(task_id)

        stack.enter_context(patch.object(f.db, 'terminal_worktree_raw_audit', observe_closure))

    async def gated_get() -> tuple:
        await f.permits.acquire()
        item = await get()
        f.takes.append(item[1])
        return item

    def trace_put(item: tuple) -> None:
        put(item)
        f.puts.append(item[1])

    async def dispatch(dispatcher: Any, item: tuple) -> None:
        if f.drop:
            # A single lost handoff, strictly after tracked removal and before
            # native submission. Never replace the lost item from the fixture.
            f.drop = False
            queue._queue.task_done()
        else:
            await consume(dispatcher, item)
        f.retired.put_nowait(item[1])

    def spawn(*args: Any, **kwargs: Any) -> Any:
        outcome = delegate(*args, **kwargs)
        assert isinstance(outcome, Committed)
        f.children.extend(outcome.child_ids)
        return outcome

    def observe_snapshot(conn: Any, parent: str, agent: str, sid: str, **kwargs: Any) -> Any:
        assert conn.in_transaction
        result = snapshot(conn, parent, agent, sid, **kwargs)
        assert not f.snapshots and not result['notifications']
        f.snapshots.append(sid)
        return result

    @contextmanager
    def observe_admission(conn: Any, predecessor: Any, agent: str, sid: str):
        assert conn.in_transaction and predecessor.id == f.parent and agent == MANAGER
        assert sid not in f.deliveries and sid != predecessor.current_session_id
        with admission(conn, predecessor, agent, sid):
            assert f.db.get_task(f.parent) == predecessor
            keys = [row[0] for row in conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                'WHERE initiator_task_id=? AND session_id=? ORDER BY notification_id', (f.parent, sid))]
            yield
        assert conn.in_transaction and f.db.get_task(f.parent).current_session_id == sid
        f.deliveries[sid] = (predecessor.current_session_id, keys)

    def provider(cmd: Any, workspace: Path, session_id: str, timeout_seconds: int, **kwargs: Any) -> ExecutorResult:
        from runtime.adapters.codex import CodexAdapter
        from runtime.orchestrator.executors import CodexExecutor
        try:
            task, agent = f.org.sessions.get_by_session(session_id)
            linked = f.mode == 'linked'
            worker = f.phase == 'ordinary' and (task in f.children or linked)
            recovery = f.org.sessions.is_recovery_session(task, agent, session_id)
            usage = None
            if f.mode == 'manager_return' and f.snapshots:
                assert task == f.parent and agent == MANAGER
                dispatch = kwargs['task_dispatch']
                assert dispatch.profile.kind == 'builtin' and type(dispatch.executor) is CodexExecutor
                assert type(dispatch.adapter) is CodexAdapter and tuple(cmd) == dispatch.argv
                assert Path(cmd[0]) == Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-codex'
                assert tuple(kwargs['running'].process.args) == dispatch.argv
                prompt = kwargs['input_text']
                result = _run_command(cmd, workspace, session_id, timeout_seconds, **kwargs)
                assert result.provider_launched and result.returncode == 0 and result.success
                assert result.agent_session_id == f.provider_id
                assert hashlib.sha256(prompt.encode()).hexdigest() in result.stdout_tail
                assert session_id in prompt and '=== BLOCKED-JOBS-RESULTS (system) ===' not in prompt
                assert ('resume' in cmd) == recovery
                f.launches.append(session_id)
                asyncio.run_coroutine_threadsafe(
                    _manager_report(f, session_id, prompt, recovery), loop).result(20)
                return result
            if worker:
                dispatch = kwargs['task_dispatch']
                assert dispatch.profile.kind == 'builtin' and type(dispatch.executor) is CodexExecutor
                assert type(dispatch.adapter) is CodexAdapter and dispatch.profile.name == 'codex'
                process = kwargs['running'].process
                assert tuple(process.args) == tuple(cmd) == dispatch.argv
                assert Path(cmd[0]) == Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-codex'
                assert cmd[1] == 'exec' and 'gpt-5-target' in cmd
                selection = 'qa-private' if f.mode in RECOVERY_CASES else None
                assert dispatch.selection.requested_model_provider == selection
                assert [v for v in cmd if v.startswith('model_provider=')] == (
                    ['model_provider="qa-private"'] if selection else [])
                f.processes.append(process)
                f.launches.append(session_id)
                usage = shell['usage_supply'](f, task, agent, session_id, 'H' if recovery else 'F',
                    purpose='unattributed' if recovery else 'manager_decision' if linked else 'worker_execution',
                    thread='THR-private' if linked else None)
                if recovery:
                    assert cmd[1:4] == ['exec', 'resume', f.provider_id]
                    assert f.mode in ('resume', 'pause') and f.origin != session_id
                    print('A7 attempts at recovery', f.mode, len(f.attempts), flush=True)
                    assert len(f.attempts) == 1 and f.db.get_task(task).orchestration_step_count == f.child_step
                    if f.mode == 'pause':
                        assert session_id == f.reserved
                    with shell['usage_reader'](f) as reader:
                        claim, = reader.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,'
                            'claimed_at,expires_at,state,accepted_result_id FROM task_completion_recoveries WHERE task_id=?',
                            (task,))
                        assert claim[:3] == (f.origin, session_id, f.provider_id) and claim[5:] == ('claimed', None)
                        assert (datetime.fromisoformat(claim[4]) - datetime.fromisoformat(claim[3])).total_seconds() == 120
                elif f.mode in RECOVERY_CASES:
                    assert not hasattr(f, 'origin') and 'resume' not in cmd
                    f.origin = session_id
                    f.child_step = f.db.get_task(task).orchestration_step_count
                    original = ExecutorResult(success=True, duration_seconds=7, session_id=session_id,
                        agent_session_id=f.provider_id, returncode=0, token_usage=usage,
                        provider_launched=f.mode != 'unlaunched')
                    f.returns.append(original)
                    return original
            pending = asyncio.run_coroutine_threadsafe(
                _callback(shell, f, session_id, kwargs['input_text']), loop)
            pending.result(timeout=20)
            if recovery:
                f.accepted = _child_snapshot(shell, f, task, 'accepted')
                with shell['usage_reader'](f) as reader:
                    assert reader.execute('SELECT state,accepted_result_id FROM task_completion_recoveries '
                        'WHERE recovery_session_id=?', (session_id,)).fetchone() == ('callback_accepted', f.entries[-1][3])
        except BaseException as exc:
            f.errors.append(exc)
            raise
        return ExecutorResult(success=True, duration_seconds=0, session_id=session_id, returncode=0,
                              token_usage=usage, provider_launched=worker)

    stack.enter_context(shell['usage_watch'](f))
    stack.enter_context(patch.object(queue._queue, 'get', gated_get))
    stack.enter_context(patch.object(queue._queue, '_put', trace_put))
    stack.enter_context(patch.object(queue, '_consume', dispatch))
    stack.enter_context(patch.object(f.db, 'try_delegate', spawn))
    stack.enter_context(patch.object(sequential_initiator, 'snapshot_delivery', observe_snapshot))
    stack.enter_context(patch.object(sequential_initiator, 'admission_delivery', observe_admission))
    stack.enter_context(patch('runtime.orchestrator.executors._run_command', provider))
    f.child_wake = stack.enter_context(patch.object(run_step, '_enqueue_parent_if_waiting',
        wraps=run_step._enqueue_parent_if_waiting))
    f.publish = stack.enter_context(patch.object(run_step, '_enqueue_task_generation_aware',
        wraps=run_step._enqueue_task_generation_aware))
    continuation = f.org.orchestrator._workflow_continuation
    f.wake = stack.enter_context(patch.object(continuation, 'wake', wraps=continuation.wake))


def _idle(f: Any) -> None:
    f.queue.assert_native_idle()
    assert not f.queue._admission_reservations and not f.queue._native_publication_puts
    assert not f.org.sessions.iter_active()
    assert not f.db._task_pause_store._live


async def _advance(f: Any, action: str, *, drop: bool = False) -> None:
    queue = f.queue
    assert queue._queue.qsize() == 1, (action, f.puts, f.takes)
    before = len(f.entries)
    f.drop = drop
    f.permits.release()
    task_id = await asyncio.wait_for(f.retired.get(), 45)
    if f.errors:
        raise f.errors[0]
    _idle(f)
    assert len(f.entries) == before + int(not drop), (action, task_id, f.db.get_task(task_id).status)
    if drop:
        assert task_id == (f.ids.visit_task_id if f.mode == 'manager_return' else f.parent)
        return
    actual, owner, sid, result_id = f.entries[-1]
    assert (actual, owner) == (action, task_id)
    if action in OUTCOMES:
        visit, = f.conn.execute('SELECT id,state,result_id FROM workflow_seq_visits WHERE task_id=?', (task_id,))
        assert tuple(visit)[1:] == ('completed', result_id)
        evidence = {row[0]: json.loads(row[1]) for row in f.conn.execute(
            'SELECT kind,evidence_bytes FROM workflow_seq_evidence WHERE visit_id=?', (visit[0],))}
        outer, terminal = evidence['outer'], evidence['terminal']
        assert outer['positive'] and outer['close_removed'] and outer['release_removed']
        assert terminal['receipt']['quiescent'] and terminal['classification'] == 'success'
        assert outer['invocation_id'] == terminal['invocation_id']
        assert outer['session_id'] == terminal['session_id'] == sid


async def _drained(f: Any) -> None:
    await asyncio.wait_for(f.queue._queue.join(), 5)
    _idle(f)
    assert not f.queue._pending_counts and not f.queue._queue.qsize()
    assert f.puts == f.takes, (f.puts, f.takes)
    # A retired worker and an empty live tracker can still leave a durable
    # unknown after outer cleanup. Require the original producers to be clear.
    with f.db.coherent_read_view() as conn:
        control = f.db._task_pause_store.row_uncommitted(f.parent)
        assert control is not None
        retained = [(entry['task_id'], entry['phase']) for entry in control['journal']['entries']]
        rows, size = conn.execute(
            'SELECT count(*),sum(length(CAST(payload AS BLOB))) FROM audit_log WHERE task_id=?',
            (f.parent,)).fetchone()
        if retained:
            print('Root audit counts', dict(conn.execute(
                'SELECT action,count(*) FROM audit_log WHERE task_id=? GROUP BY action',
                (f.parent,)).fetchall()), flush=True)
    print('DRAIN', f.phase, 'root audit rows/bytes', rows, size, 'retained', retained, flush=True)
    assert not retained


def _parked(f: Any) -> None:
    task = f.db.get_task(f.parent)
    assert (task.status.value, task.block_kind.value, task.assigned_agent, task.team,
            task.orchestration_step_count, task.current_session_id) == (
                'in_progress', 'delegated', MANAGER, 'engineering', f.step, f.previous)
    assert f.db.get_task(f.children[0]).status.value == 'completed'
    value = observation(f.db, f.parent)
    assert value['disposition'] == 'pending' and not value['pending'] and not value['has_unfinished']
    assert not value['ordinary_outstanding'] and value['continuation_result_id'] is None
    assert eligible(f.org.orchestrator, task)
    assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 1


async def _linked(shell: dict, f: Any) -> None:
    from runtime.models import ThreadInvocationPurpose, ThreadRecord
    await _configure(shell, f)
    thread = 'THR-private'
    f.db.insert_thread(ThreadRecord(id=thread, subject='Private linked usage'))
    assert f.db.add_thread_participant(thread, WORKER, added_by='founder')
    reply = f.db.mint_thread_invocation(thread_id=thread, agent_name=WORKER, triggering_seq=0,
                                        purpose=ThreadInvocationPurpose.REPLY)
    response = await f.client.post('/api/v1/orgs/scratch/threads/' + thread + '/dispatch', headers=f.auth,
        json=dict(thread_id=thread, dispatcher=WORKER, invocation_token=reply.invocation_token, brief='Private work'))
    assert response.status_code == 200, response.status_code
    f.parent = response.json()['task_id']
    assert f.db.get_task(f.parent).dispatched_from_thread_id == thread
    assert f.conn.execute("SELECT 1 FROM thread_messages WHERE thread_id=? AND seq=? AND kind='system'",
        (thread, response.json()['system_message_seq'])).fetchone()
    await _advance(f, 'linked')
    assert f.db.get_task(f.parent).status.value == 'completed'
    assert f.conn.execute("SELECT count(*) FROM thread_invocations WHERE thread_id=? AND purpose='task_followup'",
        (thread,)).fetchone()[0] == 1
    shell['check_usage'](f, 'A7 linked')


async def _defer(shell: dict, f: Any, child: str) -> None:
    loop = asyncio.get_running_loop()
    store = f.db._task_pause_store
    writer = store.writer

    async def control(action: str, generation: int) -> None:
        response = await f.client.post(API + '/' + f.parent + '/' + action, headers=f.auth,
                                       json=dict(expected_generation=generation))
        assert response.status_code == 200 and response.json()['changed'], response.status_code

    @contextmanager
    def gate(*args, **kwargs):
        with writer(*args, **kwargs) as pair:
            yield pair
            row = pair[1]
            pause = row and kwargs.get('admission') and any(e['task_id'] == child and
                e['phase'] == 'recovery_deferred' for e in row['journal']['entries'])
        # The journal write has committed and released its locks.
        if pause and not hasattr(f, 'paused'):
            invocation = kwargs['invocation']
            assert invocation.owner == 'recovery' and not f.db._lock._is_owned()
            assert invocation.move_reservation.session_id == invocation.session_id != f.origin
            f.paused = True
            asyncio.run_coroutine_threadsafe(control('pause', row['generation']), loop).result(10)

    with patch.object(store, 'writer', gate):
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 45) == child
    if f.errors:
        raise f.errors[0]
    _idle(f)
    with f.db.coherent_read_view():
        row = store.row_uncommitted(f.parent)
    assert row['held'] and not shell['s6queue'](f)
    entry, = [e for e in row['journal']['entries'] if e['task_id'] == child]
    proof = entry['context']['recovery_return']
    f.reserved = proof['recovery_session_id']
    assert entry['phase'] == 'recovery_deferred' and entry['session_id'] == f.reserved != f.origin
    from runtime.orchestrator.task_pause import fingerprint
    current = f.db.get_task(child)
    assert entry['owner'] == 'recovery' and entry['fingerprint'] == fingerprint(current)
    assert current.current_session_id == f.origin and f.launches == [f.origin]
    assert not f.db.get_latest_task_result(child, WORKER, f.origin)
    assert type(proof['selection_version']) is int
    assert proof == dict(origin_session_id=f.origin, provider_session_id=f.provider_id,
        recovery_session_id=f.reserved, duration_seconds=7, deadline_at=None, selection_version=2,
        origin_executor='codex', requested_model_provider='qa-private')
    assert not f.conn.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (child,)).fetchone()
    print('A7 attempts at deferral', f.mode, len(f.attempts), flush=True)
    assert len(f.attempts) == 1
    shell['check_usage'](f, 'A7 deferred ' + f.mode)
    if f.mode == 'landed':
        assert f.db.admit_task_completion_callback(task_id=child, agent=WORKER, session_id=f.origin,
            output_summary='Already landed', confidence_score=80)
        with shell['usage_reader'](f) as reader:
            reader.execute('BEGIN')
            landed, = reader.execute('SELECT id,typeof(id),agent,session_id,status FROM task_results WHERE task_id=?',
                                     (child,))
            f.landed = landed[0]
            assert type(f.landed) is int and landed[1:] == ('integer', WORKER, f.origin, 'completed')
            assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                                  (f.parent,)).fetchone() == (1, row['generation'])
        f.admitted = _child_snapshot(shell, f, child, 'landed')
        assert not f.admitted[0] and not f.admitted[2]
        # A landed child can also make the parent eligible. Consume it
        # while held, before Resume is allowed to publish the parent.
        owner = entry['owner_identity']
        with patch.object(f.queue, 'enqueue_if_absent', wraps=f.queue.enqueue_if_absent) as discovered:
            await discover_pause_work(f.org, f.queue)
            discovered.assert_any_call('scratch', child, metadata=owner)
        assert shell['s6queue'](f) == [child]
        assert f.queue._queue._queue[0] == ('scratch', child, owner)
        assert f.queue._pending_counts[('scratch', child)] == 1
        await _without_callback(f, child)
        print('A7 held adoption parent puts/pending', f.puts.count(f.parent),
              f.queue._pending_counts[('scratch', f.parent)], flush=True)
        assert f.takes[-1] == child and f.takes.count(child) == 2
        assert shell['s6queue'](f) == [f.parent]
        assert [c.args[1] for c in f.publish.call_args_list] == [f.parent]
        assert f.db.get_task(f.parent).current_session_id == f.previous
        with shell['usage_reader'](f) as reader:
            assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                                  (f.parent,)).fetchone() == (1, row['generation'])
        assert f.db.get_latest_task_result(child, WORKER, f.origin)['id'] == f.landed
        assert f.db.get_task(child).status.value == 'completed' and f.launches == [f.origin]
    from runtime.orchestrator import authority
    expected = f.parent if f.mode == 'landed' else child
    with patch.object(authority, 'enqueue_task_generation_aware',
                      wraps=authority.enqueue_task_generation_aware) as published:
        prior_puts = len(f.puts)
        await control('resume', row['generation'])
        targets = [call.args[3] for call in published.call_args_list]
        print('A7 resume', f.mode, 'publications', len(targets), 'new puts', len(f.puts) - prior_puts, flush=True)
        if f.mode == 'landed':
            # The child consumer already published this parent. Resume must
            # coalesce it, without entering the generation publisher again.
            assert not targets and len(f.puts) == prior_puts
        else:
            assert targets == [child] and f.puts[prior_puts:] == [child]
            assert published.call_args.kwargs['metadata'] == entry['owner_identity']
    with shell['usage_reader'](f) as reader:
        assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                              (f.parent,)).fetchone() == (0, row['generation'] + 1)
    assert shell['s6queue'](f) == [expected] and f.puts[-1] == expected
    assert f.queue._pending_counts[('scratch', expected)] == 1


async def _without_callback(f: Any, child: str) -> None:
    before = len(f.entries)
    f.permits.release()
    assert await asyncio.wait_for(f.retired.get(), 45) == child
    if f.errors:
        raise f.errors[0]
    assert len(f.entries) == before
    _idle(f)


async def _manager_report(f: Any, sid: str, prompt: str, recovery: bool) -> None:
    from scripts.workflow_source_page_cases import report_failure
    task = f.db.get_task(f.parent)
    assert task.current_session_id == sid and task.orchestration_step_count == f.step
    with f.db.coherent_read_view() as conn:
        page = sequential_initiator.delivered_page(conn, f.parent, MANAGER, sid)
        assert not conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications').fetchone()
    notice, = page['notifications']
    key = notice['notification_id']
    assert notice['run_id'] == f.ids.run_id and notice['cause'] == 'Shutdown unconfirmed'
    assert page['cursor'] == key
    if not recovery:
        assert f.deliveries == {sid: (f.snapshots[0], [key])}
        rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
        item, = json.loads(rendered.splitlines()[0])['page']['notifications']
        assert {k: v for k, v in item.items() if k not in ('run_number', 'display_id')} == notice
        f.notice, f.origin = notice, sid
        f.progress = await report_failure(f, sid, notice)
        assert f.db.get_latest_task_result(f.parent, MANAGER, sid) is None
        return  # clean exit with progress but no completion

    assert notice == f.notice and f.deliveries[sid] == (f.origin, [key])
    assert f.launches == [f.origin, sid] and sid != f.origin
    assert f.db.get_latest_task_result(f.parent, MANAGER, f.origin) is None
    assert 'Your previous turn ended without a HappyRanch completion callback' in prompt
    assert 'Workflow events (stored delivery for this session)' not in prompt
    claim, = f.conn.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,'
        'claimed_at,expires_at,state,accepted_result_id FROM task_completion_recoveries WHERE task_id=?', (f.parent,))
    assert tuple(claim[:3]) == (f.origin, sid, f.provider_id) and tuple(claim[5:]) == ('claimed', None)
    assert (datetime.fromisoformat(claim[4]) - datetime.fromisoformat(claim[3])).total_seconds() == 120
    binding = load_session_policy_binding(db=f.db, task_id=f.parent, agent_name=MANAGER, session_id=sid)
    body = dict(agent=MANAGER, session_id=sid, status='completed', confidence=80,
                output_summary='Previously reported shutdown uncertainty and held conflicting work.',
                manager_self_evaluation=_assessment(binding, f.parent, sid))
    path = API + '/' + f.parent + '/completion'
    denied = await f.client.post(path, headers=f.auth, json=dict(body,
        decision=dict(action='delegate', agent=WORKER, prompt='new work')))
    assert denied.status_code == 403 and denied.json()['detail']['code'] == 'recovery_purpose_forbidden'
    assert f.db.get_latest_task_result(f.parent, MANAGER, sid) is None
    f.wait = dict(action='workflow_wait', run_ids=[f.ids.run_id], consume_notifications=[key])
    response = await f.client.post(path, headers=f.auth, json=dict(body, decision=f.wait))
    assert response.status_code == 200
    f.result = f.db.get_latest_task_result(f.parent, MANAGER, sid)
    f.entries.append(('recover', f.parent, sid, f.result['id']))


async def _manager_return(shell: dict, f: Any) -> None:
    """Use S6b's private visit setup and the ordinary worker for both manager turns."""
    from runtime.orchestrator.task_pause import DeferredRootPause, TaskInvocation
    from runtime.workflows import sequential_cancel_clock as clocks
    from scripts.workflow_source_page_cases import check_failure_receipt
    run, = f.conn.execute('SELECT * FROM workflow_seq_runs')
    f.ids = shell['dr_ids'](f, run)
    f.batch_ids = (f.ids,)
    await _advance(f, 'visit', drop=True)
    shell['s6blaunch'](f, 0)
    start = time.time_ns() // 1000
    assert (await shell['founder_cancel_task'](f.ids.carrier_task_id,
        shell['CancelBody'](rationale='private stop'), f.org))['ok']
    upper = json.loads(shell['s6bclock'](f, f.ids, start)[1])['upper']
    due = dict(upper, elapsed_us=upper['elapsed_us']+60000000, utc_us=upper['utc_us']+60000000)
    with patch.object(clocks, '_sample', return_value=due):
        await asyncio.to_thread(f.org.orchestrator._workflow_continuation.wake, f.parent)
    f.step = f.db.get_task(f.parent).orchestration_step_count + 1
    commit = TaskInvocation._commit_local
    interrupted = []

    def check_bind(inv: Any, ctx: Any = None) -> bool:
        if inv.owner == 'recovery' and not inv.admitted:
            assert inv.recovery_proof['origin_session_id'] == f.origin
            assert inv.recovery_proof['provider_session_id'] == f.provider_id
            assert inv.recovery_proof['origin_executor'] == 'codex'
            assert not interrupted
            claim = f.db._claim_task_completion_recovery_uncommitted
            def competing(**kwargs: Any) -> bool:
                # Writer fault only. The origin row and staged page must both
                # roll back when the real claim sees an existing result.
                f.db._insert_task_result(f.parent, MANAGER, f.origin, 'Late original', 80)
                return claim(**kwargs)
            try:
                with patch.object(f.db, '_claim_task_completion_recovery_uncommitted', competing):
                    commit(inv, ctx)
            except DeferredRootPause as exc:
                assert str(exc) == 'completion recovery no longer eligible'
            else:
                raise AssertionError('recovery overtook original result')
            assert not inv.admitted and inv.recovery_deadline is None
            assert f.db.get_latest_task_result(f.parent, MANAGER, f.origin) is None
            assert inv.session_id not in f.deliveries
            def abort() -> None:
                assert f.db.get_task(f.parent).current_session_id == inv.session_id
                assert f.deliveries[inv.session_id] == (f.origin, [f.notice['notification_id']])
                raise InterruptedError('after recovery bind')
            try:
                with patch.object(inv, 'admission_effects', abort):
                    commit(inv, ctx)
            except InterruptedError as exc:
                assert str(exc) == 'after recovery bind'
                interrupted.append(inv.session_id)
            else:
                raise AssertionError('missing bind cut')
            with shell['s5reopen'](f) as reader:
                assert reader.execute('SELECT current_session_id FROM tasks WHERE id=?',
                                      (f.parent,)).fetchone()[0] == f.origin
                assert not reader.execute('SELECT 1 FROM task_completion_recoveries').fetchone()
                assert not reader.execute('SELECT 1 FROM workflow_seq_inbox_deliveries WHERE session_id=?',
                                          (inv.session_id,)).fetchone()
            assert not inv.admitted and inv.recovery_deadline is None
            del f.deliveries[inv.session_id]  # discard observation of the rolled-back staging
        return commit(inv, ctx)

    with patch.object(TaskInvocation, '_commit_local', check_bind):
        await _advance(f, 'recover')
    _, _, sid, result_id = f.entries[-1]
    assert interrupted == [sid] and f.snapshots == [f.entries[0][2]]
    with shell['s5reopen'](f) as reader:
        row, = reader.execute('SELECT state,recovery_session_id,accepted_result_id FROM task_completion_recoveries')
        assert tuple(row) == ('callback_consumed', sid, result_id)
        assert not reader.execute("SELECT 1 FROM audit_log WHERE action='task_resumed_from_jobs'").fetchone()
        assert [tuple(r) for r in reader.execute('SELECT session_id,notification_id FROM workflow_seq_inbox_deliveries '
            'ORDER BY session_id')] == sorted((s, f.notice['notification_id']) for s in (f.origin, sid))
    check_failure_receipt(shell, f, sid, f.wait, f.result, f.notice, f.progress)
    print('PASS D6-R manager omission, provider resume, short pages and single receipt', flush=True)


async def _prefix(shell: dict, f: Any) -> None:
    await _configure(shell, f)
    response = await f.client.post(API, headers=f.auth,
        json=dict(owner=MANAGER, team='engineering', brief='Private return'))
    assert response.status_code == 200, response.status_code
    f.parent = response.json()['task_id']
    pending = f.db.get_task(f.parent)
    assert pending.status.value == 'pending' and pending.current_session_id is None
    if f.phase != 'ordinary':
        await _advance(f, 'start')
        if f.mode == 'manager_return':
            await _manager_return(shell, f)
            return
        for node in OUTCOMES:
            await _advance(f, node)
        assert f.conn.execute('SELECT state FROM workflow_seq_runs').fetchone()[0] == 'finished'
        await _advance(f, 'wait')
    await _advance(f, 'delegate')
    parent = f.db.get_task(f.parent)
    f.step, f.previous = parent.orchestration_step_count, parent.current_session_id
    child, = f.children
    assert f.entries[-1][2] == f.previous and shell['s6queue'](f) == [child]
    f.publish.reset_mock()
    f.child_wake.reset_mock()
    f.wake.reset_mock()
    if f.mode in ('pause', 'landed'):
        await _defer(shell, f, child)
    if f.mode == 'unlaunched':
        await _without_callback(f, child)
        assert f.db.get_task(child).status.value == 'failed' and not f.db.get_latest_task_result(child, WORKER, f.origin)
    else:
        if f.mode != 'landed':
            await _advance(f, 'child')
        assert f.db.get_task(child).status.value == 'completed'
    if f.phase == 'ordinary':
        f.committed = _child_snapshot(shell, f, child, 'retired')
        print('A7 retired launches/deliveries/results/attempts/rows', f.mode,
              len(f.launches), f.takes.count(child), len(f.committed[1]), len(f.attempts),
              f.conn.execute('SELECT count(*) FROM session_token_usage').fetchone()[0], flush=True)
        if f.mode == 'ordinary':
            assert len(f.committed[0]) == len(f.committed[1]) == 1
            assert not f.committed[2] and not f.consumptions
    if f.mode in RECOVERY_CASES:
        assert f.takes.count(child) == f.puts.count(child) == (2 if f.mode in ('pause', 'landed') else 1)
        assert f.puts.count(f.parent) == 2 and f.takes.count(f.parent) == 1
        assert f.queue._pending_counts[('scratch', f.parent)] == 1
        if f.mode in ('resume', 'pause'):
            _check_consumption(f, child)
        else:
            assert not f.consumptions and not f.committed[2]
            if f.mode == 'landed':
                landed, = f.committed[1]
                assert f.committed[1] == f.admitted[1]
                assert landed[:6] == (f.landed, 'integer', WORKER, f.origin, 'completed', 'Already landed')
            else:
                assert not f.committed[1]
        original, = f.returns
        assert original.task_executor == 'codex'
        assert len(set(f.launches)) == len(f.launches) == (2 if f.mode in ('resume', 'pause') else 1)
        if f.mode == 'unlaunched':
            assert original._codex_origin is None
        else:
            origin = original._codex_origin
            assert (origin.org, origin.task_id, origin.agent, origin.session_id, origin.requested_model_provider) == (
                'scratch', child, WORKER, f.origin, 'qa-private')
            if f.mode == 'landed':
                assert len(f.committed[0]) == 1
    claims = f.conn.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,accepted_result_id,state '
        'FROM task_completion_recoveries WHERE task_id=?', (child,)).fetchall()
    if f.mode in ('resume','pause'):
        claim, = claims
        assert tuple(claim) == (f.origin, f.entries[-1][2], f.provider_id, f.entries[-1][3], 'callback_consumed')
        assert len(f.attempts) == 2
        from runtime.orchestrator.usage_read_model import read_efficiency, read_workload
        from datetime import timedelta
        end = datetime.now(timezone.utc) + timedelta(seconds=1)
        window = dict(now=end, timezone_name='UTC')
        workload = read_workload(f.db, **window)
        runs = {row['agent']: row['current']['task_runs'] for row in workload['agents']}
        print('A7 workload worker/manager', f.mode, runs.get(WORKER), runs.get(MANAGER), flush=True)
        assert runs == {WORKER: 2, MANAGER: f.step}
        assert read_efficiency(f.db, **window)['rows'] == []
        stats = read_efficiency(f.db, **window, executor='codex', model='gpt-5-target')
        assert stats['unattributed']['current']['recovery'] == 1
        rows = {r['run_type']: r['current'] for r in stats['rows']}
        worker = rows['worker_task']
        assert worker['runs'] == worker['usage_coverage']['known'] == worker['usage_coverage']['total'] == 1
        assert [worker[k]['value'] for k in ('fresh_input', 'reread', 'output')] == [36, 17, 11]
        print('A7 cohort worker/manager/recovery', f.mode, worker['runs'], rows['manager_decision']['runs'],
              stats['unattributed']['current']['recovery'], flush=True)
        assert rows['manager_decision']['runs'] == f.step
        assert sum(row['runs'] for row in rows.values()) == f.step + 1
    else:
        assert not claims and len(f.attempts) == int(f.phase == 'ordinary')
    shell['check_usage'](f, 'A7 ' + f.mode)
    assert any(call.args[1] == child for call in f.child_wake.call_args_list)
    assert any(call.args[1] == f.parent for call in f.publish.call_args_list)
    assert shell['s6queue'](f) == [f.parent]
    if f.phase != 'ordinary':
        assert any(call.args[0] == f.parent for call in f.wake.call_args_list)
        _parked(f)
    if f.phase in ('periodic', 'lose'):
        await _advance(f, 'loss', drop=True)
        await _drained(f)
        _parked(f)
        print('LOSS after dequeue', f.parent, f.step, f.previous, child, f.takes, flush=True)


async def _finish(f: Any) -> None:
    if f.phase in ('boot', 'periodic'):
        _parked(f)
        wakes = sum(call.args[0] == f.parent for call in f.wake.call_args_list)
        assert wakes, 'target never reached by recovery'
        print('RECOVERY', f.phase, 'wakes', wakes, 'pending', f.queue._queue.qsize(),
              'parent puts/takes', f.puts.count(f.parent), f.takes.count(f.parent),
              'inbox pending', bool(observation(f.db, f.parent)['pending']), flush=True)
    await _advance(f, 'done')
    await _drained(f)
    parent = f.db.get_task(f.parent)
    assert not f.actions and parent.status.value == 'completed'
    assert parent.orchestration_step_count == f.step + 1
    assert f.entries[-1][1] == f.parent and f.entries[-1][2] != f.previous
    events = f.db.get_audit_logs(f.parent)
    starts = [row['payload'] for row in events if row['action'] == 'session_start']
    assert len(starts) == sum(row['action'] == 'session_end' for row in events) == f.step + 1
    assert all(row['invocation_purpose'] == 'manager_decision' for row in starts)
    assert sum(row['session_id'] == f.entries[-1][2] for row in starts) == 1
    assert sum(row['action'] == 'orchestration_step' and row['payload']['step_number'] == f.step + 1
               for row in events) == 1
    workflow = int(f.phase != 'ordinary')
    counts = tuple(f.conn.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in (
        'workflow_seq_runs', 'workflow_seq_visits', 'task_results', 'workflow_seq_consumed_notifications'))
    if f.mode == 'unlaunched':
        assert counts == (0, 0, f.step + 1, 0), counts
    else:
        assert counts == (workflow, 4 * workflow, f.step + 2 + 4 * workflow, workflow), counts
    print('ONE', f.phase, f.parent, f.step, f.step + 1, f.previous, f.entries[-1][2], counts, flush=True)


async def _arm(shell: dict, phase: str, scratch: str) -> None:
    mode = phase
    if mode in RECOVERY_CASES or mode == 'linked':
        phase = 'ordinary'
    shell['usage_failures'] = []
    home = Path(scratch).resolve()
    os.environ['HAPPYRANCH_DAEMON_HOME'] = str(home)
    for key in ('HAPPYRANCH_TASK_TMP_ROOT', 'HAPPYRANCH_TASK_SCRATCH_MANIFEST'):
        os.environ.pop(key, None)
    lock = acquire_daemon_lock(home)
    prepare_layout_references()
    if phase != 'boot':
        _initialize(shell, home, mode)
    else:
        assert lock.proof.proven
    record_daemon_pid(home)
    runtime = RuntimeDir.load(home / 'runtime')
    assert runtimes.load().active == runtime.root
    loop = asyncio.get_running_loop()
    with ExitStack() as stack:
        stack.enter_context(patch('runtime.platform.backend_factory.select_session_backend',
                                  return_value=MacOSProcessGroupBackend()))
        state = await asyncio.to_thread(DaemonState.from_runtime, runtime, shell['Settings'](),
                                        startup_lock_proof=lock.proof)
        queue = state.queue
        queue.bind_loop(loop)
        try:
            assert not state.broken_orgs, state.broken_orgs
            org = state.orgs['scratch']
            f = SimpleNamespace(org=org, root=org.root, db=org.db, conn=org.db._conn, queue=queue,
                db_path=shell['OrgPaths'](org.root).db_path, coordinator=state.profile_coordinator,
                auth={'x-happyranch-surface': 'cli', 'authorization': 'Bearer synthetic-setup-founder'},
                primary=shell['CODING'], catalog=shell['dr_catalog'](), phase=phase,
                mode=mode, provider_id='10000000-0000-4000-8000-000000000002',
                entries=[], snapshots=[], children=[], actions=['done'])
            if phase == 'boot':
                f.parent, f.step, f.previous, child = json.loads((home / 'loss.json').read_text())
                f.children.append(child)
            else:
                f.actions = (['start', 'wait'] if phase != 'ordinary' else []) + ['delegate', 'done']
            if phase == 'ordinary':
                shell['usage_register'](f)
            _instrument(stack, shell, f)
            await asyncio.to_thread(_initialize_runnable_startup, state, lock_proof=lock.proof)
            assert state.orgs.get('scratch') is org and not state.broken_orgs
            state.host_cleanup_recovery.start()
            validation = getattr(f.db, '_coding_startup_validation', None)
            if validation is not None:
                validation.start(state, org)
            await discover_completed_workflow_handoffs(state)
            await _wire_then_start_workers(state, loop)
            if validation is not None:
                await asyncio.wait_for(asyncio.shield(validation.task), 30)
            assert org.orchestrator._sessions is org.sessions and org.orchestrator._queue is queue
            assert org.orchestrator._host_supervisor is state.host_supervisor
            assert not org.db.recover_orphaned_running_jobs(now_iso=datetime.now(timezone.utc).isoformat())
            attach_jobs_resume_main_loop(loop, lambda slug: state.orgs[slug].orchestrator)
            assert not org.db.list_tasks_blocked_on_jobs()
            await discover_pause_work(org, queue)
            with f.db.coherent_read_view() as conn:
                layout = shell['validate_workflow_schema'](conn, expected_org_slug='scratch')
                budget = _ReadBudget()
                with _sql_budget(conn, budget):
                    _, indexed = session_mode(conn, budget)
                structures = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema "
                    "WHERE name IN ('workflow_seq_pending','workflow_seq_live_children')")}
                assert len(structures) == 2 * int(indexed) and indexed != shell['pr2_classic']
                print('LAYOUT', layout, 'indexed', indexed, flush=True)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                         base_url='http://private') as f.client:
                if mode == 'linked':
                    await _linked(shell, f)
                    assert not shell['usage_failures'], shell['usage_failures']
                    return
                if phase != 'boot':
                    await _prefix(shell, f)
                    assert not shell['usage_failures'], shell['usage_failures']
                    if mode == 'manager_return':
                        return
                if phase == 'lose':
                    (home / 'loss.json').write_text(json.dumps((f.parent, f.step, f.previous, f.children[0])))
                    return
                if phase == 'periodic':
                    f.wake.reset_mock()
                    for _ in range(2):
                        await sweep_sequential(org, queue, publish=True)
                        await discover_pause_work(org, queue)
                await _finish(f)
                if mode in RECOVERY_CASES:
                    assert f.puts.count(f.parent) == f.takes.count(f.parent) == 2
                    assert len(f.entries) == 2 + int(mode in ('resume', 'pause'))
                    before = (list(f.launches), list(f.entries), list(f.puts), list(f.takes), len(f.consumptions))
                    await discover_pause_work(org, queue)
                    await _drained(f)
                    assert (f.launches, f.entries, f.puts, f.takes, len(f.consumptions)) == before
                    assert _child_snapshot(shell, f, f.children[0], 'replay') == f.committed
                    assert all(proc.poll() is not None for proc in f.processes)
                    shell['check_usage'](f, 'A7 terminal ' + mode)
                    assert not shell['usage_failures'], shell['usage_failures']
        finally:
            await queue.stop(timeout=30)
            await state.close_all()
            state.metrics_store.close()
