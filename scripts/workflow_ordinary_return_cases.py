"""Private worker-level cases for the schema shell's ordinary_return selector."""
from __future__ import annotations

import asyncio
import base64
from contextlib import closing, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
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


def run_cases(shell: dict) -> None:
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
    for phases in [('ordinary',), ('intact',), ('periodic',), ('lose', 'boot')]:
        with tempfile.TemporaryDirectory(prefix='ordinary-return-') as scratch:
            for phase in phases:
                print('BEGIN ordinary return', phase, sys.executable, sys.version, flush=True)
                result = subprocess.run([sys.executable, '-c', child, phase, scratch,
                    *flags, '--sequential=ordinary_return'], input=shell['schema_source'], text=True)
                if result.returncode:
                    failures.append((phase, result.returncode))
                    break
        # A broken positive control cannot establish a recovery regression.
        if failures and phases[0] in ('ordinary', 'intact'):
            break
    assert not failures, failures


def _initialize(shell: dict, home: Path) -> None:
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
            enrolled_at=None, system_prompt='Private ordinary return test')
        (root / 'org/agents' / (name + '.md')).write_text(shell['render_agent_text'](agent))
    paths = shell['OrgPaths'](root)
    with closing(shell['initialize_fresh_org_database'](paths.db_path, expected_org_slug='scratch')) as db:
        shell['initialize_fresh_reviewer_agents'](paths, db)
    binary = home / 'private-codex'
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
    if task_id == f.parent:
        assert task.team == 'engineering' and agent == MANAGER and task.block_kind is None
        body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        f.source = task
        action = f.actions.pop(0)
        if action == 'start':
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
                assert f.snapshots.count(sid) == 1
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
    response = await f.client.post(API + '/' + task_id + '/completion', headers=f.auth, json=body)
    assert response.status_code == 200, (action, response.status_code)
    row, = f.conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? AND session_id=?',
        (task_id, agent, sid))
    assert type(row[0]) is int
    f.entries.append((action, task_id, sid, row[0]))
    print('ENTRY callback', action, task_id, agent, sid, task.orchestration_step_count, row[0], flush=True)


def _instrument(stack: ExitStack, shell: dict, f: Any) -> None:
    loop = asyncio.get_running_loop()
    queue = f.queue
    get, consume, put = queue._queue.get, queue._consume, queue._queue._put
    delegate = f.db.try_delegate
    snapshot = sequential_initiator.snapshot_delivery
    f.permits = asyncio.Semaphore(0)
    f.retired = asyncio.Queue()
    f.errors = []
    f.takes = []
    f.puts = []
    f.drop = False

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
        f.snapshots.append(sid)
        return result

    def provider(cmd: Any, workspace: Path, session_id: str, timeout_seconds: int, **kwargs: Any) -> ExecutorResult:
        try:
            pending = asyncio.run_coroutine_threadsafe(
                _callback(shell, f, session_id, kwargs['input_text']), loop)
            pending.result(timeout=20)
        except BaseException as exc:
            f.errors.append(exc)
            raise
        return ExecutorResult(success=True, duration_seconds=0, session_id=session_id, returncode=0)

    stack.enter_context(patch.object(queue._queue, 'get', gated_get))
    stack.enter_context(patch.object(queue._queue, '_put', trace_put))
    stack.enter_context(patch.object(queue, '_consume', dispatch))
    stack.enter_context(patch.object(f.db, 'try_delegate', spawn))
    stack.enter_context(patch.object(sequential_initiator, 'snapshot_delivery', observe_snapshot))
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
        assert task_id == f.parent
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
    await _advance(f, 'child')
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
        print('RECOVERY', f.phase, 'wakes', wakes, 'pending', f.queue._queue.qsize(), flush=True)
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
    assert counts == (workflow, 4 * workflow, f.step + 2 + 4 * workflow, workflow), counts
    print('ONE', f.phase, f.parent, f.step, f.step + 1, f.previous, f.entries[-1][2], counts, flush=True)


async def _arm(shell: dict, phase: str, scratch: str) -> None:
    home = Path(scratch).resolve()
    os.environ['HAPPYRANCH_DAEMON_HOME'] = str(home)
    for key in ('HAPPYRANCH_TASK_TMP_ROOT', 'HAPPYRANCH_TASK_SCRATCH_MANIFEST'):
        os.environ.pop(key, None)
    lock = acquire_daemon_lock(home)
    prepare_layout_references()
    if phase != 'boot':
        _initialize(shell, home)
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
                entries=[], snapshots=[], children=[], actions=['done'])
            if phase == 'boot':
                f.parent, f.step, f.previous, child = json.loads((home / 'loss.json').read_text())
                f.children.append(child)
            else:
                f.actions = (['start', 'wait'] if phase != 'ordinary' else []) + ['delegate', 'done']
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
                if phase != 'boot':
                    await _prefix(shell, f)
                if phase == 'lose':
                    (home / 'loss.json').write_text(json.dumps((f.parent, f.step, f.previous, f.children[0])))
                    return
                if phase == 'periodic':
                    f.wake.reset_mock()
                    for _ in range(2):
                        await sweep_sequential(org, queue, publish=True)
                        await discover_pause_work(org, queue)
                await _finish(f)
        finally:
            await queue.stop(timeout=30)
            await state.close_all()
            state.metrics_store.close()
